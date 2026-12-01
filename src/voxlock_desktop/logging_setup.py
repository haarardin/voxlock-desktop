"""Application logging for field diagnostics without recording microphone content."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys

from PySide6.QtCore import QSettings

LOGGING_SETTING_KEY = "diagnostic_logging_enabled"
LOGGING_BACKUP_COUNT = 2


class PrivateRotatingHandler(RotatingFileHandler):
    """Private rotating logs that cannot reopen after being disabled."""

    def __init__(self, *args, **kwargs):
        self._recording_enabled = True
        super().__init__(*args, **kwargs)

    def emit(self, record):
        # A concurrent worker may have captured this handler reference just
        # before the Settings toggle detached and closed it. Ignore that late
        # emit instead of reopening the file (Windows blocks its deletion).
        if self._recording_enabled:
            super().emit(record)

    def close(self):
        # Handler.handle() and FileHandler.close() share a reentrant lock.
        # Set the flag under that lock to prevent a late emit reopening it.
        self.acquire()
        try:
            self._recording_enabled = False
            super().close()
        finally:
            self.release()

    def _open(self):
        fd = os.open(self.baseFilename, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        if os.name == "posix":
            os.chmod(self.baseFilename, 0o600)
        return os.fdopen(fd, self.mode, encoding=self.encoding or "utf-8")


def log_file() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "VoxLockDesktop"
    elif sys.platform == "darwin":
        return Path.home() / "Library" / "Logs" / "VoxLockDesktop" / "voxlock-desktop.log"
    else:
        base = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local" / "state"))) / "voxlock-desktop"
    return base / "logs" / "voxlock-desktop.log"


def is_diagnostic_logging_enabled() -> bool:
    """Persist across launches on both Windows registry and Linux Qt settings."""
    return QSettings("VoxLock", "VoxLockDesktop").value(
        LOGGING_SETTING_KEY, True, type=bool
    )


def configure_logging(debug: bool = False, enabled: bool = True) -> Path:
    """Configure diagnostics without touching filesystem when logging is disabled."""
    path = log_file()
    root = logging.getLogger("voxlock_desktop")
    root.propagate = False
    for handler in root.handlers[:]:
        root.removeHandler(handler)
        handler.close()
    if not enabled:
        # Child loggers inherit this effective level; no StreamHandler or file
        # handler is left open, and restarting with logging off creates no file.
        root.setLevel(logging.CRITICAL + 1)
        root.addHandler(logging.NullHandler())
        return path

    root.setLevel(logging.DEBUG if debug else logging.INFO)
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    # PyInstaller --windowed / --noconsole sets sys.stderr to None on Windows.
    # A StreamHandler with no stream would raise while logging even the
    # startup message, masking the download failure we need to display.
    if sys.stderr is not None:
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(formatter)
        root.addHandler(console)
    else:
        root.addHandler(logging.NullHandler())

    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name == "posix":
            os.chmod(path.parent, 0o700)
        handler = PrivateRotatingHandler(
            str(path), maxBytes=1_000_000, backupCount=LOGGING_BACKUP_COUNT, encoding="utf-8"
        )
        handler.setFormatter(formatter)
        root.addHandler(handler)
    except OSError:
        root.exception("Unable to create persistent log %s", path)

    root.info("VoxLock Desktop diagnostics started (debug=%s)", debug)
    root.info("Log file: %s", path)
    return path


def delete_saved_logs() -> tuple[int, int]:
    """Delete only VoxLock's rotating diagnostic logs, never models/audio/data.

    The caller must disable logging first, so all of our file handles are
    closed before unlinking, including on Windows.
    """
    logger = logging.getLogger("voxlock_desktop")
    if any(isinstance(handler, RotatingFileHandler) for handler in logger.handlers):
        raise RuntimeError("Disable diagnostic logging before deleting log files.")
    path = log_file()
    count, total_bytes = 0, 0
    for suffix in ("", *(f".{i}" for i in range(1, LOGGING_BACKUP_COUNT + 1))):
        candidate = path.with_name(path.name + suffix)
        try:
            total_bytes += candidate.stat().st_size
            candidate.unlink()
            count += 1
        except FileNotFoundError:
            pass
    return count, total_bytes

"""Application logging for field diagnostics without recording microphone content."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys


class PrivateRotatingHandler(RotatingFileHandler):
    """Create log files readable only by the current user on POSIX."""

    def _open(self):
        fd = os.open(self.baseFilename, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        if os.name == "posix":
            os.chmod(self.baseFilename, 0o600)
        return os.fdopen(fd, self.mode, encoding=self.encoding or "utf-8")


def log_file() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "VoxLockDesktop"
    else:
        base = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local" / "state"))) / "voxlock-desktop"
    return base / "logs" / "voxlock-desktop.log"


def configure_logging(debug: bool = False) -> Path:
    path = log_file()
    root = logging.getLogger("voxlock_desktop")
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    for handler in root.handlers[:]:
        root.removeHandler(handler)
        handler.close()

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
            str(path), maxBytes=1_000_000, backupCount=2, encoding="utf-8"
        )
        handler.setFormatter(formatter)
        root.addHandler(handler)
    except OSError:
        root.exception("Unable to create persistent log %s", path)

    root.info("VoxLock Desktop diagnostics started (debug=%s)", debug)
    root.info("Log file: %s", path)
    return path

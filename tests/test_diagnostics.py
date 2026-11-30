"""Regression tests for Linux capture timeouts and field diagnostics."""
from __future__ import annotations

import logging
import os
import stat
import time

import pytest

from voxlock_desktop.devices import _read_exact_timeout
from voxlock_desktop.logging_setup import configure_logging


@pytest.mark.skipif(os.name == "nt", reason="POSIX select() supports pipes; Windows does not.")
def test_capture_stall_is_bounded():
    read_fd, write_fd = os.pipe()
    try:
        with os.fdopen(read_fd, "rb", buffering=0) as pipe:
            started = time.monotonic()
            with pytest.raises(TimeoutError, match="No microphone audio"):
                _read_exact_timeout(pipe, 16, timeout=0.03)
            assert time.monotonic() - started < 1.0
    finally:
        os.close(write_fd)


@pytest.mark.skipif(os.name == "nt", reason="POSIX select() supports pipes; Windows does not.")
def test_capture_reads_short_chunks():
    read_fd, write_fd = os.pipe()
    try:
        os.write(write_fd, b"sample-stream")
        with os.fdopen(read_fd, "rb", buffering=0) as pipe:
            assert _read_exact_timeout(pipe, 13, timeout=0.1) == b"sample-stream"
    finally:
        os.close(write_fd)


def test_persistent_logging(tmp_path, monkeypatch):
    if os.name == "nt":
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    else:
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    path = configure_logging(debug=True)
    logger = logging.getLogger("voxlock_desktop.test")
    logger.info("TEST: started enrollment")
    for handler in logging.getLogger("voxlock_desktop").handlers:
        handler.flush()
    assert path.is_file()
    assert "TEST: started enrollment" in path.read_text(encoding="utf-8")
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    for handler in logging.getLogger("voxlock_desktop").handlers[:]:
        logging.getLogger("voxlock_desktop").removeHandler(handler)
        handler.close()


def test_windowed_executable_logging_without_stdout_or_stderr(tmp_path, monkeypatch):
    """PyInstaller --windowed can set both standard streams to None on Windows."""
    from voxlock_desktop import logging_setup

    monkeypatch.setattr(logging_setup, "log_file", lambda: tmp_path / "win-gui.log")
    root = logging.getLogger("voxlock_desktop")
    try:
        # Restore the process-wide streams before assertions / test reporting.
        with monkeypatch.context() as mp:
            mp.setattr(logging_setup.sys, "stderr", None)
            mp.setattr(logging_setup.sys, "stdout", None)
            path = logging_setup.configure_logging(debug=True)
            root.info("windowed downloader started")
            for handler in root.handlers:
                handler.flush()
        assert path.is_file()
        assert "windowed downloader started" in path.read_text(encoding="utf-8")
    finally:
        for handler in root.handlers[:]:
            root.removeHandler(handler)
            handler.close()


def test_disabled_logging_creates_no_file_and_can_delete_old_logs(tmp_path, monkeypatch):
    from voxlock_desktop import logging_setup

    path = tmp_path / "logs" / "voxlock-desktop.log"
    monkeypatch.setattr(logging_setup, "log_file", lambda: path)
    root = logging.getLogger("voxlock_desktop")
    child = logging.getLogger("voxlock_desktop.engine")
    try:
        logging_setup.configure_logging(enabled=False)
        child.error("Do not write this message")
        assert not path.exists()
        assert not path.parent.exists()

        logging_setup.configure_logging(enabled=True)
        child.info("Last diagnostic entry")
        for handler in root.handlers:
            handler.flush()
        assert path.exists()
        assert b"Last diagnostic entry" in path.read_bytes()

        logging_setup.configure_logging(enabled=False)
        before = path.read_bytes()
        child.error("Must not append after switch off")
        assert path.read_bytes() == before

        unrelated = path.parent / "voice_profile.wav"
        unrelated.write_bytes(b"keep")
        backup = path.with_name(path.name + ".1")
        backup.write_text("old archived logs", encoding="utf-8")
        count, saved_bytes = logging_setup.delete_saved_logs()
        assert count == 2
        assert saved_bytes >= len(before)
        assert not path.exists()
        assert not backup.exists()
        assert unrelated.read_bytes() == b"keep"
    finally:
        logging_setup.configure_logging(enabled=False)


def test_log_preference_survives_settings_reload():
    from PySide6.QtCore import QSettings
    from voxlock_desktop.logging_setup import LOGGING_SETTING_KEY, is_diagnostic_logging_enabled

    settings = QSettings("VoxLock", "VoxLockDesktop")
    was_set = settings.contains(LOGGING_SETTING_KEY)
    old = settings.value(LOGGING_SETTING_KEY)
    try:
        settings.setValue(LOGGING_SETTING_KEY, False)
        settings.sync()
        assert is_diagnostic_logging_enabled() is False
        settings.setValue(LOGGING_SETTING_KEY, True)
        settings.sync()
        assert is_diagnostic_logging_enabled() is True
    finally:
        if was_set:
            settings.setValue(LOGGING_SETTING_KEY, old)
        else:
            settings.remove(LOGGING_SETTING_KEY)
        settings.sync()

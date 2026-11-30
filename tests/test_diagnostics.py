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

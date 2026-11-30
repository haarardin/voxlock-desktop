"""Cross-platform GUI single-instance lock and activation tests."""
from __future__ import annotations

import os
import subprocess
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
import pytest

from voxlock_desktop.single_instance import SingleInstance


def _app():
    return QApplication.instance() or QApplication([])


def test_second_instance_is_refused_and_first_receives_activation(tmp_path):
    app = _app()
    first = SingleInstance(tmp_path)
    second = SingleInstance(tmp_path)
    seen = []
    try:
        assert first.acquire()
        first.listen(lambda: seen.append("activate"))
        assert not second.acquire()
        assert second.activate_existing()
        deadline = time.monotonic() + 2
        while not seen and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert seen == ["activate"]
    finally:
        second.release()
        first.release()


def test_lock_is_released_and_can_be_reacquired(tmp_path):
    first = SingleInstance(tmp_path)
    assert first.acquire()
    first.release()
    second = SingleInstance(tmp_path)
    try:
        assert second.acquire()
    finally:
        second.release()


def test_existing_process_prevents_a_second_gui_even_without_ipc(tmp_path):
    first = SingleInstance(tmp_path)
    second = SingleInstance(tmp_path)
    try:
        assert first.acquire()
        assert not second.acquire()
        # An unavailable IPC listener only affects focus, not uniqueness.
        assert not second.activate_existing()
    finally:
        second.release()
        first.release()


def test_stale_lock_is_reclaimed_after_child_process_crash(tmp_path):
    _app()
    script = (
        "import os\n"
        "from pathlib import Path\n"
        "from voxlock_desktop.single_instance import SingleInstance\n"
        f"instance = SingleInstance(Path({str(tmp_path)!r}))\n"
        "assert instance.acquire()\n"
        "os._exit(0)\n"
    )
    child = subprocess.run([sys.executable, "-c", script],
                           capture_output=True, text=True, timeout=15)
    assert child.returncode == 0, child.stderr
    again = SingleInstance(tmp_path)
    try:
        assert again.acquire()
    finally:
        again.release()

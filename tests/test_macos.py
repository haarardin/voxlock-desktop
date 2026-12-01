"""macOS routing contracts, permission-safe callbacks and local data paths."""
from types import SimpleNamespace
import sys
import threading
import time

import numpy as np
import pytest

from voxlock_desktop import devices, engine, model_store, logging_setup


def mock_core_audio(monkeypatch):
    items = [
        {"name": "MacBook Microphone", "max_input_channels": 1,
         "max_output_channels": 0, "hostapi": 0, "default_samplerate": 16000},
        {"name": "MacBook Speakers", "max_input_channels": 0,
         "max_output_channels": 2, "hostapi": 0, "default_samplerate": 48000},
        {"name": "BlackHole 2ch", "max_input_channels": 2,
         "max_output_channels": 2, "hostapi": 0, "default_samplerate": 16000},
    ]
    class Stream:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.closed = False
            self.active = False
        def start(self): self.active = True
        def abort(self): self.active = False
        def close(self):
            self.closed = True
            self.active = False
    fake = SimpleNamespace(query_devices=lambda index=None: items if index is None else items[index],
                           query_hostapis=lambda: [{"name": "Core Audio"}],
                           InputStream=Stream, OutputStream=Stream)
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    monkeypatch.setattr(devices, "is_linux", lambda: False)
    monkeypatch.setattr(devices, "is_windows", lambda: False)
    monkeypatch.setattr(devices, "is_macos", lambda: True)
    return fake


def test_mac_lists_only_microphones_and_blackhole_output(monkeypatch):
    mock_core_audio(monkeypatch)
    assert [d.key for d in devices.list_inputs()] == ["0"]
    assert [d.key for d in devices.list_outputs()] == ["2"]
    with pytest.raises(RuntimeError, match="not physical speakers"):
        devices.MacOSSession("0", "1").open()
    with pytest.raises(RuntimeError, match="not BlackHole"):
        devices.MacOSSession("2").open()
    with pytest.raises(RuntimeError, match="Select BlackHole"):
        devices.make_session("0")


def test_mac_stereo_callback_routing_and_silence(monkeypatch):
    mock_core_audio(monkeypatch)
    session = devices.make_session("0", "2")
    session.open()
    try:
        assert session.capture.kwargs["channels"] == 1
        assert session.playback.kwargs["channels"] == 2
        audio = np.arange(640, dtype=np.float32) / 640
        session._capture_callback(audio[:, None], 640, None, None)
        assert np.array_equal(session.read(), audio)
        out = np.ones((640, 2), dtype=np.float32)
        session._playback_callback(out, 640, None, None)
        assert not out.any()
        session.write(audio)
        session._playback_callback(out, 640, None, None)
        assert np.array_equal(out[:, 0], audio)
        assert np.array_equal(out[:, 1], audio)
        session.write(audio)
        session.abort_capture()
        session._playback_callback(out, 640, None, None)
        assert not out.any()
        with pytest.raises(RuntimeError, match="cancelled"):
            session.read()
    finally:
        session.close()


def test_mac_enrollment_without_blackhole(monkeypatch):
    mock_core_audio(monkeypatch)
    session = devices.make_session("0", create_output=False)
    session.open()
    try:
        assert session.capture is not None
        assert session.playback is None
        errors = []
        def read():
            try: session.read()
            except RuntimeError as exc: errors.append(str(exc))
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        time.sleep(.02)
        session.abort_capture()
        reader.join(.5)
        assert not reader.is_alive()
        assert errors and "cancelled" in errors[0]
    finally:
        session.close()


def test_mac_native_paths_outside_application(monkeypatch, tmp_path):
    from pathlib import Path
    monkeypatch.delenv("VOXLOCK_MODEL_DIR", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(model_store.platform, "system", lambda: "Darwin")
    expected = tmp_path / "Library/Application Support/VoxLockDesktop"
    assert engine.data_directory() == expected
    assert model_store.local_model_directory() == expected / model_store.MODEL_SUBDIR
    # Patch only platform identification in the logging helper, not os.name.
    monkeypatch.setattr(logging_setup.sys, "platform", "darwin")
    if logging_setup.os.name != "nt":
        assert logging_setup.log_file() == tmp_path / "Library/Logs/VoxLockDesktop/voxlock-desktop.log"


def test_mac_resampling_emits_fixed_model_frames_and_lost_output_fails(monkeypatch):
    fake = mock_core_audio(monkeypatch)
    original_query = fake.query_devices
    def query(index=None):
        value = original_query(index)
        if index is None:
            return [dict(item, default_samplerate=48000) for item in value]
        return dict(value, default_samplerate=48000)
    fake.query_devices = query
    session = devices.make_session("0", "2")
    session.open()
    try:
        # Fixed-size native blocks, with streaming resampler startup delay.
        for _ in range(4):
            session._capture_callback(np.ones((1920, 1), dtype=np.float32)*.1,
                                      1920, None, None)
        assert session.read().shape == (devices.BLOCK,)
        assert session.read().shape == (devices.BLOCK,)
        session.playback.active = False
        with pytest.raises(RuntimeError, match="BlackHole playback stopped"):
            session.write(np.zeros(devices.BLOCK, dtype=np.float32))
    finally:
        session.close()


def test_mac_permission_denied_blocks_capture_and_pending_request_is_unique(monkeypatch):
    from PySide6.QtCore import Qt
    from voxlock_desktop import ui
    calls = []

    class PermissionHost:
        status = Qt.PermissionStatus.Denied
        def checkPermission(self, permission):
            return self.status
        def requestPermission(self, permission, context, callback):
            calls.append(callback)

    class Window:
        _microphone_permission_pending = False
        _quit_requested = False
        def notify(self, message, **kwargs):
            calls.append(message)
        def refresh_devices(self):
            calls.append("refreshed")
        def _microphone_permission_finished(self, permission):
            ui.MainWindow._microphone_permission_finished(self, permission)

    host = PermissionHost()
    window = Window()
    monkeypatch.setattr(ui, "is_macos", lambda: True)
    monkeypatch.setattr(ui.sys, "frozen", True, raising=False)
    monkeypatch.setattr(ui, "QApplication", SimpleNamespace(instance=lambda: host))
    check = ui.MainWindow._microphone_permission_granted
    assert not check(window)
    assert "denied" in calls[-1]
    host.status = Qt.PermissionStatus.Undetermined
    assert not check(window)
    assert not check(window)
    callbacks = [call for call in calls if callable(call)]
    assert len(callbacks) == 1
    callbacks[0](SimpleNamespace(status=lambda: Qt.PermissionStatus.Granted))
    assert not window._microphone_permission_pending
    assert "refreshed" in calls
    host.status = Qt.PermissionStatus.Granted
    assert check(window)

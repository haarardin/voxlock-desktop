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
    from voxlock_desktop import ui
    calls = []
    statuses = ["denied"]

    class Window:
        _microphone_permission_pending = False
        _quit_requested = False
        def notify(self, message, **kwargs):
            calls.append(message)
        def refresh_devices(self):
            calls.append("refreshed")
        def _microphone_permission_finished(self, granted):
            ui.MainWindow._microphone_permission_finished(self, granted)

    window = Window()
    window.microphone_permission_result = SimpleNamespace(emit=window._microphone_permission_finished)
    monkeypatch.setattr(ui, "is_macos", lambda: True)
    monkeypatch.setattr(ui.sys, "frozen", True, raising=False)
    monkeypatch.setattr(ui.macos_permissions, "microphone_status", lambda: statuses[0])
    monkeypatch.setattr(ui.macos_permissions, "request_microphone", lambda callback: calls.append(callback))
    check = ui.MainWindow._microphone_permission_granted
    assert not check(window)
    assert "denied" in calls[-1]
    statuses[0] = "undetermined"
    assert not check(window)
    assert not check(window)
    callbacks = [call for call in calls if callable(call)]
    assert len(callbacks) == 1
    callbacks[0](True)
    assert not window._microphone_permission_pending
    assert "refreshed" in calls
    statuses[0] = "granted"
    assert check(window)


def test_native_permission_maps_restricted_and_unknown_to_denied(monkeypatch):
    from voxlock_desktop import macos_permissions
    state = [3]
    callbacks = []
    fake = SimpleNamespace(
        AVCaptureDevice=SimpleNamespace(
            authorizationStatusForMediaType_=lambda media: state[0],
            requestAccessForMediaType_completionHandler_=lambda media, cb: cb(1)),
        AVMediaTypeAudio="audio",
        AVAuthorizationStatusAuthorized=3,
        AVAuthorizationStatusNotDetermined=0,
    )
    monkeypatch.setitem(sys.modules, "AVFoundation", fake)
    for value, expected in [(0, "undetermined"), (1, "denied"), (2, "denied"),
                            (3, "granted"), (99, "denied")]:
        state[0] = value
        assert macos_permissions.microphone_status() == expected
    macos_permissions.request_microphone(callbacks.append)
    assert callbacks == [True]


def test_mac_permission_callback_is_queued_to_gui_thread(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from voxlock_desktop import ui
    app = QApplication.instance() or QApplication([])
    window = ui.MainWindow(enable_tray=False)
    calls = []
    monkeypatch.setattr(window, "refresh_devices", lambda: calls.append(threading.get_ident()))
    main_thread = threading.get_ident()
    worker = threading.Thread(target=lambda: window.microphone_permission_result.emit(True))
    worker.start()
    worker.join(1)
    assert not calls
    app.processEvents()
    assert calls == [main_thread]
    window.deleteLater()
    app.processEvents()


def test_native_quit_menu_routes_through_worker_shutdown(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QAction
    from voxlock_desktop import ui
    app = QApplication.instance() or QApplication([])
    calls = []
    monkeypatch.setattr(ui, "is_macos", lambda: True)
    monkeypatch.setattr(ui.MainWindow, "quit_app", lambda self: calls.append("quit"))
    window = ui.MainWindow(enable_tray=False)
    assert window.native_quit_action.menuRole() == QAction.MenuRole.QuitRole
    window.native_quit_action.trigger()
    assert calls == ["quit"]
    window.deleteLater()
    app.processEvents()

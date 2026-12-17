"""Offscreen UI smoke test: verify all pages and controls can be constructed."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from voxlock_desktop.ui import MainWindow


def test_window_construction_and_navigation():
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    assert window.pages.count() == 4
    assert window.start_button.text()
    assert window.record_button.text()
    window.navigate(1)
    assert window.pages.currentIndex() == 1
    window.navigate(0)
    assert window.pages.currentIndex() == 0
    window.tray.hide() if window.tray else None
    window.deleteLater()
    app.processEvents()


def test_loading_can_be_cancelled_without_starting_audio(monkeypatch):
    from voxlock_desktop import ui
    from voxlock_desktop.engine import IsolationWorker
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.input_combo.clear()
    window.input_combo.addItem("Mock microphone", "mock")
    window.auto_mode.setChecked(True)
    monkeypatch.setattr(ui, "is_linux", lambda: True)
    monkeypatch.setattr(IsolationWorker, "start", lambda worker: None)
    window.start_processing()
    assert window.start_button.isEnabled()
    assert "Cancel Startup" in window.start_button.text()
    assert window.worker is not None
    window.stop_processing()
    assert window.worker.cancelled.is_set()
    # A delayed ready signal must not reactivate the already cancelled worker.
    window._processing_ready("Mock virtual microphone")
    assert "Isolation Active" not in window.status.text()
    window._worker_finished()
    assert window.worker is None
    assert window.start_button.isEnabled()
    if window.tray:
        window.tray.hide()
    window.deleteLater()
    app.processEvents()


def test_record_button_reports_progress_and_capture_errors(monkeypatch):
    from voxlock_desktop import ui
    from voxlock_desktop.engine import EnrollmentWorker
    app = QApplication.instance() or QApplication([])
    window = MainWindow(enable_tray=False)
    window.input_combo.clear()
    window.input_combo.addItem("Mock microphone", "mock")
    window._input_profiles["mock"] = "a" * 64
    monkeypatch.setattr(EnrollmentWorker, "start", lambda worker: None)
    warnings = []
    monkeypatch.setattr(ui.QMessageBox, "warning",
                        lambda *args: warnings.append(args))
    window.record_button.click()
    assert window.recorder is not None
    assert "Connecting" in window.record_feedback.text()
    window._enrollment_progress(50)
    assert "50%" in window.record_feedback.text()
    window._enrollment_failed("No microphone audio received for 4s")
    assert warnings
    assert "Recording error" in window.record_feedback.text()
    assert "No microphone audio" in window.message.text()
    window._enrollment_done()
    window.deleteLater()
    app.processEvents()


def test_all_ui_copy_is_english():
    """Catch untranslated GUI strings before they reach either installer."""
    from pathlib import Path
    from voxlock_desktop import ui
    source = Path(ui.__file__).read_text(encoding="utf-8")
    assert not any("\u0400" <= char <= "\u052f" for char in source)
    app = QApplication.instance() or QApplication([])
    window = MainWindow(enable_tray=False)
    assert "Microphone" in window.nav_buttons[0].text()
    assert "My Voice" in window.nav_buttons[1].text()
    assert "Settings" in window.nav_buttons[2].text()
    assert "About" in window.nav_buttons[3].text()
    assert "Start Isolation" in window.start_button.text()
    assert "Record Voice Sample" in window.record_button.text()
    assert "Open Model Folder" in [
        child.text() for child in window.pages.widget(2).findChildren(
            __import__("PySide6.QtWidgets", fromlist=["QPushButton"]).QPushButton
        )
    ]
    window.deleteLater()
    app.processEvents()


def test_model_download_error_uses_english_and_shows_manual_path(monkeypatch, tmp_path):
    from voxlock_desktop import ui
    app = QApplication.instance() or QApplication([])
    window = MainWindow(enable_tray=False)
    messages = []
    monkeypatch.setattr(ui.QMessageBox, "warning", lambda *args: messages.append(args))
    monkeypatch.setattr(ui, "local_model_directory", lambda: tmp_path)
    window._startup_in_progress = True
    window._processing_failed("Model download timed out")
    assert "Model Download Failed" in window.status.text()
    assert messages
    title, details = messages[-1][1:3]
    assert title == "Could Not Load VoxLock Model"
    assert "Required files for manual installation" in details
    assert "Save the files in" in details
    assert str(tmp_path) in details
    assert "Start Isolation" in details
    window.deleteLater()
    app.processEvents()


def test_download_status_is_visible_only_during_startup():
    app = QApplication.instance() or QApplication([])
    window = MainWindow(enable_tray=False)
    window._startup_in_progress = True
    window._model_loading_status("Downloading the VoxLock model (up to 150s).")
    assert "Downloading the VoxLock model" in window.status.text()
    assert "Downloading the VoxLock model" in window.message.text()
    window._startup_in_progress = False
    window._model_loading_status("Unexpected stale status")
    assert "Unexpected stale status" not in window.status.text()
    window.deleteLater()
    app.processEvents()


def test_close_after_model_failure_quits_instead_of_hiding_in_tray():
    from PySide6.QtGui import QCloseEvent
    app = QApplication.instance() or QApplication([])
    window = MainWindow(enable_tray=False)
    window._last_processing_error = "Model download timed out"

    class FakeTray:
        def isVisible(self):
            return True
        def showMessage(self, *args, **kwargs):
            raise AssertionError("Should not hide a failed app in the system tray")

    window.tray = FakeTray()
    event = QCloseEvent()
    window.closeEvent(event)
    assert window._quit_requested
    window.deleteLater()
    app.processEvents()


def test_logging_switch_can_disable_and_delete_without_writing_logs(monkeypatch):
    from PySide6.QtCore import QSettings
    from voxlock_desktop import ui
    from voxlock_desktop.logging_setup import LOGGING_SETTING_KEY

    app = QApplication.instance() or QApplication([])
    settings = QSettings("VoxLock", "VoxLockDesktop")
    old_present = settings.contains(LOGGING_SETTING_KEY)
    old_setting = settings.value(LOGGING_SETTING_KEY)
    called = []
    deleted = []
    monkeypatch.setattr(ui, "configure_logging",
                        lambda **kwargs: called.append(kwargs))
    monkeypatch.setattr(ui, "delete_saved_logs",
                        lambda: (deleted.append(True) or (2, 2000)))
    try:
        window = MainWindow(enable_tray=False)
        window.logging_checkbox.setChecked(False)
        assert not window.logging_checkbox.isChecked()
        assert window.clear_logs_button.isEnabled()
        assert settings.value(LOGGING_SETTING_KEY, type=bool) is False
        if called:
            assert called[-1]["enabled"] is False
        window.clear_logs_button.click()
        assert deleted == [True]
        assert "Deleted 2 log file" in window.log_feedback.text()

        window.logging_checkbox.setChecked(True)
        assert window.logging_checkbox.isChecked()
        assert not window.clear_logs_button.isEnabled()
        assert settings.value(LOGGING_SETTING_KEY, type=bool) is True
        assert called[-1]["enabled"] is True
        window.deleteLater()
        app.processEvents()
    finally:
        if old_present:
            settings.setValue(LOGGING_SETTING_KEY, old_setting)
        else:
            settings.remove(LOGGING_SETTING_KEY)
        settings.sync()


def test_power_mode_persists_and_unknown_value_defaults_to_continuous():
    from PySide6.QtCore import QSettings
    from voxlock_desktop.activity import MODE_BALANCED, MODE_CONTINUOUS

    app = QApplication.instance() or QApplication([])
    settings = QSettings("VoxLock", "VoxLockDesktop")
    old_present = settings.contains("power_mode")
    old_value = settings.value("power_mode")
    windows = []
    try:
        settings.setValue("power_mode", "unknown")
        first = MainWindow(enable_tray=False)
        windows.append(first)
        assert first.power_mode.currentData() == MODE_CONTINUOUS
        first.power_mode.setCurrentIndex(first.power_mode.findData(MODE_BALANCED))
        settings.sync()
        assert settings.value("power_mode") == MODE_BALANCED
        second = MainWindow(enable_tray=False)
        windows.append(second)
        assert second.power_mode.currentData() == MODE_BALANCED
    finally:
        for window in windows:
            window.deleteLater()
        app.processEvents()
        if old_present:
            settings.setValue("power_mode", old_value)
        else:
            settings.remove("power_mode")
        settings.sync()


def test_manual_activity_range_persists_and_reaches_worker(monkeypatch, tmp_path):
    from PySide6.QtCore import QSettings
    from voxlock_desktop import ui
    from voxlock_desktop.activity import MODE_BALANCED
    from voxlock_desktop.engine import IsolationWorker

    app = QApplication.instance() or QApplication([])
    settings = QSettings("VoxLock", "VoxLockDesktop")
    keys = ("power_mode", "activity_sleep_db", "activity_wake_db", "input_profile_id", "output")
    old = {key: (settings.contains(key), settings.value(key)) for key in keys}
    windows = []
    try:
        settings.setValue("power_mode", MODE_BALANCED)
        settings.setValue("activity_sleep_db", -20)
        settings.setValue("activity_wake_db", -40)
        first = MainWindow(enable_tray=False)
        windows.append(first)
        assert (first.sleep_threshold.value(), first.wake_threshold.value()) == (-53, -48)
        assert first.sleep_threshold.maximum() == -49
        assert first.wake_threshold.minimum() == -52
        first.wake_threshold.setValue(-42)
        first.sleep_threshold.setValue(-46)
        settings.sync()
        second = MainWindow(enable_tray=False)
        windows.append(second)
        assert (second.sleep_threshold.value(), second.wake_threshold.value()) == (-46, -42)
        assert second.sleep_threshold.maximum() == -43
        assert second.wake_threshold.minimum() == -45
        second.input_combo.clear()
        second.input_combo.addItem("Mock microphone", "mock")
        second._input_profiles["mock"] = "b" * 64
        second.auto_mode.setChecked(False)
        sample = tmp_path / "profile.wav"
        sample.touch()
        monkeypatch.setattr(ui, "profile_file", lambda _identity: sample)
        monkeypatch.setattr(ui, "is_linux", lambda: True)
        monkeypatch.setattr(IsolationWorker, "start", lambda worker: None)
        second.start_processing()
        assert second.worker is not None
        assert second.worker.power_mode == MODE_BALANCED
        assert (second.worker.sleep_db, second.worker.wake_db) == (-46, -42)
        second.reset_thresholds_button.click()
        assert (second.sleep_threshold.value(), second.wake_threshold.value()) == (-53, -48)
        assert (second.worker.sleep_db, second.worker.wake_db) == (-46, -42)
        second.stop_processing()
        second._worker_finished()
        assert settings.value("activity_sleep_db", type=int) == -53
        assert settings.value("activity_wake_db", type=int) == -48
    finally:
        for window in windows:
            window.deleteLater()
        app.processEvents()
        for key, (present, value) in old.items():
            if present:
                settings.setValue(key, value)
            else:
                settings.remove(key)
        settings.sync()


def test_runtime_model_contract_error_is_not_a_download_failure(monkeypatch):
    from voxlock_desktop import ui
    app = QApplication.instance() or QApplication([])
    window = MainWindow(enable_tray=False)
    messages = []
    monkeypatch.setattr(ui.QMessageBox, "warning", lambda *args: messages.append(args))
    window._processing_failed("Model returned invalid mono PCM")
    assert "Isolation Error" in window.status.text()
    assert "invalid mono PCM" in window.message.text()
    assert not messages
    window.deleteLater()
    app.processEvents()


def test_malformed_persisted_activity_threshold_falls_back_to_defaults():
    from PySide6.QtCore import QSettings
    app = QApplication.instance() or QApplication([])
    settings = QSettings("VoxLock", "VoxLockDesktop")
    keys = ("activity_sleep_db", "activity_wake_db")
    old = {key: (settings.contains(key), settings.value(key)) for key in keys}
    window = None
    try:
        settings.setValue("activity_sleep_db", -53)
        settings.setValue("activity_wake_db", "invalid")
        window = MainWindow(enable_tray=False)
        assert (window.sleep_threshold.value(), window.wake_threshold.value()) == (-53, -48)
    finally:
        if window is not None:
            window.deleteLater()
        app.processEvents()
        for key, (present, value) in old.items():
            if present:
                settings.setValue(key, value)
            else:
                settings.remove(key)
        settings.sync()


def test_microphone_switch_selects_only_matching_profile(monkeypatch, tmp_path):
    from PySide6.QtCore import QSettings
    from voxlock_desktop import ui, devices, engine
    app = QApplication.instance() or QApplication([])
    settings = QSettings("VoxLock", "VoxLockDesktop")
    keys = ("input_profile_id", "output")
    old = {key: (settings.contains(key), settings.value(key)) for key in keys}
    a = devices.profile_identity("test", "a")
    b = devices.profile_identity("test", "b")
    inputs = [devices.Device("0", "Mic A", a), devices.Device("1", "Mic B", b)]
    monkeypatch.setattr(ui, "list_inputs", lambda: inputs)
    monkeypatch.setattr(ui, "list_outputs", lambda: [])
    monkeypatch.setattr(ui, "is_linux", lambda: True)
    monkeypatch.setattr(ui, "is_macos", lambda: False)
    monkeypatch.setattr(engine, "data_directory", lambda: tmp_path)
    monkeypatch.setattr(ui, "data_directory", lambda: tmp_path)
    monkeypatch.setattr(engine.IsolationWorker, "start", lambda worker: None)
    path_a = engine.profile_file(a)
    path_a.parent.mkdir(parents=True)
    path_a.touch()
    legacy = tmp_path / "profiles" / "my_voice.wav"
    legacy.touch()
    window = MainWindow(enable_tray=False)
    try:
        window.input_combo.setCurrentIndex(0)
        assert "recorded for this microphone" in window.profile_status.text()
        window.input_combo.setCurrentIndex(1)
        assert "No voice profile for this microphone" in window.profile_status.text()
        assert "legacy sample kept" in window.profile_status.text()
        window.start_processing()
        assert window.worker is None
        path_b = engine.profile_file(b)
        path_b.parent.mkdir(parents=True)
        path_b.touch()
        window.refresh_profile()
        window.start_processing()
        assert window.worker.voice_sample == str(path_b)
        assert window.worker.profile_id == b
        window.stop_processing()
        window._worker_finished()
        inputs[:] = [devices.Device("0", "Mic B", b), devices.Device("1", "Mic A", a)]
        window.refresh_devices()
        assert window.input_combo.currentData() == "0"
        assert window._selected_profile_id() == b
        assert window._selected_profile() == path_b
        window.input_combo.setCurrentIndex(1)
        assert window._selected_profile() == path_a
        window._preview_saved("old-before.wav", "old-after.wav")
        assert window.before_button.isEnabled()
        inputs[:] = [devices.Device("0", "Mic B", b)]
        window.refresh_devices()
        assert window.input_combo.currentIndex() == -1
        assert window._selected_profile() is None
        assert window.preview_paths is None
        assert not window.before_button.isEnabled() and not window.after_button.isEnabled()
        window.start_processing()
        assert window.worker is None
        inputs.append(devices.Device("1", "Mic A", a))
        window.refresh_devices()
        assert window._selected_profile() == path_a
        inputs[:] = [devices.Device("0", "Ambiguous mic", None)]
        window.refresh_devices()
        assert window.input_combo.currentIndex() == -1
        window.input_combo.setCurrentIndex(0)
        assert "ambiguous" in window.profile_status.text()
        window.start_processing()
        assert window.worker is None
        window.toggle_enrollment()
        assert window.recorder is None
        window.auto_mode.setChecked(True)
        window.start_processing()
        assert window.worker is not None and window.worker.voice_sample is None
        first_worker = window.worker
        # A QThread can already have stopped while its queued finished signal
        # has not yet been processed. Do not replace it or start enrollment.
        window.start_processing()
        window.toggle_enrollment()
        assert window.worker is first_worker and window.recorder is None
        window.stop_processing()
        window._worker_finished()
    finally:
        window.deleteLater()
        app.processEvents()
        for key, (present, value) in old.items():
            if present:
                settings.setValue(key, value)
            else:
                settings.remove(key)
        settings.sync()


def test_enrollment_cleanup_cannot_be_overtaken_by_new_worker(monkeypatch):
    from voxlock_desktop import ui
    app = QApplication.instance() or QApplication([])
    window = MainWindow(enable_tray=False)
    monkeypatch.setattr(ui.EnrollmentWorker, "start", lambda worker: None)
    window.input_combo.clear()
    window._input_profiles["mock"] = "a" * 64
    window.input_combo.addItem("Mock mic", "mock")
    key = "input_profile_id"
    old = window.settings.contains(key), window.settings.value(key)
    try:
        window.toggle_enrollment()
        first_recorder = window.recorder
        assert first_recorder is not None and not first_recorder.isRunning()
        window.toggle_enrollment()
        window.auto_mode.setChecked(True)
        window.start_processing()
        assert window.recorder is first_recorder and window.worker is None
        # A cancellation arriving after the atomic replacement must not
        # report a cancelled recording if the new reference was committed.
        first_recorder.saved = True
        first_recorder.cancelled.set()
        window.record_feedback.setText("Voice profile saved successfully.")
        window._enrollment_done()
        assert "saved successfully" in window.record_feedback.text()
    finally:
        if window.recorder is not None:
            window._enrollment_done()
        if old[0]:
            window.settings.setValue(key, old[1])
        else:
            window.settings.remove(key)
        window.settings.sync()
        window.deleteLater()
        app.processEvents()

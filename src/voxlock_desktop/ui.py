"""PySide6 desktop UI, styled after the VoxLock concept screen."""
from __future__ import annotations

from collections import deque
from pathlib import Path
import logging
import platform
import sys

from PySide6.QtCore import Qt, QSettings, QUrl, QRectF, Signal, Slot
from PySide6.QtGui import QAction, QColor, QDesktopServices, QPainter, QPen, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton,
    QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from .devices import is_linux, is_macos, is_windows, list_inputs, list_outputs
from .engine import EnrollmentWorker, IsolationWorker, data_directory, profile_file
from .activity import (
    MODE_CONTINUOUS, MODE_BALANCED, DEFAULT_SLEEP_DB, DEFAULT_WAKE_DB,
    MIN_THRESHOLD_DB, MAX_THRESHOLD_DB, validate_thresholds,
)
from .model_store import local_model_directory
from . import macos_permissions
from .logging_setup import (
    LOGGING_SETTING_KEY, configure_logging, delete_saved_logs,
    is_diagnostic_logging_enabled, log_file,
)
from .style import QSS

logger = logging.getLogger(__name__)

GREEN = "#38db9f"
BG = "#10151e"


def label(text: str, kind: str = "") -> QLabel:
    widget = QLabel(text)
    if kind:
        widget.setObjectName(kind)
    widget.setWordWrap(True)
    return widget


def card(title: str | None = None, hero: bool = False) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("hero" if hero else "panel")
    inner = QVBoxLayout(frame)
    inner.setContentsMargins(20, 18, 20, 18)
    inner.setSpacing(12)
    if title:
        inner.addWidget(label(title, "section"))
    return frame, inner


def button(text: str, kind: str = "") -> QPushButton:
    result = QPushButton(text)
    if kind:
        result.setObjectName(kind)
    result.setCursor(Qt.PointingHandCursor)
    return result


def add_row(layout: QVBoxLayout, title: str, control: QWidget, note: str = ""):
    layout.addWidget(label(title, "muted"))
    layout.addWidget(control)
    if note:
        layout.addWidget(label(note, "small"))


class LevelGraph(QWidget):
    """RMS history, not an invented or simulated waveform."""

    def __init__(self, color: str, parent=None):
        super().__init__(parent)
        self.color = QColor(color)
        self.history = deque([0.0] * 66, maxlen=66)
        self.setMinimumHeight(100)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def push(self, level: float):
        self.history.append(max(0.02, min(1.0, (level + 70.0) / 60.0)))
        self.update()

    def reset(self):
        self.history = deque([0.0] * 66, maxlen=66)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        mid = h / 2
        painter.setPen(QPen(QColor("#344253"), 1))
        painter.drawLine(0, int(mid), w, int(mid))
        bars = list(self.history)
        bar_step = w / max(1, len(bars))
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.color)
        for i, value in enumerate(bars):
            height = max(2, value * (h - 15) * 0.85)
            painter.drawRoundedRect(
                QRectF(i * bar_step + 1, mid - height / 2,
                       max(2.5, bar_step - 3), height), 2, 2
            )
        painter.end()


class MainWindow(QMainWindow):
    microphone_permission_result = Signal(bool)

    def __init__(self, enable_tray: bool = True, debug_logging: bool = False):
        super().__init__()
        self.settings = QSettings("VoxLock", "VoxLockDesktop")
        self.debug_logging = debug_logging
        self.worker: IsolationWorker | None = None
        self.recorder: EnrollmentWorker | None = None
        self.preview_paths: tuple[str, str] | None = None
        self._input_profiles: dict[str, str | None] = {}
        # None means first selection; "" means an explicit choice is required.
        self._preferred_input_profile_id = (
            self.settings.value("input_profile_id", "") if self.settings.contains("input_profile_id") else None
        )
        self._quit_requested = False
        self._microphone_permission_pending = False
        self.microphone_permission_result.connect(
            self._microphone_permission_finished, Qt.ConnectionType.QueuedConnection
        )
        self._startup_in_progress = False
        self._last_processing_error = None
        self.enable_tray = enable_tray
        self.setWindowTitle("VoxLock Desktop")
        self.resize(1320, 900)
        self.setMinimumSize(950, 690)
        self.setStyleSheet(QSS)
        self._build()
        self.input_combo.currentIndexChanged.connect(self._input_changed)
        if is_macos():
            self._configure_native_menu()
        self._configure_tray()
        self.refresh_devices()
        self.refresh_profile()

    def _build(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header = QWidget()
        hl = QHBoxLayout(header)
        hl.setContentsMargins(24, 15, 24, 15)
        hl.addWidget(label("◉  VoxLock Desktop", "brand"))
        hl.addSpacing(20)
        self.status = label("●  Processing stopped", "muted")
        hl.addWidget(self.status)
        hl.addStretch()
        hl.addWidget(label("⌁  Local · " + platform.system(), "muted"))
        outer.addWidget(header)

        body = QHBoxLayout()
        body.setSpacing(0)
        outer.addLayout(body, stretch=1)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(200)
        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(12, 20, 12, 18)
        sl.setSpacing(7)
        self.nav_buttons: list[QPushButton] = []
        for text, index in [
            ("◉   Microphone", 0),
            ("♙   My Voice", 1),
            ("⚙   Settings", 2),
            ("ⓘ   About", 3),
        ]:
            nav = button(text, "nav")
            nav.setCheckable(True)
            nav.clicked.connect(lambda checked=False, i=index: self.navigate(i))
            self.nav_buttons.append(nav)
            sl.addWidget(nav)
        sl.addStretch()
        sl.addWidget(label("VoxLock · ONNX · 16 kHz", "small"))
        sl.addWidget(label("No cloud recordings", "small"))
        body.addWidget(sidebar)

        self.pages = QStackedWidget()
        body.addWidget(self.pages, stretch=1)
        self.pages.addWidget(self._dashboard())
        self.pages.addWidget(self._profile_page())
        self.pages.addWidget(self._settings_page())
        self.pages.addWidget(self._about_page())
        self.navigate(0)

    def _dashboard(self) -> QWidget:
        wrapper = self._scroll_page()
        layout = wrapper.widget().layout()

        hero, h = card(hero=True)
        titlebar = QHBoxLayout()
        head = QVBoxLayout()
        head.addWidget(label("Voice Isolation", "heading"))
        head.addWidget(label(
            "Keep only your voice — VoxLock suppresses other speakers in the background.",
            "muted"
        ))
        titlebar.addLayout(head, stretch=1)
        self.start_button = button("▶  Start Isolation", "primary")
        self.start_button.clicked.connect(self.toggle_processing)
        titlebar.addWidget(self.start_button)
        h.addLayout(titlebar)
        layout.addWidget(hero)

        columns = QHBoxLayout()
        columns.setSpacing(16)
        layout.addLayout(columns)
        center = QVBoxLayout()
        center.setSpacing(14)
        columns.addLayout(center, stretch=7)
        side = QVBoxLayout()
        side.setSpacing(14)
        columns.addLayout(side, stretch=3)

        devices, dv = card("Audio Devices")
        self.input_combo = QComboBox()
        self.output_combo = QComboBox()
        add_row(dv, "Input Microphone", self.input_combo,
                "Physical microphone: USB, Bluetooth, or built-in")
        add_row(dv, "Output / Virtual Microphone", self.output_combo,
                "Linux: created automatically · macOS: BlackHole 2ch · Windows: CABLE Input")
        self.refresh_button = button("↻  Refresh Devices")
        self.refresh_button.clicked.connect(self.refresh_devices)
        dv.addWidget(self.refresh_button)
        center.addWidget(devices)

        profile, pv = card("Voice Profile")
        self.profile_status = label("", "muted")
        pv.addWidget(self.profile_status)
        self.auto_mode = QCheckBox("Automatically select the first speaker")
        self.auto_mode.setChecked(False)
        self.auto_mode.toggled.connect(self._refresh_profile_hint)
        pv.addWidget(self.auto_mode)
        self.profile_hint = label("", "small")
        pv.addWidget(self.profile_hint)
        pr = QHBoxLayout()
        self.record_button = button("●  Record Voice Sample (8 seconds)")
        self.record_button.clicked.connect(self.toggle_enrollment)
        pr.addWidget(self.record_button)
        pv.addLayout(pr)
        self.record_progress = QProgressBar()
        self.record_progress.setValue(0)
        self.record_progress.hide()
        pv.addWidget(self.record_progress)
        self.record_feedback = label("Recording status will appear here after you click Record.", "small")
        pv.addWidget(self.record_feedback)
        center.addWidget(profile)

        before, bv = card("Original Audio")
        bv.addWidget(label("Microphone: your voice, background sounds, and other speakers", "small"))
        self.input_graph = LevelGraph("#b78bd4")
        bv.addWidget(self.input_graph)
        self.input_level = label("−∞ dBFS", "muted")
        bv.addWidget(self.input_level)
        center.addWidget(before)

        after, av = card("Isolated Audio")
        av.addWidget(label("Processed sound sent to your virtual microphone", "small"))
        self.output_graph = LevelGraph(GREEN)
        av.addWidget(self.output_graph)
        self.output_level = label("−∞ dBFS", "muted")
        av.addWidget(self.output_level)
        center.addWidget(after)

        preview, pv = card("Quality Check")
        self.preview_button = button("◉  Record Comparison (5 seconds)")
        self.preview_button.clicked.connect(self.request_preview)
        self.preview_button.setEnabled(False)
        pv.addWidget(self.preview_button)
        self.before_button = button("▶  Play Original Recording")
        self.after_button = button("▶  Play Isolated Recording")
        self.before_button.clicked.connect(lambda: self.open_preview(0))
        self.after_button.clicked.connect(lambda: self.open_preview(1))
        self.before_button.setEnabled(False)
        self.after_button.setEnabled(False)
        pv.addWidget(self.before_button)
        pv.addWidget(self.after_button)
        self.performance = label("Model: 24 ms algorithmic latency; end-to-end latency not measured", "small")
        pv.addWidget(self.performance)
        center.addWidget(preview)

        how, hw = card("How It Works")
        for number, name, explanation in [
            ("01", "Microphone", "Captures speech and ambient sound"),
            ("↓", "VoxLock AI", "Isolates your voice using its reference sample"),
            ("03", "Virtual Microphone", "Clean voice audio for calls and meetings"),
        ]:
            step, st = card()
            st.addWidget(label(f"{number}   {name}", "section"))
            st.addWidget(label(explanation, "small"))
            hw.addWidget(step)
        hw.addWidget(label(
            "Processing runs on your CPU. Audio recordings are saved "
            "only when you request them.", "muted"
        ))
        side.addWidget(how)

        help_card, hp = card("Setup Guide")
        self.connection_help = label(
            "Linux: select VoxLock_Microphone in Discord, Telegram, or your browser."
            if is_linux() else
            "macOS: install BlackHole 2ch, select it as VoxLock output, "
            "then choose BlackHole 2ch as the microphone in your calling app."
            if is_macos() else
            "Windows: install VB-CABLE and select CABLE Input "
            "(playback) in VoxLock, then select CABLE Output (recording) in Discord.",
            "muted"
        )
        hp.addWidget(self.connection_help)
        side.addWidget(help_card)

        state, sp = card("Status")
        self.message = label("Ready. Select a microphone and record your voice sample.", "muted")
        sp.addWidget(self.message)
        side.addWidget(state)
        side.addStretch()
        return wrapper

    def _scroll_page(self) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(20, 18, 20, 22)
        layout.setSpacing(15)
        scroll.setWidget(content)
        return scroll

    def _information_page(self, title: str, subtitle: str) -> tuple[QScrollArea, QVBoxLayout]:
        page = self._scroll_page()
        layout = page.widget().layout()
        layout.addWidget(label(title, "heading"))
        layout.addWidget(label(subtitle, "muted"))
        return page, layout

    def _profile_page(self):
        page, layout = self._information_page(
            "My Voice", "A voice sample helps VoxLock isolate your voice specifically."
        )
        p, pv = card("How to Record Your Voice Profile")
        pv.addWidget(label(
            "1. Select your microphone on the Microphone tab.\n"
            "2. Speak a few sentences in a quiet room for 8 seconds.\n"
            "3. Return to the main tab and click Start Isolation.\n"
            "Repeat once for every microphone or input mode you use.",
            "muted"
        ))
        btn = button("Go to Voice Recording", "primary")
        btn.clicked.connect(lambda: self.navigate(0))
        pv.addWidget(btn)
        layout.addWidget(p)
        location, lv = card("Voice Sample Location")
        self.profile_location = label("Select a microphone to see its profile path.", "muted")
        self.profile_location.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lv.addWidget(self.profile_location)
        open_btn = button("Open Profile Folder")
        open_btn.clicked.connect(lambda: self.open_directory(data_directory() / "profiles"))
        lv.addWidget(open_btn)
        layout.addWidget(location)
        layout.addStretch()
        return page

    def _settings_page(self):
        page, layout = self._information_page(
            "Settings", "Manage audio routing and local files."
        )
        details, dl = card("Platform Audio Routing")
        dl.addWidget(label(
            "Linux: requires PipeWire with pipewire-pulse (or PulseAudio), "
            "pactl, parec, and pacat. The virtual microphone is available only "
            "while isolation is running.\n\n"
            "Windows: requires VB-CABLE or another virtual audio device. "
            "VoxLock routes audio to the selected playback endpoint; the driver is not "
            "installed by this app.\n\n"
            "macOS: install BlackHole 2ch separately, grant microphone permission "
            "in System Settings > Privacy & Security > Microphone, then select "
            "BlackHole 2ch as the output and as the input in calling apps. "
            "Keep your normal speakers/headphones as the system output.", "muted"
        ))
        layout.addWidget(details)
        power, pw = card("Power & Performance")
        self.power_mode = QComboBox()
        self.power_mode.addItem("Maximum Quality (continuous)", MODE_CONTINUOUS)
        self.power_mode.addItem("Balanced (experimental activity sleep)", MODE_BALANCED)
        saved_mode = self.settings.value("power_mode", MODE_CONTINUOUS)
        self.power_mode.setCurrentIndex(max(0, self.power_mode.findData(saved_mode)))
        self.power_mode.currentIndexChanged.connect(
            lambda _index: self.settings.setValue("power_mode", self.power_mode.currentData())
        )
        pw.addWidget(self.power_mode)
        thresholds = QWidget()
        threshold_layout = QVBoxLayout(thresholds)
        threshold_layout.setContentsMargins(0, 0, 0, 0)
        threshold_layout.addWidget(label("Manual activity range (peak 10-ms RMS)"))
        self.sleep_threshold = QSpinBox()
        self.wake_threshold = QSpinBox()
        for control in (self.sleep_threshold, self.wake_threshold):
            control.setSuffix(" dBFS")
            control.setKeyboardTracking(False)
        try:
            # Read raw settings first: some QVariant conversions silently
            # produce zero for malformed numeric strings.
            sleep_db = int(str(self.settings.value("activity_sleep_db", DEFAULT_SLEEP_DB)))
            wake_db = int(str(self.settings.value("activity_wake_db", DEFAULT_WAKE_DB)))
            validate_thresholds(sleep_db, wake_db)
        except (ValueError, TypeError, OverflowError):
            sleep_db, wake_db = DEFAULT_SLEEP_DB, DEFAULT_WAKE_DB
        self.sleep_threshold.setRange(MIN_THRESHOLD_DB, wake_db - 1)
        self.wake_threshold.setRange(sleep_db + 1, MAX_THRESHOLD_DB)
        self.sleep_threshold.setValue(sleep_db)
        self.wake_threshold.setValue(wake_db)
        for name, control in (("Sleep below", self.sleep_threshold),
                              ("Wake at or above", self.wake_threshold)):
            row = QHBoxLayout()
            row.addWidget(label(name))
            row.addStretch()
            row.addWidget(control)
            threshold_layout.addLayout(row)
        self.sleep_threshold.valueChanged.connect(self._activity_thresholds_changed)
        self.wake_threshold.valueChanged.connect(self._activity_thresholds_changed)
        self.reset_thresholds_button = button("Reset activity range")
        self.reset_thresholds_button.clicked.connect(self._reset_activity_thresholds)
        threshold_layout.addWidget(self.reset_thresholds_button)
        threshold_layout.addWidget(label(
            "Between the thresholds, the current active/sleep state is retained. "
            "Raise both thresholds to ignore more background noise; lower them "
            "to preserve quieter speech. No automatic calibration. "
            "Use the Detector dBFS reading in the performance status to tune these values; "
            "the Original Audio graph shows full-block RMS instead.", "small"
        ))
        pw.addWidget(thresholds)
        self.power_mode.currentIndexChanged.connect(
            lambda _index: thresholds.setEnabled(self.power_mode.currentData() == MODE_BALANCED)
        )
        thresholds.setEnabled(self.power_mode.currentData() == MODE_BALANCED)
        pw.addWidget(label(
            "Balanced skips model inference during quiet periods while keeping the virtual "
            "microphone alive. It adds a fixed 120 ms logical PCM delay and may miss very "
            "quiet speech. Only applies to recorded voice profiles; automatic speaker "
            "selection stays continuous. Changes apply on the next Start Isolation.", "small"
        ))
        layout.addWidget(power)
        model, ml = card("Local Model")
        model_path = label(str(local_model_directory()), "muted")
        model_path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        ml.addWidget(model_path)
        model_open = button("Open Model Folder")
        model_open.clicked.connect(lambda: self.open_directory(local_model_directory()))
        ml.addWidget(model_open)
        ml.addWidget(label(
            "On first use, the ONNX files download here (not to the Hugging Face cache). "
            "If the download fails, copy the files here manually and try again.", "small"
        ))
        layout.addWidget(model)
        diagnostics, gl = card("Diagnostics")
        self.logging_checkbox = QCheckBox("Enable diagnostic file logging")
        self.logging_checkbox.setChecked(is_diagnostic_logging_enabled())
        self.logging_checkbox.toggled.connect(self._set_diagnostic_logging)
        gl.addWidget(self.logging_checkbox)
        gl.addWidget(label(
            "When disabled, VoxLock stops creating and updating diagnostic logs. "
            "Errors will still appear in the application. Enable logging to investigate problems.", "small"
        ))
        self.log_location = label(str(log_file()), "muted")
        self.log_location.setTextInteractionFlags(Qt.TextSelectableByMouse)
        gl.addWidget(self.log_location)
        self.clear_logs_button = button("Delete Saved Logs")
        self.clear_logs_button.setEnabled(not self.logging_checkbox.isChecked())
        self.clear_logs_button.clicked.connect(self._clear_saved_logs)
        gl.addWidget(self.clear_logs_button)
        self.log_feedback = label(
            "Turn logging off to delete existing logs." if self.logging_checkbox.isChecked()
            else "Logging is off. You may delete previous logs.", "small"
        )
        gl.addWidget(self.log_feedback)
        layout.addWidget(diagnostics)
        privacy, pl = card("Privacy")
        pl.addWidget(label(
            "ONNX model files are stored in the application's local model folder. "
            "Missing model files may be downloaded from Hugging Face on first use; "
            "voice samples and test recordings always remain local.", "muted"
        ))
        open_btn = button("Open Local Data Folder")
        open_btn.clicked.connect(lambda: self.open_directory(data_directory()))
        pl.addWidget(open_btn)
        layout.addWidget(privacy)
        layout.addStretch()
        return page

    def _about_page(self):
        page, layout = self._information_page(
            "About VoxLock Desktop", "An open-source desktop application for AI-powered voice isolation."
        )
        info, il = card("Components")
        il.addWidget(label(
            "User interface: Python + PySide6\n"
            "Voice isolation: VoxLock (Apache 2.0)\n"
            "Inference: ONNX Runtime, INT8\n"
            "Linux: PulseAudio / PipeWire\n"
            "Windows: PortAudio and a third-party virtual audio cable\n"
            "macOS: Core Audio / PortAudio and BlackHole 2ch", "muted"
        ))
        link = button("VoxLock Source Code ↗")
        link.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://github.com/arbazsiddiqui/voxlock"))
        )
        il.addWidget(link)
        layout.addWidget(info)
        layout.addStretch()
        return page

    def _set_diagnostic_logging(self, enabled: bool):
        self.settings.setValue(LOGGING_SETTING_KEY, enabled)
        self.settings.sync()
        configure_logging(debug=self.debug_logging, enabled=enabled)
        self.clear_logs_button.setEnabled(not enabled)
        self.log_feedback.setText(
            "Diagnostic logging enabled. Disable it before deleting logs."
            if enabled else
            "Diagnostic logging disabled. Existing files are retained until deleted."
        )

    def _clear_saved_logs(self):
        try:
            count, total_bytes = delete_saved_logs()
        except (OSError, RuntimeError) as exc:
            QMessageBox.warning(self, "Unable to Delete Logs", str(exc))
            return
        self.log_feedback.setText(
            f"Deleted {count} log file(s), freeing {total_bytes:,} bytes."
        )

    def navigate(self, index: int):
        self.pages.setCurrentIndex(index)
        for i, item in enumerate(self.nav_buttons):
            item.setChecked(i == index)

    def _configure_native_menu(self):
        # Route Cmd+Q and the native application menu through the worker
        # cancellation path, not directly through QApplication.quit().
        menu = self.menuBar().addMenu("VoxLock Desktop")
        self.native_quit_action = QAction("Quit VoxLock Desktop", self)
        self.native_quit_action.setMenuRole(QAction.MenuRole.QuitRole)
        self.native_quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        self.native_quit_action.triggered.connect(self.quit_app)
        menu.addAction(self.native_quit_action)

    def _configure_tray(self):
        self.tray = None
        if not self.enable_tray or not QSystemTrayIcon.isSystemTrayAvailable():
            return
        from PySide6.QtWidgets import QStyle
        icon = self.style().standardIcon(QStyle.SP_MediaVolume)
        self.setWindowIcon(icon)
        self.tray = QSystemTrayIcon(icon, self)
        menu = QMenu(self)
        open_action = QAction("Show VoxLock", self)
        open_action.triggered.connect(self._show_from_tray)
        menu.addAction(open_action)
        stop_action = QAction("Stop Isolation", self)
        stop_action.triggered.connect(self.stop_processing)
        menu.addAction(stop_action)
        exit_action = QAction("Quit", self)
        exit_action.triggered.connect(self.quit_app)
        menu.addAction(exit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self._show_from_tray()
            if reason == QSystemTrayIcon.Trigger else None
        )
        self.tray.setToolTip("VoxLock Desktop")
        self.tray.show()

    def _show_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def refresh_devices(self):
        if self.recorder is not None or self.worker is not None:
            return
        desired_input = self._preferred_input_profile_id
        self.input_combo.blockSignals(True)
        self.input_combo.clear()
        self.output_combo.clear()
        self._input_profiles.clear()
        try:
            inputs, outputs = list_inputs(), list_outputs()
            for item in inputs:
                self._input_profiles[item.key] = item.profile_id
                self.input_combo.addItem(item.label, item.key)
            if desired_input is not None:
                # Never silently select another microphone if the previous one
                # disappeared, changed capture mode, or became ambiguous.
                index = next((i for i, item in enumerate(inputs)
                              if desired_input and item.profile_id == desired_input), -1)
                self.input_combo.setCurrentIndex(index)
            elif self.input_combo.currentData() is not None:
                self._preferred_input_profile_id = self._selected_profile_id() or ""
            for item in outputs:
                self.output_combo.addItem(item.label, item.key)
            desired_output = self.settings.value("output", "")
            pos = self.output_combo.findData(desired_output)
            if pos >= 0:
                self.output_combo.setCurrentIndex(pos)
            if not is_linux() and self.output_combo.count():
                if self.output_combo.findData(desired_output) < 0:
                    for i in range(self.output_combo.count()):
                        if "CABLE Input" in self.output_combo.itemText(i):
                            self.output_combo.setCurrentIndex(i)
                            break
            if not inputs and is_macos():
                self.notify("No Core Audio microphone found. Check microphone permission and Audio MIDI Setup.")
            elif not inputs and is_windows():
                self.notify(
                    "No compatible microphone detected. WDM-KS devices are unsupported; "
                    "connect a physical microphone or enable VM microphone passthrough "
                    "(WASAPI/MME), then click Refresh Devices."
                )
            elif inputs and self.input_combo.currentIndex() < 0:
                self.message.setText(
                    "Previous microphone is unavailable or ambiguous. "
                    "Select an input microphone before starting."
                )
            else:
                self.message.setText(
                    f"Microphones found: {len(inputs)}. "
                    "Check the selected device before starting."
                )
        except Exception as exc:
            logger.exception("Unable to enumerate audio devices")
            self.message.setText(f"Could not enumerate audio devices: {exc}")
        finally:
            self.input_combo.blockSignals(False)
            self._input_changed(remember=False)

    def _selected_profile_id(self):
        return self._input_profiles.get(self.input_combo.currentData())

    def _selected_profile(self):
        identity = self._selected_profile_id()
        return profile_file(identity) if identity else None

    def _input_changed(self, *_, remember=True):
        if remember:
            self._preferred_input_profile_id = self._selected_profile_id() or ""
        self._clear_preview()
        self.refresh_profile()
        self.record_feedback.setText("Record a sample for the selected microphone.")

    def _clear_preview(self):
        # The files are retained until the next comparison, but do not present
        # a previous microphone/session's recording as the current result.
        self.preview_paths = None
        self.before_button.setEnabled(False)
        self.after_button.setEnabled(False)

    def refresh_profile(self):
        path = self._selected_profile()
        exists = path is not None and path.is_file()
        if self.input_combo.currentData() is None:
            self.profile_status.setText("○  Select a microphone")
        elif path is None:
            self.profile_status.setText("○  Microphone identity unavailable or ambiguous")
        elif exists:
            self.profile_status.setText("✓  Voice profile · recorded for this microphone")
        else:
            self.profile_status.setText("○  No voice profile for this microphone")
            if (data_directory() / "profiles" / "my_voice.wav").is_file():
                self.profile_status.setText(
                    "○  No voice profile for this microphone (legacy sample kept; record again)"
                )
        self.profile_location.setText(str(path) if path else "No identifiable microphone selected.")
        if self.recorder is None and self.worker is None:
            self.record_button.setText("●  Re-record Voice Sample (8 seconds)" if exists
                                       else "●  Record Voice Sample (8 seconds)")
        self._refresh_profile_hint()

    def _refresh_profile_hint(self):
        if self.auto_mode.isChecked():
            self.profile_hint.setText(
                "Warning: the first few seconds are transmitted unfiltered; "
                "another person could be selected as the first speaker."
            )
        else:
            self.profile_hint.setText(
                "Recommended for suppressing other speakers. "
                "VoxLock uses the sample recorded for the selected microphone. "
                "Record again after changing the capture mode if quality suffers."
            )

    def _microphone_permission_granted(self):
        if not is_macos() or not getattr(sys, "frozen", False):
            return True
        try:
            status = macos_permissions.microphone_status()
            if status == "granted":
                return True
            if status == "undetermined":
                if not self._microphone_permission_pending:
                    self._microphone_permission_pending = True
                    self.notify("Allow microphone access in the macOS permission prompt, then try again.")
                    macos_permissions.request_microphone(self.microphone_permission_result.emit)
            else:
                self.notify("Microphone access denied. Enable VoxLock Desktop in System Settings > Privacy & Security > Microphone.", error=True)
        except Exception as exc:
            self._microphone_permission_pending = False
            self.notify(f"Could not request microphone access: {exc}", error=True)
        return False

    @Slot(bool)
    def _microphone_permission_finished(self, granted):
        self._microphone_permission_pending = False
        if not self._quit_requested:
            if granted:
                self.refresh_devices()
                self.notify("Microphone access granted. Click Record or Start Isolation again.")
            else:
                self.notify("Microphone access denied. Enable VoxLock Desktop in System Settings > Privacy & Security > Microphone.", error=True)

    def toggle_enrollment(self):
        if self.recorder is not None:
            if self.recorder.isRunning():
                self.recorder.cancel()
                self.record_button.setEnabled(False)
            return
        if self.worker is not None:
            self.notify("Stop isolation before recording a new voice sample.")
            return
        if not self._microphone_permission_granted():
            return
        microphone = self.input_combo.currentData()
        if microphone is None:
            self.notify("Select an input microphone.")
            return
        identity = self._selected_profile_id()
        if identity is None:
            self.notify("Microphone identity is unavailable or ambiguous. Refresh Devices or "
                        "select a uniquely identifiable input before recording.", error=True)
            return
        self.settings.setValue("input_profile_id", identity)
        self._clear_preview()
        self.recorder = EnrollmentWorker(microphone, parent=self, profile_id=identity)
        self.input_combo.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.recorder.progress.connect(self.record_progress.setValue)
        self.recorder.progress.connect(self._enrollment_progress)
        self.recorder.success.connect(self._enrollment_ready)
        self.recorder.failure.connect(self._enrollment_failed)
        self.recorder.finished.connect(self._enrollment_done)
        self.record_progress.setValue(0)
        self.record_progress.show()
        self.record_button.setText("■  Cancel Recording")
        self.record_feedback.setText("Connecting to the selected microphone...")
        logger.info("User requested enrollment with input: %s", microphone)
        self.recorder.start()
        self.notify("Speak naturally for 8 seconds.")

    def _enrollment_progress(self, percent: int):
        self.record_feedback.setText(f"Recording voice sample: {percent}% — keep speaking into your microphone.")

    def _enrollment_failed(self, message: str):
        logger.error("Enrollment failed: %s", message)
        self.record_feedback.setText("Recording error: " + message)
        self.notify("Could not record voice sample: " + message, error=True)
        QMessageBox.warning(self, "Voice Recording Failed",
                            message + "\n\nLog file: " + str(log_file()))

    def _enrollment_ready(self, path: str):
        logger.info("Enrollment saved to %s", path)
        self.record_feedback.setText("Voice profile saved successfully.")
        self.refresh_profile()
        self.notify("Voice profile saved locally: " + path)

    def _enrollment_done(self):
        self.record_button.setEnabled(True)
        self.input_combo.setEnabled(True)
        self.refresh_button.setEnabled(True)
        self.record_progress.hide()
        if self.recorder and self.recorder.cancelled.is_set() and not self.recorder.saved:
            self.record_feedback.setText("Recording cancelled.")
        self.recorder = None
        self.refresh_profile()
        if self._quit_requested:
            self._finish_quit_if_idle()

    def toggle_processing(self):
        if self.worker is not None:
            self.stop_processing()
        else:
            self.start_processing()

    def start_processing(self):
        if self.worker is not None:
            return
        if self.recorder is not None:
            self.notify("Finish recording your voice profile first.")
            return
        if not self._microphone_permission_granted():
            return
        microphone = self.input_combo.currentData()
        if microphone is None:
            self.notify(
                "No supported input microphone is available. "
                + ("Check macOS microphone permission and Audio MIDI Setup." if is_macos() else
                   "Connect a microphone; in a Windows VM enable passthrough and select WASAPI/MME.")
            )
            return
        if is_linux():
            output = None
        else:
            output = self.output_combo.currentData()
            if output is None:
                self.notify("Install and select BlackHole 2ch, then Refresh Devices." if is_macos()
                            else "Select a virtual output such as CABLE Input (VB-CABLE).")
                return
            if output == microphone:
                self.notify("Input and output audio devices must be different.")
                return
        identity = self._selected_profile_id()
        path = self._selected_profile()
        automatic = self.auto_mode.isChecked()
        if not automatic and path is None:
            self.notify("Microphone identity is unavailable or ambiguous. Refresh Devices or "
                        "select a uniquely identifiable input.", error=True)
            return
        if not automatic and not path.is_file():
            self.notify("Record a voice sample for this microphone first. "
                        "Existing samples for other microphones are not used automatically.")
            return
        sample = None if automatic else str(path)
        self.settings.setValue("input_profile_id", identity or "")
        self.settings.setValue("output", output or "")
        self._clear_preview()
        self._last_processing_error = None
        self._startup_in_progress = True
        self.worker = IsolationWorker(
            microphone, output, sample, parent=self, power_mode=self.power_mode.currentData(),
            sleep_db=self.sleep_threshold.value(), wake_db=self.wake_threshold.value(),
            profile_id=None if automatic else identity
        )
        self.worker.ready.connect(self._processing_ready)
        self.worker.model_status.connect(self._model_loading_status)
        self.worker.levels.connect(self._levels)
        self.worker.performance.connect(self.performance.setText)
        self.worker.preview_saved.connect(self._preview_saved)
        self.worker.error.connect(self._processing_failed)
        self.worker.finished.connect(self._worker_finished)
        self.start_button.setText("■  Cancel Startup")
        self.start_button.setEnabled(True)
        self.record_button.setEnabled(False)
        self.input_combo.setEnabled(False)
        self.output_combo.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.auto_mode.setEnabled(False)
        self.status.setText("◌  Checking local model / connecting...")
        self.notify("Checking model files. Missing weights will download within 150 seconds; click Cancel Startup to stop.")
        self.worker.start()

    def _activity_thresholds_changed(self, _value):
        sleep_db, wake_db = self.sleep_threshold.value(), self.wake_threshold.value()
        self.sleep_threshold.setMaximum(wake_db - 1)
        self.wake_threshold.setMinimum(sleep_db + 1)
        self.settings.setValue("activity_sleep_db", sleep_db)
        self.settings.setValue("activity_wake_db", wake_db)

    def _reset_activity_thresholds(self):
        # Restore both bounds together, without transient invalid ranges.
        for control in (self.sleep_threshold, self.wake_threshold):
            control.blockSignals(True)
            control.setRange(MIN_THRESHOLD_DB, MAX_THRESHOLD_DB)
        self.sleep_threshold.setValue(DEFAULT_SLEEP_DB)
        self.wake_threshold.setValue(DEFAULT_WAKE_DB)
        for control in (self.sleep_threshold, self.wake_threshold):
            control.blockSignals(False)
        self._activity_thresholds_changed(0)

    def _model_loading_status(self, message: str):
        if not self._quit_requested and self._startup_in_progress:
            self.status.setText("◌  " + message)
            self.notify(message)

    def _processing_failed(self, message: str):
        logger.error("Processing initialization or runtime failed: %s", message)
        self._last_processing_error = message
        # Runtime PCM/stream contract failures are not download failures.
        is_model = self._startup_in_progress and (
            "model" in message.lower() or "onnx" in message.lower()
        )
        self.status.setText("●  Model Download Failed" if is_model
                            else "●  Isolation Error")
        self.notify("Isolation Error: " + message, error=True)
        if is_model and not self._quit_requested:
            QMessageBox.warning(
                self, "Could Not Load VoxLock Model",
                message + "\n\n"
                "Required files for manual installation:\n"
                "enroll.onnx\nchunk_int8.onnx\nconfig.yaml\n\n"
                "Save the files in:\n" + str(local_model_directory()) +
                "\n\nAfter copying the files, click Start Isolation again."
            )

    def _processing_ready(self, source: str):
        if self.worker is None or self.worker.cancelled.is_set():
            return
        self._startup_in_progress = False
        self.status.setText("●  Isolation Active")
        self.status.setObjectName("ok")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.start_button.setText("■  Stop Isolation")
        self.start_button.setObjectName("danger")
        self.start_button.style().unpolish(self.start_button)
        self.start_button.style().polish(self.start_button)
        self.start_button.setEnabled(True)
        self.preview_button.setEnabled(True)
        self.notify("Active. Select this input in calling apps: " + source)

    def stop_processing(self):
        if self.worker is not None:
            self.start_button.setEnabled(False)
            self.status.setText("◌  Stopping...")
            self.worker.stop()

    def _processing_stopped(self):
        if self._last_processing_error is None:
            self.status.setText("●  Processing stopped")
        self.status.setObjectName("muted")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.start_button.setText("▶  Start Isolation")
        self.start_button.setObjectName("primary")
        self.start_button.style().unpolish(self.start_button)
        self.start_button.style().polish(self.start_button)
        self.start_button.setEnabled(True)
        self.record_button.setEnabled(True)
        self.input_combo.setEnabled(True)
        self.output_combo.setEnabled(True)
        self.refresh_button.setEnabled(True)
        self.auto_mode.setEnabled(True)
        self.preview_button.setEnabled(False)
        self.performance.setText("Model: 24 ms algorithmic latency; end-to-end latency not measured")

    def _worker_finished(self):
        self._startup_in_progress = False
        self.worker = None
        self._processing_stopped()
        if self._quit_requested:
            self._finish_quit_if_idle()

    def _levels(self, before: float, after: float):
        self.input_graph.push(before)
        self.output_graph.push(after)
        self.input_level.setText(f"{before:.0f} dBFS")
        self.output_level.setText(f"{after:.0f} dBFS")

    def request_preview(self):
        if not self.worker or not self.worker.isRunning():
            self.notify("Start isolation first.")
            return
        self.worker.request_preview()
        self.preview_button.setEnabled(False)
        self.notify("Recording a 5-second before-and-after comparison.")

    def _preview_saved(self, before: str, after: str):
        self.preview_paths = before, after
        self.before_button.setEnabled(True)
        self.after_button.setEnabled(True)
        self.preview_button.setEnabled(True)
        self.notify("Recordings saved. Use the buttons to listen to them.")

    def open_preview(self, index: int):
        if self.preview_paths:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.preview_paths[index]))

    def open_directory(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))

    def notify(self, message: str, error: bool = False):
        (logger.error if error else logger.info)("UI: %s", message)
        self.message.setText(message)
        self.message.setObjectName("warning" if error else "muted")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)

    def _finish_quit_if_idle(self):
        worker_running = self.worker is not None and self.worker.isRunning()
        recorder_running = self.recorder is not None and self.recorder.isRunning()
        if not worker_running and not recorder_running:
            QApplication.instance().quit()

    def quit_app(self):
        self._quit_requested = True
        self.hide()
        if self.recorder and self.recorder.isRunning():
            self.recorder.cancel()
        if self.worker:
            self.worker.stop()
        self._finish_quit_if_idle()

    def closeEvent(self, event):
        # Closing the window during a model download must stop the child
        # and exit, not silently hide the stalled-looking app in the tray.
        if self._startup_in_progress or self._last_processing_error is not None:
            # After a startup/runtime failure, close really means Quit; do
            # not hide a failed app in the system tray and look frozen.
            self.quit_app()
        elif not self._quit_requested and self.tray and self.tray.isVisible():
            self.hide()
            self.tray.showMessage(
                "VoxLock Desktop", "VoxLock Desktop is still running in the system tray.",
                QSystemTrayIcon.Information, 1500
            )
        else:
            self.quit_app()
        # The window stays alive until the worker QThreads have actually finished.
        event.ignore()

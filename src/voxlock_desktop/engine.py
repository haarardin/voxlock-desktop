"""Audio worker threads. No microphone audio is sent to an external service.

During isolation, the virtual mic only receives model output or silence. If
inference or capture fails, processing stops rather than exposing raw speech.
"""
from __future__ import annotations

from collections import deque
from pathlib import Path
import logging
import os
import platform
import re
import tempfile
import subprocess
import sys
import threading
import time

import numpy as np
import soundfile as sf
from PySide6.QtCore import QThread, Signal

from .devices import BLOCK, SAMPLE_RATE, make_session, require_input_profile
from .activity import (
    ActivityGatedStream, MODE_BALANCED, MODE_CONTINUOUS, MODES, OUTPUT_DELAY_BLOCKS,
    DEFAULT_SLEEP_DB, DEFAULT_WAKE_DB, validate_thresholds,
)
from .model_store import local_model_directory, require_local_model, LocalModelError, ModelCheckCancelled

logger = logging.getLogger(__name__)

MODEL_DOWNLOAD_TIMEOUT_SECONDS = 150.0


def data_directory() -> Path:
    if platform.system() == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
        return base / "VoxLockDesktop"
    if platform.system() == "Darwin":
        return Path.home() / "Library" / "Application Support" / "VoxLockDesktop"
    base = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share")))
    return base / "voxlock-desktop"


def profile_file(profile_id: str) -> Path:
    """A separate reference per enumerated microphone/input path."""
    if not isinstance(profile_id, str) or not re.fullmatch(r"[0-9a-f]{64}", profile_id):
        raise ValueError("Invalid microphone profile identity")
    return data_directory() / "profiles" / profile_id / "my_voice.wav"


def write_private_wav(path: Path, audio: np.ndarray) -> None:
    """Keep speaker embeddings/reference voice audio private to this OS user."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            sf.write(handle, audio, SAMPLE_RATE, format="WAV", subtype="PCM_16")
    except Exception:
        raise
    if os.name == "posix":
        os.chmod(path, 0o600)


def save_profile(path: Path, audio: np.ndarray, cancelled: threading.Event) -> bool:
    """Replace only a completed profile; failed or cancelled writes keep the old WAV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".voice-", suffix=".wav", dir=path.parent)
    os.close(fd)
    temporary = Path(name)
    try:
        write_private_wav(temporary, audio)
        if cancelled.is_set():
            return False
        os.replace(temporary, path)
        return True
    finally:
        temporary.unlink(missing_ok=True)


def capture_pcm_block(session) -> np.ndarray:
    """The enrollment WAV and live model must see the same valid mono PCM."""
    pcm = np.asarray(session.read(), dtype=np.float32)
    if pcm.shape != (BLOCK,) or not np.all(np.isfinite(pcm)):
        raise RuntimeError("Capture returned invalid mono PCM")
    return pcm


def level_db(samples: np.ndarray) -> float:
    if len(samples) == 0:
        return -80.0
    rms = float(np.sqrt(np.mean(np.square(samples.astype(np.float64)))))
    return max(-80.0, 20.0 * np.log10(max(1e-8, rms)))


class AudioFIFO:
    """Bounded 16 kHz PCM FIFO: overflow discards oldest, underflow is silence."""

    def __init__(self, max_samples: int = SAMPLE_RATE):
        self.max_samples = max_samples
        self.lock = threading.Lock()
        self.chunks: deque[np.ndarray] = deque()
        self.size = 0
        self.dropped = 0

    def push(self, data: np.ndarray) -> None:
        x = np.asarray(data, dtype=np.float32).reshape(-1).copy()
        if not len(x):
            return
        with self.lock:
            if len(x) > self.max_samples:
                self.dropped += len(x) - self.max_samples
                x = x[-self.max_samples:]
            self.chunks.append(x)
            self.size += len(x)
            excess = self.size - self.max_samples
            while excess > 0:
                old = self.chunks[0]
                n = min(excess, len(old))
                if n == len(old):
                    self.chunks.popleft()
                else:
                    self.chunks[0] = old[n:]
                self.size -= n
                self.dropped += n
                excess -= n

    def pop(self, count: int) -> np.ndarray:
        out = np.zeros(count, dtype=np.float32)
        with self.lock:
            pos = 0
            while pos < count and self.chunks:
                front = self.chunks[0]
                n = min(count - pos, len(front))
                out[pos:pos + n] = front[:n]
                pos += n
                self.size -= n
                if n == len(front):
                    self.chunks.popleft()
                else:
                    self.chunks[0] = front[n:]
        return out


class EnrollmentWorker(QThread):
    progress = Signal(int)
    success = Signal(str)
    failure = Signal(str)

    def __init__(self, microphone: str, duration: int = 8, parent=None, *, profile_id: str):
        super().__init__(parent)
        self.microphone = microphone
        self.profile_id = profile_id
        self.duration = duration
        self.cancelled = threading.Event()
        self.saved = False
        self.session = None

    def cancel(self):
        self.cancelled.set()
        session = self.session
        if session is not None:
            session.abort_capture()

    def run(self):
        samples = []
        try:
            logger.info("Enrollment starting: microphone=%s, duration=%ss",
                        self.microphone, self.duration)
            require_input_profile(self.microphone, self.profile_id)
            self.session = make_session(self.microphone, create_output=False)
            self.session.open()
            require_input_profile(self.microphone, self.profile_id)
            for frame in range(int(self.duration * SAMPLE_RATE / BLOCK)):
                if self.cancelled.is_set():
                    return
                samples.append(capture_pcm_block(self.session).copy())
                if frame % 5 == 0:
                    self.progress.emit(min(100, int(100 * (frame + 1) * BLOCK /
                                                    (self.duration * SAMPLE_RATE))))
            if self.cancelled.is_set():
                return
            audio = np.concatenate(samples).astype(np.float32)
            if len(audio) < 3 * SAMPLE_RATE:
                raise ValueError("Voice profile must contain at least 3 seconds.")
            if level_db(audio) < -48:
                raise ValueError("Voice sample is too quiet. Move closer and try again.")
            require_input_profile(self.microphone, self.profile_id)
            path = profile_file(self.profile_id)
            if not save_profile(path, audio, self.cancelled):
                return
            self.saved = True
            self.progress.emit(100)
            logger.info("Enrollment complete, voice sample saved: %s", path)
            self.success.emit(str(path))
        except Exception as exc:
            if not self.cancelled.is_set():
                logger.exception("Enrollment failed")
                self.failure.emit(str(exc))
        finally:
            if self.session:
                self.session.close()
                self.session = None
            logger.info("Enrollment worker exited (cancelled=%s)", self.cancelled.is_set())


class IsolationWorker(QThread):
    model_status = Signal(str)
    ready = Signal(str)
    levels = Signal(float, float)
    performance = Signal(str)
    error = Signal(str)
    stopped = Signal()
    preview_saved = Signal(str, str)

    def __init__(self, microphone: str, output: str | None,
                 voice_sample: str | None, parent=None, *, power_mode=MODE_CONTINUOUS,
                 sleep_db=DEFAULT_SLEEP_DB, wake_db=DEFAULT_WAKE_DB,
                 profile_id: str | None = None):
        super().__init__(parent)
        self.microphone = microphone
        self.output = output
        self.voice_sample = voice_sample
        self.profile_id = profile_id
        if power_mode not in MODES:
            raise ValueError("Unsupported power mode")
        self.power_mode = power_mode
        validate_thresholds(sleep_db, wake_db)
        self.sleep_db, self.wake_db = sleep_db, wake_db
        self.cancelled = threading.Event()
        self.session = None
        self.fifo = AudioFIFO(max_samples=SAMPLE_RATE // 2)
        self._writer = None
        self._writer_error = None
        self._preview_request = threading.Event()
        self._download_proc: subprocess.Popen | None = None
        self._download_lock = threading.Lock()

    def stop(self):
        self.cancelled.set()
        with self._download_lock:
            proc = self._download_proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                # The child may have exited between poll() and terminate().
                logger.debug("Downloader already exited during cancellation")
        if self.session:
            self.session.abort_capture()

    def _ensure_model(self) -> Path:
        model_dir = local_model_directory()
        self.model_status.emit("Checking local model files...")
        try:
            return require_local_model(model_dir, cancelled=self.cancelled)
        except ModelCheckCancelled:
            raise
        except (LocalModelError, OSError) as exc:
            logger.warning("App-local model unavailable (%s); attempting network download", exc)

        if self.cancelled.is_set():
            raise ModelCheckCancelled("Cancelled before model download")
        argv = (
            [sys.executable, "--download-model", "--model-dir", str(model_dir)]
            if getattr(sys, "frozen", False)
            else [sys.executable, "-m", "voxlock_desktop.app",
                  "--download-model", "--model-dir", str(model_dir)]
        )
        logger.info("Starting bounded local model download to %s", model_dir)
        self.model_status.emit(
            f"Downloading the VoxLock model (up to {MODEL_DOWNLOAD_TIMEOUT_SECONDS:.0f}s). "
            "You can cancel at any time."
        )
        try:
            process = subprocess.Popen(
                argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors="replace"
            )
        except OSError as exc:
            raise LocalModelError(
                f"Model download could not start: {exc}\n"
                f"Save enroll.onnx, chunk_int8.onnx and config.yaml manually in:\n"
                f"{model_dir}\nThen press Start again."
            ) from exc
        with self._download_lock:
            self._download_proc = process
        deadline = time.monotonic() + MODEL_DOWNLOAD_TIMEOUT_SECONDS
        output = ""
        try:
            while True:
                if self.cancelled.is_set():
                    raise ModelCheckCancelled("Model download cancelled")
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError(
                        f"Model download timed out after {MODEL_DOWNLOAD_TIMEOUT_SECONDS:.0f} seconds"
                    )
                try:
                    # Child prints only a few filenames and errors. Limit text
                    # length surfaced to UI; never include private voice data.
                    stdout, _ = process.communicate(timeout=min(0.25, left))
                    output = (stdout or "")[-1500:]
                    break
                except subprocess.TimeoutExpired:
                    continue
            if process.returncode:
                marker = model_dir / ".last-download-error.txt"
                try:
                    detail = marker.read_text(encoding="utf-8").strip()[-1500:]
                except OSError:
                    detail = ""
                raise RuntimeError(
                    f"Model download failed (exit {process.returncode}). "
                    f"{detail or output.strip() or 'Network unavailable or server rejected the request.'}"
                )
            verified = require_local_model(model_dir, cancelled=self.cancelled)
            self.model_status.emit("Model download completed. Loading neural network...")
            return verified
        except (RuntimeError, OSError, TimeoutError) as exc:
            raise LocalModelError(
                f"{exc}\nSave enroll.onnx, chunk_int8.onnx and config.yaml manually in:\n"
                f"{model_dir}\nThen press Start again."
            ) from exc
        finally:
            if process.poll() is None:
                try:
                    process.kill()
                except OSError:
                    logger.debug("Downloader already exited before kill()")
            try:
                process.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                logger.warning("Downloader did not exit after kill")
            with self._download_lock:
                if self._download_proc is process:
                    self._download_proc = None

    def request_preview(self):
        self._preview_request.set()

    def _output_loop(self):
        deadline = time.monotonic() + 0.06
        try:
            while not self.cancelled.is_set():
                remaining = deadline - time.monotonic()
                if remaining > 0 and self.cancelled.wait(remaining):
                    return
                self.session.write(self.fifo.pop(BLOCK))
                deadline = max(deadline + 0.04, time.monotonic())
        except Exception as exc:
            if not self.cancelled.is_set():
                self._writer_error = str(exc)
                self.cancelled.set()
                self.session.abort_capture()

    def run(self):
        preview_raw: list[np.ndarray] = []
        preview_clean: list[np.ndarray] = []
        preview_start = None
        preview_clean_samples = 0
        preview_count = 5 * SAMPLE_RATE // BLOCK
        preview_samples = preview_count * BLOCK
        try:
            # Download is isolated in a killable child process with a hard
            # deadline. VoxLock itself never downloads or uses the HF cache.
            if self.cancelled.is_set():
                return
            if self.profile_id is not None:
                require_input_profile(self.microphone, self.profile_id)
                if self.voice_sample is None or Path(self.voice_sample) != profile_file(self.profile_id):
                    raise RuntimeError("Voice sample does not match the selected microphone profile.")
            model_dir = self._ensure_model()
            if self.cancelled.is_set():
                return
            logger.info("Loading offline VoxLock ONNX model from %s", model_dir)
            import voxlock

            model = voxlock.VoxLock(model_dir=str(model_dir), precision="int8", threads=1)
            if self.cancelled.is_set():
                return
            if self.voice_sample:
                sample = voxlock.load_audio(self.voice_sample)
                if len(sample) < SAMPLE_RATE * 3:
                    raise ValueError("Record at least 3 seconds of voice.")
                stream = model.stream(sample)
            else:
                stream = model.live()  # May pass through other voices while enrolling.
            gate = None
            if self.voice_sample and self.power_mode == MODE_BALANCED:
                gate = ActivityGatedStream(
                    stream, sleep_db=self.sleep_db, wake_db=self.wake_db
                )
                stream = gate
            if self.profile_id is not None:
                require_input_profile(self.microphone, self.profile_id)
            self.session = make_session(self.microphone, self.output)
            self.session.open()
            if self.profile_id is not None:
                require_input_profile(self.microphone, self.profile_id)
            logger.info("Audio capture and virtual output initialized")
            if self.cancelled.is_set():
                return
            self._writer = threading.Thread(
                target=self._output_loop, name="voxlock-playback", daemon=True
            )
            self._writer.start()
            self.ready.emit({
                "Linux": "VoxLock Microphone",
                "Darwin": "BlackHole 2ch: choose it as microphone in your calling app",
                "Windows": "VB-CABLE: choose CABLE Output as microphone",
            }[platform.system()])
            frames = 0
            # Enrolled Stream.push returns a contiguous, variable-length prefix.
            # The activity gate instead emits fixed blocks with leading silence.
            output_cursor = -OUTPUT_DELAY_BLOCKS * BLOCK if gate else 0
            inference_wall_ms = 0.0
            active_steps = 0
            cpu_mark = time.process_time()
            wall_mark = time.monotonic()
            while not self.cancelled.is_set():
                pcm = capture_pcm_block(self.session)
                if self.cancelled.is_set():
                    break
                before_work = gate.active_blocks + gate.flushes if gate else 0
                t0 = time.monotonic()
                filtered = np.asarray(stream.push(pcm), dtype=np.float32)
                elapsed_ms = (time.monotonic() - t0) * 1000
                if self.cancelled.is_set():
                    break
                if filtered.ndim != 1 or not np.all(np.isfinite(filtered)):
                    raise RuntimeError("Model returned invalid mono PCM")
                input_start = frames * BLOCK
                output_end = output_cursor + len(filtered)
                if self.voice_sample and output_end > input_start + BLOCK:
                    raise RuntimeError("Model returned audio beyond the captured timeline")
                did_work = gate is None or gate.active_blocks + gate.flushes > before_work
                if did_work:
                    inference_wall_ms += elapsed_ms
                    active_steps += 1
                self.fifo.push(filtered)

                if self._preview_request.is_set():
                    self._preview_request.clear()
                    preview_start = input_start
                    preview_clean_samples = 0
                    preview_raw, preview_clean = [], []
                if preview_start is not None:
                    if len(preview_raw) < preview_count:
                        preview_raw.append(pcm.copy())
                    if self.voice_sample:
                        # Intersect the actual emitted PCM interval with the
                        # requested input interval. This also handles partial
                        # chunks and the gate's initial negative timeline.
                        lo = max(preview_start, output_cursor)
                        hi = min(preview_start + preview_samples, output_end)
                        if hi > lo:
                            piece = filtered[lo - output_cursor:hi - output_cursor].copy()
                            preview_clean.append(piece)
                            preview_clean_samples += len(piece)
                        complete = (len(preview_raw) == preview_count
                                    and preview_clean_samples == preview_samples)
                    else:
                        # Automatic enrollment has no verified timeline
                        # contract; preserve the legacy comparison behavior.
                        preview_clean.append(filtered.copy())
                        complete = len(preview_raw) == preview_count
                    if complete:
                        self._save_preview(preview_raw, preview_clean)
                        preview_raw, preview_clean = [], []
                        preview_start = None
                    elif self.voice_sample and input_start >= preview_start + preview_samples + SAMPLE_RATE:
                        raise RuntimeError("Model did not complete the comparison audio interval")

                output_cursor = output_end
                frames += 1
                ui_interval = 15 if gate and gate.state == "sleep" else 3
                if frames % ui_interval == 0:
                    self.levels.emit(level_db(pcm), level_db(filtered))
                if frames % 25 == 0:
                    mean_ms = inference_wall_ms / active_steps if active_steps else None
                    active_time = f"{mean_ms:.1f} ms" if mean_ms is not None else "idle"
                    cpu_now, wall_now = time.process_time(), time.monotonic()
                    process_cpu = 100 * (cpu_now - cpu_mark) / max(1e-6, wall_now - wall_mark)
                    cpu_mark, wall_mark = cpu_now, wall_now
                    activity = (f"{gate.state.title()} · model duty: {gate.duty_cycle:.0%} · "
                                f"wakes: {gate.wakeups} · "
                                f"Detector: {gate.detector.last_peak_db:.1f} dBFS "
                                f"(sleep {gate.detector.sleep_db:g}, wake {gate.detector.wake_db:g}) · "
                                if gate else "Continuous · ")
                    self.performance.emit(
                        activity + f"Active step: {active_time} · "
                        f"Process CPU: {process_cpu:.1f}% of one core · "
                        f"Buffered: {int(self.fifo.size * 1000 / SAMPLE_RATE)} ms"
                    )
                    inference_wall_ms = 0.0
                    active_steps = 0
                if self._writer_error:
                    raise RuntimeError(self._writer_error)
            # A playback failure can cancel capture/inference without causing
            # read() itself to raise. Preserve its diagnostic on that path too.
            if self._writer_error:
                raise RuntimeError(self._writer_error)
        except Exception as exc:
            if not self.cancelled.is_set() or self._writer_error:
                logger.exception("VoxLock processing stopped with an error")
                # On output failure, abort_capture wakes the reader with a
                # cancellation error. Preserve the actual output failure.
                self.error.emit(self._writer_error or str(exc))
        finally:
            self.cancelled.set()
            if self.session:
                self.session.abort_capture()
            if self._writer:
                self._writer.join(timeout=2)
            if self.session:
                self.session.close()
                self.session = None
            logger.info("Isolation worker exited, cancelled=%s", self.cancelled.is_set())
            self.stopped.emit()

    def _save_preview(self, raw: list[np.ndarray], clean: list[np.ndarray]):
        directory = data_directory() / "previews"
        directory.mkdir(parents=True, exist_ok=True)
        source = np.concatenate(raw) if raw else np.empty(0, np.float32)
        target = np.concatenate(clean) if clean else np.empty(0, np.float32)
        # Enrolled comparisons are aligned by the actual model PCM timeline.
        # Automatic enrollment retains its legacy variable-length output.
        raw_path = directory / "before.wav"
        clean_path = directory / "after.wav"
        write_private_wav(raw_path, source)
        write_private_wav(clean_path, target)
        self.preview_saved.emit(str(raw_path), str(clean_path))

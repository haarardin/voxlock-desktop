"""Audio backends. Linux uses PulseAudio-compatible PipeWire; Windows and macOS use PortAudio.

No virtual audio driver is installed on Windows. Install VB-CABLE separately and
select its CABLE Input playback endpoint as the app output.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
import hashlib
import json
import logging
import os
import platform
import select
import shutil
import subprocess
import time
from threading import Lock

import numpy as np
import soxr

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
BLOCK = 640  # 40 ms at VoxLock's 16 kHz
SINK_NAME = "voxlock_desktop_sink"
SOURCE_NAME = "voxlock_desktop_mic"


@dataclass(frozen=True)
class Device:
    key: str
    label: str
    profile_id: str | None = None


def profile_identity(*parts) -> str:
    """Versioned, filename-safe identity for an audio input path (not a serial number)."""
    encoded = json.dumps([1, *parts], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _distinct_profile_ids(inputs: list[Device]) -> list[Device]:
    # PortAudio does not expose a persistent hardware ID. Never silently share
    # a profile between simultaneously visible indistinguishable endpoints.
    counts = Counter(item.profile_id for item in inputs if item.profile_id)
    return [replace(item, profile_id=None) if counts[item.profile_id] > 1 else item
            for item in inputs]


def require_input_profile(microphone: str, expected: str) -> None:
    current = next((item for item in list_inputs() if item.key == microphone), None)
    if current is None or current.profile_id != expected:
        raise RuntimeError("Microphone identity changed or is ambiguous. Refresh Devices, "
                           "select the microphone, and record its voice sample if needed.")


def _portaudio_profile(platform_name, item, api):
    return profile_identity(platform_name, api, item["name"],
                            int(round(item["default_samplerate"])),
                            int(item["max_input_channels"]))


def is_linux() -> bool:
    return platform.system() == "Linux"


def is_windows() -> bool:
    return platform.system() == "Windows"


def is_macos() -> bool:
    return platform.system() == "Darwin"


def _pactl(*args: str) -> str:
    completed = subprocess.run(
        ["pactl", *args], capture_output=True, text=True, timeout=8, check=True
    )
    return completed.stdout.strip()


def list_inputs() -> list[Device]:
    if is_linux():
        if not shutil.which("pactl"):
            raise RuntimeError("pactl is missing. Install pulseaudio-utils.")
        sources = []
        try:
            # Distinguish internal and headset mics exposed through one source.
            items = json.loads(_pactl("--format=json", "list", "sources"))
            if not isinstance(items, list):
                raise ValueError("Unexpected pactl source list")
        except (subprocess.CalledProcessError, ValueError):
            # Older pactl lacks JSON output. Keep automatic mode usable, but
            # do not bind recorded profiles to an unknown input port.
            for line in _pactl("list", "short", "sources").splitlines():
                parts = line.split()
                if len(parts) >= 2 and not parts[1].endswith(".monitor") and parts[1] != SOURCE_NAME:
                    sources.append(Device(parts[1], parts[1]))
            return sources
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if not isinstance(name, str) or not name or name.endswith(".monitor") or name == SOURCE_NAME:
                continue
            raw_port = item.get("active_port")
            port = raw_port.get("name") if isinstance(raw_port, dict) else raw_port
            if isinstance(port, str) and port:
                identity = profile_identity("Linux", name, port)
            elif raw_port in (None, "") and not item.get("ports"):
                # USB/virtual sources without a port have a valid source-only identity.
                identity = profile_identity("Linux", name, "")
            else:
                # A source reporting multiple possible routes without a known
                # active route must not share an enrollment with another route.
                identity = None
            label = f"{name} [{port}]" if isinstance(port, str) and port else name
            sources.append(Device(name, label, identity))
        return _distinct_profile_ids(sources)
    if is_windows():
        return _distinct_profile_ids(_windows_devices("input"))
    if is_macos():
        return _distinct_profile_ids(_macos_devices("input"))
    raise RuntimeError("Supported operating systems: Linux, Windows and macOS.")


def list_outputs() -> list[Device]:
    if is_linux():
        return [Device(SINK_NAME, "VoxLock Microphone (PipeWire / PulseAudio)")]
    if is_windows():
        return _windows_devices("output")
    if is_macos():
        return _macos_devices("output")
    return []


def is_virtual_cable_output(name: str) -> bool:
    """Avoid routing private microphone audio to physical speakers by default."""
    lower = name.casefold()
    return any(phrase in lower for phrase in (
        "cable input", "cable-a input", "cable-b input",
        "vb-audio", "voicemeeter input", "voicemeeter aux input",
        "voicemeeter vaio3 input", "virtual audio cable",
        "virtual cable", "vac line", "virtual input",
    ))


def _windows_blocking_host_api_supported(name: str) -> bool:
    """WDM-KS PortAudio does not implement blocking read()/write() streams."""
    normalized = name.casefold().replace(" ", "").replace("-", "")
    return "wdmks" not in normalized


def _windows_api_priority(name: str) -> int:
    """Prefer Windows audio mixer APIs that support blocking PortAudio IO."""
    normalized = name.casefold()
    if "wasapi" in normalized:
        return 0
    if "mme" in normalized:
        return 1
    return 2


def _windows_devices(direction: str) -> list[Device]:
    try:
        import sounddevice as sd
    except ImportError as exc:
        raise RuntimeError(
            "Windows requires sounddevice. Run: pip install -e '.[windows]'"
        ) from exc
    devices = sd.query_devices()
    hostapis = sd.query_hostapis()
    result = []
    for index, item in enumerate(devices):
        if item[f"max_{direction}_channels"] < 1:
            continue
        if direction == "output" and not is_virtual_cable_output(item["name"]):
            continue
        api = hostapis[item["hostapi"]]["name"]
        if not _windows_blocking_host_api_supported(api):
            continue
        identity = _portaudio_profile("Windows", item, api) if direction == "input" else None
        result.append((_windows_api_priority(api), Device(str(index), f"{item['name']}  [{api}]", identity)))
    result.sort(key=lambda pair: pair[0])
    return [device for _priority, device in result]


def is_macos_virtual_output(name: str) -> bool:
    """Only explicitly supported loopback driver endpoints; never speakers."""
    return name.strip().casefold() == "blackhole 2ch"


def _macos_devices(direction: str) -> list[Device]:
    import sounddevice as sd
    hostapis = sd.query_hostapis()
    result = []
    for index, item in enumerate(sd.query_devices()):
        if item[f"max_{direction}_channels"] < 1:
            continue
        if hostapis[item["hostapi"]]["name"].casefold() != "core audio":
            continue
        virtual = is_macos_virtual_output(item["name"])
        if direction == "output" and (not virtual or item["max_output_channels"] < 2):
            continue
        if direction == "input" and "blackhole" in item["name"].casefold():
            continue
        identity = _portaudio_profile("Darwin", item, "Core Audio") if direction == "input" else None
        result.append(Device(str(index), f"{item['name']}  [Core Audio]", identity))
    return result


def _read_exact(pipe, count: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < count:
        piece = pipe.read(count - len(chunks))
        if not piece:
            raise RuntimeError("Microphone stream closed or was disconnected.")
        chunks.extend(piece)
    return bytes(chunks)


def _read_exact_timeout(pipe, count: int, timeout: float = 4.0) -> bytes:
    """Read PCM without hanging forever if a PulseAudio source goes silent."""
    fd = pipe.fileno()
    result = bytearray()
    deadline = time.monotonic() + timeout
    while len(result) < count:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"No microphone audio received for {timeout:g}s")
        ready, _, _ = select.select([fd], [], [], remaining)
        if not ready:
            raise TimeoutError(f"No microphone audio received for {timeout:g}s")
        data = os.read(fd, count - len(result))
        if not data:
            raise RuntimeError("Audio capture subprocess closed its output")
        result.extend(data)
        deadline = time.monotonic() + timeout
    return bytes(result)


class LinuxSession:
    """16 kHz mono f32 PCM through parec/pacat and a private null sink."""

    def __init__(self, microphone: str, create_output: bool = True):
        self.microphone = microphone
        self.create_output = create_output
        self.modules: list[str] = []
        self.capture = None
        self.playback = None
        self.lock = Lock()

    def open(self) -> None:
        for command in ("pactl", "parec", "pacat"):
            if not shutil.which(command):
                raise RuntimeError(f"{command} is missing (install pulseaudio-utils).")
        try:
            if self.create_output:
                # Fail clearly rather than silently connect to a different app's sink.
                sinks = _pactl("list", "short", "sinks")
                if any(SINK_NAME in line for line in sinks.splitlines()):
                    raise RuntimeError(
                        f"{SINK_NAME} already exists. Remove stale modules or restart PipeWire."
                    )
                self.modules.append(_pactl(
                    "load-module", "module-null-sink",
                    f"sink_name={SINK_NAME}",
                    "sink_properties=device.description=VoxLock_Internal",
                ))
                self.modules.append(_pactl(
                    "load-module", "module-remap-source",
                    f"master={SINK_NAME}.monitor",
                    f"source_name={SOURCE_NAME}",
                    "source_properties=device.description=VoxLock_Microphone",
                ))
                logger.info("Starting virtual playback sink: %s", SINK_NAME)
                self.playback = subprocess.Popen(
                    ["pacat", "--playback", "--raw", "--format=float32le",
                     "--rate=16000", "--channels=1", "--latency-msec=50", f"--device={SINK_NAME}"],
                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE, bufsize=0,
                )
            logger.info("Starting microphone capture from %s", self.microphone)
            self.capture = subprocess.Popen(
                ["parec", "--record", "--raw", "--format=float32le",
                 "--rate=16000", "--channels=1", "--latency-msec=50", f"--device={self.microphone}"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
            )
        except Exception:
            logger.exception("Could not initialize Linux audio session")
            self.close()
            raise

    def read(self) -> np.ndarray:
        if self.capture is None or self.capture.stdout is None:
            raise RuntimeError("Microphone capture was not started.")
        try:
            pcm = _read_exact_timeout(self.capture.stdout, BLOCK * 4)
        except (RuntimeError, TimeoutError) as exc:
            code = self.capture.poll()
            if code is not None and self.capture.stderr is not None:
                details = self.capture.stderr.read(4096).decode("utf-8", errors="replace").strip()
                raise RuntimeError(f"parec exited with code {code}: {details}") from exc
            raise RuntimeError(f"Cannot receive audio from {self.microphone}: {exc}") from exc
        return np.frombuffer(pcm, dtype="<f4").copy()

    def write(self, pcm: np.ndarray) -> None:
        if self.playback is None or self.playback.stdin is None:
            raise RuntimeError("Virtual microphone output was not started.")
        self.playback.stdin.write(np.asarray(pcm, dtype="<f4").tobytes())

    def abort_capture(self) -> None:
        with self.lock:
            if self.capture is not None and self.capture.poll() is None:
                self.capture.terminate()

    def close(self) -> None:
        with self.lock:
            procs = [self.capture, self.playback]
            self.capture = self.playback = None
        for proc in procs:
            if proc is None:
                continue
            try:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                    proc.wait(timeout=1)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe:
                    try:
                        pipe.close()
                    except OSError:
                        pass
        for module in reversed(self.modules):
            try:
                _pactl("unload-module", module)
            except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
                pass
        self.modules.clear()


class WindowsSession:
    """PortAudio capture/playback, continuously resampled to/from 16 kHz.

    The selected output must be a virtual cable playback endpoint (e.g. VB-CABLE
    'CABLE Input'). Apps then select its corresponding recording endpoint.
    """

    def __init__(self, microphone: str, output: str | None = None):
        self.microphone, self.output = int(microphone), (
            int(output) if output is not None else None
        )
        self.capture = None
        self.playback = None
        self.input_rate = 0
        self.output_rate = 0
        self.to_model = None
        self.from_model = None
        self._pending_input = np.empty(0, dtype=np.float32)

    def open(self) -> None:
        import sounddevice as sd

        hostapis = sd.query_hostapis()
        input_device = sd.query_devices(self.microphone)
        input_api = hostapis[input_device["hostapi"]]["name"]
        if not _windows_blocking_host_api_supported(input_api):
            raise RuntimeError(
                f"Input device '{input_device['name']}' uses '{input_api}', which cannot "
                "be used with VoxLock's blocking audio stream. Select its Windows WASAPI "
                "or MME variant instead. For a virtual machine, enable microphone passthrough."
            )
        if input_device["max_input_channels"] < 1:
            raise RuntimeError("The selected device is not a recording input.")
        if self.output is not None:
            target = sd.query_devices(self.output)
            output_api = hostapis[target["hostapi"]]["name"]
            if not _windows_blocking_host_api_supported(output_api):
                raise RuntimeError(
                    f"Output '{target['name']}' uses unsupported '{output_api}'. "
                    "Select its Windows WASAPI or MME variant instead."
                )
            if (target["max_output_channels"] < 1
                    or not is_virtual_cable_output(target["name"])):
                raise RuntimeError(
                    "Select a virtual cable playback endpoint (e.g. CABLE Input), "
                    "not speakers or headphones."
                )
        self.input_rate = int(round(input_device["default_samplerate"])) or 48000
        self.to_model = soxr.ResampleStream(
            self.input_rate, SAMPLE_RATE, 1, dtype="float32", quality="LQ"
        ) if self.input_rate != SAMPLE_RATE else None
        try:
            self.capture = sd.RawInputStream(
                device=self.microphone, samplerate=self.input_rate, channels=1,
                dtype="float32", blocksize=int(round(self.input_rate * 0.04)),
            )
            self.capture.start()
            if self.output is not None:
                self.output_rate = int(round(sd.query_devices(self.output)["default_samplerate"])) or 48000
                self.from_model = soxr.ResampleStream(
                    SAMPLE_RATE, self.output_rate, 1, dtype="float32", quality="LQ"
                ) if self.output_rate != SAMPLE_RATE else None
                self.playback = sd.RawOutputStream(
                    device=self.output, samplerate=self.output_rate,
                    channels=1, dtype="float32",
                )
                self.playback.start()
        except Exception:
            self.close()
            raise

    def read(self) -> np.ndarray:
        frames = int(round(self.input_rate * 0.04))
        deadline = time.monotonic() + 4
        while len(self._pending_input) < BLOCK:
            if time.monotonic() >= deadline:
                raise TimeoutError("Windows resampler did not produce a complete audio block")
            pcm, overflow = self.capture.read(frames)
            if overflow:
                # The missing sample count is unknown. Do not silently join
                # discontinuous capture into a stateful speaker model.
                self._pending_input = np.empty(0, dtype=np.float32)
                raise RuntimeError("Windows microphone input overflow; restart isolation or enrollment.")
            raw = np.frombuffer(pcm, dtype="<f4")
            data = self.to_model.resample_chunk(raw) if self.to_model else raw
            self._pending_input = np.concatenate((self._pending_input, data))
        result = self._pending_input[:BLOCK].copy()
        self._pending_input = self._pending_input[BLOCK:]
        return result

    def write(self, pcm: np.ndarray) -> None:
        if self.playback is None:
            raise RuntimeError("No virtual cable playback device selected.")
        data = self.from_model.resample_chunk(pcm) if self.from_model else pcm
        if len(data):
            self.playback.write(np.asarray(data, dtype="<f4").tobytes())

    def abort_capture(self) -> None:
        if self.capture:
            try:
                self.capture.abort()
            except Exception:
                pass

    def close(self) -> None:
        for stream in (self.capture, self.playback):
            if stream:
                try:
                    stream.abort()
                    stream.close()
                except Exception:
                    pass
        self.capture = self.playback = None


class MacOSSession:
    """CoreAudio via PortAudio, bounded callback queues and stereo BlackHole output."""

    def __init__(self, microphone: str, output: str | None = None):
        from queue import Queue
        from threading import Event
        self.microphone = int(microphone)
        self.output = int(output) if output is not None else None
        self.capture = self.playback = None
        self.input_rate = self.output_rate = 0
        self.to_model = self.from_model = None
        self._input = Queue(maxsize=12)
        self._output = Queue(maxsize=12)
        self._stopped = Event()
        self._pending_output = np.empty(0, dtype=np.float32)
        self._pending_input = np.empty(0, dtype=np.float32)

    @staticmethod
    def _enqueue_latest(queue, data):
        from queue import Full, Empty
        try:
            queue.put_nowait(data)
        except Full:
            try:
                queue.get_nowait()
            except Empty:
                pass
            try:
                queue.put_nowait(data)
            except Full:
                pass

    def _capture_callback(self, indata, frames, time_info, status):
        if not self._stopped.is_set():
            self._enqueue_latest(self._input, np.asarray(indata[:, 0], dtype=np.float32).copy())

    def _playback_callback(self, outdata, frames, time_info, status):
        from queue import Empty
        outdata.fill(0)
        if self._stopped.is_set():
            self._pending_output = np.empty(0, dtype=np.float32)
            return
        pos = 0
        while pos < frames:
            if not len(self._pending_output):
                try:
                    self._pending_output = self._output.get_nowait()
                except Empty:
                    break
            count = min(frames - pos, len(self._pending_output))
            outdata[pos:pos + count, :] = self._pending_output[:count, None]
            self._pending_output = self._pending_output[count:]
            pos += count

    def open(self):
        import sounddevice as sd
        hostapis = sd.query_hostapis()
        source = sd.query_devices(self.microphone)
        if (hostapis[source["hostapi"]]["name"].casefold() != "core audio"
                or source["max_input_channels"] < 1
                or "blackhole" in source["name"].casefold()):
            raise RuntimeError("Select a real Core Audio microphone, not BlackHole.")
        target = None
        if self.output is not None:
            target = sd.query_devices(self.output)
            if (self.output == self.microphone
                    or hostapis[target["hostapi"]]["name"].casefold() != "core audio"
                    or target["max_output_channels"] < 2
                    or not is_macos_virtual_output(target["name"])):
                raise RuntimeError("Install and select BlackHole 2ch, not physical speakers.")
        self.input_rate = int(round(source["default_samplerate"]))
        self.to_model = (soxr.ResampleStream(self.input_rate, SAMPLE_RATE, 1,
                                             dtype="float32", quality="LQ")
                         if self.input_rate != SAMPLE_RATE else None)
        try:
            if self._stopped.is_set():
                raise RuntimeError("Audio startup cancelled.")
            self.capture = sd.InputStream(
                device=self.microphone, samplerate=self.input_rate, channels=1,
                dtype="float32", blocksize=round(self.input_rate * 0.04),
                callback=self._capture_callback,
            )
            self.capture.start()
            if self._stopped.is_set():
                raise RuntimeError("Audio startup cancelled.")
            if target is not None:
                self.output_rate = int(round(target["default_samplerate"]))
                self.from_model = (soxr.ResampleStream(SAMPLE_RATE, self.output_rate, 1,
                                                       dtype="float32", quality="LQ")
                                   if self.output_rate != SAMPLE_RATE else None)
                self.playback = sd.OutputStream(
                    device=self.output, samplerate=self.output_rate, channels=2,
                    dtype="float32", blocksize=round(self.output_rate * 0.04),
                    callback=self._playback_callback,
                )
                self.playback.start()
            if self._stopped.is_set():
                raise RuntimeError("Audio startup cancelled.")
        except Exception as exc:
            self.close()
            raise RuntimeError(
                f"Core Audio could not start: {exc}. Check System Settings > "
                "Privacy & Security > Microphone and Audio MIDI Setup."
            ) from exc

    def read(self):
        from queue import Empty
        deadline = time.monotonic() + 4
        while not self._stopped.is_set():
            if len(self._pending_input) >= BLOCK:
                result = self._pending_input[:BLOCK].copy()
                self._pending_input = self._pending_input[BLOCK:]
                return result
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("No Core Audio microphone frames for 4s. Check microphone permission and connection.")
            try:
                pcm = self._input.get(timeout=min(remaining, 0.1))
            except Empty:
                if self.capture is not None and not self.capture.active and not self._stopped.is_set():
                    raise RuntimeError("Core Audio microphone stopped. Reconnect the microphone and check permissions.")
                continue
            data = self.to_model.resample_chunk(pcm) if self.to_model else pcm
            self._pending_input = np.concatenate((self._pending_input, data))
        raise RuntimeError("Audio capture cancelled.")

    def write(self, pcm):
        if self.playback is None:
            raise RuntimeError("No BlackHole 2ch playback stream.")
        if self._stopped.is_set():
            return
        if not self.playback.active:
            raise RuntimeError("BlackHole playback stopped. Check Audio MIDI Setup and reconnect the device.")
        data = self.from_model.resample_chunk(pcm) if self.from_model else pcm
        if len(data):
            self._enqueue_latest(self._output, np.asarray(data, dtype=np.float32).copy())

    def abort_capture(self):
        self._stopped.set()

    def close(self):
        self._stopped.set()
        for stream in (self.capture, self.playback):
            if stream is not None:
                try:
                    stream.abort()
                except Exception:
                    logger.debug("Core Audio abort failed", exc_info=True)
                try:
                    stream.close()
                except Exception:
                    logger.debug("Core Audio close failed", exc_info=True)
        self.capture = self.playback = None


def make_session(microphone: str, output: str | None = None,
                 create_output: bool = True):
    if is_linux():
        return LinuxSession(microphone, create_output=create_output)
    if is_windows():
        return WindowsSession(microphone, output if create_output else None)
    if is_macos():
        if create_output and output is None:
            raise RuntimeError("Select BlackHole 2ch before starting isolation.")
        return MacOSSession(microphone, output if create_output else None)
    raise RuntimeError("Only Linux, Windows and macOS are supported.")

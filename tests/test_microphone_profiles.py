"""Microphone-bound enrollment and device identity regressions."""
import json
import sys
import threading
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from voxlock_desktop import devices, engine


def test_linux_profile_distinguishes_active_ports(monkeypatch):
    monkeypatch.setattr(devices, "is_linux", lambda: True)
    monkeypatch.setattr(devices.shutil, "which", lambda _: "/usr/bin/pactl")
    items = [{"name": "alsa_input.card", "active_port": "internal-mic"},
             {"name": "alsa_input.usb", "active_port": None},
             {"name": "sink.monitor"}, {"name": devices.SOURCE_NAME}]
    monkeypatch.setattr(devices, "_pactl", lambda *args: json.dumps(items))
    first, usb = devices.list_inputs()
    assert first.profile_id != usb.profile_id
    items[0]["active_port"] = {"name": "headset-mic"}
    new, same_usb = devices.list_inputs()
    assert first.key == new.key and first.profile_id != new.profile_id
    assert same_usb.profile_id == usb.profile_id
    with pytest.raises(RuntimeError, match="identity changed"):
        devices.require_input_profile(first.key, first.profile_id)
    devices.require_input_profile(new.key, new.profile_id)


@pytest.mark.parametrize("system", ["Windows", "Darwin"])
def test_portaudio_profile_survives_index_changes_and_rejects_duplicates(monkeypatch, system):
    monkeypatch.setattr(devices, "is_linux", lambda: False)
    monkeypatch.setattr(devices, "is_windows", lambda: system == "Windows")
    monkeypatch.setattr(devices, "is_macos", lambda: system == "Darwin")
    api = "Windows WASAPI" if system == "Windows" else "Core Audio"
    mic = {"name": "USB microphone", "hostapi": 0, "max_input_channels": 1,
           "max_output_channels": 0, "default_samplerate": 48000}
    other = dict(mic, name="Built-in mic")
    items = [mic, other]
    fake = SimpleNamespace(query_devices=lambda: items,
                           query_hostapis=lambda: [{"name": api}])
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    first, second = devices.list_inputs()
    assert first.profile_id != second.profile_id
    items.reverse()
    moved = next(d for d in devices.list_inputs() if d.label.startswith("USB"))
    assert moved.key != first.key and moved.profile_id == first.profile_id
    with pytest.raises(RuntimeError, match="identity changed"):
        devices.require_input_profile(first.key, first.profile_id)
    devices.require_input_profile(moved.key, moved.profile_id)
    items.append(dict(mic))
    duplicates = [d for d in devices.list_inputs() if d.label.startswith("USB")]
    assert len(duplicates) == 2 and all(d.profile_id is None for d in duplicates)


def test_portaudio_rate_and_api_are_part_of_identity():
    item = {"name": "USB mic", "default_samplerate": 48000, "max_input_channels": 1}
    original = devices._portaudio_profile("Windows", item, "Windows WASAPI")
    assert original != devices._portaudio_profile("Windows", item, "MME")
    assert original != devices._portaudio_profile("Windows",
                                                   dict(item, default_samplerate=16000),
                                                   "Windows WASAPI")


def test_profiles_are_separate_and_cancel_preserves_old_sample(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "data_directory", lambda: tmp_path)
    a = engine.profile_file(devices.profile_identity("Linux", "mic-a", ""))
    b = engine.profile_file(devices.profile_identity("Linux", "mic-b", ""))
    legacy = tmp_path / "profiles" / "my_voice.wav"
    legacy.parent.mkdir()
    legacy.write_bytes(b"old shared profile")
    cancelled = threading.Event()
    pcm = np.full(640, 0.25, dtype=np.float32)
    assert engine.save_profile(a, pcm, cancelled)
    assert engine.save_profile(b, pcm * 2, cancelled)
    assert np.allclose(sf.read(a)[0], pcm)
    assert np.allclose(sf.read(b)[0], pcm * 2)
    assert engine.save_profile(a, pcm * 3, cancelled)
    cancelled.set()
    assert not engine.save_profile(a, pcm, cancelled)
    assert np.allclose(sf.read(a)[0], pcm * 3)
    assert np.allclose(sf.read(b)[0], pcm * 2)
    assert legacy.read_bytes() == b"old shared profile"
    assert not list(a.parent.glob(".voice-*.wav"))
    with pytest.raises(ValueError):
        engine.profile_file("../other")


@pytest.mark.parametrize("fail_check", [2, 3])
def test_enrollment_rejects_changed_device_without_saving(monkeypatch, tmp_path, fail_check):
    identity = devices.profile_identity("Linux", "mic", "internal")
    monkeypatch.setattr(engine, "data_directory", lambda: tmp_path)
    calls = []
    def check(key, expected):
        calls.append((key, expected))
        if len(calls) == fail_check:
            raise RuntimeError("Microphone identity changed")
    class Session:
        def open(self): pass
        def read(self): return np.full(640, 0.25, dtype=np.float32)
        def close(self): pass
    monkeypatch.setattr(engine, "require_input_profile", check)
    monkeypatch.setattr(engine, "make_session", lambda *args, **kw: Session())
    worker = engine.EnrollmentWorker("mic", duration=3, profile_id=identity)
    errors = []
    worker.failure.connect(errors.append)
    worker.run()
    assert errors and "identity changed" in errors[0]
    assert not engine.profile_file(identity).exists()


def test_enrolled_worker_rejects_stale_device_before_model_load(monkeypatch):
    def check(*args):
        raise RuntimeError("Microphone identity changed")
    monkeypatch.setattr(engine, "require_input_profile", check)
    worker = engine.IsolationWorker("0", None, "profile.wav", profile_id="a" * 64)
    monkeypatch.setattr(worker, "_ensure_model", lambda: pytest.fail("Must check device first"))
    errors = []
    worker.error.connect(errors.append)
    worker.run()
    assert errors and "identity changed" in errors[0]


def test_failed_profile_write_keeps_previous_file(monkeypatch, tmp_path):
    path = tmp_path / "profile" / "my_voice.wav"
    pcm = np.full(640, 0.25, dtype=np.float32)
    cancelled = threading.Event()
    assert engine.save_profile(path, pcm, cancelled)
    previous = path.read_bytes()
    def fail(temporary, audio):
        temporary.write_bytes(b"partial")
        raise OSError("disk full")
    monkeypatch.setattr(engine, "write_private_wav", fail)
    with pytest.raises(OSError, match="disk full"):
        engine.save_profile(path, pcm * 2, cancelled)
    assert path.read_bytes() == previous
    assert not list(path.parent.glob(".voice-*.wav"))


@pytest.mark.parametrize("active_port", [None, "", {}, {"description": "Internal"}, 42])
def test_linux_unknown_active_port_with_routes_has_no_profile(monkeypatch, active_port):
    monkeypatch.setattr(devices, "is_linux", lambda: True)
    monkeypatch.setattr(devices.shutil, "which", lambda _: "/usr/bin/pactl")
    items = [{"name": "alsa_input.card", "ports": [{"name": "internal-mic"},
                                                   {"name": "headset-mic"}],
              "active_port": active_port},
             {"name": "alsa_input.usb", "ports": [], "active_port": None}]
    monkeypatch.setattr(devices, "_pactl", lambda *args: json.dumps(items))
    routed, usb = devices.list_inputs()
    assert routed.profile_id is None
    assert usb.profile_id == devices.profile_identity("Linux", usb.key, "")


@pytest.mark.parametrize("response", ["invalid JSON", "{}", "null"])
def test_linux_unusable_json_keeps_only_automatic_input(monkeypatch, response):
    monkeypatch.setattr(devices, "is_linux", lambda: True)
    monkeypatch.setattr(devices.shutil, "which", lambda _: "/usr/bin/pactl")
    monkeypatch.setattr(devices, "_pactl", lambda *args: response if args[0].startswith("--format")
                        else "1\talsa_input.usb\tmodule-alsa-card.c\n2\tsink.monitor")
    inputs = devices.list_inputs()
    assert [item.key for item in inputs] == ["alsa_input.usb"]
    assert inputs[0].profile_id is None


@pytest.mark.parametrize("bad_pcm", [
    np.full(640, np.nan, dtype=np.float32),
    np.full(640, np.inf, dtype=np.float32),
    np.ones((640, 2), dtype=np.float32),
    np.ones(639, dtype=np.float32),
])
def test_invalid_capture_does_not_replace_enrollment(monkeypatch, tmp_path, bad_pcm):
    identity = devices.profile_identity("Linux", "mic", "internal")
    monkeypatch.setattr(engine, "data_directory", lambda: tmp_path)
    monkeypatch.setattr(engine, "require_input_profile", lambda *args: None)
    path = engine.profile_file(identity)
    pcm = np.full(640, 0.25, dtype=np.float32)
    assert engine.save_profile(path, pcm, threading.Event())
    previous = path.read_bytes()
    session = SimpleNamespace(open=lambda: None, read=lambda: bad_pcm, close=lambda: None)
    monkeypatch.setattr(engine, "make_session", lambda *args, **kw: session)
    worker = engine.EnrollmentWorker("mic", duration=3, profile_id=identity)
    errors = []
    worker.failure.connect(errors.append)
    worker.run()
    assert errors and "invalid mono PCM" in errors[0]
    assert not worker.saved
    assert path.read_bytes() == previous


def test_isolation_rejects_profile_from_another_microphone(monkeypatch, tmp_path):
    a, b = "a" * 64, "b" * 64
    monkeypatch.setattr(engine, "data_directory", lambda: tmp_path)
    monkeypatch.setattr(engine, "require_input_profile", lambda *args: None)
    worker = engine.IsolationWorker("0", None, str(engine.profile_file(b)), profile_id=a)
    monkeypatch.setattr(worker, "_ensure_model", lambda: pytest.fail("Must check profile first"))
    errors = []
    worker.error.connect(errors.append)
    worker.run()
    assert errors and "does not match" in errors[0]

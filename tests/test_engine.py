"""Exercise processing lifecycle without a physical microphone or model download."""
import sys
import time
from types import SimpleNamespace

import numpy as np
import pytest

from voxlock_desktop import engine


def test_enrolled_stream_outputs_only_model_audio_and_cleans_up(monkeypatch):
    instances = []

    class FakeSession:
        def __init__(self):
            self.opens = 0
            self.closes = 0
            self.read_count = 0
            self.outputs = []
            instances.append(self)

        def open(self):
            self.opens += 1

        def read(self):
            self.read_count += 1
            time.sleep(0.04)
            if self.read_count > 8:
                raise RuntimeError("simulated microphone disconnect")
            return np.ones(engine.BLOCK, dtype=np.float32)

        def write(self, audio):
            self.outputs.append(audio.copy())

        def abort_capture(self):
            pass

        def close(self):
            self.closes += 1

    class FakeStream:
        def push(self, block):
            # Model explicitly mutes a speaker; raw audio must never be output.
            return np.zeros_like(block)

    class FakeModel:
        def __init__(self, model_dir, precision, threads):
            assert model_dir == "/test/local/models"
            assert precision == "int8"
            assert threads == 1

        def stream(self, sample):
            assert len(sample) >= engine.SAMPLE_RATE * 3
            return FakeStream()

    fake_voxlock = SimpleNamespace(
        VoxLock=FakeModel,
        load_audio=lambda path: np.zeros(engine.SAMPLE_RATE * 3, np.float32),
    )
    monkeypatch.setitem(sys.modules, "voxlock", fake_voxlock)
    monkeypatch.setattr(engine.IsolationWorker, "_ensure_model",
                        lambda self: "/test/local/models")
    monkeypatch.setattr(engine, "make_session",
                        lambda microphone, output: FakeSession())

    worker = engine.IsolationWorker("test_microphone", None, "sample.wav")
    errors = []
    worker.error.connect(errors.append)
    # Execute synchronously; only the playback sub-thread runs concurrently.
    worker.run()
    assert len(instances) == 1
    assert instances[0].opens == 1
    assert instances[0].closes == 1
    assert instances[0].read_count == 9
    assert instances[0].outputs, "playback writer did not run"
    assert all(np.all(x == 0) for x in instances[0].outputs)
    assert worker.cancelled.is_set()


def test_output_failure_preserves_cause_when_reader_is_cancelled(monkeypatch):
    import threading
    wake = threading.Event()

    class Session:
        def open(self): pass
        def read(self):
            if wake.wait(2):
                raise RuntimeError("Audio capture cancelled.")
            raise TimeoutError("test timed out waiting for output failure")
        def write(self, audio):
            raise RuntimeError("BlackHole playback stopped")
        def abort_capture(self):
            wake.set()
        def close(self): pass

    monkeypatch.setitem(sys.modules, "voxlock", SimpleNamespace(
        VoxLock=lambda **kw: SimpleNamespace(live=lambda: object())))
    monkeypatch.setattr(engine.IsolationWorker, "_ensure_model", lambda self: "/test")
    monkeypatch.setattr(engine, "make_session", lambda *args: Session())
    worker = engine.IsolationWorker("0", "2", None)
    errors = []
    worker.error.connect(errors.append)
    worker.run()
    assert errors == ["BlackHole playback stopped"]
    assert worker.cancelled.is_set()


def test_balanced_mode_skips_silence_in_worker_but_keeps_output(monkeypatch):
    from voxlock_desktop.activity import MODE_BALANCED
    writes = []
    calls = []

    class Session:
        def open(self): pass
        def read(self):
            time.sleep(.04)
            calls.append("read")
            if len(calls) > 10:
                raise RuntimeError("test end")
            return np.zeros(engine.BLOCK, np.float32)
        def write(self, audio):
            writes.append(audio.copy())
        def abort_capture(self): pass
        def close(self): pass

    class Model:
        def push(self, pcm):
            raise AssertionError("silence must not invoke inference")
        def flush(self):
            raise AssertionError("never opened a segment")

    monkeypatch.setitem(sys.modules, "voxlock", SimpleNamespace(
        VoxLock=lambda **kw: SimpleNamespace(stream=lambda sample: Model()),
        load_audio=lambda path: np.ones(3 * engine.SAMPLE_RATE, np.float32)))
    monkeypatch.setattr(engine.IsolationWorker, "_ensure_model", lambda self: "/test")
    monkeypatch.setattr(engine, "make_session", lambda *args: Session())
    worker = engine.IsolationWorker("0", "2", "profile.wav", power_mode=MODE_BALANCED)
    errors = []
    worker.error.connect(errors.append)
    worker.run()
    assert errors == ["test end"]
    assert writes and all(not x.any() for x in writes)


def test_auto_selection_stays_continuous_even_with_balanced_setting(monkeypatch):
    from voxlock_desktop.activity import MODE_BALANCED
    reads = []
    pushes = []

    class Session:
        def open(self): pass
        def read(self):
            time.sleep(.04)
            reads.append(1)
            if len(reads) > 4:
                raise RuntimeError("test end")
            return np.zeros(engine.BLOCK, np.float32)
        def write(self, pcm): pass
        def abort_capture(self): pass
        def close(self): pass

    class Live:
        def push(self, pcm):
            pushes.append(1)
            return pcm

    monkeypatch.setitem(sys.modules, "voxlock", SimpleNamespace(
        VoxLock=lambda **kw: SimpleNamespace(live=lambda: Live())))
    monkeypatch.setattr(engine.IsolationWorker, "_ensure_model", lambda self: "/test")
    monkeypatch.setattr(engine, "make_session", lambda *args: Session())
    worker = engine.IsolationWorker("0", "2", None, power_mode=MODE_BALANCED)
    worker.run()
    assert len(pushes) == 4


def test_balanced_comparison_is_aligned_and_excludes_pre_request_audio(monkeypatch):
    from voxlock_desktop.activity import MODE_BALANCED, OUTPUT_DELAY_BLOCKS
    recorded = []
    count = 5 * engine.SAMPLE_RATE // engine.BLOCK
    start = 6

    class Session:
        index = 0
        def open(self): pass
        def read(self):
            if self.index == start:
                worker.request_preview()
            if self.index >= start + count + OUTPUT_DELAY_BLOCKS:
                raise RuntimeError("test end")
            pcm = np.full(engine.BLOCK, .1 + self.index / 1000, np.float32)
            self.index += 1
            return pcm
        def write(self, pcm): pass
        def abort_capture(self): pass
        def close(self): pass

    class Model:
        def push(self, pcm):
            return pcm * .5
        def flush(self):
            return np.empty(0, np.float32)

    monkeypatch.setitem(sys.modules, "voxlock", SimpleNamespace(
        VoxLock=lambda **kw: SimpleNamespace(stream=lambda sample: Model()),
        load_audio=lambda path: np.ones(3 * engine.SAMPLE_RATE, np.float32)))
    monkeypatch.setattr(engine.IsolationWorker, "_ensure_model", lambda self: "/test")
    monkeypatch.setattr(engine, "make_session", lambda *args: Session())
    worker = engine.IsolationWorker("0", "2", "profile.wav", power_mode=MODE_BALANCED)
    monkeypatch.setattr(worker, "_save_preview",
                        lambda raw, clean: recorded.append((np.concatenate(raw), np.concatenate(clean))))
    worker.run()
    assert len(recorded) == 1
    raw, clean = recorded[0]
    assert len(raw) == len(clean) == 5 * engine.SAMPLE_RATE
    np.testing.assert_array_equal(raw[:engine.BLOCK], np.full(engine.BLOCK, .106, np.float32))
    np.testing.assert_array_equal(clean, raw * .5)


def test_continuous_comparison_is_aligned_with_variable_model_output(monkeypatch):
    recorded = []
    count = 5 * engine.SAMPLE_RATE // engine.BLOCK
    start = 6

    class Session:
        index = 0
        def open(self): pass
        def read(self):
            if self.index == start:
                worker.request_preview()
            if self.index >= start + count + 1:
                raise RuntimeError("test end")
            pcm = np.full(engine.BLOCK, .1 + self.index / 1000, np.float32)
            self.index += 1
            return pcm
        def write(self, pcm): pass
        def abort_capture(self): pass
        def close(self): pass

    class Model:
        def __init__(self):
            self.tail = np.empty(0, np.float32)
        def push(self, pcm):
            data = np.concatenate((self.tail, pcm * .5))
            self.tail = data[-384:].copy()
            return data[:-384]

    monkeypatch.setitem(sys.modules, "voxlock", SimpleNamespace(
        VoxLock=lambda **kw: SimpleNamespace(stream=lambda sample: Model()),
        load_audio=lambda path: np.ones(3 * engine.SAMPLE_RATE, np.float32)))
    monkeypatch.setattr(engine.IsolationWorker, "_ensure_model", lambda self: "/test")
    monkeypatch.setattr(engine, "make_session", lambda *args: Session())
    worker = engine.IsolationWorker("0", "2", "profile.wav")
    monkeypatch.setattr(worker, "_save_preview",
                        lambda raw, clean: recorded.append((np.concatenate(raw), np.concatenate(clean))))
    worker.run()
    assert len(recorded) == 1
    raw, clean = recorded[0]
    assert len(raw) == len(clean) == 5 * engine.SAMPLE_RATE
    np.testing.assert_array_equal(raw[:engine.BLOCK], np.full(engine.BLOCK, .106, np.float32))
    np.testing.assert_array_equal(clean, raw * .5)


@pytest.mark.parametrize("bad_output", [
    np.full(engine.BLOCK, np.nan, np.float32),
    np.ones((2, engine.BLOCK), np.float32),
    np.ones(engine.BLOCK + 1, np.float32),
])
def test_continuous_invalid_model_output_never_reaches_fifo(monkeypatch, bad_output):
    class Session:
        def open(self): pass
        def read(self): return np.ones(engine.BLOCK, np.float32)
        def write(self, pcm): pass
        def abort_capture(self): pass
        def close(self): pass

    monkeypatch.setitem(sys.modules, "voxlock", SimpleNamespace(
        VoxLock=lambda **kw: SimpleNamespace(
            stream=lambda sample: SimpleNamespace(push=lambda pcm: bad_output)),
        load_audio=lambda path: np.ones(3 * engine.SAMPLE_RATE, np.float32)))
    monkeypatch.setattr(engine.IsolationWorker, "_ensure_model", lambda self: "/test")
    monkeypatch.setattr(engine, "make_session", lambda *args: Session())
    worker = engine.IsolationWorker("0", "2", "profile.wav")
    errors, queued = [], []
    worker.error.connect(errors.append)
    monkeypatch.setattr(worker.fifo, "push", lambda pcm: queued.append(pcm))
    worker.run()
    assert len(errors) == 1
    assert "Model returned" in errors[0]
    assert not queued


def test_stop_during_capture_does_not_run_inference(monkeypatch):
    calls = []

    class Session:
        def open(self): pass
        def read(self):
            worker.stop()
            return np.ones(engine.BLOCK, np.float32)
        def write(self, pcm): pass
        def abort_capture(self): pass
        def close(self): pass

    monkeypatch.setitem(sys.modules, "voxlock", SimpleNamespace(
        VoxLock=lambda **kw: SimpleNamespace(
            stream=lambda sample: SimpleNamespace(push=lambda pcm: calls.append(pcm))),
        load_audio=lambda path: np.ones(3 * engine.SAMPLE_RATE, np.float32)))
    monkeypatch.setattr(engine.IsolationWorker, "_ensure_model", lambda self: "/test")
    monkeypatch.setattr(engine, "make_session", lambda *args: Session())
    worker = engine.IsolationWorker("0", "2", "profile.wav")
    worker.run()
    assert not calls


def test_output_failure_preserves_cause_when_read_returns_normally(monkeypatch):
    import threading
    wake = threading.Event()

    class Session:
        def open(self): pass
        def read(self):
            if not wake.wait(2):
                raise TimeoutError("test timed out waiting for output failure")
            return np.zeros(engine.BLOCK, np.float32)
        def write(self, audio):
            raise RuntimeError("Playback failed during capture")
        def abort_capture(self):
            wake.set()
        def close(self): pass

    monkeypatch.setitem(sys.modules, "voxlock", SimpleNamespace(
        VoxLock=lambda **kw: SimpleNamespace(live=lambda: object())))
    monkeypatch.setattr(engine.IsolationWorker, "_ensure_model", lambda self: "/test")
    monkeypatch.setattr(engine, "make_session", lambda *args: Session())
    worker = engine.IsolationWorker("0", "2", None)
    errors = []
    worker.error.connect(errors.append)
    worker.run()
    assert errors == ["Playback failed during capture"]


def test_stop_during_inference_discards_late_model_output(monkeypatch):
    class Session:
        def open(self): pass
        def read(self): return np.ones(engine.BLOCK, np.float32)
        def write(self, pcm): pass
        def abort_capture(self): pass
        def close(self): pass

    def push(pcm):
        worker.stop()
        return pcm * .5

    monkeypatch.setitem(sys.modules, "voxlock", SimpleNamespace(
        VoxLock=lambda **kw: SimpleNamespace(
            stream=lambda sample: SimpleNamespace(push=push)),
        load_audio=lambda path: np.ones(3 * engine.SAMPLE_RATE, np.float32)))
    monkeypatch.setattr(engine.IsolationWorker, "_ensure_model", lambda self: "/test")
    monkeypatch.setattr(engine, "make_session", lambda *args: Session())
    worker = engine.IsolationWorker("0", "2", "profile.wav")
    queued = []
    monkeypatch.setattr(worker.fifo, "push", lambda pcm: queued.append(pcm))
    worker.run()
    assert not queued


def test_worker_applies_custom_gate_range_and_reports_detector_level(monkeypatch):
    from voxlock_desktop.activity import MODE_BALANCED
    calls = []
    noise = np.full(engine.BLOCK, 10 ** (-50 / 20), np.float32)

    class Session:
        index = 0
        def open(self): pass
        def read(self):
            self.index += 1
            if self.index > 75:
                raise RuntimeError("test end")
            return np.full(engine.BLOCK, .1, np.float32) if self.index == 26 else noise.copy()
        def write(self, pcm): pass
        def abort_capture(self): pass
        def close(self): pass

    class Model:
        def push(self, pcm):
            calls.append("push")
            return pcm * .5
        def flush(self):
            calls.append("flush")
            return np.empty(0, np.float32)

    monkeypatch.setitem(sys.modules, "voxlock", SimpleNamespace(
        VoxLock=lambda **kw: SimpleNamespace(stream=lambda sample: Model()),
        load_audio=lambda path: np.ones(3 * engine.SAMPLE_RATE, np.float32)))
    monkeypatch.setattr(engine.IsolationWorker, "_ensure_model", lambda self: "/test")
    monkeypatch.setattr(engine, "make_session", lambda *args: Session())
    worker = engine.IsolationWorker("0", "2", "profile.wav", power_mode=MODE_BALANCED,
                                    sleep_db=-46, wake_db=-42)
    reports = []
    worker.performance.connect(reports.append)
    worker.run()
    assert calls.count("push") == 15
    assert calls.count("flush") == 1
    assert len(reports) == 3
    assert reports[0].startswith("Sleep") and "wakes: 0" in reports[0]
    assert reports[-1].startswith("Sleep") and "wakes: 1" in reports[-1]
    assert "Detector: -50.0 dBFS (sleep -46, wake -42)" in reports[-1]

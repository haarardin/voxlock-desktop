"""Deterministic activity gate timeline, privacy and resource regressions."""
import numpy as np
import pytest

from voxlock_desktop.activity import (
    ActivityGatedStream, AudioActivityDetector, BLOCK, HANGOVER_BLOCKS,
    LOOKAHEAD_BLOCKS, OUTPUT_DELAY_BLOCKS,
)


def block(value=0.0):
    return np.full(BLOCK, value, dtype=np.float32)


class DelayedModel:
    """Models upstream variable output and 384-sample overlap-add tail."""
    def __init__(self, transform=lambda x: x * 0.5):
        self.tail = np.empty(0, np.float32)
        self.pushes = 0
        self.flushes = 0
        self.transform = transform

    def push(self, pcm):
        self.pushes += 1
        data = np.concatenate((self.tail, self.transform(pcm)))
        self.tail = data[-384:].copy()
        return data[:-384]

    def flush(self):
        self.flushes += 1
        tail = self.tail
        self.tail = np.empty(0, np.float32)
        return tail


def test_long_silence_runs_no_inference_and_keeps_fixed_output():
    model = DelayedModel()
    gate = ActivityGatedStream(model)
    for _ in range(2500):
        out = gate.push(block())
        assert out.shape == (BLOCK,)
        assert not out.any()
    assert model.pushes == model.flushes == gate.wakeups == 0
    assert gate.state == "sleep"
    assert gate.duty_cycle == 0
    assert len(gate.lookahead) == LOOKAHEAD_BLOCKS
    assert len(gate.pending) == 2 * BLOCK


def test_pre_roll_tail_and_repeated_wakes_are_sample_aligned():
    model = DelayedModel()
    gate = ActivityGatedStream(model)
    # A quiet consonant just before a loud block must reach the model even
    # though it could not trigger the detector on its own.
    burst = [block(0.0002), block(0.0003), block(0.2), block(0.1)]
    raw = [block()] * 10
    for _ in range(12):
        raw.extend(burst)
        raw.extend([block()] * 32)
    actual = np.concatenate([gate.push(x) for x in raw])
    expected = np.concatenate([block()] * OUTPUT_DELAY_BLOCKS + raw)[:len(actual)] * 0.5
    np.testing.assert_array_equal(actual, expected)
    assert model.flushes == gate.wakeups == 12
    assert model.pushes == gate.active_blocks
    assert model.pushes < len(raw) * 0.65
    assert gate.state == "sleep"


def test_rejected_speaker_never_bypasses_filter_even_at_wakeup():
    model = DelayedModel(lambda x: np.zeros_like(x))
    gate = ActivityGatedStream(model)
    for value in [0] * 20 + [0.8] * 3 + [0] * 25 + [0.7] * 20 + [0] * 30:
        assert not gate.push(block(value)).any()
    assert model.pushes > 0
    assert model.flushes == 2


def test_hangover_and_hysteresis():
    detector = AudioActivityDetector()
    assert not detector.observe(block())
    assert detector.observe(block(0.1))
    # Between wake and sleep thresholds: stay awake.
    middle = 10 ** ((detector.wake_db - 2) / 20)
    assert detector.observe(block(middle))
    for _ in range(HANGOVER_BLOCKS - 1):
        assert detector.observe(block())
        assert detector.state == "hangover"
    assert not detector.observe(block())
    assert detector.state == "sleep"
    assert not detector.observe(block(middle))


def test_short_sound_within_block_can_wake_model():
    gate = ActivityGatedStream(DelayedModel())
    x = block()
    x[:160] = .003
    gate.push(x)
    assert gate.wakeups == 1


def test_noise_floor_is_bounded_and_not_trained_on_loud_audio():
    detector = AudioActivityDetector()
    initial = detector.floor_db
    for _ in range(100):
        detector.observe(block(0.2))
    assert detector.floor_db == initial
    for _ in range(HANGOVER_BLOCKS + 250):
        detector.observe(block(0.0001))
    assert -80 <= detector.floor_db <= -60
    assert -72 <= detector.wake_db <= -52


@pytest.mark.parametrize("bad", [np.zeros(1, np.float32), block(float("nan")), block(float("inf"))])
def test_bad_input_fails_closed(bad):
    gate = ActivityGatedStream(DelayedModel())
    with pytest.raises(ValueError):
        gate.push(bad)


def test_model_contract_violation_never_replays_late_or_future_audio():
    class BadModel(DelayedModel):
        def push(self, pcm):
            return np.ones(BLOCK + 1, np.float32)
    with pytest.raises(RuntimeError, match="latency contract"):
        ActivityGatedStream(BadModel()).push(block(.1))


def test_bad_flush_is_not_silently_discarded():
    class BadModel(DelayedModel):
        def flush(self):
            return np.empty(0, np.float32)
    gate = ActivityGatedStream(BadModel())
    gate.push(block(.1))
    for _ in range(HANGOVER_BLOCKS - 1):
        gate.push(block())
    with pytest.raises(RuntimeError, match="flush did not complete"):
        gate.push(block())


def test_nonfinite_model_output_is_rejected():
    gate = ActivityGatedStream(DelayedModel(lambda x: np.full_like(x, np.nan)))
    with pytest.raises(RuntimeError, match="Non-finite model audio"):
        gate.push(block(.1))


def test_incomplete_due_block_fails_before_emitting_partial_output():
    class SlowModel:
        def push(self, pcm):
            return np.zeros(0, np.float32)

    gate = ActivityGatedStream(SlowModel())
    assert not gate.push(block(.1)).any()
    with pytest.raises(RuntimeError, match="output deadline"):
        gate.push(block(.1))


def test_non_mono_model_output_is_rejected():
    class StereoModel:
        def push(self, pcm):
            return np.zeros((2, BLOCK // 2), np.float32)

    with pytest.raises(RuntimeError, match="mono PCM"):
        ActivityGatedStream(StereoModel()).push(block(.1))


def test_quiet_stationary_noise_keeps_model_asleep():
    rng = np.random.default_rng(42)
    model = DelayedModel()
    gate = ActivityGatedStream(model)
    for _ in range(500):
        quiet = rng.normal(0, 0.00015, BLOCK).astype(np.float32)
        assert not gate.push(quiet).any()
    assert model.pushes == 0
    assert gate.state == "sleep"


def test_loud_stationary_noise_is_conservatively_processed():
    # Deliberate trade-off: RMS does not classify speech. Never silently
    # increase the threshold over sustained audio that might be speech.
    model = DelayedModel()
    gate = ActivityGatedStream(model)
    for _ in range(100):
        gate.push(block(.01))
    assert gate.active_blocks == 100
    assert gate.state == "active"

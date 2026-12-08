"""Windows resampler reads are normalized to the engine's frame size."""
from types import SimpleNamespace
import numpy as np
import pytest
from voxlock_desktop import devices


def test_windows_resampler_variable_length_normalized_without_loss():
    session = devices.WindowsSession("0")
    session.input_rate = 48000
    session.capture = SimpleNamespace(read=lambda n: (np.zeros(n, dtype="<f4").tobytes(), False))
    expected = np.arange(1920, dtype=np.float32)
    outputs = iter([expected[:0], expected[:256], expected[256:1000], expected[1000:]])
    session.to_model = SimpleNamespace(resample_chunk=lambda raw: next(outputs))
    actual = np.concatenate([session.read() for _ in range(3)])
    np.testing.assert_array_equal(actual, expected)
    assert len(session._pending_input) == 0


def test_windows_capture_overflow_rejects_discontinuous_audio():
    session = devices.WindowsSession("0")
    session.input_rate = 48000
    session._pending_input = np.ones(100, np.float32)
    session.capture = SimpleNamespace(
        read=lambda n: (np.zeros(n, dtype="<f4").tobytes(), True))
    with pytest.raises(RuntimeError, match="input overflow"):
        session.read()
    assert len(session._pending_input) == 0

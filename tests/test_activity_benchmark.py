"""Offline benchmark counts model work without needing downloaded weights."""
import importlib.util
from pathlib import Path
import numpy as np

from voxlock_desktop.activity import BLOCK, HANGOVER_BLOCKS, OUTPUT_DELAY_BLOCKS

spec = importlib.util.spec_from_file_location(
    "benchmark_activity", Path(__file__).resolve().parents[1] / "tools/benchmark_activity.py"
)
benchmark_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark_module)


def test_benchmark_counts_work_and_flushes():
    class Model:
        def stream(self, profile):
            return self
        def push(self, pcm):
            return pcm * .5
        def flush(self):
            return np.empty(0, np.float32)

    blocks = np.zeros((60, BLOCK), np.float32)
    blocks[10:13] = .2
    continuous = benchmark_module.benchmark(Model(), np.ones(48000), blocks, False)
    balanced = benchmark_module.benchmark(Model(), np.ones(48000), blocks, True)
    assert continuous["model_input_blocks"] == len(blocks)
    assert 0 < balanced["model_input_blocks"] < len(blocks)
    assert balanced["wakeups"] == balanced["flushes"] == 1
    assert balanced["cpu_seconds"] >= 0


def test_benchmark_respects_manual_thresholds():
    class Model:
        def stream(self, profile):
            return self
        def push(self, pcm):
            return pcm
        def flush(self):
            return np.empty(0, np.float32)

    blocks = np.zeros((60, BLOCK), np.float32)
    blocks[0:30] = 10 ** (-45 / 20)
    default = benchmark_module.benchmark(Model(), np.ones(48000), blocks, True)
    tuned = benchmark_module.benchmark(
        Model(), np.ones(48000), blocks, True, sleep_db=-43, wake_db=-40
    )
    assert default["model_input_blocks"] > 0
    assert tuned["model_input_blocks"] == tuned["wakeups"] == 0

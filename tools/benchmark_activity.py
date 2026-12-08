#!/usr/bin/env python3
"""Compare processing CPU time using the same offline voice profile and audio.

This is not a real-time audio-device or battery benchmark. Model loading and
voice enrollment are excluded; audio is never uploaded or written by this tool.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import statistics
import time

import numpy as np

from voxlock_desktop.activity import (
    ActivityGatedStream, BLOCK, SAMPLE_RATE, HANGOVER_BLOCKS, OUTPUT_DELAY_BLOCKS,
    DEFAULT_SLEEP_DB, DEFAULT_WAKE_DB, validate_thresholds,
)
from voxlock_desktop.model_store import require_local_model


def benchmark(model, profile, blocks, balanced, *,
              sleep_db=DEFAULT_SLEEP_DB, wake_db=DEFAULT_WAKE_DB):
    validate_thresholds(sleep_db, wake_db)
    stream = model.stream(profile)
    gate = ActivityGatedStream(stream, sleep_db=sleep_db, wake_db=wake_db) if balanced else None
    processor = gate if gate is not None else stream
    cpu_start = time.process_time()
    wall_start = time.perf_counter()
    output_samples = 0
    for block in blocks:
        out = np.asarray(processor.push(block))
        if out.ndim != 1 or not np.all(np.isfinite(out)):
            raise RuntimeError("Model produced invalid audio")
        if gate is not None and len(out) != BLOCK:
            raise RuntimeError("Balanced did not produce a complete output block")
        output_samples += len(out)
    if gate is None:
        tail = np.asarray(stream.flush())
        if tail.ndim != 1 or not np.all(np.isfinite(tail)):
            raise RuntimeError("Model produced invalid flush audio")
        output_samples += len(tail)
    elif gate.state != "sleep":
        raise RuntimeError("Benchmark tail did not bring activity gate to sleep")
    if output_samples != len(blocks) * BLOCK:
        raise RuntimeError("Benchmark output sample count mismatch")
    wall = time.perf_counter() - wall_start
    cpu = time.process_time() - cpu_start
    return {
        "cpu_seconds": cpu,
        "wall_seconds": wall,
        "model_input_blocks": gate.active_blocks if gate else len(blocks),
        "flushes": gate.flushes if gate else 1,
        "wakeups": gate.wakeups if gate else 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True, help="Enrolled voice WAV (at least 3 seconds)")
    parser.add_argument("--audio", type=Path, required=True, help="Representative conversation or quiet recording")
    parser.add_argument("--model-dir", type=Path, help="Existing pinned INT8 model directory")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--sleep-db", type=int, default=DEFAULT_SLEEP_DB)
    parser.add_argument("--wake-db", type=int, default=DEFAULT_WAKE_DB)
    args = parser.parse_args()
    try:
        validate_thresholds(args.sleep_db, args.wake_db)
    except ValueError as exc:
        parser.error(str(exc))
    if not 1 <= args.repeats <= 20:
        parser.error("--repeats must be between 1 and 20")
    import voxlock
    profile = voxlock.load_audio(args.profile)
    audio = voxlock.load_audio(args.audio)
    if len(profile) < 3 * SAMPLE_RATE:
        parser.error("Voice profile must be at least 3 seconds")
    if not len(audio):
        parser.error("Audio file is empty")
    if not np.all(np.isfinite(profile)) or not np.all(np.isfinite(audio)):
        parser.error("Audio must be finite")
    # Identical complete blocks and enough trailing quiet for both paths.
    pad = (-len(audio)) % BLOCK + (HANGOVER_BLOCKS + OUTPUT_DELAY_BLOCKS + 2) * BLOCK
    blocks = np.pad(audio, (0, pad)).astype(np.float32).reshape(-1, BLOCK)
    directory = require_local_model(args.model_dir)
    model = voxlock.VoxLock(model_dir=str(directory), precision="int8", threads=1)
    runs = {"continuous": [], "balanced": []}
    # Alternate order to reduce systematic warm-cache/thermal bias.
    for i in range(args.repeats):
        order = ("continuous", "balanced") if i % 2 == 0 else ("balanced", "continuous")
        for mode in order:
            runs[mode].append(benchmark(
                model, profile, blocks, mode == "balanced",
                sleep_db=args.sleep_db, wake_db=args.wake_db
            ))
    results = {
        mode: {
            **{key: statistics.median(r[key] for r in samples) for key in samples[0]},
            "runs": samples,
        }
        for mode, samples in runs.items()
    }
    continuous = results["continuous"]
    balanced = results["balanced"]
    cpu = continuous["cpu_seconds"]
    report = {
        "source_audio_seconds": len(audio) / SAMPLE_RATE,
        "processed_audio_seconds": blocks.size / SAMPLE_RATE,
        "block_count": len(blocks),
        "repeats": args.repeats,
        "sleep_db": args.sleep_db,
        "wake_db": args.wake_db,
        "continuous": continuous,
        "balanced": balanced,
        "balanced_model_duty_cycle": balanced["model_input_blocks"] / len(blocks),
        "processing_cpu_reduction_percent": 100 * (1 - balanced["cpu_seconds"] / cpu) if cpu else None,
        "notes": "Offline processing only; includes detector and wrapper overhead, excludes loading, enrollment, GUI, audio devices and battery usage. Compare speech quality separately.",
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

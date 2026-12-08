"""Conservative sound activity gating for an enrolled VoxLock stream.

The model stays loaded. A fixed lookahead delays input instead of replaying
old audio into an unbounded output FIFO. All output is model audio or zeros.
"""
from __future__ import annotations

from collections import deque
import math
import numpy as np

from .devices import BLOCK, SAMPLE_RATE

RMS_FRAME = SAMPLE_RATE // 100
MODE_CONTINUOUS = "continuous"
MODE_BALANCED = "balanced"
MODES = (MODE_CONTINUOUS, MODE_BALANCED)
LOOKAHEAD_BLOCKS = 2  # 80 ms, including quiet consonants before detection
HANGOVER_BLOCKS = 15  # 600 ms after last detected sound
OUTPUT_DELAY_BLOCKS = LOOKAHEAD_BLOCKS + 1  # 120 ms of logical PCM delay

MIN_THRESHOLD_DB = -95
MAX_THRESHOLD_DB = 0
DEFAULT_SLEEP_DB = -53
DEFAULT_WAKE_DB = -48


def validate_thresholds(sleep_db, wake_db):
    """Require finite ordered thresholds in the supported dBFS range."""
    if not MIN_THRESHOLD_DB <= sleep_db < wake_db <= MAX_THRESHOLD_DB:
        raise ValueError("Thresholds must satisfy -95 <= sleep < wake <= 0 dBFS")


class AudioActivityDetector:
    """Peak 10-ms RMS with manual sleep/wake thresholds and hysteresis.

    This detects sound, not speakers or speech. Sustained loud noise keeps
    inference running. Quiet speech below the wake threshold can be missed.
    Thresholds never adapt automatically.
    """

    def __init__(self, *, sleep_db=DEFAULT_SLEEP_DB, wake_db=DEFAULT_WAKE_DB):
        validate_thresholds(sleep_db, wake_db)
        self.sleep_db = sleep_db
        self.wake_db = wake_db
        self.quiet_blocks = HANGOVER_BLOCKS
        self.active = False
        self.state = "sleep"
        self.last_peak_db = None

    def observe(self, pcm: np.ndarray) -> bool:
        frames = pcm.reshape(-1, RMS_FRAME)
        # 10-ms subframes avoid averaging a short consonant over all 40 ms.
        energy = float(np.max(np.mean(frames * frames, axis=1)))
        if not math.isfinite(energy):
            raise ValueError("Non-finite microphone audio")
        db = 10.0 * math.log10(max(1e-10, energy))
        self.last_peak_db = db
        threshold = self.sleep_db if self.active else self.wake_db
        if db >= threshold:
            self.quiet_blocks = 0
            self.active = True
            self.state = "active"
        elif self.active:
            self.quiet_blocks += 1
            if self.quiet_blocks >= HANGOVER_BLOCKS:
                self.active = False
                self.state = "sleep"
            else:
                self.state = "hangover"
        else:
            self.state = "sleep"
        return self.active


class ActivityGatedStream:
    """Sample-aligned bounded wrapper around VoxLock Stream.push/flush.

    At tick n, process input n-2 and emit model timeline block n-1 (relative
    to the delayed input). The two-block staging window accommodates the
    upstream 24-ms overlap-add tail. Missing samples are silence; model
    results that fall outside the contract fail closed instead of being
    replayed late. No private upstream state is modified.
    """

    def __init__(self, stream, *, sleep_db=DEFAULT_SLEEP_DB, wake_db=DEFAULT_WAKE_DB):
        self.stream = stream
        self.detector = AudioActivityDetector(sleep_db=sleep_db, wake_db=wake_db)
        self.lookahead = deque(
            (np.zeros(BLOCK, np.float32) for _ in range(LOOKAHEAD_BLOCKS))
        )
        self.pending = np.zeros(2 * BLOCK, np.float32)
        self.tick = 0
        self.cursor = 0
        self.segment_open = False
        self.active_blocks = 0
        self.flushes = 0
        self.wakeups = 0

    @property
    def state(self):
        return self.detector.state

    @property
    def duty_cycle(self):
        return self.active_blocks / max(1, self.tick)

    def _stage(self, data, end):
        audio = np.asarray(data, dtype=np.float32)
        if audio.ndim != 1:
            raise RuntimeError("VoxLock must return mono PCM")
        if not np.all(np.isfinite(audio)):
            raise RuntimeError("Non-finite model audio")
        if not len(audio):
            return
        base = (self.tick - 1) * BLOCK
        offset = self.cursor - base
        if offset < 0 or offset + len(audio) > len(self.pending) or self.cursor + len(audio) > end:
            raise RuntimeError("VoxLock output exceeded the fixed activity-gate latency contract")
        self.pending[offset:offset + len(audio)] = audio
        self.cursor += len(audio)

    def push(self, pcm):
        raw = np.asarray(pcm, dtype=np.float32)
        if raw.shape != (BLOCK,):
            raise ValueError("Activity gate requires 640-sample mono blocks")
        if not np.all(np.isfinite(raw)):
            raise ValueError("Non-finite microphone audio")
        active = self.detector.observe(raw)
        self.lookahead.append(raw.copy())
        delayed = self.lookahead.popleft()
        start = self.tick * BLOCK
        if active:
            if not self.segment_open:
                self.segment_open = True
                self.cursor = start
                self.wakeups += 1
            self._stage(self.stream.push(delayed), start + BLOCK)
            # Never emit an incomplete due block and replay its missing
            # samples later. The permitted upstream tail is one block.
            if self.cursor < start:
                raise RuntimeError("VoxLock missed the activity-gate output deadline")
            self.active_blocks += 1
        elif self.segment_open:
            # Flush the previous segment's remaining filtered samples, never
            # feed unprocessed input through. Upstream preserves LSTM + voice.
            self._stage(self.stream.flush(), start)
            if self.cursor != start:
                raise RuntimeError("VoxLock flush did not complete the audio segment")
            self.segment_open = False
            self.flushes += 1
        output = self.pending[:BLOCK].copy()
        self.pending[:BLOCK] = self.pending[BLOCK:]
        self.pending[BLOCK:] = 0
        self.tick += 1
        return output

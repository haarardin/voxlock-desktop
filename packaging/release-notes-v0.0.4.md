# VoxLock Desktop v0.0.4

## Experimental Balanced power mode

- Opt-in activity-gated INT8 ONNX inference; Maximum Quality remains default.
- Manually adjustable sleep/wake thresholds, default -53 / -48 dBFS, 1 dB steps in -95 to 0 dBFS, persisted in Settings > Power & Performance. No automatic calibration. Changes apply at next Start Isolation.
- 600 ms hangover, 80 ms lookahead and fixed 120 ms logical PCM delay (not device-to-device latency).
- Actual detector peak, effective thresholds, model duty, wake count, inference time, process CPU and FIFO depth in diagnostics.
- The model stays loaded, with enrolled speaker and recurrent state retained. Enrolled output is model PCM or silence.

## Reliability

- Sample-aligned five-second comparison WAVs in both enrolled modes.
- Invalid model PCM and missed output deadlines are rejected; cancellation discards late results; playback errors are preserved.
- Windows capture produces fixed 640-sample blocks and rejects reported input overflow.
- VoxLock pinned to 1.3.1; real frozen ONNX inference and waveform contract checks across Linux, Windows, macOS ARM64 and Intel.
- Offline CPU benchmark supports explicit thresholds.

## Install

Download the matching installer and SHA-256 checksum. Linux uses PipeWire/PulseAudio; Windows requires VB-CABLE; macOS requires BlackHole 2ch. Windows installers are unsigned, macOS apps are ad-hoc signed and not notarized. Models download locally on first use; no weights are bundled. Previous profiles and settings are retained.

## Limitations

Balanced detects energy, not speech or speaker identity. Background noise can keep inference active, and quiet speech can be missed. Automatic first-speaker mode remains continuous and can pass through speech during enrollment. Physical voice quality, battery savings, long-call latency and macOS/Windows hardware routing are not guaranteed by CI. Test before using Balanced in important calls.

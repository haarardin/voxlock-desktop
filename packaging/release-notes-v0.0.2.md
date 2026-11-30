# VoxLock Desktop v0.0.2

This release brings the fixes from PR #2 to Windows and Debian installers.

### What's new

- **English interface:** all navigation, recording, settings, status messages, and error dialogs are in English.
- **Reliable model downloads:** download the pinned VoxLock INT8 model directly into the app's local model folder, without using the global Hugging Face cache. The downloader runs separately, can be cancelled, and has a 150-second timeout. Failed downloads show the exact folder and file names for manual recovery.
- **Windows audio selection:** hide WDM-KS devices that do not support PortAudio blocking streams, prefer WASAPI/MME input and virtual cable output endpoints, and provide clearer virtual-machine microphone diagnostics.
- **Single instance:** prevent duplicate app processes on Windows and Linux; a second launch activates the existing window, including from the system tray.
- **Logging controls:** Settings → Diagnostics now lets you disable persistent diagnostic logs and delete existing rotated log files without affecting models or voice recordings.
- **Stability:** improve model integrity/retry handling, error reporting, cancelled downloads, Windows windowed-mode logging, and shutdown races.

### Install

**Windows 10/11 x64:** download and run `VoxLockDesktop-0.0.2-windows-x64-setup.exe`. Install [VB-CABLE](https://vb-audio.com/Cable/) separately, select a real microphone (prefer WASAPI/MME) as input and `CABLE Input` as VoxLock's output; in Discord/Zoom choose `CABLE Output` as the recording device.

**Debian 13 amd64:**
```bash
sudo apt install ./voxlock-desktop_0.0.2-1_amd64.deb
voxlock-desktop
```

The ONNX model weights are **not included** in the installers. They download on first processing start or can be placed manually in the path shown under Settings → Local Model.

The installers are **unsigned**. A real microphone and a working virtual audio route are needed to test isolation. CI verifies packaging and startup, not full physical Windows microphone capture. Native ONNX Runtime initialization itself is not covered by the download's hard timeout.

Source changes: [PR #2](https://github.com/haarardin/voxlock-desktop/pull/2). Both installer SHA256SUMS files are attached to this release.

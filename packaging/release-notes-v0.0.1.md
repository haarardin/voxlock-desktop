# VoxLock Desktop v0.0.1

First test release of **VoxLock Desktop**, an offline-capable, local target-speaker voice isolation app for Linux and Windows.

## Downloads

- **Linux (Debian 13, amd64)**: `voxlock-desktop_0.0.1-1_amd64.deb`
- **Windows (10/11, x64)**: `VoxLockDesktop-0.0.1-windows-x64-setup.exe`
- SHA-256 files: `SHA256SUMS-deb.txt` and `SHA256SUMS-windows.txt`

Both installers include the Python application and its runtime. **The ONNX voice-isolation model downloads at first use** and is then used locally.

## Windows installation and test

1. Download `VoxLockDesktop-0.0.1-windows-x64-setup.exe` from the Assets section below.
2. Install [VB-CABLE](https://vb-audio.com/Cable/) separately, using its Windows driver installer; reboot if requested. VB-CABLE is **not bundled**.
3. Run the VoxLock Desktop setup EXE. The app installs per-user and does not require Python.
4. Launch **VoxLock Desktop** from Start Menu.
5. Under Input choose your real microphone. Under Output choose the VB-CABLE **playback** endpoint, typically **CABLE Input**.
6. Record an eight-second voice sample with the Voice Profile control. Start processing.
7. In Discord, Zoom or any other calling app choose **CABLE Output** (VB-CABLE **recording** endpoint) as the microphone. Verify your speech is isolated and background voices are suppressed.
8. Test before/after recordings in VoxLock and confirm audio-device cleanup on Stop. Uninstall from Windows Settings if needed.

**Important:** this installer is **unsigned**. Windows SmartScreen may show a publisher/reputation warning. Verify the SHA-256 checksum and use only files from this project's official GitHub release. Model weights require network access during initial setup.

## Linux installation

```bash
sudo apt install ./voxlock-desktop_0.0.1-1_amd64.deb
voxlock-desktop
```

The desktop entry also appears in KDE. The package requires a running PipeWire/PulseAudio user session and installs `pulseaudio-utils` through APT.

## Validation

Automated packaging checks build self-contained bundles, start the frozen application, install/test/uninstall the Debian package, and install/test/uninstall the Windows setup EXE on GitHub Actions runners.

**Hardware tests:** The source-based Linux audio path was manually tested on Debian 13. The Windows application and its VB-CABLE audio routing still need manual testing. This is a preliminary test release, not a code-signed production release.

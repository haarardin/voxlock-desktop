# VoxLock Desktop

Native desktop UI for **local, real-time voice isolation** on Linux, Windows and macOS (macOS is experimental).
Powered by [VoxLock](https://github.com/arbazsiddiqui/voxlock) and built with
Python, PySide6 and ONNX Runtime.

![ui](https://github.com/haarardin/voxlock-desktop/blob/main/assets/reference/voxlock-desktop-concept.png)

**Status: MVP with experimental power saving.** The project owner has tested
source-based microphone capture and target-speaker isolation on Debian 13.
CI covers unit tests, packaged startup and real ONNX inference on Linux,
Windows and both macOS architectures. Physical audio quality, driver routing
and battery savings are not established by CI.

## What's new in v0.0.4

- Opt-in **Balanced** mode skips expensive inference during quiet periods.
- Manually tune sleep and wake thresholds in Settings > Power & Performance.
  Defaults: **-53 / -48 dBFS**, respectively; 1 dB steps, no automatic calibration.
- View actual detector peak, running thresholds, model duty and process CPU.
- Sample-aligned five-second comparison recordings in both enrolled modes.
- More robust model PCM validation, cancellation and Windows capture handling.

**Maximum Quality remains the default.** See [power saving and tuning](#experimental-power-saving)
and the [v0.0.4 release notes](packaging/release-notes-v0.0.4.md).

## On-demand app-local model

Installers do not bundle model weights. CI downloads them temporarily to
test real inference; weights are not committed to Git or included in artifacts.
When you first click **Start processing**, VoxLock Desktop looks for the pinned
INT8 ONNX files in its app-local model folder. If they are absent or damaged,
it downloads them directly from Hugging Face into that folder (not the global
Hugging Face cache). The download runs in a separate process with a **150-second
hard deadline** and can be cancelled by stopping or exiting the app.

On network error or timeout, a dialog shows the failure and the **exact manual
destination path**, and the UI remains usable. You can manually download
`enroll.onnx`, `chunk_int8.onnx` and `config.yaml` into that folder,
then press **Start processing** again. A SHA-256 manifest is created for
automatic downloads; it is optional for manually copied files. If you replace
model files, also remove a stale `manifest.json`.

See [exact model download URLs and troubleshooting](models/voxlock-v2-int8/README.md).

Model folders:

- Windows installed EXE: `%LOCALAPPDATA%\\Programs\\VoxLock Desktop\\models\\voxlock-v2-int8\\`
- Debian installed DEB: `~/.local/share/voxlock-desktop/models/voxlock-v2-int8/`
- Source checkout: `<repo>/models/voxlock-v2-int8/`

**Linux note:** APT installs executables under root-owned `/opt/`; downloaded
weights therefore use the writable per-user application data folder. Set
`VOXLOCK_MODEL_DIR` to an absolute writable path to override this behavior.

## GitHub Release v0.0.4

Download the appropriate installer and SHA-256 checksum from
[GitHub Releases](https://github.com/haarardin/voxlock-desktop/releases/tag/v0.0.4).
The release workflow publishes only after all three build/test workflows
succeed on the exact release commit and installer checksums are verified.

- Debian amd64: `voxlock-desktop_0.0.4-1_amd64.deb`
- Windows x64: `VoxLockDesktop-0.0.4-windows-x64-setup.exe`
- macOS Apple Silicon: `VoxLockDesktop-0.0.4-macos-arm64.dmg`
- macOS Intel: `VoxLockDesktop-0.0.4-macos-x86_64.dmg`

Installers are self-contained; model weights download on first use.
Windows requires VB-CABLE separately; macOS requires BlackHole 2ch.
Windows installers are unsigned; macOS is ad-hoc signed, not notarized.
Previous releases remain unchanged.

## macOS (Apple Silicon and Intel, experimental)

CI builds separate native DMGs for Apple Silicon (arm64) and Intel (x86_64).
The target is macOS 14 or newer; actual minimum-version and hardware validation
are pending. No Rosetta, Python installation or Homebrew is required to run the
packaged app. Intel uses ONNX Runtime 1.23.0 because recent releases do not
provide Intel macOS wheels; real model-load and synthetic inference tests gate
the build. Intel also pins the complete PyObjC AVFoundation dependency
family to 11.1: PyObjC 13.1 fails importing CoreMedia on the Intel runner
due to its unresolved Swift CoreMedia library. Apple Silicon keeps the
previously passing dependency range. The Intel workaround must pass the
native import and frozen-app smoke tests before the installer is accepted.
Install a virtual audio driver separately:

1. Download the matching DMG from [v0.0.4 Releases](https://github.com/haarardin/voxlock-desktop/releases/tag/v0.0.4), or the matching [macOS CI artifact](https://github.com/haarardin/voxlock-desktop/actions/workflows/build-macos.yml) for development testing.
2. Open it and drag VoxLockDesktop.app into Applications.
3. Install [BlackHole 2ch](https://existential.audio/blackhole/) (or
   `brew install --cask blackhole-2ch` if you already use Homebrew).
4. Launch VoxLock and allow microphone access when requested via Apple's
   native AVFoundation authorization API. If denied, open
   System Settings > Privacy & Security > Microphone and enable VoxLock Desktop.
5. Select the built-in or USB microphone as input and **BlackHole 2ch** as output.
   In Discord/Zoom/Teams/etc., select **BlackHole 2ch** as the microphone.
   Leave normal headphones/speakers selected for system and call playback.
6. Record a voice profile, start isolation, and verify a local recording and a call.

DMGs contain ad-hoc signed apps, **not Developer ID signed or notarized**. Gatekeeper
may block first launch; for a verified trusted build use System Settings >
Privacy & Security > Open Anyway if available. Do not disable Gatekeeper
globally. Driver installation may require administrator privileges. The
application does not bundle or install BlackHole.

Models, profiles and comparison recordings: `~/Library/Application Support/VoxLockDesktop/`.
Logs: `~/Library/Logs/VoxLockDesktop/voxlock-desktop.log`. Model files are
never written into the signed .app. Downloads use the existing bounded
downloader; the model folder can be opened in Settings. Source runs may
require granting microphone permission to the terminal or Python host.

Build on a native Mac with Python 3.12:
```bash
python -m pip install . 'pyinstaller>=6.15,<7' pillow
python packaging/generate_icon.py --out build/icons/voxlock.icns
python packaging/build_bundle.py --target macos
bash packaging/macos/build_dmg.sh
```
Physical microphone capture, permission prompts, BlackHole routing, and
end-to-end isolation require manual MacBook testing; CI cannot establish them.

## Prebuilt installers (GitHub Actions)

The CI workflow **Build Linux DEB and Windows installer** builds two x64
installers from the current branch and uploads them as workflow artifacts.
See [Actions / Build Linux DEB and Windows installer](https://github.com/haarardin/voxlock-desktop/actions/workflows/build-installers.yml).
For development testing, select a successful run for the branch and commit
you want to test and download its artifacts. Release v0.0.4 uses the following filenames:

- `voxlock-desktop-debian-amd64`: contains `voxlock-desktop_0.0.4-1_amd64.deb`
- `voxlock-desktop-windows-x64`: contains `VoxLockDesktop-0.0.4-windows-x64-setup.exe`

GitHub may require a signed-in account to download workflow artifacts.
Artifacts are available for 30 days; the `.exe` and `.deb` are inside
the respective downloaded ZIP archives.

### Install the DEB on Debian 13 KDE

```bash
sudo apt install ./voxlock-desktop_0.0.4-1_amd64.deb
voxlock-desktop
# Or launch VoxLock Desktop from KDE's application menu.
```

All Python dependencies and the app executable are bundled; you do not
need a separate venv. The package installs `pulseaudio-utils` through APT.
PipeWire / PulseAudio must already provide a working audio session.
To uninstall the package without deleting voice profiles:

```bash
sudo apt purge voxlock-desktop
```

### Install the EXE on Windows 10/11 x64

1. Download and unpack the Windows workflow artifact.
2. Run `VoxLockDesktop-0.0.4-windows-x64-setup.exe`.
3. Install VoxLock Desktop into your user profile; no Python or Git required.
4. Install [VB-CABLE](https://vb-audio.com/Cable/) separately
   (it is a virtual audio driver, **not included** in the installer).
5. In VoxLock Desktop, select your physical input microphone and VB-CABLE's
   **CABLE Input** as the output. In calling apps choose **CABLE Output**.
6. Record an eight-second voice profile and test local before/after recordings.

The installer is **not code-signed**. Windows SmartScreen may show a
reputation warning; only run the installer you downloaded from your own
GitHub Actions run. The app creates Start Menu shortcuts and offers a
desktop shortcut, and it can be uninstalled through Windows Settings.
User voice profiles remain after uninstall.

Since v0.0.2, model weights download to the app-local folder rather than
the global Hugging Face cache. Existing user profiles are retained on upgrade.

### Build installers locally

Linux (Debian 13 with Python 3.12 and development dependencies):

```bash
python -m pip install . 'pyinstaller>=6.15,<7'
python packaging/build_bundle.py --target linux
bash packaging/linux/build_deb.sh
```

Windows (Python 3.12, Inno Setup 6, Windows PowerShell):

```powershell
python -m pip install ".[windows]" "pyinstaller>=6.15,<7" pillow
python packaging/generate_icon.py
python packaging/build_bundle.py --target windows
$version = python -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])"
$iscc = Join-Path "${env:ProgramFiles(x86)}" "Inno Setup 6\ISCC.exe"
$bundle = (Resolve-Path ".\dist\VoxLockDesktop").Path
$icon = (Resolve-Path ".\build\icons\voxlock.ico").Path
& $iscc "/DAppVersion=$version" "/DBundleDir=$bundle" "/DIconPath=$icon" "packaging\windows\VoxLockDesktop.iss"
```

The workflows smoke-test frozen app startup. They **do not** test microphone
input, actual speaker separation, or VB-CABLE interaction on physical hardware.

## Linux: Debian 13 / KDE / PipeWire

Requirements: Python 3.10+, microphone, running PipeWire with pipewire-pulse
(or PulseAudio), and pulseaudio-utils.

~~~bash
sudo apt update
sudo apt install python3-venv pulseaudio-utils
git clone https://github.com/haarardin/voxlock-desktop.git
cd voxlock-desktop
git checkout main
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
voxlock-desktop --debug --no-tray
~~~

For this branch, the app downloads missing models on first processing start,
or accepts manual weights in `models/voxlock-v2-int8/`. No staging command,
Hugging Face global cache, or ONNX files committed to Git are necessary.

1. Select your real microphone and record an **8-second voice profile**.
2. Click **Start processing**; wait for the enabled status.
3. In Discord, Telegram or the browser select **VoxLock_Microphone**
   (display name **VoxLock Microphone**) as your input.
4. To compare, click **Record comparison (5 seconds)** and open the
   locally saved before/after WAVs using the interface.
5. Stop the app when finished; its virtual audio modules are unloaded.

### Run directly from Python (no application package installation)

From the repository root, with the runtime dependencies already installed
in a virtual environment:

```bash
source .venv/bin/activate
export PYTHONPATH="$PWD/src"
python -m voxlock_desktop --download-model
python -m voxlock_desktop --smoke-model
python -m voxlock_desktop --debug --no-tray
```

If needed, install only runtime dependencies in the venv:
`python -m pip install "PySide6>=6.6,<7" "numpy>=1.24" "soxr>=0.3" "soundfile>=0.12" "voxlock==1.3.1"`.
No PyInstaller build or DEB installation is required.

## Debugging startup or missing voice recordings (Debian)

Update the main branch (or check out the specific release tag to reproduce a release):

~~~bash
git fetch origin
git switch main
git pull --ff-only
source .venv/bin/activate
python -m pip install -e .
voxlock-desktop --debug --no-tray 2>&1 | tee ~/voxlock-desktop-terminal.log
~~~

The app now logs startup and microphone capture events to both stderr and a
persistent log. The Linux log location defaults to:

~~~text
~/.local/state/voxlock-desktop/logs/voxlock-desktop.log
~~~

The `--no-tray` option disables the KDE tray while diagnosing window issues.
The microphone recording card shows status/progress next to its button,
and an error dialog appears if capture fails. Capture stalls time out after
4 seconds without data rather than waiting forever.

Read the last errors with:

~~~bash
tail -n 100 ~/.local/state/voxlock-desktop/logs/voxlock-desktop.log
pactl info
pactl list short sources
~~~

When the log reports no microphone audio, test physical input with PulseAudio
tools separately. The app expects an actual input source (not a sink monitor).
Ctrl+C in the terminal now requests a clean shutdown.

The virtual microphone is only available while processing is running.
It uses PulseAudio-compatible modules available through PipeWire. No root
permissions are needed to run the application. You can cancel startup
while the model is loading, although an in-progress download may need
to finish before the worker exits.

## Windows 10/11

Requires Python 3.10+ (3.11 recommended), a real microphone, and a
**separately installed** virtual audio cable, e.g. [VB-CABLE](https://vb-audio.com/Cable/).

In PowerShell:

~~~powershell
git clone https://github.com/haarardin/voxlock-desktop.git
cd voxlock-desktop
git checkout main
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[windows]"
voxlock-desktop
~~~

In VoxLock Desktop select the real mic under **Input** and the virtual
cable *playback* endpoint under **Output** (usually **CABLE Input (VB-Audio
Virtual Cable)**). In the calling application select the virtual cable
*recording* endpoint (usually **CABLE Output (VB-Audio Virtual Cable)**).

For safety, VoxLock Desktop only lists recognized **virtual cable**
playback endpoints; physical speakers and headphones are intentionally
excluded from the output selector. If no virtual output is found, install
and activate VB-CABLE first. Device names differ by driver and Windows
host API. VB-CABLE is not bundled or installed by VoxLock Desktop.

## Windows audio devices and virtual machines

VoxLock uses PortAudio's blocking input/output API. Windows **WDM-KS**
does not implement its blocking-stream operations and may return
`PaErrorCode -9999: Blocking API not supported yet`. These WDM-KS
variants are now excluded from device selection. Prefer **Windows WASAPI**
or **MME** variants of your physical microphone and VB-CABLE playback
device. Device selection is separate from the model download process.

If Windows is running in a virtual machine without a microphone, it is
normal that voice enrollment and isolation cannot start. Configure
microphone passthrough / redirection in the virtual machine, or run the
application on a Windows machine with a microphone. The `CABLE Output`
recording endpoint is **not** a substitute for a physical microphone:
it captures audio sent to VB-CABLE, not your speech.

## Experimental power saving

In Settings > Power & Performance select **Balanced** and restart isolation.
Maximum Quality (continuous inference) remains the default until real-hardware
speech and power measurements validate the new mode. Balanced is available only
with an enrolled voice profile. Automatic first-speaker mode remains continuous
and retains its existing pass-through behavior during speaker selection.

Balanced keeps ONNX loaded but skips inference in quiet periods. It uses peak
10-ms RMS within each 40-ms block, manually configured thresholds, hysteresis,
600-ms hangover, and 80-ms lookahead. The output has a fixed 120-ms logical PCM
delay (including overlap-add staging; not an end-to-end latency measurement).
No replay bursts or accumulating pre-roll delay are intended. The existing
device/writer queues can still add latency or drop audio under overload.
The stream is flushed once at sleep and retains its voice/LSTM state across
segments. Output is always filtered PCM or silence in enrolled mode.

In Settings > Power & Performance, Balanced exposes a manual activity range
(default **sleep below -53 dBFS**, **wake at or above -48 dBFS**).
Both thresholds can be adjusted in 1 dB steps within -95 to 0 dBFS, with
sleep strictly below wake. Between the thresholds the detector retains its
current active/sleep decision; falling below the sleep threshold for 600 ms
allows inference to sleep. Settings persist, apply on the next Start Isolation,
and can be reset. There is no automatic noise-floor adaptation. If room
noise is near -50 dBFS, try sleep -46 and wake -42 dBFS, and verify quiet speech.
The detector measures peak 10-ms RMS, not the full-block level shown in the
Original Audio graph. The performance status reports the most recent detector
level and the thresholds actually used by the running session, so users can
tune the manual range without confusing the two different RMS measurements.

### Tune Balanced for your microphone

1. Record your voice profile; leave automatic first-speaker selection off.
2. Select Balanced and restart isolation. Observe the Detector reading while silent.
3. If ambient noise prevents sleep after speaking, raise the sleep threshold
   above the ambient peak and keep wake above sleep. For example, try -46 / -42
   dBFS for a -50 dBFS background, then retest with real microphone peaks.
4. Stop and start isolation after changes. Verify that inference returns to
   Sleep, then resumes without clipping the beginning of your speech.
5. Check quiet speech and competing voices against Maximum Quality. Reset
   the range if necessary; switch back to Maximum Quality if quality suffers.

The two thresholds form hysteresis: at or above wake starts inference;
below sleep for 600 ms permits sleep. Values between them retain the current
active/sleep decision. This is manual energy gating, not a VAD or speaker classifier.

The activity detector is not a speech classifier: loud steady noise may keep
the model awake, and sufficiently quiet speech may be missed. Compare against
Maximum Quality before enabling it for important calls. The UI reports model
duty cycle (fraction of blocks sent to inference, excluding extra flush work),
wake count, active-step wall time and FIFO depth. A separate process CPU
measurement uses process CPU time divided by elapsed time (100% means one
fully utilized logical core); it includes the GUI and audio threads but not
external audio-server processes. Model duty cycle is not CPU utilization.
With a recorded voice profile, comparison WAVs in both Balanced and Maximum
Quality cover the same requested five-second PCM interval. The worker waits
for the delayed output tail and slices variable-length model output by its
sample position. Automatic first-speaker mode retains its original comparison
behavior; alignment is not guaranteed in that mode. Neither comparison is
an end-to-end device latency test. Invalid model PCM stops processing instead
of entering the playback FIFO. On Windows, a reported microphone input
overflow stops processing rather than silently joining discontinuous audio;
restart isolation or enrollment after resolving the capture overload.
The VoxLock package is pinned to 1.3.1, the verified push/flush API version.
No new model or native dependency is needed. The installer CI on all three
operating systems tests the actual pinned model against a fixed-delay reference
and checks that synthetic digital silence performs zero gated inference calls.
Synthetic CPU timing in the smoke check is informational, not a hardware
performance guarantee; models downloaded by CI remain temporary.

### Measure processing CPU

Use an existing voice profile and representative local recording (including
silence, background noise and speech). Run from the repository after installing
the application dependencies and downloading the pinned model:

```bash
python tools/benchmark_activity.py --profile /path/to/my_voice.wav \
    --audio /path/to/conversation.wav --repeats 3 \
    --sleep-db -53 --wake-db -48
```

The benchmark alternates modes and reports median process CPU seconds,
elapsed processing time, model duty cycle, manual thresholds and wake/flush counts.
Pass the same thresholds as in Settings to reproduce the configured detector. It excludes
model load and enrollment, audio devices and GUI; it is not a battery or
end-to-end latency benchmark. No recordings are uploaded or saved. On actual
hardware, compare OS CPU usage, battery drain, onset/ending intelligibility,
quiet speech, background voices and long-duration delay separately.

## Diagnostics: switch logging on or off

Open **Settings → Diagnostics** and uncheck **Enable diagnostic file
logging** to stop future log writes immediately. The choice is saved
between launches, including model-downloader subprocesses; application
errors still appear in the UI when file logging is off.

With logging off, click **Delete Saved Logs** to remove previous
`voxlock-desktop.log` files and rotated backups, without touching voice
profiles, model weights, or comparison recordings.

Logging starts **enabled by default** for troubleshooting; you can turn it
back on at any time. The rotating log is limited to 1 MB plus two backup
files (about 3 MB total). Locations:

- Windows: `%LOCALAPPDATA%\\VoxLockDesktop\\logs\\voxlock-desktop.log`
- Linux: `~/.local/state/voxlock-desktop/logs/voxlock-desktop.log`

## Voice selection and privacy

For the recommended enrolled mode, the app saves an 8-second voice sample
locally and uses VoxLock's **model.stream(sample)** to select that voice.
No neural network training or upload of the microphone audio occurs.

The optional automatic first-speaker mode uses **model.live()**. It passes
unfiltered speech through during voice selection and may choose another
person. Avoid this mode if suppressing background voices from the first
second is important.

ONNX weights are downloaded on demand into the application's local model
folder and used locally. Microphone audio is never uploaded. The microphone is not uploaded. The voice profile and
five-second comparisons are saved only on request under:

- Linux: ~/.local/share/voxlock-desktop (or XDG_DATA_HOME/voxlock-desktop)
- Windows: %LOCALAPPDATA%/VoxLockDesktop

The comparison WAVs **contain voice recordings**. Delete them when done;
each new comparison overwrites the previous one.

## Design reference

Save the UI image from the chat in **[assets/reference/](assets/reference/README.md)**,
for example under the name **voxlock-desktop-concept.png**.
The running desktop UI is implemented in **src/voxlock_desktop/ui.py**.

## Development

~~~bash
python -m pip install -e ".[windows]" pytest
python -m pytest -q
python -m compileall -q src
~~~

Project layout:

~~~text
src/voxlock_desktop/
  app.py        Qt application entry point
  ui.py         Styled interactive interface
  style.py      Shared dark styling for Linux/Windows
  engine.py     VoxLock worker, profile capture, bounded output FIFO
  devices.py    PipeWire/PulseAudio and Windows PortAudio backends
assets/reference/
tests/
.github/workflows/
~~~

## Known limitations

This is an **MVP with test installers**, not a signed production release;
there is no autostart service yet. VoxLock documents 24 ms **algorithmic** latency, but full end-to-end
latency is unmeasured and larger. A slow CPU can cause dropouts. Devices
may reject the selected audio format. Windows virtual mic needs an external
driver. On Linux, crash leftovers can be inspected with
**pactl list short modules** and removed by module ID with **pactl
unload-module ID** only after confirming they belong to this app.

When processing fails, the app is designed to stop rather than
intentionally fall back to the raw mic. As with any experimental audio
application, verify what a call recipient actually hears before relying
on it for privacy-sensitive conversations.

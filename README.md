# VoxLock Desktop

**Keep your voice in the call, even when other people are speaking nearby.**

VoxLock Desktop is a local, real-time **target-speaker isolation** application
for Linux, Windows and macOS. It listens to a selected microphone, uses a
reference recording of your voice to extract the target speaker from the
incoming mixture, and sends the resulting audio to a virtual microphone that
ordinary calling applications can use.

It is a Python/PySide6 desktop application built around the
[VoxLock](https://github.com/arbazsiddiqui/voxlock) neural speech extraction
engine, running INT8 ONNX inference locally on the CPU. No cloud speech API,
account, GPU or model training by the user is required.

[Download installers](https://github.com/haarardin/voxlock-desktop/releases) ·
[Quick start](#quick-start) · [How it works](#how-it-works) ·
[Privacy and limitations](#privacy-and-limitations)

![VoxLock Desktop UI design concept (not an actual application screenshot)](assets/reference/voxlock-desktop-concept.png)

*Original UI design reference; the running PySide6 interface may differ.*

## What it does (and what it does not)

Ordinary noise suppression tries to distinguish speech from environmental
noise. That can leave a nearby colleague's speech intact. VoxLock instead
conditions the extraction on a selected voice, aiming to retain that speaker
while attenuating competing voices and other unwanted sound.

For example, if you work in a shared office or take a call at home while
someone else is talking, you can enroll your voice once per microphone and use the processed
microphone in your meeting application. The other participants receive the
processed stream, not the physical microphone directly, **provided the
virtual microphone is selected in the meeting application**.

- Designed to suppress competing speakers, including overlapping speech; it
  does not guarantee complete removal of every other voice or background sound.
- Works on microphone audio going **out** to your call. It does not process
  incoming call audio, system playback or individual remote participants.
- Not a speaker authentication system, transcription tool, audio encryption
  product, or dedicated acoustic echo cancellation (AEC) implementation.
- No changes to Zoom, Discord, Teams, Telegram or browser calling software
  are needed beyond selecting the appropriate recording device. Individual
  applications and operating systems may apply their own processing or
  switch devices.

**Project status:** MVP / experimental software. Source-based capture
and voice isolation have been tested by the project owner on Debian 13.
Automated checks cover Python code, frozen application startup and synthetic
inference with the pinned model. Windows and especially macOS still need
physical-device and call-routing validation. Balanced power saving is experimental.

## Quick start

> **Development branch notice:** microphone-specific enrollment is new after
> v0.0.4. The published v0.0.4 installers still use a shared voice sample.
> To try the new profile behavior, run the current source or use a successful
> CI build for the commit that contains this change.

### 1. Install

Download the installer and matching SHA-256 checksum from
[GitHub Releases](https://github.com/haarardin/voxlock-desktop/releases).
For v0.0.4, the expected filenames and setup are:

| Platform | Installer | Additional audio requirement |
| --- | --- | --- |
| Debian 13, amd64 | `voxlock-desktop_0.0.4-1_amd64.deb` | Working PipeWire with pipewire-pulse, or PulseAudio |
| Windows 10/11, x64 | `VoxLockDesktop-0.0.4-windows-x64-setup.exe` | [VB-CABLE](https://vb-audio.com/Cable/) or compatible recognized virtual cable |
| macOS 14+ target, Apple Silicon | `VoxLockDesktop-0.0.4-macos-arm64.dmg` | [BlackHole 2ch](https://existential.audio/blackhole/) |
| macOS 14+ target, Intel | `VoxLockDesktop-0.0.4-macos-x86_64.dmg` | BlackHole 2ch |

The macOS minimum-version target and hardware compatibility are not fully
validated. Choose the native architecture.

**Linux:** install the downloaded package and launch from the desktop menu or
terminal:

```bash
sudo apt install ./voxlock-desktop_0.0.4-1_amd64.deb
voxlock-desktop
```

The DEB installs the PulseAudio command-line tools and Qt system dependencies.
Run the app as your normal desktop user, not root.

**Windows:** run the setup EXE (per-user installation), then install VB-CABLE
separately. The EXE is unsigned; verify its origin and checksum before running
it. SmartScreen may show a reputation warning.

**macOS:** open the DMG, drag the app into Applications and separately install
BlackHole 2ch. Allow microphone access when requested; click Record or Start
again after permission is granted. If denied, check System Settings > Privacy
& Security > Microphone. The app is ad-hoc signed, not Developer ID signed or
notarized. For a verified, trusted build use the system's Open Anyway option if
Gatekeeper blocks launch; do not disable Gatekeeper globally.

Packaged applications include Python dependencies but **not model weights
or third-party virtual audio drivers**. No separate Python installation is
required for the installers.

Development builds are also available from successful runs of the
[Linux/Windows installer workflow](https://github.com/haarardin/voxlock-desktop/actions/workflows/build-installers.yml)
and [macOS DMG workflow](https://github.com/haarardin/voxlock-desktop/actions/workflows/build-macos.yml).
Artifacts are ZIP downloads with 30-day retention; select the intended branch
and commit.

### 2. Record your voice

1. Open VoxLock Desktop and select your actual **Input Microphone**.
2. Leave **Automatically select the first speaker** unchecked.
3. Click **Record Voice Sample (8 seconds)**. Speak naturally, alone, in a
   reasonably quiet room at your usual microphone distance.
4. Wait for the voice profile to be saved. If the sample is too quiet or
   capture fails, correct the microphone selection and record again.

This records a local reference WAV, not a training dataset or a new model.
A recording replaces only the reference for the selected microphone.
Different microphones and capture modes can change frequency response, gain
and dynamics; using a mismatched reference may distort your voice. Record
once per microphone/input path and re-record if the capture characteristics
change significantly. The matching profile is selected automatically when
you select the microphone; isolation requires that profile in enrolled mode.
You do not need to enroll again just to start another call with the same input.

The former single shared `profiles/my_voice.wav` is preserved on upgrade but
is never assigned to a microphone automatically. Record each microphone
again once. Automatic first-speaker mode remains an explicit alternative.

### 3. Start isolation and select the virtual microphone

Select the following devices. Windows and macOS require the external driver
to be installed first; click **Refresh Devices** after installing it.

| Platform | VoxLock input | VoxLock output | Microphone in your calling app |
| --- | --- | --- | --- |
| Linux | Physical microphone | VoxLock Microphone (PipeWire / PulseAudio), automatic | VoxLock_Microphone (VoxLock Microphone) |
| Windows | Physical microphone, preferably WASAPI/MME | CABLE Input (playback endpoint) | CABLE Output (recording endpoint) |
| macOS | Physical Core Audio microphone | BlackHole 2ch | BlackHole 2ch |

Click **Start Isolation**. On the first start, missing model files are
downloaded. Wait until the status reads **Isolation Active**, then select the
virtual microphone in the calling application. Linux creates its virtual
microphone only while isolation is running. Keep normal headphones or
speakers selected for call playback; do not route call playback into the cable.

### 4. Check what others will hear

While processing, click **Record Comparison (5 seconds)** and use the
**Play Original Recording** / **Play Isolated Recording** buttons to open the
saved WAVs in your system audio player. Try speaking alongside another person
(with their consent) and listen for both target intelligibility and remaining
background voices. The level graphs show signal energy, not speaker identity
or an isolation accuracy score.

Also record from the virtual microphone in another app or make a test call:
the comparison files are taken inside VoxLock, before the final device path,
and cannot establish what a remote participant actually receives.

Use **Stop Isolation** to stop capture and processing. To exit the application
completely use Quit in the tray/menu. Closing the window normally hides it
in the system tray if available, so the microphone can remain active.
Closing during startup or after a processing failure requests shutdown instead.

## How it works

### Signal path

```mermaid
flowchart LR
    A["Physical microphone<br/>Target voice + other voices + noise"] --> B["Audio capture<br/>16 kHz mono float32 PCM"]
    R["Local voice reference WAV<br/>8 seconds"] --> E["VoxLock speaker enrollment<br/>Target voice representation"]
    E --> M["VoxLock streaming<br/>INT8 ONNX extraction on CPU"]
    B --> G["Optional Balanced activity gate"]
    G --> M
    M --> F["Bounded playback FIFO<br/>Model audio or silence"]
    F --> V["Virtual audio device"]
    V --> C["Calling application"]
```

This diagram shows the enrolled mode. In automatic first-speaker mode there
is no reference WAV and the activity gate is not used. Windows and macOS
resample between device-native rates and the model rate as needed.

### Voice selection

VoxLock Desktop delegates neural inference and speaker representation to the
upstream VoxLock library. It does not implement its own neural network.

| Voice selection | Underlying API | Behavior |
| --- | --- | --- |
| **Recorded profile (default/recommended)** | `model.stream(sample)` | Load the saved reference and condition the streaming model on that voice from the start. |
| Automatic first speaker | `model.live()` | Let the upstream model select a speaker from live input. No stored sample is required. |

The enrollment worker captures eight seconds of mono PCM, checks the sample
duration (at least three seconds) and rejects recordings below -48 dBFS
overall RMS or with malformed/non-finite PCM. Failed recordings and
cancellation before atomic replacement preserve the previous reference.
The saved reference is a WAV file,
not just an embedding.
When isolation starts, VoxLock loads the selected microphone's sample and
establishes the target speaker representation via its enrollment model.

#### Microphone-specific profiles

Linux binds a profile to the PulseAudio source name and active port
(e.g. internal versus headset microphone). Windows and macOS use the
PortAudio host API, device name, default sample rate and input channel
count, not the volatile device index. Profiles use a hashed identity in
the directory name. This distinguishes common input paths but is not a hardware
serial number: identical devices may be indistinguishable, and changed
driver names, ports, API or rates may require re-enrollment. If multiple
enumerated devices have the same identity, enrolled mode refuses to use
them until a unique input is selected. Linux requires JSON-capable pactl
for enrolled mode; older versions can still enumerate for automatic mode.
A source with ports but no identifiable active port cannot be enrolled.

The app checks the selected identity before and after opening capture and
before saving enrollment; it checks again when starting isolation. If the
selected input disappears or becomes ambiguous, Refresh Devices leaves the
input unselected instead of silently switching to a different microphone.
Select the intended microphone explicitly or reconnect and refresh.
Stop isolation before switching microphones, including OS-level routing or
Bluetooth profile changes: the app does not continuously monitor hot swaps.
There is no automatic EQ, microphone calibration or cross-device voice
adaptation. Matching profiles mitigate capture mismatch, but cannot undo
physical microphone distortion or guarantee separation quality.

**Automatic mode is not private from the first second:** it may pass
unfiltered speech through while selecting a speaker, and a nearby person
may become the target instead of you. Use the recorded profile when
background speech must be suppressed from the start.

### Real-time processing and buffering

The application pins `voxlock==1.3.1` and constructs the model with
`precision="int8"` and `threads=1`. Its streaming interface receives
640 mono samples (40 ms) per iteration at 16 kHz. The model maintains
streaming state and may return variable-length PCM chunks.

- Capture and inference run in an isolation worker, separate from the Qt GUI.
  A separate playback thread drains a bounded FIFO in 40 ms blocks.
- The worker's output FIFO holds at most 500 ms of model-rate PCM. Underflow
  is zero-filled; overflow discards oldest samples to bound the backlog.
  Drivers and OS audio buffers can introduce additional latency and loss.
- In enrolled mode, the application writes model output or silence, never
  deliberately substitutes raw microphone audio on an inference failure.
  Invalid or non-finite PCM and detected capture/playback failures stop
  processing. Windows reported capture overflow also stops the session.
- The UI displays input/output levels, processing statistics and status.
  It does not measure isolation quality or end-to-end delay.

Upstream VoxLock documents 24 ms **algorithmic** latency. This is not the
latency experienced by a caller: capture blocks, model staging, FIFO,
resampling, virtual drivers, the meeting app and network all contribute.
There is no measured end-to-end latency guarantee.

### How each operating system routes audio

**Linux — PipeWire/PulseAudio compatibility layer**

```text
physical source -> parec -> VoxLock -> pacat
    -> voxlock_desktop_sink (module-null-sink)
    -> sink monitor -> voxlock_desktop_mic (module-remap-source)
    -> calling app
```

The app creates the null sink and remapped recording source with `pactl`
when processing starts, and unloads its modules on orderly shutdown.
The displayed source description is `VoxLock_Microphone`; the internal source
name is `voxlock_desktop_mic`. No kernel audio driver is installed by VoxLock.
Both capture and playback request 16 kHz mono float32 PCM and 50 ms audio
stream latency through PulseAudio tools. Those requests are not measurements.

**Windows — PortAudio / sounddevice + virtual cable**

```text
physical mic -> PortAudio capture -> resample to 16 kHz -> VoxLock
    -> resample to output rate -> CABLE Input -> VB-CABLE -> CABLE Output
    -> calling app
```

The app uses blocking PortAudio streams and continuous SoXR resampling.
It filters playback choices by recognized virtual cable names and excludes
WDM-KS devices (unsupported blocking I/O); WASAPI and MME are preferred.
The Windows input list is not proof that every listed recording endpoint is
a real microphone: select the physical input yourself. In a VM, enable
microphone passthrough/redirection. CABLE Output alone is not a physical mic.

**macOS — Core Audio via PortAudio / sounddevice + BlackHole**

```text
physical mic -> Core Audio callback capture -> resample to 16 kHz
    -> VoxLock -> resample to output rate -> stereo BlackHole 2ch
    -> calling app
```

The app accepts BlackHole 2ch as its virtual playback output, excludes
BlackHole from microphone inputs, and uses bounded callback queues. The
processed mono audio is copied into both BlackHole channels. Physical
speakers are not offered as the output. The app requests microphone permission
via AVFoundation in the packaged build; source runs may require granting
permission to the terminal or Python host.

Windows and macOS virtual cable devices belong to the separate driver and can
remain visible after VoxLock stops. Do not assume device presence means
isolation is running.

## Power and performance

Open **Settings > Power & Performance**. Changes apply when starting the
next isolation session.

| | Maximum Quality (default) | Balanced (experimental) |
| --- | --- | --- |
| Inference | Continuous, every input block | Skips model work during quiet periods |
| Voice selection | Enrolled or automatic | Enrolled only; automatic stays continuous |
| Model memory | Model stays loaded | Model stays loaded |
| Timing | Normal upstream streaming | 120 ms fixed logical PCM delay, not device latency |
| Trade-off | Safest starting point for intelligibility | May save CPU work, but can miss quiet speech |

Balanced is an energy-based activity detector, **not a speech classifier or
another speaker recognition model**. It uses peak 10 ms RMS inside each
40 ms capture block, with manual sleep/wake thresholds. Defaults:

- Sleep below **-53 dBFS** for 600 ms; wake at or above **-48 dBFS**.
- Between the thresholds, the detector retains its current active/sleep decision.
- 80 ms lookahead and 120 ms total logical PCM staging delay; the model is
  flushed at sleep, with its speaker and recurrent state retained.
- Thresholds are adjustable in 1 dB steps within -95 to 0 dBFS, with sleep
  strictly below wake. They persist and can be reset. No automatic calibration.

If ambient noise prevents sleep, observe the Detector value while silent,
raise the sleep threshold above typical ambient peaks and keep wake higher.
For example, try -46 / -42 dBFS for a -50 dBFS background, then stop/start and
test quiet speech and word onsets. Loud ambient noise or another person
speaking can keep inference active; quiet target speech can be missed.
Use Maximum Quality for important calls if Balanced degrades speech.

Performance indicators include the detector's peak and effective thresholds,
model duty (fraction of blocks sent to inference, excluding extra flush work),
wake count, active-step wall time, process CPU and FIFO depth. Process CPU
uses 100% for one logical core and includes the GUI/audio threads but not
external audio-server processes. Model duty is not CPU utilization or battery
savings. The Original Audio graph uses whole-block RMS, not detector peak RMS.

With a recorded profile, both modes save sample-aligned five-second
before/after comparisons (the worker waits for the delayed output tail).
Automatic mode does not guarantee comparison alignment.

## Model files and offline use

On enrollment, no model download is needed. When starting isolation, the
application checks for three app-local files:

- `enroll.onnx` — enrollment model.
- `chunk_int8.onnx` — streaming INT8 model.
- `config.yaml` — model configuration.

If the local validation fails, a separate downloader fetches model files via
HTTPS from Hugging Face, pinned to revision
`2413b292bc2c337bfc19a9802aaf3e011e68e9c4`.
The GUI-controlled download has a 150-second deadline and can be cancelled
with Cancel Startup or Quit. This deadline does not cover subsequent model
initialization. Automatically downloaded files have a local SHA-256 manifest
used to detect later corruption; it is not an independently signed upstream
authenticity proof.

Once valid model files and runtime dependencies are available, isolation can
run offline. No global Hugging Face cache is required.

If a download fails, the dialog gives the manual destination. Download the
three files from the exact links in the
[model installation guide](models/voxlock-v2-int8/README.md), place them in the
same folder, then restart isolation. Manually supplied files are accepted
without a manifest; remove a stale manifest if intentionally replacing files.
A model that passes file checks can still fail to load or run.

| Installation | Default model directory |
| --- | --- |
| Linux DEB | `~/.local/share/voxlock-desktop/models/voxlock-v2-int8/` |
| Windows installed | `%LOCALAPPDATA%/Programs/VoxLock Desktop/models/voxlock-v2-int8/` (relative to executable) |
| Linux/Windows source checkout | `<repository>/models/voxlock-v2-int8/` |
| macOS (including source) | `~/Library/Application Support/VoxLockDesktop/models/voxlock-v2-int8/` |

Linux respects XDG_DATA_HOME for packaged models. Set `VOXLOCK_MODEL_DIR`
to a writable absolute directory to override the default. Do not make
root-owned application folders world-writable or commit model weights to Git.

## Privacy and limitations

Microphone capture, speaker enrollment and inference run locally; the
desktop code does not upload voice samples, comparison recordings or live
microphone PCM. The model downloader requires network access if files
are missing. Your calling application, separately, sends its selected audio
to other participants according to its own behavior.

The application creates voice recordings only for explicit enrollment and
comparison requests. They are ordinary local WAV files, not encrypted by
VoxLock. On POSIX, the app sets file permissions to 0600. Treat them as
personal data, particularly the unfiltered recording.

| Platform | User data directory | Diagnostic log |
| --- | --- | --- |
| Linux | `~/.local/share/voxlock-desktop/` | `~/.local/state/voxlock-desktop/logs/voxlock-desktop.log` |
| Windows | `%LOCALAPPDATA%/VoxLockDesktop/` | `%LOCALAPPDATA%/VoxLockDesktop/logs/voxlock-desktop.log` |
| macOS | `~/Library/Application Support/VoxLockDesktop/` | `~/Library/Logs/VoxLockDesktop/voxlock-desktop.log` |

Linux honors XDG_DATA_HOME and XDG_STATE_HOME. Within the user data directory:

- `profiles/<microphone-id>/my_voice.wav`: one reference per microphone/input path,
  replaced only when re-enrolling that input.
- `profiles/my_voice.wav`: legacy shared reference, if present; preserved but
  no longer used automatically.
- `previews/before.wav` and `previews/after.wav`: the most recent saved
  comparison, overwritten on the next completed comparison.

Delete these files manually when they are no longer needed; uninstalling the
app is not a reliable way to erase personal data.

Settings > Diagnostics allows disabling persistent diagnostic logging and,
after disabling it, using **Delete Saved Logs**. Logging defaults to enabled;
it rotates at 1 MB with two backups and may contain device names, paths,
statuses and error messages, but not recorded microphone PCM. Disabling logs
does not delete WAVs or models.

**Important limitations:** target-speaker extraction is probabilistic. Similar
voices, poor enrollment, reverberation, loud noise and overlapping speech can
leave residual sound or distort target speech. No verified suppression score,
physical end-to-end latency or battery saving is claimed. Slow machines and
overloaded audio backends can drop samples. Failure handling in enrolled mode
is not a system-wide privacy boundary: a calling app can select or fall back
to the physical mic independently, and automatic mode has an intentional
unfiltered phase. Verify the actual recipient audio before relying on VoxLock
for sensitive conversations. There is no system-wide automatic routing or
autostart service.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| No microphone / enrollment fails | Select a physical mic, confirm OS permission and input level, then Refresh Devices. On Linux check the active audio session; on Windows VM check passthrough. |
| No virtual microphone | On Linux start isolation first; on Windows install VB-CABLE; on macOS install BlackHole 2ch. Select the correct endpoint in the calling app. |
| Model download fails | Follow the displayed manual path and [model guide](models/voxlock-v2-int8/README.md), or check network connectivity. |
| Other voices remain audible or your voice sounds distorted | Verify the calling app uses the virtual source; select the right physical microphone, record a clean sample for that input, disable automatic selection and compare Maximum Quality. |
| Quiet words are clipped | Switch to Maximum Quality or lower the Balanced thresholds, then restart isolation and retest. |
| Dropouts or delay | Check the process CPU and buffered audio readings, close competing workloads, and test the audio devices independently. |
| Windows WDM-KS blocking error | Choose the WASAPI or MME variant of the device, not WDM-KS. |
| macOS cannot capture | Check Privacy & Security > Microphone and Audio MIDI Setup. Verify BlackHole separately. |

For Linux source or packaged runs, useful diagnostics include:

```bash
voxlock-desktop --debug --no-tray
pactl info
pactl list short sources
pactl list short sinks
pactl list short modules
tail -n 100 "${XDG_STATE_HOME:-$HOME/.local/state}/voxlock-desktop/logs/voxlock-desktop.log"
```

If a crash leaves stale virtual modules, close all VoxLock instances and
identify only this app's modules by the names above; unload their IDs with
`pactl unload-module ID` (remapped source first, then null sink).
Never unload unrelated audio modules. A capture stall on Linux or macOS
produces a timeout instead of waiting indefinitely (four seconds without
capture data on Linux; four seconds to complete a block on macOS).

When reporting a problem, include OS, application version, device/backend
names, mode, reproduction steps and relevant redacted logs. Do not post voice
recordings unless you deliberately consent to sharing their contents.

## Development

Python 3.10+ is declared in the package metadata; CI uses Python 3.11–3.13
on Linux/Windows and 3.12 on macOS. Use a virtual environment and a working
desktop audio session.

### Run from source

Linux (Debian 13):

```bash
sudo apt update
sudo apt install git python3-venv pulseaudio-utils libegl1 libgl1 libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0
git clone https://github.com/haarardin/voxlock-desktop.git
cd voxlock-desktop
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
voxlock-desktop --debug --no-tray
```

Windows (PowerShell; install VB-CABLE separately):

```powershell
git clone https://github.com/haarardin/voxlock-desktop.git
cd voxlock-desktop
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[windows]"
voxlock-desktop
```

macOS (native Python 3.12; install BlackHole separately):

```bash
git clone https://github.com/haarardin/voxlock-desktop.git
cd voxlock-desktop
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
voxlock-desktop
```

The Intel macOS dependency pins in
[pyproject.toml](pyproject.toml) address native ONNX Runtime wheel
availability and PyObjC/CoreMedia import compatibility.

### Test and inspect

```bash
python -m pip install -e ".[windows]" pytest
python -m pytest -q
python -m compileall -q src
python -m voxlock_desktop --download-model
python -m voxlock_desktop --smoke-model
python -m voxlock_desktop --smoke-test --no-tray
```

The GUI's automatic downloader is bounded by the parent process; the
standalone --download-model command has its own per-file network limits.

For an offline comparison of continuous and gated processing CPU time
using existing local audio:

```bash
python tools/benchmark_activity.py --profile /path/to/my_voice.wav \
    --audio /path/to/conversation.wav --repeats 3 \
    --sleep-db -53 --wake-db -48
```

The benchmark excludes model load/enrollment, GUI and real audio devices;
it reports processing timing and model duty, not battery drain or
device-to-device latency.

### Build installers

Build on the target operating system with Python 3.12. See the
[Linux/Windows](.github/workflows/build-installers.yml) and
[macOS](.github/workflows/build-macos.yml) workflows for exact CI dependencies.

Linux:

```bash
python -m pip install . 'pyinstaller>=6.15,<7'
python packaging/build_bundle.py --target linux
bash packaging/linux/build_deb.sh
```

Windows (Inno Setup 6 and PowerShell):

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

macOS:

```bash
python -m pip install . 'pyinstaller>=6.15,<7' pillow
python packaging/generate_icon.py --out build/icons/voxlock.icns
python packaging/build_bundle.py --target macos
bash packaging/macos/build_dmg.sh
```

### Code map

| Source | Responsibility |
| --- | --- |
| [app.py](src/voxlock_desktop/app.py), [ui.py](src/voxlock_desktop/ui.py) | Qt lifecycle, settings, tray, controls and diagnostic CLI |
| [engine.py](src/voxlock_desktop/engine.py) | Enrollment, model initialization, streaming inference, output FIFO and comparison WAVs |
| [devices.py](src/voxlock_desktop/devices.py) | Device enumeration, Linux/Windows/macOS audio sessions, resampling |
| [activity.py](src/voxlock_desktop/activity.py) | Balanced detector, lookahead and fixed-delay streaming wrapper |
| [model_store.py](src/voxlock_desktop/model_store.py), [model_download.py](src/voxlock_desktop/model_download.py) | Local model paths, validation and pinned download |
| [logging_setup.py](src/voxlock_desktop/logging_setup.py), [single_instance.py](src/voxlock_desktop/single_instance.py) | Diagnostics and single GUI instance |
| [tests/](tests/), [tools/](tools/) | Unit tests, model smoke tests and benchmark |
| [packaging/](packaging/), [.github/workflows/](.github/workflows/) | Frozen bundles, installer scripts and CI |

CI checks unit tests, packaged startup and actual pinned-model inference
with synthetic signals, including activity-gate behavior. Temporary model
weights used by build checks are not bundled in installers. Passing CI does
not establish speech separation quality, physical mic capture, virtual driver
routing, long-call latency or battery savings.

See the [v0.0.4 release notes](packaging/release-notes-v0.0.4.md) for the
change history.

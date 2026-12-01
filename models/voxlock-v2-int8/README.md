# VoxLock INT8 model — local model directory

**Do not commit model weights to GitHub.** The app downloads these files
automatically on the first attempt to start isolation and stores them in its own
model directory, not in the Hugging Face cache.

If the download fails (including timeouts), VoxLock Desktop shows a
**visible error dialog with the exact writable directory**, leaves the app
responsive, and allows manual installation.

## Manual installation

Use the exact upstream revision `2413b292bc2c337bfc19a9802aaf3e011e68e9c4`:

- [enroll.onnx](https://huggingface.co/arbazsiddiqui/voxlock/resolve/2413b292bc2c337bfc19a9802aaf3e011e68e9c4/onnx/v2/enroll.onnx?download=true)
- [chunk_int8.onnx](https://huggingface.co/arbazsiddiqui/voxlock/resolve/2413b292bc2c337bfc19a9802aaf3e011e68e9c4/onnx/v2/chunk_int8.onnx?download=true)
- [config.yaml](https://huggingface.co/arbazsiddiqui/voxlock/resolve/2413b292bc2c337bfc19a9802aaf3e011e68e9c4/config.yaml?download=true)

All **three files go directly inside the same model folder**, without
`onnx/v2` subfolders. `manifest.json` is optional for manually copied
files; downloaded models include a generated SHA-256 manifest. If you replace
ONNX files manually, delete the existing manifest as well.

Typical install locations:
- Windows: `%LOCALAPPDATA%\Programs\VoxLock Desktop\models\voxlock-v2-int8\`
- Debian (installed .deb): `~/.local/share/voxlock-desktop/models/voxlock-v2-int8/`
- macOS (including source runs): `~/Library/Application Support/VoxLockDesktop/models/voxlock-v2-int8/`
- Source checkout (Linux/Windows): `<repository>/models/voxlock-v2-int8/`

**Why Linux differs:** `/opt/voxlock-desktop` is root-owned when installed
via APT. Downloads must not require `sudo` or change the program directory
to world-writable. The per-user application data folder is the safe equivalent.

To override the folder for special deployments, set `VOXLOCK_MODEL_DIR`
to a writable absolute directory when launching the app.

## Troubleshooting

If the model cannot be downloaded, the error message includes the destination
folder and the precise missing files. Once the files are copied manually, click
**Start processing** again. No reinstall is required.

Only model weights are fetched via HTTPS. Microphone audio and the voice
profile are processed and stored locally.

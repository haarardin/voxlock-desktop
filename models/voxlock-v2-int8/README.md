# Pinned VoxLock INT8 model (provided manually)

**Please add exactly these files to this directory before building installers:**

```text
models/voxlock-v2-int8/
├── enroll.onnx
├── chunk_int8.onnx
├── config.yaml
└── README.md
```

Download the exact files from the upstream Hugging Face model repository at the
**pinned revision** `2413b292bc2c337bfc19a9802aaf3e011e68e9c4`:

- [enroll.onnx](https://huggingface.co/arbazsiddiqui/voxlock/resolve/2413b292bc2c337bfc19a9802aaf3e011e68e9c4/onnx/v2/enroll.onnx?download=true)
- [chunk_int8.onnx](https://huggingface.co/arbazsiddiqui/voxlock/resolve/2413b292bc2c337bfc19a9802aaf3e011e68e9c4/onnx/v2/chunk_int8.onnx?download=true)
- [config.yaml](https://huggingface.co/arbazsiddiqui/voxlock/resolve/2413b292bc2c337bfc19a9802aaf3e011e68e9c4/config.yaml?download=true)

**Do not place files in the Hugging Face cache**; this app never loads model
files from the global cache.

## Add files to this PR branch

```bash
git fetch origin
git switch feat/bundled-local-model-offline
git pull --ff-only
# Copy the three model files into models/voxlock-v2-int8/
git add models/voxlock-v2-int8/enroll.onnx \
        models/voxlock-v2-int8/chunk_int8.onnx \
        models/voxlock-v2-int8/config.yaml
git commit -m "assets: include pinned VoxLock INT8 model"
git push origin feat/bundled-local-model-offline
```

**Upload via git rather than GitHub's web UI:** model files can exceed the
browser upload size limit. GitHub rejects files over 100 MiB; if any individual
file exceeds this limit, discuss Git LFS and ensure CI checks it out.

## Build behavior

The CI pipeline executes `packaging/stage_model.py` to copy these files into
the application's `models/voxlock-v2-int8/` directory and generate a
`manifest.json` with SHA-256 checksums. The resulting `.deb` installs under
`/opt/voxlock-desktop/models/voxlock-v2-int8/`; the Windows installer stores
the weights next to `VoxLockDesktop.exe` under `models/voxlock-v2-int8/`.

Both installers are **offline-capable**: they do not download models at runtime
and will refuse to run inference with missing, corrupt or incompatible model
files. The GitHub Actions packaging workflow **will fail intentionally** until
the three requested files have been added to this branch.

The upstream VoxLock model is Apache-2.0 licensed; include any notices needed
for redistribution.

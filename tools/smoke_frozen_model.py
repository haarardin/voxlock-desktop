"""Download pinned weights to an isolated temporary folder and run frozen inference.

Used by installer CI. Weights are not included in the build or release.
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Usage: smoke_frozen_model.py PATH_TO_EXECUTABLE")
    exe = Path(sys.argv[1]).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="voxlock-ci-") as directory:
        env = dict(os.environ, VOXLOCK_MODEL_DIR=directory)
        subprocess.run([str(exe), "--download-model"], env=env, check=True, timeout=150)
        for name in ("config.yaml", "enroll.onnx", "chunk_int8.onnx"):
            if not (Path(directory) / name).is_file():
                raise RuntimeError(f"Missing downloaded weight: {name}")
        subprocess.run([str(exe), "--smoke-model"], env=env, check=True, timeout=90)
    print("Frozen model inference and activity gate checks passed.", flush=True)


if __name__ == "__main__":
    main()

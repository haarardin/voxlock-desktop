"""Copy user-supplied VoxLock model files into the app bundle, without network.

Source: repository models/voxlock-v2-int8/ (never committed by this script).
Destination: packaged application models/voxlock-v2-int8/.
Generate local SHA256 manifest for runtime integrity checks. Run this step before
building the .deb or Windows .exe installer.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

from voxlock_desktop.model_store import (
    MANIFEST_FILE, MODEL_FILES, MODEL_REPO, MODEL_REVISION, MODEL_SUBDIR,
    require_local_model,
)

ROOT = Path(__file__).resolve().parents[1]
MIN_ONNX_BYTES = 1024
LFS_POINTER = b"version https://git-lfs.github.com/spec/v1"


def stage_model(source: Path, destination: Path) -> Path:
    source = Path(source).resolve()
    destination = Path(destination).resolve()
    if not source.is_dir():
        raise FileNotFoundError(
            f"Missing model directory: {source}\n"
            "Add enroll.onnx, chunk_int8.onnx and config.yaml to models/voxlock-v2-int8/ "
            "on the PR branch before packaging."
        )

    # Validate all inputs before touching destination. This catches accidental
    # Git LFS pointer checkouts, missing weights and partial transfers.
    for name in MODEL_FILES:
        path = source / name
        if not path.is_file():
            raise FileNotFoundError(f"Missing required local model file: {path}")
        with path.open("rb") as stream:
            prefix = stream.read(80)
        if prefix.startswith(LFS_POINTER):
            raise ValueError(f"{path} contains a Git LFS pointer, not model weights; run git lfs pull")
        if not prefix or (name.endswith(".onnx") and path.stat().st_size < MIN_ONNX_BYTES):
            raise ValueError(f"Local model file is empty or too small: {path}")

    destination.mkdir(parents=True, exist_ok=True)
    entries = {}
    for name in MODEL_FILES:
        source_path = source / name
        target_path = destination / name
        if source_path != target_path:
            # Stage temporary target in the same directory; no partially copied
            # model should be visible under the final name.
            with tempfile.NamedTemporaryFile(
                dir=destination, prefix=f".{name}.", suffix=".part", delete=False
            ) as tmp:
                temp_path = Path(tmp.name)
            try:
                shutil.copyfile(source_path, temp_path)
                temp_path.replace(target_path)
            finally:
                temp_path.unlink(missing_ok=True)

        hasher = hashlib.sha256()
        with target_path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                hasher.update(chunk)
        entries[name] = {"size": target_path.stat().st_size, "sha256": hasher.hexdigest()}

    manifest = {
        "repository": MODEL_REPO,
        "revision": MODEL_REVISION,
        "precision": "int8",
        "files": entries,
    }
    manifest_path = destination / MANIFEST_FILE
    with tempfile.NamedTemporaryFile(
        dir=destination, prefix=".manifest.", suffix=".part",
        mode="w", encoding="utf-8", delete=False
    ) as stream:
        temp_manifest = Path(stream.name)
        json.dump(manifest, stream, indent=2, sort_keys=True)
        stream.write("\n")
    try:
        temp_manifest.replace(manifest_path)
    finally:
        temp_manifest.unlink(missing_ok=True)

    require_local_model(destination)
    print(f"Offline VoxLock model verified in {destination}", flush=True)
    return destination


def main():
    parser = argparse.ArgumentParser(description="Stage offline VoxLock model from repository assets")
    parser.add_argument("--source", type=Path, default=ROOT / MODEL_SUBDIR)
    parser.add_argument("--dest", type=Path, default=ROOT / MODEL_SUBDIR)
    args = parser.parse_args()
    try:
        stage_model(args.source, args.dest)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"MODEL STAGING ERROR: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()

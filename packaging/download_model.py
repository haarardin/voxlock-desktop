"""Download pinned VoxLock INT8 weights directly into the app's model folder.

No huggingface_hub API or global Hugging Face cache is used. Intended for
packaging time (and explicit source-checkout setup), not Qt startup.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from voxlock_desktop.model_store import (
    MANIFEST_FILE, MODEL_FILES, MODEL_REPO, MODEL_REVISION,
    local_model_directory, require_local_model,
)

CHUNK_SIZE = 1024 * 1024
MAX_FILE_BYTES = 256 * 1024 * 1024
PER_FILE_MAX_SECONDS = 420.0
SOCKET_TIMEOUT_SECONDS = 25.0


def fetch_file(name: str, remote_path: str, directory: Path) -> tuple[str, int]:
    url = f"https://huggingface.co/{MODEL_REPO}/resolve/{MODEL_REVISION}/{remote_path}?download=true"
    target = directory / name
    # Temp file is in the destination directory: os.replace is atomic on both OSes.
    fd, part_name = tempfile.mkstemp(prefix=f".{name}.", suffix=".part", dir=directory)
    try:
        sha = hashlib.sha256()
        size = 0
        started = time.monotonic()
        print(f"Downloading pinned model file: {name}", flush=True)
        request = Request(url, headers={"User-Agent": "VoxLockDesktop-model-bundler/0.0.1"})
        with os.fdopen(fd, "wb") as file, urlopen(request, timeout=SOCKET_TIMEOUT_SECONDS) as response:
            # Final redirects should still use HTTPS, including CDN / Xet storage.
            if not response.url.lower().startswith("https://"):
                raise RuntimeError(f"Refusing non-HTTPS model redirect: {response.url}")
            length_text = response.headers.get("Content-Length")
            expected_size = int(length_text) if length_text and length_text.isdigit() else None
            if expected_size is not None and expected_size > MAX_FILE_BYTES:
                raise RuntimeError(f"Model file too large: {name} ({expected_size} bytes)")
            while True:
                if time.monotonic() - started > PER_FILE_MAX_SECONDS:
                    raise TimeoutError(f"Download exceeded {PER_FILE_MAX_SECONDS:.0f} seconds: {name}")
                chunk = response.read(CHUNK_SIZE)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_FILE_BYTES:
                    raise RuntimeError(f"Model file exceeded maximum size: {name}")
                sha.update(chunk)
                file.write(chunk)
            file.flush()
            os.fsync(file.fileno())
        if size == 0 or (name.endswith(".onnx") and size < 1024):
            raise RuntimeError(f"Downloaded model file is unexpectedly empty/small: {name} ({size} bytes)")
        if expected_size is not None and size != expected_size:
            raise RuntimeError(f"Incomplete download of {name}: {size} of {expected_size} bytes")
        os.replace(part_name, target)
        print(f"  {name}: {size:,} bytes, sha256={sha.hexdigest()}", flush=True)
        return sha.hexdigest(), size
    finally:
        if os.path.exists(part_name):
            os.unlink(part_name)


def download_model(destination: Path, retries: int = 2) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    # Valid existing model is safe to reuse; never accidentally overwrite it
    # during a failed download of the next release build.
    try:
        return require_local_model(destination)
    except (RuntimeError, ValueError):
        pass

    # A previous interrupted download may have left an obsolete manifest.
    manifest_path = destination / MANIFEST_FILE
    manifest_path.unlink(missing_ok=True)
    entries = {}
    for name, remote_path in MODEL_FILES.items():
        for attempt in range(retries + 1):
            try:
                digest, size = fetch_file(name, remote_path, destination)
                entries[name] = {"size": size, "sha256": digest}
                break
            except (HTTPError, URLError, OSError, RuntimeError, TimeoutError) as exc:
                if attempt >= retries:
                    raise RuntimeError(
                        f"Failed to download {name} from pinned {MODEL_REPO} "
                        f"revision {MODEL_REVISION}. Model folder: {destination}. "
                        f"Last error: {exc}"
                    ) from exc
                print(f"Retry {attempt + 1}/{retries} for {name}: {exc}", flush=True)
                time.sleep(min(2 ** attempt, 5))

    manifest = {
        "repository": MODEL_REPO,
        "revision": MODEL_REVISION,
        "precision": "int8",
        "files": entries,
    }
    fd, name = tempfile.mkstemp(prefix=".manifest.", suffix=".part", dir=destination)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(manifest, file, indent=2, sort_keys=True)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, manifest_path)
    finally:
        if os.path.exists(name):
            os.unlink(name)

    return require_local_model(destination)


def main():
    parser = argparse.ArgumentParser(description="Download local-only VoxLock INT8 model")
    parser.add_argument("--dest", type=Path, default=local_model_directory(),
                        help="Directory holding the ONNX files, config and manifest")
    args = parser.parse_args()
    output = download_model(args.dest)
    print(f"Offline VoxLock model is ready: {output}", flush=True)


if __name__ == "__main__":
    main()

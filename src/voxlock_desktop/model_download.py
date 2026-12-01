"""Download pinned ONNX weights into app-local storage (never HF global cache).

Called via --download-model in a child process. The UI controls the subprocess
with a hard wall-clock deadline, so DNS/SSL/network stalls cannot hang quitting.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import ssl
from pathlib import Path
import tempfile
import time
from urllib.request import Request, urlopen

from .model_store import (
    MANIFEST_FILE, MODEL_FILES, MODEL_REPO, MODEL_REVISION,
    LocalModelError, require_local_model,
)

logger = logging.getLogger(__name__)


def report(message: str) -> None:
    logger.info("%s", message)
    if sys.stdout is not None:
        print(message, flush=True)


SOCKET_TIMEOUT = 12.0
MAX_BYTES = 256 * 1024 * 1024
MAX_PER_FILE_SECONDS = 105.0
STALE_PART_SECONDS = 600.0


def _remove_stale_parts(directory: Path) -> None:
    """Remove crash leftovers, never part files from an active short download."""
    for remote_name in MODEL_FILES:
        for part in directory.glob(f".{remote_name}.*.part"):
            try:
                if time.time() - part.stat().st_mtime > STALE_PART_SECONDS:
                    part.unlink()
            except OSError:
                logger.debug("Could not remove stale model download: %s", part)


def _download_one(directory: Path, name: str, remote: str) -> tuple[str, int]:
    url = f"https://huggingface.co/{MODEL_REPO}/resolve/{MODEL_REVISION}/{remote}?download=true"
    target = directory / name
    fd, part = tempfile.mkstemp(prefix=f".{name}.", suffix=".part", dir=directory)
    part_path = Path(part)
    sha = hashlib.sha256()
    size = 0
    start = time.monotonic()
    try:
        req = Request(url, headers={"User-Agent": "VoxLockDesktop/0.0.3"})
        # Open the descriptor before creating the TLS context so even a
        # certificate-loading error cannot leak an open temporary file.
        def open_response():
            options = {}
            if sys.platform == "darwin":
                import certifi
                options["context"] = ssl.create_default_context(cafile=certifi.where())
            return urlopen(req, timeout=SOCKET_TIMEOUT, **options)

        with os.fdopen(fd, "wb") as file, open_response() as response:
            if not response.url.lower().startswith("https://"):
                raise RuntimeError("Model download redirected to a non-HTTPS URL")
            expected = response.headers.get("Content-Length")
            expected_size = int(expected) if expected and expected.isdigit() else None
            if expected_size is not None and expected_size > MAX_BYTES:
                raise RuntimeError(f"Unexpectedly large model file: {name}")
            while True:
                if time.monotonic() - start > MAX_PER_FILE_SECONDS:
                    raise TimeoutError(f"Download timed out while reading {name}")
                block = response.read(1024 * 1024)
                if not block:
                    break
                size += len(block)
                if size > MAX_BYTES:
                    raise RuntimeError(f"Model file is too large: {name}")
                sha.update(block)
                file.write(block)
            file.flush()
            os.fsync(file.fileno())
        if size < (1024 if name.endswith(".onnx") else 1):
            raise RuntimeError(f"Downloaded model file is unexpectedly small: {name}")
        if expected_size is not None and size != expected_size:
            raise RuntimeError(f"Incomplete model transfer: {name}")
        os.replace(part_path, target)
        return sha.hexdigest(), size
    finally:
        part_path.unlink(missing_ok=True)


def download_model(directory: Path) -> Path:
    directory = Path(directory).expanduser().absolute()
    try:
        return require_local_model(directory)
    except (OSError, LocalModelError):
        pass

    directory.mkdir(parents=True, exist_ok=True)
    _remove_stale_parts(directory)
    manifest_path = directory / MANIFEST_FILE

    # A previous download can have left one corrupted weight alongside valid
    # files. Reuse an existing file only if it matches the *previous* manifest.
    # Otherwise its size alone is insufficient proof that it is a good model.
    existing_manifest = None
    if manifest_path.is_file():
        try:
            candidate = json.loads(manifest_path.read_text(encoding="utf-8"))
            if (
                isinstance(candidate, dict)
                and candidate.get("repository") == MODEL_REPO
                and candidate.get("revision") == MODEL_REVISION
                and candidate.get("precision") == "int8"
                and isinstance(candidate.get("files"), dict)
            ):
                existing_manifest = candidate
        except (OSError, ValueError):
            pass

    entries = {}
    for name, remote in MODEL_FILES.items():
        path = directory / name
        size = path.stat().st_size if path.is_file() else 0
        reuse = size >= (1024 if name.endswith(".onnx") else 1)
        if reuse:
            with path.open("rb") as file:
                reuse = not file.read(64).startswith(
                    b"version https://git-lfs.github.com/spec/v1"
                )
        digest = None
        if reuse:
            sha = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    sha.update(block)
            digest = sha.hexdigest()

        if existing_manifest is not None:
            expected = existing_manifest["files"].get(name)
            # If a manifest exists and the file does not match it, the file
            # was damaged or replaced; fetch it afresh instead of trusting
            # and re-signing that damaged copy.
            reuse = (
                reuse
                and isinstance(expected, dict)
                and expected.get("size") == size
                and expected.get("sha256") == digest
            )
        elif manifest_path.is_file():
            # Invalid/stale manifest -> no trust in existing bytes.
            reuse = False

        if reuse:
            report(f"Existing model file: {name}")
            entries[name] = {"size": size, "sha256": digest}
            continue

        report(f"Downloading model file: {name}")
        digest, size = _download_one(directory, name, remote)
        entries[name] = {"size": size, "sha256": digest}

    manifest = {
        "repository": MODEL_REPO,
        "revision": MODEL_REVISION,
        "precision": "int8",
        "files": entries,
    }
    fd, name = tempfile.mkstemp(prefix=".manifest.", suffix=".part", dir=directory)
    part = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(manifest, file, indent=2, sort_keys=True)
            file.write("\n")
        os.replace(part, manifest_path)
    finally:
        part.unlink(missing_ok=True)
    return require_local_model(directory)

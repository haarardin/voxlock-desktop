"""Local VoxLock model files; no global Hugging Face cache.

Downloaded (or manually copied) weights always live in an app-owned models
folder, not in the HF cache. Linux Debian packages install under /opt (not
user-writable), so Linux frozen builds use the per-user app-data directory.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import platform
import re
import sys
import threading

logger = logging.getLogger(__name__)

MODEL_REPO = "arbazsiddiqui/voxlock"
MODEL_REVISION = "2413b292bc2c337bfc19a9802aaf3e011e68e9c4"
MODEL_SUBDIR = Path("models") / "voxlock-v2-int8"
MODEL_FILES = {
    "config.yaml": "config.yaml",
    "enroll.onnx": "onnx/v2/enroll.onnx",
    "chunk_int8.onnx": "onnx/v2/chunk_int8.onnx",
}
MANIFEST_FILE = "manifest.json"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class LocalModelError(RuntimeError):
    """Missing, incomplete, or corrupted application-local model files."""


class ModelCheckCancelled(RuntimeError):
    """Quit was requested while validating model files."""


def application_directory() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).absolute().parent
    module = Path(__file__).resolve()
    for candidate in module.parents:
        if (candidate / "pyproject.toml").is_file() and (candidate / "src" / "voxlock_desktop").is_dir():
            return candidate
    return module.parent


def local_model_directory() -> Path:
    override = os.environ.get("VOXLOCK_MODEL_DIR")
    if override:
        return Path(override).expanduser().absolute()
    if platform.system() == "Darwin":
        # Never write into a signed .app or a read-only disk image.
        return Path.home() / "Library" / "Application Support" / "VoxLockDesktop" / MODEL_SUBDIR
    if getattr(sys, "frozen", False) and platform.system() == "Linux":
        # DEB: /opt is root-owned. Do not make a shared executable path writable.
        data = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share")))
        return data / "voxlock-desktop" / MODEL_SUBDIR
    return application_directory() / MODEL_SUBDIR


def _sha256_file(path: Path, cancelled: threading.Event | None = None) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        while part := handle.read(1024 * 1024):
            if cancelled is not None and cancelled.is_set():
                raise ModelCheckCancelled("Cancelled while checking local model")
            sha.update(part)
    return sha.hexdigest()


def require_local_model(directory: Path | None = None,
                        cancelled: threading.Event | None = None) -> Path:
    """Accept manually copied files; validate manifest hashes when provided."""
    directory = Path(directory) if directory is not None else local_model_directory()
    if cancelled is not None and cancelled.is_set():
        raise ModelCheckCancelled("Cancelled before loading model")

    missing = []
    for name in MODEL_FILES:
        path = directory / name
        if not path.is_file() or path.stat().st_size < (1024 if name.endswith(".onnx") else 1):
            missing.append(name)
        else:
            with path.open("rb") as stream:
                if stream.read(64).startswith(b"version https://git-lfs.github.com/spec/v1"):
                    missing.append(name + " (Git LFS pointer)")
    if missing:
        raise LocalModelError(
            f"Missing or incomplete VoxLock model files: {', '.join(missing)}. "
            f"Save the original ONNX files manually in: {directory}"
        )

    manifest_path = directory / MANIFEST_FILE
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise LocalModelError(f"Invalid model manifest: {manifest_path}") from exc
        if (
            not isinstance(manifest, dict)
            or manifest.get("repository") != MODEL_REPO
            or manifest.get("revision") != MODEL_REVISION
            or manifest.get("precision") != "int8"
        ):
            raise LocalModelError(f"Local model version does not match pinned VoxLock INT8: {directory}")
        files = manifest.get("files")
        if not isinstance(files, dict) or set(files) != set(MODEL_FILES):
            raise LocalModelError(f"Local model manifest has an incomplete file list: {directory}")
        for name in MODEL_FILES:
            entry = files.get(name)
            if (not isinstance(entry, dict)
                or not isinstance(entry.get("size"), int)
                or isinstance(entry.get("size"), bool)
                or entry["size"] < 1
                or not isinstance(entry.get("sha256"), str)
                or not _SHA256.fullmatch(entry["sha256"])):
                raise LocalModelError(f"Invalid model manifest entry: {name}")
            path = directory / name
            if path.stat().st_size != entry["size"]:
                raise LocalModelError(f"Local model file incomplete: {path}")
            if _sha256_file(path, cancelled) != entry["sha256"]:
                raise LocalModelError(
                    f"Model checksum mismatch: {path}. For manually replaced weights, "
                    f"remove the stale {manifest_path.name} and try again."
                )

    logger.info("Using VoxLock ONNX model from %s", directory)
    return directory

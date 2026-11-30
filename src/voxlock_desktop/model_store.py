"""Local-only model resolver for frozen installers and source checkouts.

VoxLock Desktop never invokes VoxLock's implicit Hugging Face download:
the installer pipeline stages repository-supplied weights into the app's
models/ directory before the installer is built.
"""
from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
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
    """The executable directory for installers, the project root for editable runs."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent

    # Editable installation: src/voxlock_desktop/model_store.py -> repo root.
    module = Path(__file__).resolve()
    for candidate in module.parents:
        if (candidate / "pyproject.toml").is_file() and (candidate / "src" / "voxlock_desktop").is_dir():
            return candidate
    # Regular wheel install: no writable repo root. Explicitly document where
    # to install the model rather than silently falling back to HF cache.
    return module.parent


def local_model_directory() -> Path:
    return application_directory() / MODEL_SUBDIR


def _sha256_file(path: Path, cancelled: threading.Event | None = None) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        while part := handle.read(1024 * 1024):
            if cancelled is not None and cancelled.is_set():
                raise ModelCheckCancelled("Cancelled while checking the local model")
            sha.update(part)
    return sha.hexdigest()


def require_local_model(
    directory: Path | None = None, cancelled: threading.Event | None = None
) -> Path:
    """Check all pinned model files without network access or HF cache calls."""
    directory = Path(directory) if directory is not None else local_model_directory()

    if cancelled is not None and cancelled.is_set():
        raise ModelCheckCancelled("Cancelled before loading model")

    manifest_path = directory / MANIFEST_FILE
    if not manifest_path.is_file():
        raise LocalModelError(
            f"VoxLock model is not installed in {directory}. "
            "Install the complete release package or run "
            "'python packaging/download_model.py' from the repository root."
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise LocalModelError(f"Invalid local VoxLock model manifest: {manifest_path}") from exc

    if (
        not isinstance(manifest, dict)
        or manifest.get("repository") != MODEL_REPO
        or manifest.get("revision") != MODEL_REVISION
        or manifest.get("precision") != "int8"
    ):
        raise LocalModelError("Local model version does not match VoxLock Desktop's pinned INT8 model.")

    files = manifest.get("files")
    if not isinstance(files, dict) or set(files) != set(MODEL_FILES):
        raise LocalModelError("Local VoxLock model manifest has an incomplete file list.")

    for name in MODEL_FILES:
        entry = files.get(name)
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("size"), int)
            or isinstance(entry.get("size"), bool)
            or entry["size"] < 1
            or not isinstance(entry.get("sha256"), str)
            or not _SHA256.fullmatch(entry["sha256"])
        ):
            raise LocalModelError(f"Invalid local model manifest entry: {name}")
        path = directory / name
        if not path.is_file() or path.stat().st_size != entry["size"]:
            raise LocalModelError(
                f"Local model file is missing or incomplete: {path}. "
                "Reinstall the package or re-download its models."
            )
        if _sha256_file(path, cancelled=cancelled) != entry["sha256"]:
            raise LocalModelError(
                f"Local model checksum mismatch: {path}. "
                "Reinstall the package or re-download its models."
            )

    logger.info("Validated offline VoxLock model in %s", directory)
    return directory

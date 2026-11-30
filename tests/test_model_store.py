"""Verify repository-supplied models and packaged offline model resolution."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

from voxlock_desktop import engine, model_store


def _model_files(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "enroll.onnx").write_bytes(b"enroll" * 300)
    (directory / "chunk_int8.onnx").write_bytes(b"chunk_int8" * 200)
    (directory / "config.yaml").write_text("model: voxlock\n", encoding="utf-8")


def _make_manifest(directory: Path):
    files = {
        file: {"size": (directory / file).stat().st_size,
               "sha256": hashlib.sha256((directory / file).read_bytes()).hexdigest()}
        for file in model_store.MODEL_FILES
    }
    (directory / "manifest.json").write_text(
        json.dumps({"repository": model_store.MODEL_REPO,
                    "revision": model_store.MODEL_REVISION,
                    "precision": "int8", "files": files}),
        encoding="utf-8",
    )


def test_local_model_path_is_next_to_frozen_exe(tmp_path, monkeypatch):
    executable = tmp_path / "VoxLockDesktop.exe"
    monkeypatch.setattr(model_store.sys, "frozen", True, raising=False)
    monkeypatch.setattr(model_store.sys, "executable", str(executable))
    assert model_store.local_model_directory() == tmp_path / "models" / "voxlock-v2-int8"


def test_model_requires_manifest_and_files(tmp_path):
    with pytest.raises(model_store.LocalModelError, match="not installed"):
        model_store.require_local_model(tmp_path)
    _model_files(tmp_path)
    _make_manifest(tmp_path)
    assert model_store.require_local_model(tmp_path) == tmp_path
    (tmp_path / "chunk_int8.onnx").write_bytes(b"changed")
    with pytest.raises(model_store.LocalModelError, match="incomplete"):
        model_store.require_local_model(tmp_path)


def test_model_rejects_modified_file_of_same_size(tmp_path):
    _model_files(tmp_path)
    _make_manifest(tmp_path)
    before = (tmp_path / "enroll.onnx").read_bytes()
    (tmp_path / "enroll.onnx").write_bytes(b"x" + before[1:])
    with pytest.raises(model_store.LocalModelError, match="checksum mismatch"):
        model_store.require_local_model(tmp_path)


def test_model_rejects_unknown_revision(tmp_path):
    _model_files(tmp_path)
    _make_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["revision"] = "unknown"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(model_store.LocalModelError, match="version"):
        model_store.require_local_model(tmp_path)


def test_stage_model_script_stages_only_local_files(tmp_path):
    _model_files(tmp_path / "source")
    destination = tmp_path / "destination"
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, str(root / "packaging" / "stage_model.py"),
         "--source", str(tmp_path / "source"),
         "--dest", str(destination)],
        capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert model_store.require_local_model(destination) == destination


def test_stage_model_explains_missing_weights(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, str(root / "packaging" / "stage_model.py"),
         "--source", str(source),
         "--dest", str(tmp_path / "target")],
        capture_output=True, text=True, timeout=15,
    )
    assert result.returncode != 0
    assert "Missing required local model file" in result.stderr


def test_model_missing_does_not_invoke_hf_or_open_microphone(monkeypatch, tmp_path):
    def missing_model(**kwargs):
        raise model_store.LocalModelError("Offline model is not installed")
    monkeypatch.setattr(engine, "require_local_model", missing_model)
    monkeypatch.setattr(engine, "make_session",
                        lambda *args, **kwargs: pytest.fail("Audio capture must not start"))
    # The worker must fail promptly before the VoxLock import/init code.
    worker = engine.IsolationWorker("test_microphone", None, "profile.wav")
    errors = []
    worker.error.connect(errors.append)
    start = time.monotonic()
    worker.run()
    assert time.monotonic() - start < 1.0
    assert errors and "Offline model is not installed" in errors[0]
    assert worker.cancelled.is_set()

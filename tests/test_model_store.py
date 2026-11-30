"""Offline/local model storage and deterministic network failure tests."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

from voxlock_desktop import engine, model_download, model_store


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


def test_local_model_path_is_next_to_windows_frozen_exe(tmp_path, monkeypatch):
    executable = tmp_path / "VoxLockDesktop.exe"
    monkeypatch.delenv("VOXLOCK_MODEL_DIR", raising=False)
    monkeypatch.setattr(model_store.sys, "frozen", True, raising=False)
    monkeypatch.setattr(model_store.sys, "executable", str(executable))
    monkeypatch.setattr(model_store.platform, "system", lambda: "Windows")
    assert model_store.local_model_directory() == tmp_path / "models" / "voxlock-v2-int8"


def test_linux_deb_uses_writable_user_data_not_opt(tmp_path, monkeypatch):
    monkeypatch.delenv("VOXLOCK_MODEL_DIR", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(model_store.sys, "frozen", True, raising=False)
    monkeypatch.setattr(model_store.sys, "executable", "/opt/voxlock-desktop/VoxLockDesktop")
    monkeypatch.setattr(model_store.platform, "system", lambda: "Linux")
    assert model_store.local_model_directory() == tmp_path / "voxlock-desktop" / "models" / "voxlock-v2-int8"


def test_manual_files_work_without_manifest(tmp_path):
    with pytest.raises(model_store.LocalModelError, match="Save"):
        model_store.require_local_model(tmp_path)
    _model_files(tmp_path)
    assert model_store.require_local_model(tmp_path) == tmp_path


def test_manifest_detects_truncated_file(tmp_path):
    _model_files(tmp_path)
    _make_manifest(tmp_path)
    (tmp_path / "chunk_int8.onnx").write_bytes(b"changed")
    with pytest.raises(model_store.LocalModelError, match="incomplete"):
        model_store.require_local_model(tmp_path)


def test_manifest_rejects_modified_file_of_same_size(tmp_path):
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


def test_existing_manual_model_skips_network(tmp_path, monkeypatch):
    _model_files(tmp_path)
    monkeypatch.setattr(model_download, "_download_one", lambda *args: pytest.fail("No download expected"))
    assert model_download.download_model(tmp_path) == tmp_path


def test_model_downloader_writes_manifest(tmp_path, monkeypatch):
    def fake_download(directory, name, remote):
        path = tmp_path / name
        data = (name.encode() * 500)
        path.write_bytes(data)
        return hashlib.sha256(data).hexdigest(), len(data)
    monkeypatch.setattr(model_download, "_download_one", fake_download)
    result = model_download.download_model(tmp_path)
    assert result == tmp_path
    assert (tmp_path / "manifest.json").is_file()
    assert model_store.require_local_model(tmp_path) == tmp_path


def test_download_error_is_not_swallowed_and_has_local_path(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "local_model_directory", lambda: tmp_path)
    def missing(directory, cancelled=None):
        raise model_store.LocalModelError("no model")
    monkeypatch.setattr(engine, "require_local_model", missing)

    class FailedProcess:
        returncode = 1
        def __init__(self, argv, **kwargs):
            self.argv = argv
        def communicate(self, timeout=None):
            return "HTTP 403 blocked by network", None
        def poll(self):
            return 1
    monkeypatch.setattr(engine.subprocess, "Popen", FailedProcess)
    worker = engine.IsolationWorker("test_microphone", None, "profile.wav")
    with pytest.raises(model_store.LocalModelError, match="HTTP 403") as exc:
        worker._ensure_model()
    assert str(tmp_path) in str(exc.value)
    assert "enroll.onnx" in str(exc.value)


def test_model_download_deadline_kills_stalled_child(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "local_model_directory", lambda: tmp_path)
    monkeypatch.setattr(engine, "require_local_model",
                        lambda directory, cancelled=None: (_ for _ in ()).throw(
                            model_store.LocalModelError("missing")))
    monkeypatch.setattr(engine, "MODEL_DOWNLOAD_TIMEOUT_SECONDS", 0.02)

    processes = []
    class HungProcess:
        def __init__(self, argv, **kwargs):
            self.returncode = None
            self.killed = False
            processes.append(self)
        def communicate(self, timeout=None):
            if self.killed:
                return "", None
            time.sleep(min(timeout or .01, .02))
            raise subprocess.TimeoutExpired(cmd="download", timeout=timeout)
        def poll(self):
            return self.returncode
        def kill(self):
            self.killed = True
            self.returncode = -9
    monkeypatch.setattr(engine.subprocess, "Popen", HungProcess)
    worker = engine.IsolationWorker("test_microphone", None, None)
    with pytest.raises(model_store.LocalModelError, match="timed out") as exc:
        worker._ensure_model()
    assert str(tmp_path) in str(exc.value)
    assert processes and processes[0].killed


def test_corrupt_on_disk_model_is_refetched_instead_of_resigned(tmp_path, monkeypatch):
    _model_files(tmp_path)
    _make_manifest(tmp_path)
    original = (tmp_path / "enroll.onnx").read_bytes()
    (tmp_path / "enroll.onnx").write_bytes(b"X" + original[1:])
    requested = []

    def fake_download(directory, name, remote):
        requested.append(name)
        data = original if name == "enroll.onnx" else b"replacement" * 150
        (directory / name).write_bytes(data)
        return hashlib.sha256(data).hexdigest(), len(data)

    monkeypatch.setattr(model_download, "_download_one", fake_download)
    result = model_download.download_model(tmp_path)
    assert result == tmp_path
    assert requested == ["enroll.onnx"]
    assert (tmp_path / "enroll.onnx").read_bytes() == original
    assert model_store.require_local_model(tmp_path) == tmp_path


def test_failed_repair_keeps_previous_integrity_manifest(tmp_path, monkeypatch):
    _model_files(tmp_path)
    _make_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.json"
    original_manifest = manifest_path.read_bytes()
    (tmp_path / "chunk_int8.onnx").write_bytes(b"not-the-model")

    def fail_download(*args):
        raise TimeoutError("simulated network failure")

    monkeypatch.setattr(model_download, "_download_one", fail_download)
    with pytest.raises(TimeoutError, match="network failure"):
        model_download.download_model(tmp_path)
    assert manifest_path.read_bytes() == original_manifest


def test_downloader_removes_partial_files_after_network_timeout(tmp_path, monkeypatch):
    def timeout(*args, **kwargs):
        raise TimeoutError("socket timed out")

    monkeypatch.setattr(model_download, "urlopen", timeout)
    with pytest.raises(TimeoutError, match="socket timed out"):
        model_download._download_one(tmp_path, "enroll.onnx", "onnx/v2/enroll.onnx")
    assert list(tmp_path.iterdir()) == []


def test_downloader_spawn_failure_gives_manual_recovery_path(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "local_model_directory", lambda: tmp_path)
    monkeypatch.setattr(engine, "require_local_model",
                        lambda directory, cancelled=None: (_ for _ in ()).throw(
                            model_store.LocalModelError("missing")))

    def fail_spawn(*args, **kwargs):
        raise OSError("permission denied")

    monkeypatch.setattr(engine.subprocess, "Popen", fail_spawn)
    worker = engine.IsolationWorker("test_microphone", None, None)
    with pytest.raises(model_store.LocalModelError, match="could not start") as exc:
        worker._ensure_model()
    assert "permission denied" in str(exc.value)
    assert "enroll.onnx" in str(exc.value)
    assert str(tmp_path) in str(exc.value)


def test_stop_handles_downloader_that_exits_during_terminate():
    worker = engine.IsolationWorker("test_microphone", None, None)

    class RacingProcess:
        def poll(self):
            return None
        def terminate(self):
            raise ProcessLookupError("child already exited")

    worker._download_proc = RacingProcess()
    worker.stop()
    assert worker.cancelled.is_set()


def test_cleanup_stale_download_chunks_avoids_active_transfers(tmp_path, monkeypatch):
    old = tmp_path / ".chunk_int8.onnx.abcd.part"
    active = tmp_path / ".enroll.onnx.efgh.part"
    old.write_bytes(b"partial weights")
    active.write_bytes(b"still downloading")
    from voxlock_desktop.model_download import STALE_PART_SECONDS
    monkeypatch.setattr(model_download.time, "time",
                        lambda: old.stat().st_mtime + STALE_PART_SECONDS + 1)
    # Force the active file to have a fresh modified time.
    import os
    recent = old.stat().st_mtime + STALE_PART_SECONDS
    os.utime(active, (recent, recent))
    model_download._remove_stale_parts(tmp_path)
    assert not old.exists()
    assert active.exists()

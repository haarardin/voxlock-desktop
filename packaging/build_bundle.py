"""Build a self-contained VoxLock Desktop app directory with PyInstaller."""
from __future__ import annotations

import argparse
from pathlib import Path
import platform

from PyInstaller.__main__ import run


def main():
    parser = argparse.ArgumentParser(description="Build VoxLock Desktop binaries")
    parser.add_argument("--target", choices=("linux", "windows"), required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    command = [
        "--noconfirm",
        "--clean",
        "--onedir",
        "--name", "VoxLockDesktop",
        "--distpath", str(root / "dist"),
        "--workpath", str(root / "build" / "pyinstaller-work"),
        "--specpath", str(root / "build"),
        "--paths", str(root / "src"),
        # The VoxLock engine imports the model inside its worker thread.
        "--hidden-import", "voxlock",
        "--hidden-import", "voxlock.core",
        "--hidden-import", "onnxruntime",
        # No model downloads are supported at runtime. Reject accidental HF paths.
        "--exclude-module", "huggingface_hub",
        "--hidden-import", "sounddevice",
        # PySide6 is a meta-package; this GUI does not use embedded browsers.
        "--exclude-module", "PySide6.QtWebEngineWidgets",
        "--exclude-module", "PySide6.QtWebEngineCore",
        "--exclude-module", "PySide6.QtWebEngineQuick",
    ]
    if args.target == "windows":
        if platform.system() != "Windows":
            parser.error("Windows bundles must be built on Windows.")
        icon = root / "build" / "icons" / "voxlock.ico"
        if not icon.is_file():
            parser.error(f"Generate icon before building: {icon}")
        command.extend(["--windowed", "--icon", str(icon)])
    elif platform.system() != "Linux":
        parser.error("Linux bundles must be built on Linux.")

    command.append(str(root / "packaging" / "launcher.py"))
    run(command)


if __name__ == "__main__":
    main()

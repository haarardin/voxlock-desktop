"""Build a self-contained VoxLock Desktop app directory with PyInstaller."""
from __future__ import annotations

import argparse
from pathlib import Path
import platform
import plistlib
import subprocess

from PyInstaller.__main__ import run


def main():
    parser = argparse.ArgumentParser(description="Build VoxLock Desktop binaries")
    parser.add_argument("--target", choices=("linux", "windows", "macos"), required=True)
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
        # Our direct HTTPS downloader uses urllib, never the global HF cache SDK.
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
    elif args.target == "macos":
        if platform.system() != "Darwin":
            parser.error("macOS bundles must be built on macOS.")
        icon = root / "build" / "icons" / "voxlock.icns"
        if not icon.is_file():
            parser.error(f"Generate icon before building: {icon}")
        command.extend(["--windowed", "--icon", str(icon),
                        "--osx-bundle-identifier", "io.github.haarardin.voxlockdesktop",
                        "--target-architecture", platform.machine(),
                        "--collect-data", "certifi",
                        "--hidden-import", "PySide6.QtMultimedia"])
        # PyInstaller's Qt module hooks may omit the separate permission
        # plugin. Include only microphone permission, not camera/location.
        import PySide6
        permissions = Path(PySide6.__file__).parent / "Qt" / "plugins" / "permissions"
        plugins = list(permissions.glob("*microphone*.dylib"))
        if not plugins:
            parser.error(f"Missing Qt microphone permission plugin in {permissions}")
        for plugin in plugins:
            command.extend(["--add-binary", f"{plugin}:PySide6/Qt/plugins/permissions"])
    elif platform.system() != "Linux":
        parser.error("Linux bundles must be built on Linux.")

    command.append(str(root / "packaging" / "launcher.py"))
    run(command)
    if args.target == "macos":
        import tomllib
        bundle = root / "dist" / "VoxLockDesktop.app"
        plist = bundle / "Contents" / "Info.plist"
        metadata = plistlib.loads(plist.read_bytes())
        version = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
        metadata.update({
            "CFBundleDisplayName": "VoxLock Desktop",
            "CFBundleShortVersionString": version,
            "CFBundleVersion": version,
            "NSMicrophoneUsageDescription": "VoxLock needs microphone access to isolate your voice locally and record your voice profile.",
            "LSMinimumSystemVersion": "14.0",
            "NSHighResolutionCapable": True,
        })
        plist.write_bytes(plistlib.dumps(metadata))
        # PyInstaller signs nested binaries. Re-sign outer bundle after plist edit.
        subprocess.run(["codesign", "--force", "--sign", "-", str(bundle)], check=True)
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(bundle)], check=True)


if __name__ == "__main__":
    main()

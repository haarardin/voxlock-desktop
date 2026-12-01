#!/usr/bin/env bash
# Build the drag-to-Applications installer from the native PyInstaller bundle.
set -euo pipefail
cd "$(dirname "$0")/../.."
[[ "$(uname -s)" == Darwin ]] || { echo "macOS is required" >&2; exit 1; }
version="$(python -c 'import tomllib; print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])')"
arch="$(uname -m)"
app="dist/VoxLockDesktop.app"
test -d "$app"
codesign --verify --deep --strict "$app"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
ditto "$app" "$stage/VoxLockDesktop.app"
ln -s /Applications "$stage/Applications"
mkdir -p release
dmg="release/VoxLockDesktop-$version-macos-$arch.dmg"
hdiutil create -ov -format UDZO -volname "VoxLock Desktop" -srcfolder "$stage" "$dmg"
hdiutil verify "$dmg"
(cd release; shasum -a 256 "$(basename "$dmg")" > "SHA256SUMS-macos-$arch.txt")

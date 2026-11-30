#!/usr/bin/env bash
# Package the Linux PyInstaller onedir result as an installable Debian package.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
VERSION="$(python3 -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')"
BUNDLE="$ROOT/dist/VoxLockDesktop"
if [[ ! -x "$BUNDLE/VoxLockDesktop" ]]; then
  echo "Missing Linux bundle executable: $BUNDLE/VoxLockDesktop" >&2
  exit 1
fi

STAGING="$(mktemp -d)"
trap 'rm -rf "$STAGING"' EXIT
PREFIX="$STAGING/opt/voxlock-desktop"
mkdir -p "$PREFIX" "$STAGING/DEBIAN" "$STAGING/usr/bin" \
  "$STAGING/usr/share/applications" \
  "$STAGING/usr/share/icons/hicolor/scalable/apps"
cp -a "$BUNDLE/." "$PREFIX/"
chmod 0755 "$PREFIX/VoxLockDesktop"

cat > "$STAGING/usr/bin/voxlock-desktop" <<'LAUNCHER'
#!/bin/sh
exec /opt/voxlock-desktop/VoxLockDesktop "$@"
LAUNCHER
chmod 0755 "$STAGING/usr/bin/voxlock-desktop"

install -m 0644 "$ROOT/packaging/linux/voxlock-desktop.desktop" \
  "$STAGING/usr/share/applications/voxlock-desktop.desktop"
install -m 0644 "$ROOT/assets/icons/voxlock-desktop.svg" \
  "$STAGING/usr/share/icons/hicolor/scalable/apps/voxlock-desktop.svg"

SIZE="$(du -sk "$STAGING/opt" | cut -f1)"
cat > "$STAGING/DEBIAN/control" <<CONTROL
Package: voxlock-desktop
Version: ${VERSION}-1
Section: sound
Priority: optional
Architecture: amd64
Maintainer: VoxLock Desktop contributors
Installed-Size: ${SIZE}
Depends: pulseaudio-utils, libegl1, libgl1, libxcb-cursor0, libxkbcommon-x11-0, libxcb-icccm4, libxcb-keysyms1, libxcb-shape0
Recommends: pipewire-pulse | pulseaudio
Homepage: https://github.com/haarardin/voxlock-desktop
Description: Local target-speaker voice isolation for Linux
 VoxLock Desktop provides an isolated microphone through PipeWire or
 PulseAudio. The model runs locally on CPU; its bundled weights need no network.
CONTROL
chmod 0644 "$STAGING/DEBIAN/control"
mkdir -p "$ROOT/release"
OUT="$ROOT/release/voxlock-desktop_${VERSION}-1_amd64.deb"
dpkg-deb --root-owner-group --build "$STAGING" "$OUT"
dpkg-deb --info "$OUT"
dpkg-deb --contents "$OUT" | grep -E '(voxlock-desktop.desktop|usr/bin/voxlock-desktop|VoxLockDesktop$|voxlock-desktop.svg)'
echo "Package written: $OUT"

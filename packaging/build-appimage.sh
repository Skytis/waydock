#!/usr/bin/env bash
# Build an x86_64 AppImage for personal use.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ $(uname -m) != x86_64 ]]; then
  echo "This AppImage build needs an x86_64 Linux computer." >&2
  exit 1
fi
for tool in "${PYTHON:-python3}" curl objdump objcopy; do
  if ! command -v "$tool" >/dev/null; then
    echo "Missing $tool. See 'If you get stuck' in README.md for the packages to install." >&2
    exit 1
  fi
done

"${PYTHON:-python3}" -m venv .build-venv
. .build-venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt pyinstaller==6.22.3

rm -rf build dist AppDir
pyinstaller --noconfirm --name waydock --add-data 'packaging/waydock.png:packaging' waydock.py

mkdir -p AppDir/usr/bin
cp -r dist/waydock/* AppDir/usr/bin/
cp LICENSE AppDir/usr/bin/LICENSE

# The same icon is bundled in the executable and exposed to AppImage launchers.
cp packaging/waydock.png AppDir/waydock.png

cat > AppDir/org.waydock.Waydock.desktop <<'DESK'
[Desktop Entry]
Type=Application
Name=Waydock
Comment=Companion window for OBS Studio on Wayland
Exec=waydock
Icon=waydock
Categories=AudioVideo;
DESK

cat > AppDir/AppRun <<'RUN'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/waydock" "$@"
RUN
chmod +x AppDir/AppRun
chmod -R a+rX AppDir

if [ ! -x appimagetool ]; then
  curl --fail --location --retry 3 -o appimagetool.download https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x appimagetool.download
  mv appimagetool.download appimagetool
fi
ARCH=x86_64 ./appimagetool --appimage-extract-and-run AppDir Waydock-x86_64.AppImage
chmod +x Waydock-x86_64.AppImage
echo "Built: $(pwd)/Waydock-x86_64.AppImage"
echo "Start Waydock with ./Waydock-x86_64.AppImage"

#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="1.0.0"
PKG_NAME="crowpack"
OUT_DEB="${ROOT_DIR}/dist/${PKG_NAME}_${VERSION}_all.deb"

STAGE="$(mktemp -d)"
chmod 755 "${STAGE}"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p \
  "${STAGE}/DEBIAN" \
  "${STAGE}/usr/lib/crowpack" \
  "${STAGE}/usr/bin" \
  "${STAGE}/usr/share/applications" \
  "${ROOT_DIR}/dist"

cp "${ROOT_DIR}/crowpack/"*.py "${STAGE}/usr/lib/crowpack/"
chmod 644 "${STAGE}/usr/lib/crowpack/"*.py
chmod 755 "${STAGE}/usr/lib/crowpack/crowpack.py"

cat > "${STAGE}/usr/bin/crowpack" <<'EOF'
#!/bin/sh
exec python3 /usr/lib/crowpack/crowpack.py "$@"
EOF
chmod 755 "${STAGE}/usr/bin/crowpack"

cat > "${STAGE}/usr/share/applications/crowpack.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=CrowPack E-Reader Packer
Comment=Pack EPUB/PDF/TXT books, Picture Mode images, and xkcd comics for CrowPanel 4.2"
Exec=/usr/bin/crowpack
Terminal=false
Categories=Utility;Office;
EOF
chmod 644 "${STAGE}/usr/share/applications/crowpack.desktop"

cat > "${STAGE}/DEBIAN/control" <<EOF
Package: ${PKG_NAME}
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: all
Depends: python3 (>= 3.10), python3-tk, python3-pil, python3-pil.imagetk, poppler-utils, fonts-dejavu-core
Maintainer: Tethtibis <https://github.com/Tethtibis/crowpanel-ereader>
Description: Companion packer for CrowPanel 4.2" Radio-Silent E-Reader
 Zero-Pip Linux GUI and CLI tool to pre-bake condensed bitmap fonts,
 reflow EPUB/PDF/TXT books with Atkinson-dithered illustrations,
 batch-convert 400x300 1-bit Picture Mode images, and download xkcd comics.
EOF

dpkg-deb --build --root-owner-group "${STAGE}" "${OUT_DEB}"
echo "Built: ${OUT_DEB}"
dpkg-deb -I "${OUT_DEB}"
dpkg-deb -c "${OUT_DEB}"

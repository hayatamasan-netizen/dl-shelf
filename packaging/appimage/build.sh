#!/usr/bin/env bash
# DL Shelf の AppImage を作る（x86_64 の Linux 用）。
# 使い方: VERSION=0.1.0 packaging/appimage/build.sh     → dist/DL_Shelf-0.1.0-x86_64.AppImage
# 同梱するもの: Python 3.12（python-build-standalone）、PyQt6 と Web 部品、SDL2（コントローラ用）、7-Zip。Bottles は同梱しない。
# 部品の URL と SHA-256 は下の固定値だけ。一致しなければ何も作らずに止まる。
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
HERE="$ROOT/packaging/appimage"
VERSION="${VERSION:-dev}"
WORK="${WORK:-$ROOT/build/appimage}"
OUT="${OUT:-$ROOT/dist}"

PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/20261215/cpython-3.12.16%2B20261215-x86_64-unknown-linux-gnu-install_only.tar.gz"
PY_SHA="bcf13b51a5db1de95ae4e72498c0d46f14dd79a7fee55b58cb7f4166687b9093"
SZ_URL="https://github.com/ip7z/7zip/releases/download/26.06/7z2606-linux-x64.tar.xz"
SZ_SHA="2b539cf067b2ad48e1baa5093dbaa8818b73542d1222a0ffde9dc5f2922ea62e"
FONT_COMMIT="f8d157532fbfaeda587e826d4cd5b21a49186f7c"   # notofonts/noto-cjk（SIL OFL 1.1）
FONT_URL="https://raw.githubusercontent.com/notofonts/noto-cjk/$FONT_COMMIT/Sans/Variable/TTF/Subset/NotoSansJP-VF.ttf"
FONT_SHA="f4b373b226668ee33a6e54b02823dcd2d1209f17159f777421ae8c2275160369"
OFL_URL="https://raw.githubusercontent.com/notofonts/noto-cjk/$FONT_COMMIT/Sans/LICENSE"
OFL_SHA="6a73f9541c2de74158c0e7cf6b0a58ef774f5a780bf191f2d7ec9cc53efe2bf2"
TOOL_URL="https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage"
TOOL_SHA="ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0"

fetch() {  # fetch URL SHA256 DEST
  [ -f "$3" ] || curl -fsSL --retry 3 -o "$3" "$1"
  echo "$2  $3" | sha256sum -c - >/dev/null || { echo "SHA-256 が一致しません: $3" >&2; rm -f "$3"; exit 1; }
}

APPDIR="$WORK/AppDir"
rm -rf "$APPDIR" "$WORK/7z"
mkdir -p "$WORK/dl" "$WORK/7z" "$APPDIR/usr/bin" "$APPDIR/usr/share/dl-shelf" "$OUT"

echo "== 部品を取得（ハッシュ検証つき）"
fetch "$PY_URL"   "$PY_SHA"   "$WORK/dl/python.tar.gz"
fetch "$SZ_URL"   "$SZ_SHA"   "$WORK/dl/7z.tar.xz"
fetch "$FONT_URL" "$FONT_SHA" "$WORK/dl/NotoSansJP-VF.ttf"
fetch "$OFL_URL"  "$OFL_SHA"  "$WORK/dl/NotoSansJP-OFL.txt"
fetch "$TOOL_URL" "$TOOL_SHA" "$WORK/dl/appimagetool"
chmod +x "$WORK/dl/appimagetool"

echo "== Python を展開して、PyQt6 を入れる（版は requirements.txt で固定）"
tar -xzf "$WORK/dl/python.tar.gz" -C "$APPDIR/usr"          # → usr/python/
PY="$APPDIR/usr/python/bin/python3"
"$PY" -m pip install --no-cache-dir --disable-pip-version-check --only-binary=:all: -r "$HERE/requirements.txt"
rm -rf "$APPDIR/usr/python/lib/python3.12/test" "$APPDIR/usr/python/lib/python3.12/idlelib" "$APPDIR/usr/python/lib/python3.12/turtledemo"
find "$APPDIR/usr/python" -name __pycache__ -type d -prune -exec rm -rf {} +

echo "== 7-Zip"
tar -xJf "$WORK/dl/7z.tar.xz" -C "$WORK/7z" 7zz
install -m 755 "$WORK/7z/7zz" "$APPDIR/usr/bin/7zz"
ln -s 7zz "$APPDIR/usr/bin/7z"

echo "== 日本語フォント（Noto Sans JP。ボトル作成時に自動で入れる）"
mkdir -p "$APPDIR/usr/share/dl-shelf/fonts"
install -m 644 "$WORK/dl/NotoSansJP-VF.ttf" "$APPDIR/usr/share/dl-shelf/fonts/NotoSansJP-VF.ttf"
install -m 644 "$WORK/dl/NotoSansJP-OFL.txt" "$APPDIR/usr/share/dl-shelf/fonts/OFL.txt"

echo "== アプリ本体"
install -m 644 "$ROOT/shelf.py" "$ROOT/shelf_core.py" "$ROOT/umu_runtime.py" "$ROOT/gamepad.py" "$ROOT/padmap.py" "$ROOT/winicon.py" "$ROOT/x11util.py" "$ROOT/addons.py" "$ROOT/vulkan.py" "$APPDIR/usr/share/dl-shelf/"
mkdir -p "$APPDIR/usr/share/dl-shelf/padprofiles"
install -m 644 "$ROOT"/padprofiles/*.amgp "$APPDIR/usr/share/dl-shelf/padprofiles/"   # コントローラの割り当てのひな形
echo "$VERSION" > "$APPDIR/usr/share/dl-shelf/VERSION"
install -m 755 "$HERE/AppRun" "$APPDIR/AppRun"
install -m 644 "$HERE/dl-shelf.desktop" "$APPDIR/dl-shelf.desktop"
install -m 644 "$HERE/dl-shelf.png" "$APPDIR/dl-shelf.png"
install -m 644 "$HERE/dl-shelf.png" "$APPDIR/usr/share/dl-shelf/dl-shelf.png"   # ウィンドウのアイコン（shelf.py が読む）
for sz in 16 24 32 48 64 128 256 512; do
  mkdir -p "$APPDIR/usr/share/icons/hicolor/${sz}x${sz}/apps"
  install -m 644 "$HERE/icons/dl-shelf-$sz.png" "$APPDIR/usr/share/icons/hicolor/${sz}x${sz}/apps/dl-shelf.png"
done
mkdir -p "$APPDIR/usr/share/icons/hicolor/scalable/apps"
install -m 644 "$HERE/dl-shelf.svg" "$APPDIR/usr/share/icons/hicolor/scalable/apps/dl-shelf.svg"

echo "== AppImage にまとめる"
FILE="$OUT/DL_Shelf-$VERSION-x86_64.AppImage"
ARCH=x86_64 "$WORK/dl/appimagetool" --appimage-extract-and-run --no-appstream "$APPDIR" "$FILE"
ls -la "$FILE"

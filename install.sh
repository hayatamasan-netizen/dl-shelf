#!/bin/sh
# DL Shelf のインストーラ（1行で入れる用）。
#   curl -fsSL https://raw.githubusercontent.com/hayatamasan-netizen/dl-shelf/main/install.sh | sh
# することは3つだけ:
#   1. 最新の Release から AppImage と SHA256SUMS を落とす（GitHub だけ）
#   2. SHA-256 を確かめて、実行許可をつけ、~/Applications に置く
#   3. アプリのメニューに登録する（~/.local/share/applications に .desktop とアイコン）
# 管理者権限は使いません。消すときは、README の「アンインストール」を見てください。
# 環境変数: DLSHELF_REPO（所有者/名前。既定は下）, DLSHELF_INSTALL_DIR（置き場。既定 ~/Applications）, DLSHELF_VERSION（版。既定は最新。例 0.1.2）
set -eu

REPO="${DLSHELF_REPO:-hayatamasan-netizen/dl-shelf}"
DIR="${DLSHELF_INSTALL_DIR:-$HOME/Applications}"
VER="${DLSHELF_VERSION:-}"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICONS="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps"

say() { printf '%s\n' "$*"; }
die() { printf 'エラー / Error: %s\n' "$*" >&2; exit 1; }

[ "$(uname -m)" = x86_64 ] || die "x86_64 の Linux 用です / x86_64 Linux only"
command -v curl >/dev/null 2>&1 || die "curl が要ります / curl is required"
command -v sha256sum >/dev/null 2>&1 || die "sha256sum が要ります / sha256sum is required"

API="https://api.github.com/repos/$REPO/releases/latest"
[ -n "$VER" ] && API="https://api.github.com/repos/$REPO/releases/tags/v${VER#v}"
say "Release を調べています… / Looking up the release…"
JSON="$(curl -fsSL -H 'Accept: application/vnd.github+json' "$API")" || die "Release を取得できませんでした / could not fetch the release ($API)"
urls() { printf '%s' "$JSON" | grep -o '"browser_download_url": *"[^"]*"' | sed 's/.*: *"//; s/"$//'; }
APP_URL="$(urls | grep -E '/DL_Shelf-[^/]*-x86_64\.AppImage$' | head -n1 || true)"
SUM_URL="$(urls | grep -E '/SHA256SUMS$' | head -n1 || true)"
[ -n "$APP_URL" ] && [ -n "$SUM_URL" ] || die "AppImage か SHA256SUMS が見つかりません / AppImage or SHA256SUMS not found"
case "$APP_URL$SUM_URL" in https://github.com/*https://github.com/*) ;; *) die "GitHub 以外の URL は使いません / refusing non-GitHub URL";; esac

NAME="$(basename "$APP_URL")"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT INT TERM
say "ダウンロード中: $NAME（約250MB）/ Downloading…"
curl -fL --progress-bar -o "$TMP/$NAME" "$APP_URL" || die "ダウンロードに失敗しました / download failed"
curl -fsSL -o "$TMP/SHA256SUMS" "$SUM_URL" || die "SHA256SUMS を取得できませんでした / could not fetch SHA256SUMS"
WANT="$(grep -F "  $NAME" "$TMP/SHA256SUMS" | head -n1 | cut -d' ' -f1)"
[ -n "$WANT" ] || WANT="$(grep -F "$NAME" "$TMP/SHA256SUMS" | head -n1 | cut -d' ' -f1)"
GOT="$(sha256sum "$TMP/$NAME" | cut -d' ' -f1)"
[ -n "$WANT" ] && [ "$WANT" = "$GOT" ] || die "SHA-256 が一致しません。入れ替えません / checksum mismatch, not installing"
say "SHA-256 を確認しました / checksum OK"

mkdir -p "$DIR" "$APPS" "$ICONS"
chmod +x "$TMP/$NAME"
DEST="$DIR/DL_Shelf.AppImage"
[ -e "$DEST" ] && mv -f "$DEST" "$DEST.prev"
mv -f "$TMP/$NAME" "$DEST"

# アイコン（AppImage の中から取り出す。FUSE は要らない）
( cd "$TMP" && "$DEST" --appimage-extract dl-shelf.png >/dev/null 2>&1 && cp -f squashfs-root/dl-shelf.png "$ICONS/dl-shelf.png" ) || say "（アイコンは取り出せませんでしたが、動きます）"

# FUSE（AppImage を 1 つのファイルのまま開く仕組み）。無い環境では、毎回いったん展開して動かす指定にする（起動は少し遅くなります）
EXEC="\"$DEST\""
LDC="$(command -v ldconfig 2>/dev/null || echo /sbin/ldconfig)"
if [ ! -e /dev/fuse ] || ! { "$LDC" -p 2>/dev/null | grep -q 'libfuse\.so\.2'; }; then
  EXEC="env APPIMAGE_EXTRACT_AND_RUN=1 \"$DEST\""
  say "FUSE（libfuse2）が見つかりません。メニューからの起動は、毎回展開する方式にしました（少し遅くなります）。"
  say "FUSE not found: the menu entry runs the AppImage in extract-and-run mode (a bit slower). To start it by hand: $DEST --appimage-extract-and-run"
  say "速くするには libfuse2 を入れてください（Ubuntu 22.04 以降は libfuse2t64 / Fedora は fuse-libs）。"
fi

cat > "$APPS/dl-shelf.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=DL Shelf
Comment=DLsite向けの非公式ツール / Unofficial tool for DLsite
Exec=$EXEC
Icon=$ICONS/dl-shelf.png
Terminal=false
Categories=Game;
DESK
chmod +x "$APPS/dl-shelf.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS" >/dev/null 2>&1 || true

say ""
say "入れました / Installed: $DEST"
say "アプリのメニューの「DL Shelf」から起動できます。/ Start it from your app menu (DL Shelf)."
say "最初の起動で、作品の置き場の選択と、必要なものの確認が出ます。/ A first-run guide will follow."
say "ゲームの実行環境は最初の起動時に自動でダウンロードされます（約1GB）/ The game runtime is downloaded automatically on first launch (about 1 GB)."

#!/bin/bash
# DL Shelf を起動する。日本語入力（fcitx）を使う場合は、下の行の先頭の # を外す。
# export GTK_IM_MODULE=fcitx QT_IM_MODULE=fcitx XMODIFIERS=@im=fcitx
export LANG="${LANG:-ja_JP.UTF-8}"
export QTWEBENGINE_CHROMIUM_FLAGS="--disable-features=OverlayScrollbar"
exec python3 "$(dirname "$(readlink -f "$0")")/shelf.py" "$@"

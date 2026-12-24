"""X11 の窓を、外部コマンド（xdotool）なしで探す・下げる・手前へ出す。libX11 を ctypes で直接呼ぶ。
X11 以外・libX11 が無い環境では、何もせず空・False を返す（AntiMicroX の設定画面を前へ出すのに使う）。"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import threading

_lock = threading.Lock()
_x = None
_dpy = None


class _Attr(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int), ("height", ctypes.c_int),
                ("border_width", ctypes.c_int), ("depth", ctypes.c_int), ("visual", ctypes.c_void_p), ("root", ctypes.c_ulong),
                ("klass", ctypes.c_int), ("bit_gravity", ctypes.c_int), ("win_gravity", ctypes.c_int),
                ("backing_store", ctypes.c_int), ("backing_planes", ctypes.c_ulong), ("backing_pixel", ctypes.c_ulong),
                ("save_under", ctypes.c_int), ("colormap", ctypes.c_ulong), ("map_installed", ctypes.c_int),
                ("map_state", ctypes.c_int), ("all_event_masks", ctypes.c_long), ("your_event_mask", ctypes.c_long),
                ("do_not_propagate_mask", ctypes.c_long), ("override_redirect", ctypes.c_int), ("screen", ctypes.c_void_p)]


class _ClientMessage(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int), ("display", ctypes.c_void_p),
                ("window", ctypes.c_ulong), ("message_type", ctypes.c_ulong), ("format", ctypes.c_int), ("data", ctypes.c_long * 5)]


def _open():
    """接続を 1 つだけ開く。使えなければ False。"""
    global _x, _dpy
    if _dpy:
        return True
    if not os.environ.get("DISPLAY"):
        return False
    name = ctypes.util.find_library("X11")
    if not name:
        return False
    try:
        x = ctypes.CDLL(name)
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x.XInternAtom.restype = ctypes.c_ulong
        x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x.XQueryTree.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
                                 ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)), ctypes.POINTER(ctypes.c_uint)]
        x.XFree.argtypes = [ctypes.c_void_p]
        x.XGetWindowProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long, ctypes.c_int,
                                         ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
                                         ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
                                         ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte))]
        x.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_Attr)]
        x.XLowerWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x.XRaiseWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]
        x.XFlush.argtypes = [ctypes.c_void_p]
        d = x.XOpenDisplay(None)
        if not d:
            return False
        _x, _dpy = x, d
        return True
    except (OSError, AttributeError):
        return False


def _name(win: int) -> str:
    x, d = _x, _dpy
    for prop, typ in ((b"_NET_WM_NAME", b"UTF8_STRING"), (b"WM_NAME", b"STRING")):
        t, fmt, n, rest = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong()
        data = ctypes.POINTER(ctypes.c_ubyte)()
        r = x.XGetWindowProperty(d, win, x.XInternAtom(d, prop, 0), 0, 256, 0, 0, ctypes.byref(t), ctypes.byref(fmt),
                                 ctypes.byref(n), ctypes.byref(rest), ctypes.byref(data))
        if r == 0 and data and n.value:
            s = bytes(data[: n.value * (fmt.value // 8)]).decode("utf-8", "replace")
            x.XFree(data)
            return s
        if data:
            x.XFree(data)
    return ""


def _all_windows(win: int, out: list) -> None:
    x, d = _x, _dpy
    root, parent = ctypes.c_ulong(), ctypes.c_ulong()
    kids = ctypes.POINTER(ctypes.c_ulong)()
    n = ctypes.c_uint()
    if not x.XQueryTree(d, win, ctypes.byref(root), ctypes.byref(parent), ctypes.byref(kids), ctypes.byref(n)):
        return
    lst = [kids[i] for i in range(n.value)]
    if kids:
        x.XFree(kids)
    for k in lst:
        out.append(k)
        _all_windows(k, out)


def find_windows(name: str, viewable_only: bool = True) -> list[int]:
    """名前が name と完全に同じ窓の id（1x1 の補助窓などを除くため、画面に出ているものだけ）。"""
    with _lock:
        if not _open():
            return []
        wins: list = []
        try:
            _all_windows(_x.XDefaultRootWindow(_dpy), wins)
            res = []
            for w in wins:
                if _name(w) != name:
                    continue
                a = _Attr()
                if viewable_only and (not _x.XGetWindowAttributes(_dpy, w, ctypes.byref(a)) or a.map_state != 2 or a.width < 50):
                    continue
                res.append(w)
            return res
        except Exception:  # noqa: BLE001
            return []


def available() -> bool:
    with _lock:
        return _open()


def lower(win: int) -> None:
    with _lock:
        if _open():
            _x.XLowerWindow(_dpy, win)
            _x.XFlush(_dpy)


def _prop_ids(win: int, prop: bytes) -> list[int]:
    x, d = _x, _dpy
    t, fmt, n, rest = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong()
    data = ctypes.POINTER(ctypes.c_ubyte)()
    r = x.XGetWindowProperty(d, win, x.XInternAtom(d, prop, 0), 0, 4096, 0, 0, ctypes.byref(t), ctypes.byref(fmt),
                             ctypes.byref(n), ctypes.byref(rest), ctypes.byref(data))
    out: list[int] = []
    if r == 0 and data and fmt.value == 32:
        arr = ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))
        out = [arr[i] for i in range(n.value)]
    if data:
        x.XFree(data)
    return out


def hand_focus_away(own: list[int]) -> None:
    """own の窓に入力の注目が残っていたら、いちばん手前の「ほかの見えている窓」（たいていゲーム）へ移す。
    下げた AntiMicroX が注目を持ったままだと、ゲームがキーを受け取れないため。"""
    with _lock:
        if not _open() or not own:
            return
        x, d = _x, _dpy
        root = x.XDefaultRootWindow(d)
        act = _prop_ids(root, b"_NET_ACTIVE_WINDOW")
        if not act or act[0] not in own:
            return
        for w in reversed(_prop_ids(root, b"_NET_CLIENT_LIST_STACKING")):
            a = _Attr()
            if w in own or not x.XGetWindowAttributes(d, w, ctypes.byref(a)) or a.map_state != 2 or a.width < 200:
                continue
            if _name(w).startswith("DL Shelf"):  # Shelf 自身ではなく、ゲームへ移したい
                continue
            kinds = _prop_ids(w, b"_NET_WM_WINDOW_TYPE")  # パネルやデスクトップは除く（種類が無い・NORMAL だけ）
            if kinds and x.XInternAtom(d, b"_NET_WM_WINDOW_TYPE_NORMAL", 0) != kinds[0]:  # 先頭が望ましい種類
                continue
            ev = _ClientMessage()
            ev.type, ev.send_event, ev.display, ev.window = 33, 1, d, w
            ev.message_type = x.XInternAtom(d, b"_NET_ACTIVE_WINDOW", 0)
            ev.format = 32
            ev.data[0] = 2
            x.XSendEvent(d, root, 0, (1 << 20) | (1 << 19), ctypes.byref(ev))
            x.XFlush(d)
            return


def raise_and_activate(win: int) -> bool:
    """窓を出して手前へ。ウィンドウマネージャへ「この窓を有効に」と頼む（_NET_ACTIVE_WINDOW）。"""
    with _lock:
        if not _open():
            return False
        x, d = _x, _dpy
        x.XMapWindow(d, win)
        x.XRaiseWindow(d, win)
        ev = _ClientMessage()
        ev.type, ev.send_event, ev.display, ev.window = 33, 1, d, win  # 33 = ClientMessage
        ev.message_type = x.XInternAtom(d, b"_NET_ACTIVE_WINDOW", 0)
        ev.format = 32
        ev.data[0] = 2  # 2 = 操作した人から（pager 相当）
        x.XSendEvent(d, x.XDefaultRootWindow(d), 0, (1 << 20) | (1 << 19), ctypes.byref(ev))  # SubstructureRedirect | SubstructureNotify
        x.XFlush(d)
        return True

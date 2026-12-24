"""X11 のウィンドウに、アイコンそのものを持たせる（_NET_WM_ICON）。
この環境の Qt は setWindowIcon だけでは _NET_WM_ICON を付けない。.desktop が無いと、窓にもタスクバーにもアイコンが出なくなる。
libX11 を ctypes で直接呼ぶ。X11 以外・libX11 が無いときは、何もしない。"""
from __future__ import annotations

import ctypes
import ctypes.util

from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtGui import QGuiApplication, QImage
from PyQt6.QtWidgets import QWidget

SIZES = (16, 32, 48, 64, 128, 256)


def _data(png: str) -> list[int] | None:
    src = QImage(png)
    if src.isNull():
        return None
    out: list[int] = []
    for s in SIZES:
        img = src.scaled(s, s, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        img = img.convertToFormat(QImage.Format.Format_ARGB32)
        out += [img.width(), img.height()]
        for y in range(img.height()):
            for x in range(img.width()):
                out.append(img.pixel(x, y) & 0xFFFFFFFF)  # ARGB（_NET_WM_ICON の並びと同じ）
    return out


class _Setter(QObject):
    """表示される最上位の窓に、順にアイコンを付ける。"""

    def __init__(self, png: str) -> None:
        super().__init__()
        self.ok = False
        self.x = None
        self.dpy = None
        name = ctypes.util.find_library("X11")
        data = _data(png)
        if not name or not data:
            return
        try:
            x = ctypes.CDLL(name)
            x.XOpenDisplay.restype = ctypes.c_void_p
            x.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x.XInternAtom.restype = ctypes.c_ulong
            x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
            x.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_int,
                                          ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
            x.XFlush.argtypes = [ctypes.c_void_p]
            dpy = x.XOpenDisplay(None)
            if not dpy:
                return
            self.x, self.dpy = x, dpy
            self.net_icon = x.XInternAtom(dpy, b"_NET_WM_ICON", 0)
            self.cardinal = x.XInternAtom(dpy, b"CARDINAL", 0)
            self.arr = (ctypes.c_ulong * len(data))(*data)  # format 32 は C の long の並びで渡す
            self.n = len(data)
            self.ok = True
        except (OSError, AttributeError):
            self.ok = False

    def eventFilter(self, obj, ev):  # noqa: N802
        if self.ok and ev.type() == QEvent.Type.Show and isinstance(obj, QWidget) and obj.isWindow():
            try:
                self.x.XChangeProperty(self.dpy, int(obj.winId()), self.net_icon, self.cardinal, 32, 0, self.arr, self.n)  # 0 = PropModeReplace
                self.x.XFlush(self.dpy)
            except Exception:  # noqa: BLE001  アイコンのために、アプリを止めない
                pass
        return False


_keep: list = []


def install(app, png: str) -> bool:
    """X11（xcb）のときだけ、すべての最上位の窓にアイコンを付ける仕組みを入れる。入ったら True。"""
    if QGuiApplication.platformName() != "xcb":
        return False
    s = _Setter(png)
    if not s.ok:
        return False
    app.installEventFilter(s)
    _keep.append(s)
    return True

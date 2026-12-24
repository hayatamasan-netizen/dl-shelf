"""コントローラ（ゲームパッド）の入力を、Shelf の操作に変える。SDL2 を使う（Qt6 にはゲームパッドの機能が無いため）。
SDL2 が読み込めない・コントローラが無い環境では、何も起きない（Shelf は今までどおり動く）。
このファイルは画面を持たない。ボタンを「上下左右・決定・戻る」の名前に直して、コールバックへ渡すだけ。"""
from __future__ import annotations

import ctypes
import os
from typing import Callable

AXIS_ON = 16000      # スティックを「倒した」とみなす値（最大 32767）
REPEAT_FIRST = 0.40  # 押しっぱなしの、最初のくり返しまでの秒数
REPEAT_NEXT = 0.12   # 2回目以降の間隔
CONFIG_HOLD = 1.2    # SELECT と START を同時に押し続けて「割り当ての設定画面」を呼ぶまでの秒数


class Gamepad:
    """poll() を 60Hz ほどで呼ぶと、コールバック on_action(名前) が呼ばれる。名前: up down left right accept back config.
    config は、SELECT+START の長押し（ゲーム中でも、Shelf が裏にいても届く）。"""

    def __init__(self, on_action: Callable[[str], None]) -> None:
        self.on_action = on_action
        self.ok = False
        self.sdl = None
        self.pads: dict[int, object] = {}   # instance id → SDL_GameController*
        self.held: dict[str, float] = {}    # 方向 → 次にくり返す時刻
        self.axis_dir: dict[tuple[int, int], str | None] = {}
        self.combo_since: float | None = None  # SELECT と START が両方押された時刻
        self.combo_done = False
        self.down: set[int] = set()  # いま押されているボタン
        os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")  # 自前の窓を持たないので、これが無いと入力が来ない
        try:
            import sdl2  # 同梱の pysdl2（AppImage 以外では、無ければ使わない）
            self.sdl = sdl2
            if sdl2.SDL_Init(sdl2.SDL_INIT_GAMECONTROLLER | sdl2.SDL_INIT_EVENTS) != 0:
                return
            self.ok = True
            for i in range(sdl2.SDL_NumJoysticks()):
                self._open(i)
        except Exception:  # noqa: BLE001  ライブラリが無い・読めない等。黙って無効にする
            self.ok = False

    def _open(self, index: int) -> None:
        s = self.sdl
        if not s.SDL_IsGameController(index):
            return
        pad = s.SDL_GameControllerOpen(index)
        if pad:
            jid = s.SDL_JoystickInstanceID(s.SDL_GameControllerGetJoystick(pad))
            self.pads[jid] = pad

    def close(self) -> None:
        if not self.ok:
            return
        for pad in self.pads.values():
            self.sdl.SDL_GameControllerClose(pad)
        self.pads.clear()
        self.sdl.SDL_Quit()
        self.ok = False

    def _fire(self, name: str, now: float) -> None:
        if name in ("up", "down", "left", "right"):
            self.held[name] = now + REPEAT_FIRST
        self.on_action(name)

    def _release(self, name: str) -> None:
        self.held.pop(name, None)

    def poll(self, now: float) -> None:
        if not self.ok:
            return
        s = self.sdl
        ev = s.SDL_Event()
        btn = {s.SDL_CONTROLLER_BUTTON_DPAD_UP: "up", s.SDL_CONTROLLER_BUTTON_DPAD_DOWN: "down",
               s.SDL_CONTROLLER_BUTTON_DPAD_LEFT: "left", s.SDL_CONTROLLER_BUTTON_DPAD_RIGHT: "right",
               s.SDL_CONTROLLER_BUTTON_A: "accept", s.SDL_CONTROLLER_BUTTON_START: "accept",
               s.SDL_CONTROLLER_BUTTON_B: "back"}
        while s.SDL_PollEvent(ctypes.byref(ev)):
            t = ev.type
            if t == s.SDL_CONTROLLERDEVICEADDED:
                self._open(ev.cdevice.which)
            elif t == s.SDL_CONTROLLERDEVICEREMOVED:
                pad = self.pads.pop(ev.cdevice.which, None)
                if pad:
                    s.SDL_GameControllerClose(pad)
                self.held.clear()
            elif t == s.SDL_CONTROLLERBUTTONDOWN:
                self.down.add(ev.cbutton.button)
                name = btn.get(ev.cbutton.button)
                if ev.cbutton.button == s.SDL_CONTROLLER_BUTTON_START and s.SDL_CONTROLLER_BUTTON_BACK in self.down:
                    name = None  # SELECT を押しながらの START は「決定」にしない（設定画面を呼ぶ操作）
                if name:
                    self._fire(name, now)
            elif t == s.SDL_CONTROLLERBUTTONUP:
                self.down.discard(ev.cbutton.button)
                name = btn.get(ev.cbutton.button)
                if name:
                    self._release(name)
            elif t == s.SDL_CONTROLLERAXISMOTION:
                self._axis(ev.caxis.which, ev.caxis.axis, ev.caxis.value, now)
        both = {s.SDL_CONTROLLER_BUTTON_BACK, s.SDL_CONTROLLER_BUTTON_START} <= self.down
        if not both:
            self.combo_since, self.combo_done = None, False
        elif self.combo_since is None:
            self.combo_since = now
        elif not self.combo_done and now - self.combo_since >= CONFIG_HOLD:
            self.combo_done = True  # 押しっぱなしでも 1 回だけ
            self.on_action("config")
        for name, due in list(self.held.items()):  # 押しっぱなしのくり返し
            if now >= due:
                self.held[name] = now + REPEAT_NEXT
                self.on_action(name)

    def _axis(self, jid: int, axis: int, value: int, now: float) -> None:
        s = self.sdl
        if axis == s.SDL_CONTROLLER_AXIS_LEFTX:
            new = "right" if value > AXIS_ON else "left" if value < -AXIS_ON else None
        elif axis == s.SDL_CONTROLLER_AXIS_LEFTY:
            new = "down" if value > AXIS_ON else "up" if value < -AXIS_ON else None
        else:
            return
        old = self.axis_dir.get((jid, axis))
        if new == old:
            return
        self.axis_dir[(jid, axis)] = new
        if old:
            self._release(old)
        if new:
            self._fire(new, now)

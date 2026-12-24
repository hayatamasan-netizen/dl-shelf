"""作品ごとの「ボタン → キー」割り当て。AntiMicroX（別のソフト）に任せる。画面を持たない部分。
キーしか受け付けない作品（ツクール系など）を、コントローラで遊べるようにするための仕組み。
- 割り当ては AntiMicroX のプロファイル（.amgp）で持つ。ツクール系は共通のひな形を 1 つ使い回す。
- 作品を起動すると、その割り当てで AntiMicroX が立ち上がり、作品が終わると止まる。
- 作品専用の割り当ては、ひな形のコピーから始める。"""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

MODES = (("auto", "自動（ツクール系ならひな形）"), ("none", "使わない"), ("rpgmaker", "ツクール系のひな形"), ("own", "この作品専用"))
TEMPLATES = {"rpgmaker": "rpgmaker.amgp"}


def pad_dir(home: Path) -> Path:
    return Path(home) / ".config" / "dl-shelf" / "pad"


def find_antimicrox(cfg: dict, home: Path) -> list[str] | None:
    """AntiMicroX の起動コマンド。設定 antimicrox > ~/Applications の AppImage > PATH の antimicrox。"""
    p = cfg.get("antimicrox")
    if p and Path(p).expanduser().is_file():
        return [str(Path(p).expanduser())]
    apps = sorted(glob.glob(str(Path(home) / "Applications" / "AntiMicroX*.AppImage")))
    if apps:
        return [apps[-1]]
    w = shutil.which("antimicrox")
    return [w] if w else None


def is_rpgmaker(work_dir: Path) -> bool:
    """ツクール MV/MZ（js/ に rpg_core.js か rmmz_core.js がある）。VX Ace 以前は Game.exe + RGSS*.dll。"""
    d = Path(work_dir)
    for base in [d, *[c for c in d.iterdir() if c.is_dir()]] if d.is_dir() else []:
        try:
            if any((base / "js" / n).exists() for n in ("rpg_core.js", "rmmz_core.js")) or (base / "www" / "js" / "rpg_core.js").exists():
                return True
            if (base / "Game.exe").exists() and glob.glob(str(base / "RGSS*.dll")):
                return True
        except OSError:
            continue
    return False


def effective_mode(mode: str | None, work_dir: Path) -> str:
    m = mode or "auto"
    if m == "auto":
        return "rpgmaker" if is_rpgmaker(work_dir) else "none"
    return m if m in ("none", "rpgmaker", "own") else "none"


def template_path(name: str, app_dir: Path, home: Path) -> Path | None:
    """ひな形の場所。利用者が直したもの（~/.config/dl-shelf/pad/templates）を優先し、無ければ同梱品を写す。"""
    fn = TEMPLATES.get(name)
    if not fn:
        return None
    user = pad_dir(home) / "templates" / fn
    if not user.exists():
        src = Path(app_dir) / "padprofiles" / fn
        if not src.exists():
            return None
        user.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, user)
    return user


def own_path(key: str, home: Path) -> Path:
    return pad_dir(home) / "works" / (re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", key).strip(" .") + ".amgp")


def profile_for(it: dict, app_dir: Path, home: Path) -> Path | None:
    """この作品を起動するときに使う割り当てファイル。使わないなら None。"""
    m = effective_mode(it.get("pad"), it["dir"])
    if m == "none":
        return None
    if m == "rpgmaker":
        return template_path("rpgmaker", app_dir, home)
    p = own_path(it["key"], home)
    if not p.exists():  # 専用は、ひな形のコピーから始める
        t = template_path("rpgmaker", app_dir, home)
        if t is None:
            return None
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(t, p)
    return p


def _own_amx_pids() -> list[int]:
    """今動いている antimicrox の pid（AppImage の中身も含む）。"""
    out = []
    for e in Path("/proc").iterdir():
        if not e.name.isdigit():
            continue
        try:
            exe = os.readlink(e / "exe")
        except OSError:
            continue
        if os.path.basename(exe) == "antimicrox":
            out.append(int(e.name))
    return out


class AntiMicroX:
    """AntiMicroX の起動・割り当ての切り替え・設定画面を前へ出す・停止。自分が起動したものだけを止める。"""

    def __init__(self, cmd: list[str], env: dict | None = None) -> None:
        self.cmd = cmd
        self.env = env
        self.proc: subprocess.Popen | None = None
        self.profile: Path | None = None

    def _run(self, *args: str, wait: bool = True) -> subprocess.Popen | None:
        out: object = subprocess.DEVNULL
        if not wait:  # 動かし続ける側の出力は、原因を調べられるように残す（直近の 1 回分）
            try:
                log = pad_dir(Path.home()) / "antimicrox.log"
                log.parent.mkdir(parents=True, exist_ok=True)
                out = open(log, "wb")
            except OSError:
                pass
        try:
            p = subprocess.Popen([*self.cmd, *args], env=self.env, start_new_session=True,
                                 stdout=out, stderr=subprocess.STDOUT if out is not subprocess.DEVNULL else subprocess.DEVNULL)
        except OSError:
            return None
        finally:
            if out is not subprocess.DEVNULL:
                out.close()
        if wait:
            try:
                p.wait(timeout=15)
            except subprocess.TimeoutExpired:
                pass
        return p

    def running(self) -> bool:
        return bool(_own_amx_pids())

    def start(self, profile: Path) -> bool:
        """割り当てを読み込んで動かす。すでに AntiMicroX が動いていれば、割り当てだけ切り替える（止めない）。"""
        self.profile = profile
        if self.running():
            self._run("--profile", str(profile))
            return True
        if shutil.which("xdotool"):
            # 窓を隠して起動する指定（--hidden）や最小化（トレイへ入る）は、戻したときに窓の中が描かれない環境があった。
            # 普通に起動して、窓が出たら一番うしろへ下げておく（呼び出すときは手前へ出す）。
            self.proc = self._run("--profile", str(profile), wait=False)
            _raised.clear()
            if self.proc is not None:
                _lower_when_ready()
        else:
            self.proc = self._run("--hidden", "--profile", str(profile), wait=False)
        return self.proc is not None

    def reload(self) -> None:
        if self.profile and self.running():
            self._run("--profile", str(self.profile))

    def show(self) -> None:
        """設定画面を前へ出す。"""
        if self.running():
            if not _raise_window():
                self._run("--show")

    def stop(self) -> None:
        """自分が起動したものだけを止める（別に動いていたものは止めない）。"""
        p, self.proc = self.proc, None
        if p is None:
            return
        try:
            os.killpg(os.getpgid(p.pid), 15)
        except (ProcessLookupError, PermissionError):
            return
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(p.pid), 9)
            except (ProcessLookupError, PermissionError):
                pass


_raised = threading.Event()  # 設定画面を呼び出したあとは、勝手に下げない


def _find_windows(xd: str) -> list[str]:
    try:
        return subprocess.run([xd, "search", "--name", "^AntiMicroX$"], capture_output=True, text=True, timeout=5).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        return []


def _lower_when_ready(timeout: float = 20.0) -> None:
    """AntiMicroX の窓が出たら、ほかの窓のうしろへ下げる（裏のスレッドで待つ）。"""
    import time

    def work() -> None:
        xd = shutil.which("xdotool")
        end = time.time() + timeout
        while xd and time.time() < end:
            ids = _find_windows(xd)
            if ids:
                # ゲームの窓が出る時期は作品ごとにまちまちなので、しばらくのあいだ下げ続ける（呼び出されたら、やめる）。
                # 下げると、フォーカスも下の窓（ゲーム）へ移る
                for _ in range(45):
                    if _raised.is_set():
                        return
                    for w in _find_windows(xd):
                        subprocess.run([xd, "windowlower", w], capture_output=True, timeout=5)
                    time.sleep(2.0)
                return
            time.sleep(0.4)

    threading.Thread(target=work, daemon=True).start()


def _raise_window() -> bool:
    """窓を手前に出す（xdotool があるときだけ。全画面のゲームの上へ出すため）。出せたら True。"""
    xd = shutil.which("xdotool")
    if not xd:
        return False
    ids = _find_windows(xd)
    _raised.set()
    try:
        for w in ids:
            subprocess.run([xd, "windowmap", w], capture_output=True, timeout=5)
            subprocess.run([xd, "windowactivate", w], capture_output=True, timeout=5)
            subprocess.run([xd, "windowraise", w], capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return bool(ids)

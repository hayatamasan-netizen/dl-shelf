"""アプリ更新・診断情報・env_remove の画面を持たない部分のテスト。  python3 tests/test_update.py"""
import hashlib, io, json, os, sys, tempfile, urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import shelf_core as c

fails = []
def chk(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond: fails.append(name)

# --- 版の比較
chk("is_newer basic", c.is_newer("0.1.0", "v0.1.1") and c.is_newer("0.9.9", "v0.10.0"))
chk("same/older not newer", not c.is_newer("0.2.0", "v0.2.0") and not c.is_newer("0.2.0", "v0.1.9"))
chk("dev never notifies", not c.is_newer("dev", "v9.9.9") and not c.is_newer("0.1.0", "nightly"))
d = Path(tempfile.mkdtemp())
chk("app_version dev when no file", c.app_version(d) == "dev")
(d / "VERSION").write_text("0.3.0\n"); chk("app_version reads file", c.app_version(d) == "0.3.0")

# --- parse_sums
h = "a" * 64
chk("parse_sums", c.parse_sums(f"{h}  DL_Shelf-0.2.0-x86_64.AppImage\n{h.upper()} *b.txt\nbad line") == {"DL_Shelf-0.2.0-x86_64.AppImage": h, "b.txt": h})

# --- check_app_update（偽の opener）
class Resp(io.BytesIO):
    headers = {}
    def __enter__(self): return self
    def __exit__(self, *a): return False
def opener_for(payload):
    def op(req, timeout=0):
        if isinstance(payload, Exception): raise payload
        return Resp(json.dumps(payload).encode())
    return op
rel = {"tag_name": "v0.2.0", "html_url": "https://github.com/o/r/releases/tag/v0.2.0", "assets": [
    {"name": "DL_Shelf-0.2.0-x86_64.AppImage", "size": 5, "browser_download_url": "https://github.com/o/r/releases/download/v0.2.0/DL_Shelf-0.2.0-x86_64.AppImage"},
    {"name": "SHA256SUMS", "browser_download_url": "https://github.com/o/r/releases/download/v0.2.0/SHA256SUMS"}]}
r = c.check_app_update("0.1.0", "o/r", opener_for(rel))
chk("update found", r and r["version"] == "0.2.0" and r["appimage"]["name"].endswith(".AppImage") and r["sums"])
chk("no update when current", c.check_app_update("0.2.0", "o/r", opener_for(rel)) is None)
chk("404 (private repo) silent", c.check_app_update("0.1.0", "o/r", opener_for(urllib.error.HTTPError("u", 404, "nf", {}, None))) is None)
chk("network error silent", c.check_app_update("0.1.0", "o/r", opener_for(OSError("down"))) is None)
chk("garbage json silent", c.check_app_update("0.1.0", "o/r", lambda req, timeout=0: Resp(b"<html>")) is None)
bad = json.loads(json.dumps(rel)); bad["assets"][0]["browser_download_url"] = "https://evil.example/x.AppImage"
rb = c.check_app_update("0.1.0", "o/r", opener_for(bad))
chk("non-GitHub asset URL dropped", rb is not None and rb["appimage"] is None)
chk("dev current: no request", c.check_app_update("dev", "o/r", opener_for(AssertionError("called"))) is None)

# --- download_verified / replace_appimage
data = b"x" * 3_000_000
class Dl(Resp):
    def __init__(s): super().__init__(data); s.headers = {"Content-Length": str(len(data))}
dest = d / "new"
seen = []
c.download_verified("https://github.com/o/r/a", hashlib.sha256(data).hexdigest(), dest, lambda a, b: seen.append((a, b)), lambda req, timeout=0: Dl())
chk("download ok and progress", dest.read_bytes() == data and seen and seen[-1][0] == len(data))
dest2 = d / "new2"
try:
    c.download_verified("https://github.com/o/r/a", "0" * 64, dest2, None, lambda req, timeout=0: Dl()); ok = False
except ValueError: ok = True
chk("hash mismatch raises and leaves no file", ok and not dest2.exists())
try:
    c.download_verified("https://evil.example/a", h, d / "n3", None, lambda req, timeout=0: Dl()); ok = False
except ValueError: ok = True
chk("non-GitHub download refused", ok)
tgt = d / "App.AppImage"; tgt.write_bytes(b"old")
prev = c.replace_appimage(dest, tgt)
chk("replace keeps .prev and is executable", tgt.read_bytes() == data and prev.read_bytes() == b"old" and os.access(tgt, os.X_OK) and not dest.exists())

# --- env_remove
env = {"PATH": "/bin", "PULSE_SINK": "a", "CHROME_REMOTE_DESKTOP_X": "b", "CHROME_REMOTE_DESKTOP_Y": "c", "HOME": "/h"}
out = c.env_without(env, ["PULSE_SINK", "CHROME_REMOTE_DESKTOP_*"])
chk("env_without names and prefix globs", set(out) == {"PATH", "HOME"} and set(env) >= {"PULSE_SINK"})
chk("env_without empty/None keeps all", c.env_without(env, []) == env and c.env_without(env, None) == env)

# --- 診断情報の伏せ字
home = Path("/home/alice99"); games = home / "Games" / "Game"
title, maker = "ひみつの作品タイトル", "ないしょサークル"
info = {"OS": "Test Linux", "ボトル": "Games"}
log = (f"{games}/{maker}/{title}/game.exe を起動\nRJ01234567 を取得 user alice99 mail bob@example.com ip 192.168.1.20\n"
       f"/home/alice99/.local/share/dl-shelf/shelf.log\nエラー: wine failed")
txt = c.build_diagnostics(info, log, home, {"<games>": games}, [title, maker])
for bad_s in (title, maker, "RJ01234567", "alice99", "/home/", "bob@example.com", "192.168.1.20"):
    chk(f"redacted: {bad_s}", bad_s not in txt)
chk("keeps useful facts", "Test Linux" in txt and "wine failed" in txt and "<games>" in txt)
chk("empty log ok", "(なし)" in c.build_diagnostics(info, "", home, {}, []))

# --- Flatpak から作品フォルダが見えるか / 許可の追加
import subprocess
class RR:
    def __init__(s, rc, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
real_run = subprocess.run
seen_cmds = []
def fake_run(cmd, **kw):
    seen_cmds.append(cmd); return RR(0 if "ok" in str(cmd[-1]) else 2)
subprocess.run = fake_run
try:
    chk("flatpak_sees True when ls works", c.flatpak_sees(Path("/x/ok")) is True and seen_cmds[-1][:3] == ["flatpak", "run", "--command=ls"])
    chk("flatpak_sees False when ls fails", c.flatpak_sees(Path("/x/no")) is False)
    subprocess.run = lambda cmd, **kw: (_ for _ in ()).throw(OSError("nope"))
    chk("flatpak_sees None when flatpak missing", c.flatpak_sees(Path("/x")) is None)
    subprocess.run = lambda cmd, **kw: RR(0)
    chk("grant_access ok", c.grant_access(Path("/x/Games"))[0] is True)
    subprocess.run = lambda cmd, **kw: RR(1, "", "boom")
    ok, msg = c.grant_access(Path("/x/Games"))
    chk("grant_access failure reported", ok is False and "boom" in msg)
finally:
    subprocess.run = real_run
chk("grant cmd is a user-level, single-path override", c.grant_access_cmd(Path("/x/Games")) == ["flatpak", "override", "--user", "--filesystem=/x/Games", c.BOTTLES_APP])
chk("access_dir: parent of games, never the whole home", c.access_dir(Path("/h/u/Games/Game"), Path("/h/u")) == Path("/h/u/Games") and c.access_dir(Path("/h/u/Game"), Path("/h/u")) == Path("/h/u/Game"))

# --- 置き場の引っ越し
import shutil
r0 = Path(tempfile.mkdtemp()); old = r0 / "old"; new = r0 / "new"
(old / "Game/サークル/作品").mkdir(parents=True); (old / "Game/サークル/作品/a.exe").write_bytes(b"x" * 1000)
(old / "inbox").mkdir(); (old / "save-backups").mkdir(); (old / "save-backups/s.tar").write_bytes(b"s")
items = [(old / "Game", "Game"), (old / "inbox", "inbox"), (old / "patch-backups", "patch-backups"), (old / "save-backups", "save-backups")]
plan = c.library_move_plan(items, new)
chk("plan skips missing dirs, no problems", len(plan["moves"]) == 3 and not plan["problems"])
(new / "Game").mkdir(parents=True); (new / "Game/x").write_text("1")
chk("plan refuses non-empty destination", c.library_move_plan(items, new)["problems"] != [])
shutil.rmtree(new / "Game"); (new / "Game").mkdir()   # 空のフォルダなら可
plan = c.library_move_plan(items, new)
chk("plan allows empty destination", not plan["problems"])
chk("plan refuses moving into itself", c.library_move_plan([(old / "Game", "Game")], old / "Game/sub")["problems"] != [])
chk("plan: same place is a no-op", c.library_move_plan([(old / "Game", "Game")], old)["moves"] == [])
msgs = []
c.move_library(plan["moves"], msgs.append)
chk("move: files arrive, sources gone", (new / "Game/サークル/作品/a.exe").read_bytes() == b"x" * 1000 and (new / "save-backups/s.tar").exists() and not (old / "Game").exists())
# 別ドライブ相当（rename が失敗する）: コピー→検証→元を消す
import os as _os
real_rename = _os.rename
(old / "Game/サークル/作品").mkdir(parents=True, exist_ok=True); (old / "Game/サークル/作品/b.exe").write_bytes(b"y" * 50)
def bad_rename(a, b): raise OSError(18, "cross-device")
_os.rename = bad_rename
try:
    p2 = c.library_move_plan([(old / "Game", "Game2")], new)
    c.move_library(p2["moves"], msgs.append)
finally:
    _os.rename = real_rename
chk("move: cross-device copy path", (new / "Game2/サークル/作品/b.exe").read_bytes() == b"y" * 50 and not (old / "Game").exists())

# --- 同梱の日本語フォント
ad = Path(tempfile.mkdtemp()); bd = Path(tempfile.mkdtemp())
chk("bundled_font none when absent", c.bundled_font(ad) is None)
(ad / "fonts").mkdir(); (ad / "fonts" / c.BUNDLED_FONT_FILE).write_bytes(b"\0\1\0\0font")
bf = c.bundled_font(ad)
chk("bundled_font found", bf is not None and bf.name == c.BUNDLED_FONT_FILE)
chk("install_bundled_font copies into drive_c/windows/Fonts", c.install_bundled_font(bd, bf, lambda m: None) and (bd / "drive_c/windows/Fonts" / c.BUNDLED_FONT_FILE).read_bytes() == bf.read_bytes())
reg = "[Software\\\\Wine\\\\Fonts\\\\Replacements] 1\n#time=1\n" + "".join(f'"{n}"="Noto Sans JP"\n' for n in c.FONT_NAMES) + "\n[Other]\n"
(bd / "user.reg").write_text(reg)
chk("font_status honours the family", c.font_status(bd, "Noto Sans JP") and not c.font_status(bd))

print("FAILED:", fails) if fails else print("ALL PASSED")
sys.exit(1 if fails else 0)

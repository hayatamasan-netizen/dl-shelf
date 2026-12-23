"""設定ファイル・ボトルの場所・更新確認の既定値のテスト（画面なし）。使い方: python3 tests/test_config.py"""
import json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).resolve().parent.parent))
import shelf_core as c

fails = []
def chk(name, cond):
    print(("OK  " if cond else "FAIL"), name)
    if not cond: fails.append(name)

home = Path(tempfile.mkdtemp())
for k in [k for k in os.environ if k.startswith("DLSHELF_")]: del os.environ[k]

chk("no config file -> {}", c.load_config(home) == {})
c.save_config_key(home, "bottle", "Mine")
chk("config round trip", c.load_config(home) == {"bottle": "Mine"} and c.config_path(home) == home / ".config/dl-shelf/config.json")
c.save_config_key(home, "auto_update_check", True)
chk("save keeps other keys", c.load_config(home) == {"bottle": "Mine", "auto_update_check": True})
c.config_path(home).write_text("{broken")
chk("broken config -> {} (all defaults)", c.load_config(home) == {})
os.environ["DLSHELF_CONFIG"] = str(home / "alt.json")
(home / "alt.json").write_text(json.dumps({"games_dir": "~/x"}))
chk("DLSHELF_CONFIG overrides config path", c.load_config(home) == {"games_dir": "~/x"})
del os.environ["DLSHELF_CONFIG"]

d = Path("/default")
chk("cfg_path: default", c.cfg_path({}, "k", "DLSHELF_T", d) == d)
chk("cfg_path: config > default", c.cfg_path({"k": "/cfg"}, "k", "DLSHELF_T", d) == Path("/cfg"))
os.environ["DLSHELF_T"] = "/env"
chk("cfg_path: env > config", c.cfg_path({"k": "/cfg"}, "k", "DLSHELF_T", d) == Path("/env"))
del os.environ["DLSHELF_T"]
chk("cfg_path: ~ expands", c.cfg_path({"k": "~/z"}, "k", "DLSHELF_T", d) == Path.home() / "z")

# bottle location: flatpak default -> Bottles' own custom path -> explicit override
chk("default bottles dir (flatpak)", c.bottle_dir(home, "Games") == home / ".var/app/com.usebottles.bottles/data/bottles/bottles/Games")
b = home / ".var/app/com.usebottles.bottles/data/bottles"; b.mkdir(parents=True)
(b / "data.yml").write_text("a: 1\ncustom_bottles_path: /mnt/ssd/Bottles\n")
chk("Bottles' custom_bottles_path is used", c.bottle_dir(home, "Games") == Path("/mnt/ssd/Bottles/Games"))
(b / "data.yml").write_text("custom_bottles_path: ''\n")
chk("empty custom path -> default", c.bottle_dir(home, "G") == b / "bottles" / "G")
c.set_bottles_dir_override(Path("/over"))
chk("explicit override wins", c.bottle_dir(home, "G") == Path("/over/G"))
c.set_bottles_dir_override(None)

# User-Agent: standard by default, QtWebEngine removed only when asked
ua = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) QtWebEngine/6.8.2 Chrome/134.0.0.0 Safari/537.36"
chk("UA unchanged by default", c.browser_user_agent(ua, False) == ua)
chk("UA: QtWebEngine removed when enabled", "QtWebEngine" not in c.browser_user_agent(ua, True) and "Chrome/134.0.0.0" in c.browser_user_agent(ua, True))
chk("UA code path is gated by the setting", "hide_qtwebengine_ua" in (Path(__file__).resolve().parent.parent / "shelf.py").read_text())

# ---- first-run setup helpers
h2 = Path(tempfile.mkdtemp())
for k in [k for k in os.environ if k.startswith("DLSHELF_")]: del os.environ[k]
chk("needs_setup: fresh home", c.needs_setup(h2) is True)
c.save_config_key(h2, "games_dir", "/x")
chk("needs_setup: skipped when games_dir is set by hand", c.needs_setup(h2) is False)
h3 = Path(tempfile.mkdtemp())
os.environ["DLSHELF_GAMES"] = "/y"
chk("needs_setup: skipped when DLSHELF_GAMES is set", c.needs_setup(h3) is False)
del os.environ["DLSHELF_GAMES"]
root = Path(tempfile.mkdtemp()) / "lib"
c.apply_setup(h3, root)
cfg3 = c.load_config(h3)
chk("apply_setup writes config + folders", cfg3["games_dir"] == str(root / "Game") and cfg3["inbox_dir"] == str(root / "inbox")
    and cfg3["setup_done"] is True and (root / "Game").is_dir() and (root / "inbox").is_dir())
chk("needs_setup: done after setup", c.needs_setup(h3) is False)

rep = {r["key"]: r for r in c.env_report(h3, "Games", "no-flatpak")}
chk("env_report: no flatpak -> flatpak+bottles not ok, with install hint", not rep["flatpak"]["ok"] and not rep["bottles"]["ok"] and "flatpak.org" in rep["flatpak"]["msg"])
rep = {r["key"]: r for r in c.env_report(h3, "Games", "no-bottles")}
chk("env_report: no Bottles -> hint contains the install command", rep["flatpak"]["ok"] and not rep["bottles"]["ok"] and "flatpak install flathub com.usebottles.bottles" in rep["bottles"]["msg"])
rep = {r["key"]: r for r in c.env_report(h3, "Games", "ok")}
chk("env_report: no bottle yet -> only the bottle is missing", rep["bottles"]["ok"] and not rep["bottle"]["ok"])
bdir = c.bottle_dir(h3, "Games"); bdir.mkdir(parents=True); (bdir / "bottle.yml").write_text("Name: Games\n")
chk("env_report: bottle found", {r["key"]: r for r in c.env_report(h3, "Games", "ok")}["bottle"]["ok"])

os.environ["DLSHELF_7Z"] = "/opt/x/7zz"
chk("sevenzip: env override", c.sevenzip() == "/opt/x/7zz")
del os.environ["DLSHELF_7Z"]

import subprocess, shutil
class R:  # fake CompletedProcess
    def __init__(s, rc, out="", err=""): s.returncode, s.stdout, s.stderr = rc, out, err
real_run, real_which = subprocess.run, shutil.which
calls = []
def fake_run(cmd, **kw):
    calls.append(cmd)
    if cmd[:3] == ["flatpak", "info", c.BOTTLES_APP]: return R(0)
    if "new" in cmd: (c.bottle_dir(h4, "Mine")).mkdir(parents=True); (c.bottle_dir(h4, "Mine") / "bottle.yml").write_text("x"); return R(0)
    return R(1)
h4 = Path(tempfile.mkdtemp())
subprocess.run, shutil.which = fake_run, (lambda n: "/usr/bin/" + n if n == "flatpak" else real_which(n))
try:
    chk("bottles_status ok when flatpak info succeeds", c.bottles_status() == "ok")
    ok, msg = c.create_bottle("Mine", lambda m: None, h4)
    nb = [x for x in calls if "new" in x][0]
    chk("create_bottle: uses bottles-cli new --environment gaming (no runner/component names forced)",
        ok and nb[:4] == ["flatpak", "run", "--command=bottles-cli", c.BOTTLES_APP] and "--bottle-name" in nb and nb[nb.index("--environment") + 1] == "gaming" and "--runner" not in nb)
    subprocess.run = lambda cmd, **kw: R(1, "", "boom")
    chk("create_bottle: failure is reported, not hidden", c.create_bottle("Zed", lambda m: None, h4)[0] is False)
    shutil.which = lambda n: None
    chk("bottles_status: no flatpak", c.bottles_status() == "no-flatpak")
finally:
    subprocess.run, shutil.which = real_run, real_which

# no personal strings in the shipped code
root = Path(__file__).resolve().parent.parent
src = (root / "shelf.py").read_text() + (root / "shelf_core.py").read_text()
import re
chk("no absolute home paths in source", "/home/" not in src)
chk("no product codes (RJ/VJ/BJ) in source", not re.search(r"\b[RVB]J\d{6,8}\b", src))
chk("no IP addresses in source", not re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", src))
print("FAILED:", fails) if fails else print("ALL PASSED")
sys.exit(1 if fails else 0)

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

# no personal strings in the shipped code
root = Path(__file__).resolve().parent.parent
src = (root / "shelf.py").read_text() + (root / "shelf_core.py").read_text()
import re
chk("no absolute home paths in source", "/home/" not in src)
chk("no product codes (RJ/VJ/BJ) in source", not re.search(r"\b[RVB]J\d{6,8}\b", src))
chk("no IP addresses in source", not re.search(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", src))
print("FAILED:", fails) if fails else print("ALL PASSED")
sys.exit(1 if fails else 0)

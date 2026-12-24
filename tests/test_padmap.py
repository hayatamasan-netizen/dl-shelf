"""padmap（作品ごとのボタン→キー割り当て）の、画面なしで確かめられる部分。"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import glob
import padmap  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
t = Path(tempfile.mkdtemp())
home = t / "home"
mz = t / "mz"
(mz / "js").mkdir(parents=True)
(mz / "js" / "rmmz_core.js").write_text("x")
plain = t / "plain"
plain.mkdir()
(plain / "a.exe").write_text("x")

assert padmap.is_rpgmaker(mz) and not padmap.is_rpgmaker(plain)
assert padmap.effective_mode(None, mz) == "rpgmaker" and padmap.effective_mode("auto", plain) == "none"
assert padmap.effective_mode("none", mz) == "none" and padmap.effective_mode("own", plain) == "own"

it_mz = {"key": "m/mz", "dir": mz}
it_plain = {"key": "m/plain", "dir": plain}
p = padmap.profile_for(it_mz, ROOT, home)  # ひな形が利用者側へ写され、2 回目は同じものを使う
assert p and p.exists() and p.parent.name == "templates"
p.write_text(p.read_text() + "<!-- edited -->")
assert "edited" in padmap.profile_for(it_mz, ROOT, home).read_text()
assert padmap.profile_for(it_plain, ROOT, home) is None
own = padmap.profile_for({**it_plain, "pad": "own"}, ROOT, home)  # 専用は、ひな形のコピーから始まる
assert own and own.parent.name == "works" and "edited" in own.read_text()
assert padmap.own_path("a/b:c", home).name == "a_b_c.amgp"

x = (ROOT / "padprofiles" / "rpgmaker.amgp").read_text()
assert x.count("<dpadbutton") == 4 and x.count("<stickbutton") == 4 and "<mode>keyboard</mode>" in x

(home / "Applications").mkdir(parents=True)
assert padmap.find_antimicrox({}, home) is None or padmap.find_antimicrox({}, home)[0].endswith("antimicrox")
(home / "Applications" / "AntiMicroX.AppImage").write_text("")
assert padmap.find_antimicrox({}, home) == [str(home / "Applications" / "AntiMicroX.AppImage")]
print("padmap ok")

# --- 追加機能（addons）---
import addons  # noqa: E402

data = t / "data"
assert addons.status(data, "antimicrox", t / "nohome")["state"] == "none"
fake = t / "fake.AppImage"
fake.write_bytes(b"x")
import hashlib  # noqa: E402
a = addons.ADDONS["antimicrox"]
saved = dict(a)
a["sha256"] = hashlib.sha256(b"x").hexdigest()
a["url"] = "https://github.com/x/y"


class _R:  # 偽の応答
    headers = {"Content-Length": "1"}

    def __enter__(self):
        return self

    def __exit__(self, *e):
        return False
    _d = [b"x", b""]

    def read(self, n):
        return self._d.pop(0) if self._d else b""


p = addons.install(data, "antimicrox", opener=lambda req, timeout=60: _R())
assert p.is_file() and p.stat().st_mode & 0o111 and addons.status(data, "antimicrox", t)["state"] == "ok"
assert padmap.find_antimicrox({}, t / "nohome", data) == [str(p)]  # 追加機能で入れたものが使われる
a["version"] = "9.9.9"
assert addons.status(data, "antimicrox", t)["state"] == "update"  # 推す版が変わると「更新」
assert addons.remove(data, "antimicrox") and addons.status(data, "antimicrox", t / "nohome")["state"] == "none"
a.update(saved)
bad = False
try:
    addons.ADDONS["antimicrox"]["sha256"] = "0" * 64
    addons.ADDONS["antimicrox"]["url"] = "https://github.com/x/y"
    _R._d = [b"x", b""]
    addons.install(data, "antimicrox", opener=lambda req, timeout=60: _R())
except ValueError:
    bad = True
assert bad and addons.status(data, "antimicrox", t / "nohome")["state"] == "none"  # ハッシュ違いは置かない
a.update(saved)

import vulkan  # noqa: E402
assert vulkan.check()[0] in ("ok", "no-loader", "no-device", "error")
import x11util  # noqa: E402
assert x11util.find_windows("no-such-window-xyz") == []
print("addons ok")


# コントローラがつながっているときだけ AntiMicroX を立ち上げる（その判定）
class _P:
    def __init__(self, ok, pads):
        self.ok, self.pads = ok, pads


assert padmap.controller_present(_P(True, {1: object()})) is True
assert padmap.controller_present(_P(True, {})) is False  # SDL が使えて、つながっていない
assert padmap.controller_present(_P(False, {})) == bool(glob.glob("/dev/input/js*"))  # SDL なしは js デバイスで見る
print("controller_present ok")

"""padmap（作品ごとのボタン→キー割り当て）の、画面なしで確かめられる部分。"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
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

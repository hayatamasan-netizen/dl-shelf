import json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).resolve().parent.parent))
import shelf_core as c

fails = []
def chk(name, cond):
    print(("OK  " if cond else "FAIL"), name)
    if not cond: fails.append(name)

# ---- plan_runner
inst = ["kron4ek-wine-11.21-amd64", "kron4ek-wine-11.23-wow64", "soda-9.0-1", "soda-11.0-10"]
chk("sort soda-11 > soda-9", c.standard_runner(inst) == "soda-11.0-10")
chk("work runner installed", c.plan_runner("kron4ek-wine-11.21-amd64", "soda-11.0-10", inst, "soda-11.0-10") == ("kron4ek-wine-11.21-amd64", ""))
chk("no work -> default", c.plan_runner(None, "soda-11.0-10", inst, "kron4ek-wine-11.21-amd64") == ("soda-11.0-10", ""))
t, n = c.plan_runner("gone-1", "soda-11.0-10", inst, None)
chk("work runner missing -> default + note", t == "soda-11.0-10" and "gone-1" in n)
t, n = c.plan_runner(None, "soda-12.0-1", inst, "kron4ek-wine-11.21-amd64")
chk("default missing -> Bottles standard (soda newest)", t == "soda-11.0-10" and "soda-12.0-1" in n)
t, n = c.plan_runner(None, "soda-12.0-1", ["kron4ek-wine-11.21-amd64", "ge-proton-9"], "ge-proton-9")
chk("default missing, no soda -> current", t == "ge-proton-9")
t, n = c.plan_runner(None, "x", ["a-1", "a-2"], None)
chk("default missing, no soda, no current -> newest", t == "a-2")
chk("no runners -> None", c.plan_runner(None, "x", [], "x")[0] is None)
chk("nothing set -> keep current", c.plan_runner(None, None, inst, "kron4ek-wine-11.21-amd64") == ("kron4ek-wine-11.21-amd64", ""))

# ---- align_runner with fakes
home = Path(tempfile.mkdtemp())
rd = home / ".var/app/com.usebottles.bottles/data/bottles/runners"
for r in inst: (rd / r).mkdir(parents=True)
bd = home / "Games/Bottles/Games"; bd.mkdir(parents=True)
yml = bd / "bottle.yml"
def setyml(r): yml.write_text(f"Name: Games\nRunner: {r}\nRunnerPath: ''\n")
setyml("soda-11.0-10")
logs = []; calls = []
def fake_set(b, r, log):
    calls.append(r); setyml(r); return True
none_left = lambda b, h, o: []
some_left = lambda b, h, o: [{"pid": 1, "comm": "wineserver", "cmd": ""}]

chk("same runner: ok, no switch", c.align_runner("Games", bd, home, None, "soda-11.0-10", logs.append, fake_set, none_left) and not calls)
chk("switch to work runner", c.align_runner("Games", bd, home, "kron4ek-wine-11.21-amd64", "soda-11.0-10", logs.append, fake_set, none_left) and calls == ["kron4ek-wine-11.21-amd64"] and c.bottle_runner(bd) == "kron4ek-wine-11.21-amd64")
chk("back to default for a plain work", c.align_runner("Games", bd, home, None, "soda-11.0-10", logs.append, fake_set, none_left) and c.bottle_runner(bd) == "soda-11.0-10")
calls.clear(); logs.clear()
chk("refuse while Wine runs", c.align_runner("Games", bd, home, "kron4ek-wine-11.21-amd64", "soda-11.0-10", logs.append, fake_set, some_left) is False and not calls and c.bottle_runner(bd) == "soda-11.0-10" and any("切り替えません" in l for l in logs))
chk("no switch needed + Wine running = ok", c.align_runner("Games", bd, home, None, "soda-11.0-10", logs.append, fake_set, some_left) is True)
setyml("kron4ek-wine-11.21-amd64"); calls.clear(); logs.clear()
chk("default missing -> falls back to soda-11.0-10", c.align_runner("Games", bd, home, None, "soda-99-1", logs.append, fake_set, none_left) and calls == ["soda-11.0-10"] and any("Bottles標準" in l for l in logs))
setyml("soda-11.0-10")
def boom(b, r, log): raise TimeoutError("x")
chk("set raises -> False", c.align_runner("Games", bd, home, "kron4ek-wine-11.21-amd64", "soda-11.0-10", logs.append, boom, none_left) is False)
chk("set 'succeeds' but yml unchanged -> False", c.align_runner("Games", bd, home, "kron4ek-wine-11.21-amd64", "soda-11.0-10", logs.append, lambda b, r, l: True, none_left) is False)
chk("set fails -> False", c.align_runner("Games", bd, home, "kron4ek-wine-11.21-amd64", "soda-11.0-10", logs.append, lambda b, r, l: False, none_left) is False)

# no runners dir at all
home2 = Path(tempfile.mkdtemp()); bd2 = home2 / "Games/Bottles/Games"; bd2.mkdir(parents=True); (bd2 / "bottle.yml").write_text("Runner: soda-1\n")
calls.clear()
chk("no runners installed -> no switch, ok", c.align_runner("Games", bd2, home2, "x", "soda-1", logs.append, fake_set, none_left) is True and not calls)

# ---- settings
d = Path(tempfile.mkdtemp()); (d / "settings.json").write_text(json.dumps({"a": 1, "default_runner": "old"}))
c.save_setting(d, "default_runner", "new")
chk("save_setting keeps other keys", c.load_settings(d) == {"a": 1, "default_runner": "new"} and not (d / "settings.json.tmp").exists())
chk("load_settings broken file -> {}", (d / "settings.json").write_text("{bad") is not None and c.load_settings(d) == {})
print("FAILED:", fails) if fails else print("ALL PASSED")
sys.exit(1 if fails else 0)

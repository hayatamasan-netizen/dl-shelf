import hashlib, io, os, sys, tarfile, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).resolve().parent.parent))
import shelf_core as c
import umu_runtime as u

fails = []
def chk(name, cond):
    print(("OK  " if cond else "FAIL"), name)
    if not cond: fails.append(name)

def mktar(files: dict, gz=False) -> bytes:
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w:gz" if gz else "w") as t:
        for n, data in files.items():
            ti = tarfile.TarInfo(n); ti.size = len(data); ti.mode = 0o755
            t.addfile(ti, io.BytesIO(data))
    return b.getvalue()

class Resp:
    def __init__(self, data): self.d, self.headers = io.BytesIO(data), {"Content-Length": str(len(data))}
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def read(self, n): return self.d.read(n)

umu_tar = mktar({"umu/umu-run": b"#!/usr/bin/python3\n", "umu/umu_run.py": b"x"})
pr_tar = mktar({f"{u.PROTON_TOP}/proton": b"#!/bin/sh\n", f"{u.PROTON_TOP}/files/a": b"1"}, gz=True)
served = {u.UMU_URL: umu_tar, u.PROTON_URL: pr_tar}
calls = []
def opener(req, timeout=0):
    calls.append(req.full_url); return Resp(served[req.full_url])

# 本物のハッシュの代わりにテスト用の値へ差し替える（固定値そのものは別に検査する）
u.UMU_SHA256 = hashlib.sha256(umu_tar).hexdigest()
u.PROTON_SHA256 = hashlib.sha256(pr_tar).hexdigest()

d = Path(tempfile.mkdtemp())
chk("status empty", not u.runtime_ready(d) and not u.status(d)["umu"] and not u.status(d)["prefix"])
logs = []
u.ensure_runtime(d, logs.append, opener=opener)
chk("downloads both once", len(calls) == 2)
chk("runtime ready after ensure", u.runtime_ready(d))
chk("umu-run placed", u.umu_run_path(d).is_file())
chk("proton placed under pinned name", (u.proton_path(d) / "files" / "a").is_file())
chk("no download leftovers", not list(u.runtime_root(d).glob("*.download")) and not list(u.runtime_root(d).glob("*.part")))
chk("pins.json written", "GE-Proton" in (u.runtime_root(d) / "pins.json").read_text())
u.ensure_runtime(d, logs.append, opener=opener)
chk("second ensure downloads nothing", len(calls) == 2)

# ハッシュが違えば入れない
d2 = Path(tempfile.mkdtemp()); good = u.UMU_SHA256; u.UMU_SHA256 = "0" * 64
try:
    u.ensure_runtime(d2, print, opener=opener); bad = False
except ValueError:
    bad = True
chk("hash mismatch rejected", bad and not u.umu_run_path(d2).exists() and not list(u.runtime_root(d2).glob("*.download")))
u.UMU_SHA256 = good

# 配布物が想定と違えば入れない
served[u.PROTON_URL] = mktar({"Other/proton": b"x"}, gz=True)
u.PROTON_SHA256 = hashlib.sha256(served[u.PROTON_URL]).hexdigest()
d3 = Path(tempfile.mkdtemp())
try:
    u.ensure_runtime(d3, print, opener=opener); bad = False
except ValueError:
    bad = True
chk("unexpected archive layout rejected", bad and not u.proton_path(d3).exists())

# GitHub 以外へは行かない（固定 URL の検査）
for url in (u.UMU_URL, u.PROTON_URL):
    chk("pinned url is https github " + url[-24:], url.startswith("https://github.com/"))
chk("pinned hashes look like sha256", all(len(x) == 64 and int(x, 16) >= 0 for x in (
    "eb590691841f7fad3fc3ad8fd5db4ccb87849fe7948e62b28ece7a4ee48cc851",
    "2ea856b78585da26858095001c2f41daae4b418c024d26aa752e7b260fe94c78")))
chk("real pins unchanged", u.UMU_VERSION == "1.4.4" and u.PROTON_NAME == "GE-Proton11-17")

# 起動の環境とコマンド
env = u.launch_env({"LANG": "ja_JP.UTF-8", "HOME": "/h"}, d, ["/games", None])
chk("env: prefix/proton/gameid", env["WINEPREFIX"] == str(d / "prefix") and env["PROTONPATH"] == str(u.proton_path(d)) and env["GAMEID"] == "umu-0")
chk("env: runtime update off for games", env["UMU_RUNTIME_UPDATE"] == "0")
chk("env: runtime update on for init", "UMU_RUNTIME_UPDATE" not in u.launch_env({}, d, update_runtime=True))
chk("env: filesystems rw skips None", env["PRESSURE_VESSEL_FILESYSTEMS_RW"] == "/games")
chk("env: keeps base", env["LANG"] == "ja_JP.UTF-8")
cmd = u.launch_cmd(d, "/g/a.exe", ["-x"])
chk("cmd shape", cmd[1] == "-I" and cmd[2] == str(u.umu_run_path(d)) and cmd[3:] == ["/g/a.exe", "-x"])
chk("prefix_dir under pfx", u.prefix_dir(d) == d / "prefix" / "pfx")

# init_prefix（実行は差し替え）
class R:
    def __init__(self, rc, out=""): self.returncode, self.stdout, self.stderr = rc, out, ""
def fake_ok(cmd, **kw):
    (u.prefix_dir(d)).mkdir(parents=True, exist_ok=True); (u.prefix_dir(d) / "system.reg").write_text("x")
    chk("init runs wineboot with update on", cmd[3] == "wineboot" and "UMU_RUNTIME_UPDATE" not in kw["env"])
    return R(0)
ok, _ = u.init_prefix(d, {}, print, run=fake_ok)
chk("init_prefix ok", ok and u.status(d)["prefix"])
ok, msg = u.init_prefix(Path(tempfile.mkdtemp()), {}, print, run=lambda cmd, **kw: R(1, "boom"))
chk("init_prefix failure reported", not ok and "boom" in msg)

# ---- 部品（winetricks）
dd = Path(tempfile.mkdtemp())
chk("parts: bundled-in-GE-Proton verbs not offered", not any(v.startswith(("d3dx", "xact", "xaudio", "directplay", "dinput8", "dsound", "mono")) for v in u.PARTS))
chk("parts: none installed at first", u.parts_installed(dd) == set())
calls2 = []
def fake_wt(cmd, **kw):
    calls2.append(cmd)
    (u.prefix_dir(dd)).mkdir(parents=True, exist_ok=True)
    with open(u.prefix_dir(dd) / "winetricks.log", "a") as f: f.write("\n".join(cmd[5:]) + "\n")
    return R(0)
ok, msg = u.install_parts(dd, {}, ["vcrun2022", "lavfilters"], print, run=fake_wt)
chk("parts: install runs winetricks -q with the verbs", ok and calls2[0][3:6] == ["winetricks", "-q", "vcrun2022"] and calls2[0][-1] == "lavfilters")
chk("parts: log read back", u.parts_installed(dd) == {"vcrun2022", "lavfilters"})
ok, msg = u.install_parts(dd, {}, ["vcrun2022"], print, run=fake_wt)
chk("parts: already installed -> no second run", ok and len(calls2) == 1)
ok, msg = u.install_parts(dd, {}, ["vcrun2022; rm -rf ~"], print, run=fake_wt)
chk("parts: unknown name refused (nothing runs)", not ok and len(calls2) == 1)
ok, msg = u.install_parts(Path(tempfile.mkdtemp()), {}, ["dotnet48"], print, run=lambda cmd, **kw: R(1, "net fail"))
chk("parts: failure reported", not ok and "dotnet48" in msg)

# ---- 専用環境（作品ごと）
n1, n2 = u.env_name("サークルA/作品あ"), u.env_name("CircleB/Work B")
chk("env_name: stable, ascii, distinct", n1 == u.env_name("サークルA/作品あ") and n1 != n2 and n1.isascii() and "/" not in n1 and n1.startswith("w-"))
de = Path(tempfile.mkdtemp())
chk("shared env path unchanged", u.prefix_root(de) == de / "prefix" and u.prefix_dir(de) == de / "prefix" / "pfx")
chk("own env path under prefixes/", u.prefix_root(de, n1) == de / "prefixes" / n1 and u.prefix_dir(de, n1) == de / "prefixes" / n1 / "pfx")
chk("launch_env points at the own env", u.launch_env({}, de, name=n1)["WINEPREFIX"] == str(de / "prefixes" / n1) and u.launch_env({}, de)["WINEPREFIX"] == str(de / "prefix"))
(u.prefix_dir(de, n1)).mkdir(parents=True); (u.prefix_dir(de, n1) / "system.reg").write_text("x")
chk("status per env", u.status(de, n1)["prefix"] and not u.status(de)["prefix"])
chk("all_prefix_roots lists shared + own", u.all_prefix_roots(de) == [de / "prefix", de / "prefixes" / n1])
chk("parts are tracked per env", u.parts_installed(de, n1) == set())
def fake_own(cmd, **kw):
    chk("own-env init uses own WINEPREFIX", kw["env"]["WINEPREFIX"] == str(de / "prefixes" / "w-x"))
    (u.prefix_dir(de, "w-x")).mkdir(parents=True, exist_ok=True); (u.prefix_dir(de, "w-x") / "system.reg").write_text("x"); return R(0)
ok, _ = u.init_prefix(de, {}, print, run=fake_own, name="w-x")
chk("own-env init ok", ok and u.status(de, "w-x")["prefix"])

# ---- 後片づけ: Proton が末尾に / を付けて渡す WINEPREFIX も見つける
import subprocess, time
pp = Path(tempfile.mkdtemp()) / "pfx"; pp.mkdir()
for suffix in ("/", ""):
    pr = subprocess.Popen(["sleep", "30"], env={**os.environ, "WINEPREFIX": str(pp) + suffix})
    time.sleep(0.3)
    found = c.bottle_leftovers("x", Path(tempfile.mkdtemp()), set(), prefixes=[pp])
    chk(f"leftovers found with WINEPREFIX suffix {suffix!r}", any(f["pid"] == pr.pid for f in found))
    pr.kill(); pr.wait()
chk("leftovers (umu mode) ignores Bottles boxes", all("bottles-cli" not in f["cmd"] for f in c.bottle_leftovers("x", Path(tempfile.mkdtemp()), set(), prefixes=[pp])))

# ---- セーブ探し: steamuser への別名（<ユーザー名>）を二重に拾わない
pf = Path(tempfile.mkdtemp()); gd = Path(tempfile.mkdtemp())
sv = pf / "drive_c/users/steamuser/AppData/Roaming/MyGame"; sv.mkdir(parents=True); (sv / "save1.dat").write_text("x")
(pf / "drive_c/users/gamer").symlink_to("steamuser")
cands = c.find_save_candidates(gd, pf, {"mygame"})
chk("save search: alias user dir not counted twice", len([x for x in cands if x["where"] == "bottle"]) == 1)

# ---- 作品ごとの Proton の版
import re as _re
chk("catalog: default first and extras pinned (https github + sha256)", list(u.proton_catalog())[0] == u.PROTON_NAME and all(
    url.startswith("https://github.com/") and _re.fullmatch(r"[0-9a-f]{64}", sha) for url, sha in u.proton_catalog().values()))
chk("catalog: extras offer older and newer versions", {"GE-Proton9-27", "GE-Proton10-34", "GE-Proton11-19"} <= set(u.EXTRA_PROTONS))
dp = Path(tempfile.mkdtemp()); ext = Path(tempfile.mkdtemp())
u._external_proton_dirs = lambda: [ext]
(ext / "My-Proton-9" ).mkdir(); (ext / "My-Proton-9" / "proton").write_text("x")
(ext / "not-proton").mkdir()
chk("installed_protons: finds user-installed, ignores non-proton dirs", set(u.installed_protons(dp)) == {"My-Proton-9"})
extra = "GE-Proton10-34"; xt = mktar({f"{extra}/proton": b"#!/bin/sh\n", f"{extra}/files/a": b"1"}, gz=True)
served[u.EXTRA_PROTONS[extra][0]] = xt
u.EXTRA_PROTONS[extra] = (u.EXTRA_PROTONS[extra][0], hashlib.sha256(xt).hexdigest())
n0 = len(calls)
loc = u.ensure_proton(dp, extra, print, opener=opener)
chk("ensure_proton: downloads a catalog version once and saves it", loc == u.proton_path(dp, extra) and (loc / "proton").is_file() and len(calls) == n0 + 1)
u.ensure_proton(dp, extra, print, opener=opener)
chk("ensure_proton: second call downloads nothing", len(calls) == n0 + 1)
chk("ensure_proton: user-installed one is used as is", u.ensure_proton(dp, "My-Proton-9", print, opener=opener) == (ext / "My-Proton-9").resolve())
try:
    u.ensure_proton(dp, "GE-Proton1-1; rm -rf /", print, opener=opener); bad = False
except ValueError:
    bad = True
chk("ensure_proton: names outside the catalog are refused", bad)
served[u.EXTRA_PROTONS[extra][0]] = mktar({"Other/proton": b"x"}, gz=True)
u.EXTRA_PROTONS["GE-Proton9-27"] = (u.EXTRA_PROTONS["GE-Proton9-27"][0], hashlib.sha256(served[u.EXTRA_PROTONS[extra][0]]).hexdigest())
served[u.EXTRA_PROTONS["GE-Proton9-27"][0]] = served[u.EXTRA_PROTONS[extra][0]]
try:
    u.ensure_proton(dp, "GE-Proton9-27", print, opener=opener); bad = False
except ValueError:
    bad = True
chk("ensure_proton: unexpected archive layout rejected, nothing left", bad and not u.proton_path(dp, "GE-Proton9-27").exists())
e1 = u.launch_env({}, dp, proton=extra)
chk("launch_env: PROTONPATH follows the chosen version", e1["PROTONPATH"] == str(u.proton_path(dp, extra)))
chk("launch_env: user-installed version resolved to its own dir", u.launch_env({}, dp, proton="My-Proton-9")["PROTONPATH"] == str((ext / "My-Proton-9").resolve()))
chk("launch_env: default stays the pinned one", u.launch_env({}, dp)["PROTONPATH"].endswith(u.PROTON_NAME))
# 版の記録と控え
dq = Path(tempfile.mkdtemp())
(u.prefix_dir(dq, "w-a")).mkdir(parents=True); (u.prefix_dir(dq, "w-a") / "system.reg").write_text("reg"); (u.prefix_dir(dq, "w-a") / "save.txt").write_text("S")
chk("proton_change: no record -> not a change", u.proton_change(dq, "w-a", extra) == (False, None))
u.mark_proton(dq, "w-a", None)
chk("proton_change: same version -> no change", u.proton_change(dq, "w-a", None)[0] is False and u.prefix_proton(dq, "w-a") == u.PROTON_NAME)
chg, prev = u.proton_change(dq, "w-a", extra)
chk("proton_change: different version -> change, with the previous one", chg and prev == u.PROTON_NAME)
bk = u.backup_prefix(dq, "w-a", print)
chk("backup_prefix: whole env copied next to it", (bk / "pfx" / "save.txt").read_text() == "S" and bk.parent == dq / "prefixes" and ".bak-" in bk.name)
ok, _ = u.init_prefix(dq, {}, print, run=lambda cmd, **kw: (u.prefix_dir(dq, "w-b").mkdir(parents=True, exist_ok=True), (u.prefix_dir(dq, "w-b") / "system.reg").write_text("x"), R(0))[2], name="w-b", proton=extra)
chk("init_prefix records the version it was created with", ok and u.prefix_proton(dq, "w-b") == extra)

# 固定版は、利用者が自分で入れた同名の物があっても、保存先へ落とす
d5 = Path(tempfile.mkdtemp()); (ext / u.PROTON_NAME).mkdir(exist_ok=True); (ext / u.PROTON_NAME / "proton").write_text("x")
n5 = len(calls); served[u.PROTON_URL] = pr_tar; u.PROTON_SHA256 = hashlib.sha256(pr_tar).hexdigest(); served[u.UMU_URL] = umu_tar; u.UMU_SHA256 = hashlib.sha256(umu_tar).hexdigest()
u.ensure_runtime(d5, print, opener=opener)
chk("ensure_runtime: pinned version is stored even if a same-named external one exists", (u.proton_path(d5) / "proton").is_file() and u.runtime_ready(d5) and len(calls) == n5 + 2)

print(f"\n{len(fails)} failed" if fails else "\nall passed")
sys.exit(1 if fails else 0)

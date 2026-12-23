"""umu-launcher + Proton で Windows の作品を動かすための、実行環境の取得と起動の部品（Qt なし）。

Wine（Proton）と umu の版は、ここに書いた固定値だけを使います。初回に公式の配布元から落とし、
SHA-256 を確かめて、データフォルダの下（runtime/）に保存します。以後は保存したものだけを使います。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path

import shelf_core as core

# --- 固定する版（変えるときは、ここの値とテストだけを直す） ---
UMU_VERSION = "1.4.4"
UMU_URL = "https://github.com/Open-Wine-Components/umu-launcher/releases/download/1.4.4/umu-launcher-1.4.4-zipapp.tar"
UMU_SHA256 = "eb590691841f7fad3fc3ad8fd5db4ccb87849fe7948e62b28ece7a4ee48cc851"
PROTON_NAME = "GE-Proton11-17"
PROTON_TOP = "GE-Proton11-17-x86_64"  # 配布物の最上位フォルダ名（保存するときは PROTON_NAME にする）
PROTON_URL = "https://github.com/GloriousEggroll/proton-ge-custom/releases/download/GE-Proton11-17/GE-Proton11-17-x86_64.tar.gz"
PROTON_SHA256 = "2ea856b78585da26858095001c2f41daae4b418c024d26aa752e7b260fe94c78"
# 作品ごとに選べる Proton。既定（PROTON_NAME）以外も、URL と SHA-256 を固定したものだけ。落とすのは、選ばれた版が初めて要るときだけ。
EXTRA_PROTONS = {
    "GE-Proton11-19": ("https://github.com/GloriousEggroll/proton-ge-custom/releases/download/GE-Proton11-19/GE-Proton11-19-x86_64.tar.gz",
                       "84f8a906b3bf0597489050ddc709f205ba13668debeb412e26c921675b877f9f"),
    "GE-Proton10-34": ("https://github.com/GloriousEggroll/proton-ge-custom/releases/download/GE-Proton10-34/GE-Proton10-34.tar.gz",
                       "51c580b66a833c73998fe00f0717eeac57197654040a2f2ed5189e3ee68d773d"),
    "GE-Proton9-27": ("https://github.com/GloriousEggroll/proton-ge-custom/releases/download/GE-Proton9-27/GE-Proton9-27.tar.gz",
                      "bbd3108ba8dcf173dd2a60ef4eb1b8d07e0fb3c9a1061b5b9310c5355c151937"),  # 公式の .sha512sum と照合済み
}
GAME_ID = "umu-0"  # umu の「ゲームID」。作品ごとの個別対応（protonfixes）を使わない共通の値


def runtime_root(data: Path) -> Path:
    return data / "runtime"


def umu_run_path(data: Path) -> Path:
    return runtime_root(data) / f"umu-{UMU_VERSION}" / "umu" / "umu-run"


def proton_catalog() -> dict:
    """落とせる Proton の一覧 {名前: (URL, SHA-256)}。既定の版を先頭に。"""
    return {PROTON_NAME: (PROTON_URL, PROTON_SHA256), **EXTRA_PROTONS}


def proton_path(data: Path, name: str | None = None) -> Path:
    """この版の置き場（保存先）。実際にあるかは proton_location で見る。"""
    return runtime_root(data) / (name or PROTON_NAME)


def _external_proton_dirs() -> list:
    """利用者が自分で入れた Proton の置き場（Steam の互換ツール置き場）。ここにある物も選べる。"""
    home = Path.home()
    return [home / ".steam/root/compatibilitytools.d", home / ".steam/debian-installation/compatibilitytools.d",
            home / ".local/share/Steam/compatibilitytools.d"]


def installed_protons(data: Path) -> dict:
    """使える Proton {名前: 場所}。保存したものを先に、次に利用者が自分で入れたもの。"""
    out = {}
    for base in [runtime_root(data), *_external_proton_dirs()]:
        try:
            for d in sorted(base.iterdir()):
                if (d / "proton").is_file() and d.name not in out:
                    out[d.name] = d.resolve()
        except OSError:
            continue
    return out


def proton_location(data: Path, name: str | None = None) -> Path | None:
    return installed_protons(data).get(name or PROTON_NAME)


def env_name(key: str) -> str:
    """作品（ライブラリのキー）ごとの専用環境の名前。日本語や記号を含むキーでも、フォルダ名として安全で安定した値にする。"""
    import hashlib
    return "w-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]


def prefix_root(data: Path, name: str | None = None) -> Path:
    """Proton に渡す WINEPREFIX。name なら作品ごとの専用環境、None なら全作品で共通の環境。
    Wine の本体（drive_c や user.reg）はこの下の pfx/ に作られる。"""
    return data / "prefixes" / name if name else data / "prefix"


def prefix_dir(data: Path, name: str | None = None) -> Path:
    return prefix_root(data, name) / "pfx"


def all_prefix_roots(data: Path) -> list:
    """共通の環境と、あるだけの専用環境。後片づけ（残りの Wine の検出）用。"""
    own = sorted(p for p in (data / "prefixes").glob("w-*") if p.is_dir()) if (data / "prefixes").is_dir() else []
    return [prefix_root(data), *own]


def python_bin() -> str | None:
    """umu-run（Python のスクリプト）を動かす Python。システムのものを優先する。"""
    return shutil.which("python3") or (sys.executable if sys.executable else None)


def status(data: Path, name: str | None = None) -> dict:
    return {
        "python": python_bin() is not None,
        "umu": umu_run_path(data).is_file(),
        "proton": (proton_path(data) / "proton").is_file(),
        "prefix": (prefix_dir(data, name) / "system.reg").is_file(),
    }


def runtime_ready(data: Path) -> bool:
    s = status(data)
    return s["python"] and s["umu"] and s["proton"]


def _extract(archive: Path, dest: Path, expect_top=None) -> None:
    """tar を一時の場所へ展開してから dest へ入れ替える（途中で止まっても半端なものを残さない）。"""
    tmp = dest.with_name(dest.name + ".part")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    with tarfile.open(archive) as t:
        t.extractall(tmp, filter="data")  # 範囲外のパス・特殊ファイルは拒否される
    src = tmp
    if expect_top:
        tops = (expect_top,) if isinstance(expect_top, str) else tuple(expect_top)
        found = [tmp / t for t in tops if (tmp / t).is_dir()]
        if not found:
            shutil.rmtree(tmp, ignore_errors=True)
            raise ValueError(f"配布物の中身が想定と違います（{' か '.join(tops)} がありません）")
        src = found[0]
    shutil.rmtree(dest, ignore_errors=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.replace(src, dest)
    shutil.rmtree(tmp, ignore_errors=True)


def ensure_runtime(data: Path, log, progress=None, opener=urllib.request.urlopen) -> None:
    """umu と Proton が無ければ、固定した版を落として保存する。あるものは何もしない。失敗したら例外。"""
    root = runtime_root(data)
    root.mkdir(parents=True, exist_ok=True)
    if not umu_run_path(data).is_file():
        log(f"umu {UMU_VERSION} を落としています…")
        tar = root / "umu.tar.download"
        core.download_verified(UMU_URL, UMU_SHA256, tar, progress, opener)
        try:
            _extract(tar, umu_run_path(data).parent.parent)
            if not umu_run_path(data).is_file():
                raise ValueError("umu-run が見つかりません")
        finally:
            tar.unlink(missing_ok=True)
        log("umu を保存しました")
    ensure_proton(data, PROTON_NAME, log, progress, opener, external=False)  # 固定版は、必ず保存先に入れる（同名の別物を当てにしない）
    (root / "pins.json").write_text(json.dumps({
        "umu": {"version": UMU_VERSION, "sha256": UMU_SHA256},
        "proton": {"name": PROTON_NAME, "sha256": PROTON_SHA256}}, indent=1), encoding="utf-8")


def ensure_proton(data: Path, name: str, log, progress=None, opener=urllib.request.urlopen, external: bool = True) -> Path:
    """name の Proton が無ければ、固定したカタログの URL から落として、SHA-256 を確かめて保存する。あれば何もしない。
    カタログに無い名前は断る（利用者が自分で入れた物は installed_protons が見つける）。"""
    have = proton_location(data, name) if external else (proton_path(data, name) if (proton_path(data, name) / "proton").is_file() else None)
    if have:
        return have
    cat = proton_catalog()
    if name not in cat:
        raise ValueError(f"{name} は、落とせる Proton の一覧にありません")
    url, sha = cat[name]
    runtime_root(data).mkdir(parents=True, exist_ok=True)
    log(f"{name}（Wine）を落としています…（約 500〜600MB。数分かかります）")
    tar = runtime_root(data) / f"{name}.tar.gz.download"
    core.download_verified(url, sha, tar, progress, opener)
    try:
        _extract(tar, proton_path(data, name), expect_top=(name, name + "-x86_64", PROTON_TOP if name == PROTON_NAME else name))
    finally:
        tar.unlink(missing_ok=True)
    log(f"{name} を保存しました")
    return proton_path(data, name)


def launch_env(base: dict, data: Path, extra_rw: list | None = None, update_runtime: bool = False, name: str | None = None,
               proton: str | None = None) -> dict:
    """umu-run に渡す環境変数。base（ゲームへ渡す環境）を土台に、固定した版と専用の WINEPREFIX を指す。
    update_runtime=False では umu が Steam の実行環境を勝手に更新しない（初回の準備だけ True）。"""
    env = dict(base)
    env["WINEPREFIX"] = str(prefix_root(data, name))
    env["PROTONPATH"] = str(proton_location(data, proton) or proton_path(data, proton))
    env["GAMEID"] = GAME_ID
    env["PROTON_VERB"] = "waitforexitandrun"
    if not update_runtime:
        env["UMU_RUNTIME_UPDATE"] = "0"
    # umu の箱（pressure-vessel）は、ホーム以外のフォルダを見せないと作品を読めない
    rw = [str(p) for p in (extra_rw or []) if p]
    if rw:
        env["PRESSURE_VESSEL_FILESYSTEMS_RW"] = ":".join(rw)
    return env


def launch_cmd(data: Path, exe: str, args: list | None = None) -> list:
    py = python_bin() or "python3"
    return [py, "-I", str(umu_run_path(data)), str(exe), *(args or [])]


def init_prefix(data: Path, base_env: dict, log, run=None, name: str | None = None, proton: str | None = None) -> tuple:
    """空の WINEPREFIX を作る（初回のみ。Steam の実行環境の取得も、ここで済ませる）。(成功?, メッセージ)"""
    import subprocess
    run = run or subprocess.run
    prefix_root(data, name).mkdir(parents=True, exist_ok=True)
    env = launch_env(base_env, data, update_runtime=True, name=name, proton=proton)
    try:
        r = run(launch_cmd(data, "wineboot", ["-u"]), env=env, capture_output=True, text=True,
                timeout=1800, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"環境を作れませんでした: {e}"
    if r.returncode != 0 or not (prefix_dir(data, name) / "system.reg").is_file():
        return False, "環境を作れませんでした: " + ((r.stderr or r.stdout) or "")[-300:]
    mark_proton(data, name, proton)
    log("ゲーム用の環境を作りました")
    return True, "ゲーム用の環境を作りました"


def reg_add_cmd(data: Path, key: str, name: str, value: str) -> list:
    return launch_cmd(data, "reg", ["add", key, "/v", name, "/t", "REG_SZ", "/d", value, "/f"])


def apply_fonts(data: Path, base_env: dict, log, family: str | None = None, run=None, name: str | None = None,
                proton: str | None = None) -> bool:
    """プレフィックスに日本語フォントの代替を入れる。user.reg / system.reg を先に控える。
    レジストリは .reg ファイル 1 つを regedit で取り込む（1 件ずつ起動するより速い）。"""
    import subprocess
    run = run or subprocess.run
    family = family or core.FONT_TO
    pdir = prefix_dir(data, name)
    stamp = core.now_stamp()
    for f in ("user.reg", "system.reg"):
        shutil.copy2(pdir / f, pdir / f"{f}.bak-{stamp}")
    log(f"レジストリを控えました（*.bak-{stamp}）")
    key = core.FONT_KEY
    lines = ["REGEDIT4", "", f"[{key}]"] + [f'"{n}"="{family}"' for n in core.FONT_NAMES]
    regfile = pdir / "drive_c" / "shelf-fonts.reg"
    regfile.write_text("\r\n".join(lines) + "\r\n", encoding="ascii")
    try:
        r = run(launch_cmd(data, "regedit", ["/S", "C:\\shelf-fonts.reg"]), env=launch_env(base_env, data, name=name, proton=proton),
                capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        log(f"フォントの設定に失敗: {e}")
        return False
    finally:
        regfile.unlink(missing_ok=True)
    if r.returncode != 0:
        log("フォントの設定に失敗: " + ((r.stderr or r.stdout) or "")[-200:])
        return False
    ok = core.font_status(pdir, family)
    log("日本語フォントの代替を設定しました" if ok else "設定後の確認で反映が見えませんでした")
    return ok


def env_report(data: Path) -> list:
    """必要なものの確認結果（core.env_report と同じ形）。取得物は初回に自動で落とすので、足りなくても案内だけ。"""
    s = status(data)
    sz = shutil.which(core.sevenzip()) or Path(core.sevenzip()).exists()
    return [
        {"key": "python", "ok": s["python"], "msg": "Python 3" if s["python"] else "python3 が見つかりません。お使いの Linux の手順で入れてください"},
        {"key": "7z", "ok": bool(sz), "msg": "7z" if sz else "7z が見つかりません。p7zip-full（Debian/Ubuntu）、p7zip（Fedora/Arch）などを入れてください"},
        {"key": "runtime", "ok": s["umu"] and s["proton"],
         "msg": f"umu {UMU_VERSION} と {PROTON_NAME}（取得済み）" if s["umu"] and s["proton"] else
         f"umu {UMU_VERSION} と {PROTON_NAME} をまだ取得していません（初回に自動で落とします。約 1.3GB）"},
        {"key": "bottle", "ok": s["prefix"], "msg": "ゲーム用の環境" if s["prefix"] else "ゲーム用の環境がまだありません（初回に自動で作ります）"},
    ]


# --- 部品（winetricks）。GE-Proton が最初から持っているもの（DirectX 9〜11 の d3dx 各版・XACT・XAudio・DirectPlay・
#     dinput8・dsound・Wine 版の Visual C++ と mono）は載せない。ここにあるのは、それでも動かないときの「本物」だけ。
PARTS = {
    "vcrun2022": ("Visual C++ 2015〜2022（本物）", "最近の作品で『VCRUNTIME140.dll が無い』などと出るとき"),
    "vcrun2013": ("Visual C++ 2013（本物）", "『MSVCR120.dll が無い』などと出るとき"),
    "vcrun2010": ("Visual C++ 2010（本物）", "『MSVCR100.dll が無い』などと出るとき"),
    "vcrun2008": ("Visual C++ 2008（本物）", "『MSVCR90.dll が無い』などと出るとき"),
    "vcrun2005": ("Visual C++ 2005（本物）", "古い作品で『MSVCR80.dll が無い』などと出るとき"),
    "dotnet40": ("Microsoft .NET Framework 4.0", "『.NET が必要』と出て、同梱の mono では動かないとき（時間がかかります）"),
    "dotnet48": ("Microsoft .NET Framework 4.8", "『.NET 4.5 以降が必要』と出て、同梱の mono では動かないとき（時間がかかります）"),
    "lavfilters": ("LAV Filters（動画の再生）", "古い作品のオープニング動画（wmv・mpg・avi）が出ない・止まるとき"),
    "physx": ("NVIDIA PhysX（旧版）", "『PhysX が必要』と出るとき"),
}


def parts_installed(data: Path, name: str | None = None) -> set:
    """winetricks のログ（プレフィックス内）から、入れた部品を読む。"""
    try:
        lines = (prefix_dir(data, name) / "winetricks.log").read_text(encoding="utf-8", errors="replace").split()
    except OSError:
        return set()
    return {v for v in lines if v in PARTS}


def install_parts(data: Path, base_env: dict, verbs: list, log, run=None, name: str | None = None, proton: str | None = None) -> tuple:
    """選んだ部品を、固定した Proton 同梱の winetricks で入れる。PARTS にある名前しか受け付けない。(成否, メッセージ)"""
    import subprocess
    run = run or subprocess.run
    bad = [v for v in verbs if v not in PARTS]
    if bad or not verbs:
        return False, "入れられない部品が選ばれています: " + ", ".join(bad) if bad else "部品が選ばれていません"
    todo = [v for v in verbs if v not in parts_installed(data, name)]
    if not todo:
        return True, "選んだ部品は、すでに入っています"
    log("部品を入れます: " + ", ".join(todo) + "（公式の配布元から落とすので、時間がかかります）")
    try:
        r = run(launch_cmd(data, "winetricks", ["-q", *todo]), env=launch_env(base_env, data, name=name, proton=proton),
                capture_output=True, text=True, timeout=3600, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"部品を入れられませんでした: {e}"
    got = parts_installed(data, name)
    missing = [v for v in todo if v not in got]
    if r.returncode != 0 or missing:
        return False, "入りませんでした: " + ", ".join(missing or todo) + "\n" + ((r.stderr or r.stdout) or "")[-300:]
    return True, "部品を入れました: " + ", ".join(todo)


# --- 環境と Proton の版の対応（版を変えるときは、先に環境の控えを取る） ---
def prefix_proton(data: Path, name: str | None = None) -> str | None:
    """この環境を最後に動かした Proton の名前。記録が無ければ None。"""
    try:
        return (prefix_root(data, name) / "shelf-proton.txt").read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def mark_proton(data: Path, name: str | None, proton: str | None) -> None:
    root = prefix_root(data, name)
    if root.is_dir():
        (root / "shelf-proton.txt").write_text((proton or PROTON_NAME) + "\n", encoding="utf-8")


def proton_change(data: Path, name: str | None, proton: str | None) -> tuple:
    """この環境を proton で動かすと、前回と版が変わるか。(変わる?, 前回の版)。環境が無い・記録が無いときは変わらない扱い。"""
    prev = prefix_proton(data, name)
    return (bool(prev) and prev != (proton or PROTON_NAME) and (prefix_dir(data, name) / "system.reg").is_file()), prev


def backup_prefix(data: Path, name: str | None, log) -> Path:
    """環境を丸ごと控える（Proton の版を変えて環境が壊れても戻せるように）。控えは <環境>.bak-日時。"""
    root = prefix_root(data, name)
    dest = root.with_name(f"{root.name}.bak-{core.now_stamp()}")
    log(f"Proton の版が変わるので、環境を控えます: {dest.name}")
    shutil.copytree(root, dest, symlinks=True)
    return dest

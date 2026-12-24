"""追加機能（なくても Shelf は動く、別のソフト）の取得・更新・削除。画面を持たない部分。
版は固定し、SHA-256 を確かめてから置く。勝手に最新を追わない（Shelf の新しい版が推す版が変わったときだけ「更新」になる）。
置き場: <データフォルダ>/addons/<名前>/ 。入れた版は addons/state.json に残す。"""
from __future__ import annotations

import glob
import json
import shutil
from pathlib import Path

import shelf_core as core

ADDONS = {
    "antimicrox": {
        "name": "AntiMicroX",
        "does": "キー（矢印・Enter など）しか受け付けない作品を、コントローラで遊べるようにします（作品ごとのボタン割り当て）",
        "version": "3.6.2",
        "url": "https://github.com/AntiMicroX/antimicrox/releases/download/3.6.2/AntiMicroX-x86_64.AppImage",
        "sha256": "ad7f4187137070d0e6b0d9b9beadf22693103f54210b3daca10d617e0414c69d",
        "size": 40973504,
        "file": "AntiMicroX-3.6.2-x86_64.AppImage",
        "license": "GPL-3.0",
        "home": "https://github.com/AntiMicroX/antimicrox",
    },
}


def addons_dir(data: Path) -> Path:
    return Path(data) / "addons"


def _state(data: Path) -> dict:
    try:
        return json.loads((addons_dir(data) / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(data: Path, st: dict) -> None:
    d = addons_dir(data)
    d.mkdir(parents=True, exist_ok=True)
    (d / "state.json").write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def installed_path(data: Path, key: str) -> Path | None:
    """Shelf が入れたものの実行ファイル。無ければ None。"""
    info = _state(data).get(key)
    if not info:
        return None
    p = addons_dir(data) / key / info.get("file", "")
    return p if p.is_file() else None


def external_path(key: str, home: Path) -> Path | None:
    """利用者が自分で入れたもの（~/Applications の AppImage か、PATH の実行ファイル）。"""
    if key == "antimicrox":
        found = sorted(glob.glob(str(Path(home) / "Applications" / "AntiMicroX*.AppImage")))
        if found:
            return Path(found[-1])
        w = shutil.which("antimicrox")
        return Path(w) if w else None
    return None


def status(data: Path, key: str, home: Path) -> dict:
    """{state: none|ok|update|external, version, path}。external は、利用者が自分で入れたもの（Shelf は消さない・更新しない）。"""
    a = ADDONS[key]
    p = installed_path(data, key)
    if p:
        v = _state(data)[key].get("version", "?")
        return {"state": "ok" if v == a["version"] else "update", "version": v, "path": p}
    e = external_path(key, home)
    if e:
        return {"state": "external", "version": "", "path": e}
    return {"state": "none", "version": "", "path": None}


def install(data: Path, key: str, progress=None, opener=None) -> Path:
    """固定した版を落として、SHA-256 を確かめて置く（更新も同じ。前の版は置き換える）。置いた実行ファイルを返す。"""
    a = ADDONS[key]
    d = addons_dir(data) / key
    d.mkdir(parents=True, exist_ok=True)
    part = d / (a["file"] + ".part")
    kw = {"opener": opener} if opener else {}
    core.download_verified(a["url"], a["sha256"], part, progress, **kw)
    dest = d / a["file"]
    part.chmod(0o755)
    part.replace(dest)
    for old in d.iterdir():  # 前の版を片づける
        if old.is_file() and old != dest and old.suffix != ".part":
            old.unlink(missing_ok=True)
    st = _state(data)
    st[key] = {"version": a["version"], "file": a["file"], "sha256": a["sha256"]}
    _save_state(data, st)
    return dest


def remove(data: Path, key: str) -> bool:
    """Shelf が入れたものだけを消す。"""
    d = addons_dir(data) / key
    existed = d.exists()
    shutil.rmtree(d, ignore_errors=True)
    st = _state(data)
    st.pop(key, None)
    _save_state(data, st)
    return existed

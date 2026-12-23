"""DLsite Shelf の「画面を持たない部分」（2026-12-20 追加）。

パッチ当て・更新確認・ボトルの後片づけ・ランナー切り替え・日本語フォント・セーブのバックアップ。
Qt を読み込まないので、画面なしでテストできる。パスは全部、呼ぶ側から渡してもらう。
"""
import json
import os
import re
import shutil
import signal
import subprocess
import time
import unicodedata
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
SITES = ("maniax", "home", "soft", "girls", "bl", "pro", "books")
JUNK_NAMES = {"thumbs.db", ".ds_store", "desktop.ini"}


def now_stamp() -> str:
    return datetime.now(JST).strftime("%Y%m%d-%H%M%S")


def _k(rel: str) -> str:
    """Windows のファイル名は大文字小文字を区別しない。比較用の鍵にする。"""
    return unicodedata.normalize("NFC", rel).lower()


def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return f"{n} B"


def list_files(root: Path) -> list:
    """root の下の通常ファイルの相対パス（/ 区切り）。シンボリックリンクは無視する。"""
    out = []
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if not os.path.islink(os.path.join(dp, d)) and d != "__MACOSX"]
        for f in fns:
            p = os.path.join(dp, f)
            if os.path.islink(p) or not os.path.isfile(p) or f.lower() in JUNK_NAMES:
                continue
            out.append(os.path.relpath(p, root).replace(os.sep, "/"))
    return out


def dir_size(path: Path) -> int:
    total = 0
    for root, _d, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


# ---------------------------------------------------------------- パッチ
def plan_patch(game_dir: Path, staged: Path) -> dict:
    """パッチの中身（staged）をゲームのフォルダ（game_dir）にどう当てるかの計画を作る。何も変えない。

    階層のずれは、(1) 既存ファイルと名前が一致する数 (2) 最上位の名前がゲームの最上位と同じ数 で
    いちばん合う「パッチ内の根っこ」を選んで合わせる。どちらも 0 なら、同名のフォルダを
    ゲームの中から探して、その親に置く（例: Dlc/ → AoiChan_Data/Dlc/）。
    """
    gfiles = list_files(game_dir)
    gmap = {_k(r): r for r in gfiles}
    gtop = {_k(r.split("/")[0]) for r in gfiles}
    sfiles = list_files(staged)
    if not sfiles:
        raise RuntimeError("パッチの中にファイルがありません")
    prefixes = {""}
    for r in sfiles:
        parts = r.split("/")[:-1]
        for i in range(1, min(len(parts), 3) + 1):
            prefixes.add("/".join(parts[:i]))
    best = None
    for pre in prefixes:
        n = len(pre) + 1 if pre else 0
        rels = [r[n:] for r in sfiles if not pre or r.startswith(pre + "/")]
        if not rels:
            continue
        hit = sum(1 for r in rels if _k(r) in gmap)
        anchor = len({_k(r.split("/")[0]) for r in rels} & gtop)
        depth = pre.count("/") + 1 if pre else 0
        score = (hit, anchor, -depth)
        if best is None or score > best[0]:
            best = (score, pre, rels)
    (hit, anchor, _d), pre, rels = best
    dest_prefix = ""
    note = "パッチ内の階層とゲームのフォルダが合っています" if not pre else f"パッチ内の「{pre}」をゲームのフォルダに合わせます"
    if hit == 0 and anchor == 0:
        gdirs = {}
        for r in gfiles:
            parts = r.split("/")[:-1]
            for i in range(1, min(len(parts), 4) + 1):
                gdirs["/".join(parts[:i])] = True
        votes = {}
        for t in {r.split("/")[0] for r in rels if "/" in r}:
            for d in gdirs:
                if _k(d.split("/")[-1]) == _k(t) and d.count("/") >= 1:
                    parent = d.rsplit("/", 1)[0]
                    votes[parent] = votes.get(parent, 0) + 1
        if votes:
            dest_prefix = max(votes, key=votes.get)
            note = f"ゲームの中の「{dest_prefix}」に置きます（同じ名前のフォルダがあるため）"
        else:
            note = "ゲームの既存ファイルと一致するものがありません。新しいファイルとして追加するだけです"
    base = staged / pre if pre else staged
    items = []
    for r in rels:
        dest = f"{dest_prefix}/{r}" if dest_prefix else r
        actual = gmap.get(_k(dest))
        src = base / r
        items.append({"src": str(src), "dest": actual or dest, "exists": actual is not None,
                      "size": src.stat().st_size,
                      "old_size": (game_dir / actual).stat().st_size if actual else 0})
    top_exes = sorted(r for r in rels if "/" not in r and r.lower().endswith(".exe"))
    return {"root": str(base), "dest_prefix": dest_prefix, "note": note, "items": items,
            "overwrite": sum(1 for i in items if i["exists"]), "new": sum(1 for i in items if not i["exists"]),
            "hit": hit, "anchor": anchor, "patcher_exes": top_exes}


def _inside(game_dir: Path, rel: str) -> Path:
    dest = game_dir / rel
    real = dest.resolve()
    if os.path.islink(dest) or not (real == game_dir.resolve() or game_dir.resolve() in real.parents):
        raise RuntimeError(f"ゲームのフォルダの外やリンクには書きません: {rel}")
    return dest


def check_space(game_dir: Path, plan: dict) -> None:
    need = sum(i["size"] for i in plan["items"]) + sum(i["old_size"] for i in plan["items"] if i["exists"])
    free = shutil.disk_usage(game_dir).free
    if free < need + (1 << 30):
        raise RuntimeError(f"空き容量が足りません（必要 約{human(need)} + 余裕1GB / 空き {human(free)}）")


def write_manifest(backup_dir: Path, m: dict) -> None:
    backup_dir.mkdir(parents=True, exist_ok=True)
    (backup_dir / "manifest.json").write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")


def apply_patch(game_dir: Path, plan: dict, backup_dir: Path, label: str, log) -> dict:
    """計画どおりに当てる。上書きされる元ファイルは backup_dir/files に退避する。失敗したら自動で戻す。"""
    check_space(game_dir, plan)
    items = plan["items"]
    m = {"kind": "files", "label": label, "time": datetime.now(JST).isoformat(timespec="seconds"),
         "status": "applying", "overwritten": [i["dest"] for i in items if i["exists"]],
         "added": [i["dest"] for i in items if not i["exists"]]}
    write_manifest(backup_dir, m)
    try:
        for n, it in enumerate(items, 1):
            dest = _inside(game_dir, it["dest"])
            if it["exists"]:
                b = backup_dir / "files" / it["dest"]
                b.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, b)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(it["src"], dest)
            if n % 200 == 0:
                log(f"  {n}/{len(items)} 件")
    except Exception:
        log("途中で失敗したので、元に戻します")
        undo_patch(game_dir, backup_dir, log)
        raise
    m["status"] = "applied"
    write_manifest(backup_dir, m)
    return m


def undo_patch(game_dir: Path, backup_dir: Path, log) -> int:
    m = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    restored = removed = 0
    for rel in m.get("overwritten", []):
        b = backup_dir / "files" / rel
        if b.is_file():
            dest = _inside(game_dir, rel)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(b, dest)
            restored += 1
    for rel in m.get("added", []):
        p = _inside(game_dir, rel)
        if p.is_file():
            p.unlink()
            removed += 1
            d = p.parent
            while d != game_dir.resolve() and d != game_dir:  # パッチが作った空フォルダを片づける
                try:
                    d.rmdir()
                except OSError:
                    break
                d = d.parent
    m["status"] = "reverted"
    write_manifest(backup_dir, m)
    log(f"元に戻しました（復元 {restored} 件 / 追加分の削除 {removed} 件）")
    return restored + removed


def list_backups(backup_root: Path, key: str) -> list:
    d = backup_root / safe_key(key)
    out = []
    if d.is_dir():
        for b in sorted(d.iterdir(), reverse=True):
            mf = b / "manifest.json"
            if mf.is_file():
                try:
                    m = json.loads(mf.read_text(encoding="utf-8"))
                except Exception:
                    continue
                out.append({"dir": b, "manifest": m, "size": dir_size(b)})
    return out


def drop_backup(backup_root: Path, backup_dir: Path) -> None:
    if backup_root.resolve() not in backup_dir.resolve().parents:
        raise RuntimeError("安全のため消しません: " + str(backup_dir))
    shutil.rmtree(backup_dir)
    try:
        backup_dir.parent.rmdir()
    except OSError:
        pass


def safe_key(key: str) -> str:
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", key).strip(" .")[:120] or "_"


# exe 形式のパッチャー: 何を書き換えるか事前に分からないので、先に全体を退避して、終わったら差分だけ残す
def snapshot(game_dir: Path) -> dict:
    snap = {}
    for r in list_files(game_dir):
        st = os.stat(game_dir / r)
        snap[r] = (st.st_size, st.st_mtime_ns)
    return snap


def full_backup(game_dir: Path, backup_dir: Path, log) -> None:
    free = shutil.disk_usage(game_dir).free
    size = dir_size(game_dir)
    if free < size + (1 << 30):
        raise RuntimeError(f"退避に必要な空きが足りません（必要 約{human(size)} + 余裕1GB / 空き {human(free)}）")
    log(f"パッチャーが何を書き換えるか分からないので、先にゲーム全体を退避します（{human(size)}）")
    for r in list_files(game_dir):
        b = backup_dir / "files" / r
        b.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(game_dir / r, b)


def finish_patcher(game_dir: Path, before: dict, backup_dir: Path, label: str, log) -> dict:
    after = snapshot(game_dir)
    changed = [r for r in after if r in before and after[r] != before[r]]
    deleted = [r for r in before if r not in after]
    added = [r for r in after if r not in before]
    keep = set(changed) | set(deleted)
    files = backup_dir / "files"
    for dp, _dn, fns in os.walk(files, topdown=False):
        for f in fns:
            rel = os.path.relpath(os.path.join(dp, f), files).replace(os.sep, "/")
            if rel not in keep:
                os.unlink(os.path.join(dp, f))
        try:
            os.rmdir(dp)
        except OSError:
            pass
    files.mkdir(parents=True, exist_ok=True)
    m = {"kind": "patcher", "label": label, "time": datetime.now(JST).isoformat(timespec="seconds"),
         "status": "applied", "overwritten": sorted(keep), "added": sorted(added)}
    write_manifest(backup_dir, m)
    log(f"パッチャーの結果: 書き換え {len(changed)} 件 / 削除 {len(deleted)} 件 / 追加 {len(added)} 件")
    return m


# ---------------------------------------------------------------- 更新確認
def fetch_update_info(rj: str, first_site: str | None = None) -> dict | None:
    sites = ([first_site] if first_site else []) + [s for s in SITES if s != first_site]
    for site in sites:
        url = f"https://www.dlsite.com/{site}/api/=/product.json?workno={rj}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                data = json.loads(r.read().decode("utf-8"))
        except Exception:
            continue
        if isinstance(data, list) and data and isinstance(data[0], dict) and data[0].get("work_name"):
            return {"update_date": data[0].get("update_date"), "site": site}
    return None


def update_flag(latest: str | None, seen: str | None, folder_mtime: float) -> bool:
    """「更新あり」の目安。seen（確認済みの更新日）が無ければ、フォルダの更新日時を基準にする。"""
    if not latest:
        return False
    base = seen or datetime.fromtimestamp(folder_mtime, JST).strftime("%Y-%m-%d %H:%M:%S")
    return latest > base


def should_auto_check(state_file: Path, today: str | None = None) -> bool:
    today = today or datetime.now(JST).strftime("%Y-%m-%d")
    try:
        return json.loads(state_file.read_text(encoding="utf-8")).get("last_date") != today
    except Exception:
        return True


def mark_checked(state_file: Path) -> None:
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps({"last_date": datetime.now(JST).strftime("%Y-%m-%d")}), encoding="utf-8")


def check_updates(entries: list, update_entry, log, interval: float = 1.5, fetch=fetch_update_info,
                  sleep=time.sleep) -> int:
    """entries: [(key, rj, site)]。作品ごとに interval 秒あけて問い合わせ、結果を update_entry(key, **fields) で記録する。"""
    ok = 0
    for n, (key, rj, site) in enumerate(entries):
        if n:
            sleep(interval)
        info = fetch(rj, site)
        if info and info.get("update_date"):
            update_entry(key, latest=info["update_date"], site=info.get("site"),
                         checked=datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S"))
            ok += 1
        else:
            log(f"更新日が取れませんでした: {rj}")
    return ok


# ---------------------------------------------------------------- 設定ファイル・ボトルの場所
BOTTLES_FLATPAK = ".var/app/com.usebottles.bottles/data/bottles"
_BOTTLES_OVERRIDE: Path | None = None  # 設定ファイル／環境変数で指定されたボトルの置き場


def config_path(home: Path) -> Path:
    env = os.environ.get("DLSHELF_CONFIG")
    return Path(env) if env else home / ".config" / "dl-shelf" / "config.json"


def load_config(home: Path) -> dict:
    """利用者の設定（パス・ボトル名など）。無い・壊れているときは空（＝すべて既定値）。"""
    try:
        d = json.loads(config_path(home).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config_key(home: Path, key: str, value) -> None:
    cfg = load_config(home)
    cfg[key] = value
    p = config_path(home)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def cfg_path(cfg: dict, key: str, env_name: str, default: Path) -> Path:
    """優先順位: 環境変数 > 設定ファイル > 既定値。~ は展開する。"""
    v = os.environ.get(env_name) or cfg.get(key)
    return Path(str(v)).expanduser() if v else default


def browser_user_agent(default_ua: str, hide_qtwebengine: bool) -> str:
    """アプリ内ブラウザの User-Agent。既定は QtWebEngine の標準のまま。
    設定 hide_qtwebengine_ua を true にしたときだけ、"QtWebEngine/x.y.z" の部分を外す（サイトが標準の名乗りで動かないときの回避用）。"""
    return re.sub(r"\s*QtWebEngine/[\d.]+", "", default_ua) if hide_qtwebengine else default_ua


# ---------------------------------------------------------------- アプリ自身の更新（GitHub Releases）
APP_REPO_DEFAULT = "hayatamasan-netizen/dl-shelf"  # 公開後の置き場。設定 app_update_repo で変えられる
_VER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def app_version(app_dir: Path) -> str:
    """配布物には VERSION ファイルが入っている。ソースから動かしているときは "dev"（更新の通知は出さない）。"""
    try:
        return (app_dir / "VERSION").read_text(encoding="utf-8").strip() or "dev"
    except OSError:
        return "dev"


def parse_version(s: str) -> tuple | None:
    m = _VER_RE.match((s or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def is_newer(current: str, latest: str) -> bool:
    a, b = parse_version(current), parse_version(latest)
    return bool(a and b and b > a)  # 版が読めない（dev など）ときは通知しない


def github_json(url: str, opener=urllib.request.urlopen, timeout: float = 10):
    req = urllib.request.Request(url, headers={"User-Agent": "dl-shelf", "Accept": "application/vnd.github+json"})
    with opener(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def check_app_update(current: str, repo: str, opener=urllib.request.urlopen) -> dict | None:
    """GitHub の最新の Release を見て、今より新しければ {version, page, appimage:{name,url,size}, sums:{name,url}} を返す。
    非公開のリポジトリ（404）・ネットワークなし・形式違いなど、どんな失敗でも黙って None（エラーで騒がない）。"""
    if parse_version(current) is None:
        return None
    try:
        rel = github_json(f"https://api.github.com/repos/{repo}/releases/latest", opener)
        tag = rel.get("tag_name", "")
        if not is_newer(current, tag):
            return None
        assets = {a["name"]: a for a in rel.get("assets", [])}
        app = next((a for n, a in assets.items() if n.endswith(".AppImage")), None)
        sums = assets.get("SHA256SUMS")
        ok_url = lambda u: isinstance(u, str) and u.startswith("https://github.com/")
        return {"version": tag.lstrip("v"), "page": rel.get("html_url") or f"https://github.com/{repo}/releases",
                "appimage": {"name": app["name"], "url": app["browser_download_url"], "size": app.get("size", 0)}
                if app and ok_url(app.get("browser_download_url")) else None,
                "sums": {"name": "SHA256SUMS", "url": sums["browser_download_url"]} if sums and ok_url(sums.get("browser_download_url")) else None}
    except Exception:  # noqa: BLE001
        return None


def parse_sums(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        m = re.match(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$", line)
        if m:
            out[m.group(2)] = m.group(1).lower()
    return out


def fetch_sums(url: str, opener=urllib.request.urlopen) -> dict:
    if not url.startswith("https://github.com/"):
        raise ValueError("GitHub 以外の場所からは落としません")
    req = urllib.request.Request(url, headers={"User-Agent": "dl-shelf"})
    with opener(req, timeout=30) as r:
        return parse_sums(r.read().decode("utf-8", "replace"))


def env_without(env: dict, patterns: list) -> dict:
    """設定 env_remove（変数名。末尾 * でその前方一致）に当たる環境変数を外した複製を返す。"""
    import fnmatch
    return {k: v for k, v in env.items() if not any(fnmatch.fnmatchcase(k, p) for p in (patterns or []))}


def download_verified(url: str, want_sha: str, dest: Path, progress=None, opener=urllib.request.urlopen) -> None:
    """url を dest へ落として SHA-256 を確かめる。一致しなければ dest を消して例外。"""
    import hashlib
    if not url.startswith("https://github.com/"):
        raise ValueError("GitHub 以外の場所からは落としません")
    h = hashlib.sha256()
    req = urllib.request.Request(url, headers={"User-Agent": "dl-shelf"})
    with opener(req, timeout=60) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if progress and total:
                progress(done, total)
    if h.hexdigest() != want_sha.lower():
        dest.unlink(missing_ok=True)
        raise ValueError("ダウンロードしたファイルの SHA-256 が一致しません（入れ替えはしません）")


def replace_appimage(new_file: Path, target: Path) -> Path:
    """動いている AppImage（target）を new_file で入れ替える。元のファイルは .prev として残す（戻せるように）。"""
    prev = target.with_name(target.name + ".prev")
    new_file.chmod(0o755)
    if target.exists():
        os.replace(target, prev)
    try:
        os.replace(new_file, target)
    except OSError:
        if prev.exists():
            os.replace(prev, target)
        raise
    return prev


# ---------------------------------------------------------------- 診断情報（個人が分かるものを伏せてコピーする）
_RE_CODE = re.compile(r"\b[RVB]J\d{6,8}\b")
_RE_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_RE_IPV4 = re.compile(r"(?<![\w./-])\d{1,3}(?:\.\d{1,3}){3}(?![\w.-])")  # ブラウザの版（Chrome/ の後ろの数字）は伏せない


def redact(text: str, home: Path, paths: dict | None = None, terms: list | None = None) -> str:
    """作品名・サークル名・作品コード・ユーザー名・ホームのパス・メール・IP を伏せる。
    paths は {"<games>": 作品の置き場, ...}。terms は伏せたい文字列（作品名など）。"""
    reps = [(str(p), label) for label, p in (paths or {}).items() if p and str(p) not in ("", ".", "/")]
    reps.append((str(home), "~"))
    for old, new in sorted(reps, key=lambda x: -len(x[0])):
        text = text.replace(old, new)
    for t in sorted({t for t in (terms or []) if t and len(t) >= 2}, key=len, reverse=True):
        text = text.replace(t, "<作品/サークル>")
    user = home.name
    if len(user) >= 3:
        text = re.sub(rf"(?<![\w-]){re.escape(user)}(?![\w-])", "<user>", text)
    text = _RE_CODE.sub("<作品コード>", text)
    text = _RE_MAIL.sub("<mail>", text)
    return _RE_IPV4.sub("<ip>", text)


def build_diagnostics(info: dict, log_tail: str, home: Path, paths: dict, terms: list) -> str:
    """info（版・環境の事実の辞書）とログの末尾から、AI や人に貼るための診断情報の文章を作る。"""
    head = ["# DL Shelf 診断情報",
            "（作品名・作品コード・ユーザー名・ホームのパスなどは伏せてあります。貼る前に、念のため目を通してください）", ""]
    body = [f"- {k}: {v}" for k, v in info.items()]
    text = "\n".join(head + body + ["", "## ログの末尾", log_tail.strip() or "(なし)"])
    return redact(text, home, paths, terms)


# ---------------------------------------------------------------- 初回の案内（環境の確認・ボトル作成・ライブラリの場所）
BOTTLES_APP = "com.usebottles.bottles"


def sevenzip() -> str:
    """7z の場所。環境変数 DLSHELF_7Z > PATH の 7z > 7zz（AppImage には 7zz を同梱している）。"""
    return os.environ.get("DLSHELF_7Z") or shutil.which("7z") or shutil.which("7zz") or "7z"


def needs_setup(home: Path) -> bool:
    """最初の起動の案内が要るか。設定ファイルでパスを決めている人や、環境変数で指定している人には出さない。"""
    cfg = load_config(home)
    return not (cfg.get("setup_done") or cfg.get("games_dir") or os.environ.get("DLSHELF_GAMES"))


def bottles_status() -> str:
    """"ok" / "no-flatpak" / "no-bottles"。Flatpak 版の Bottles が入っているかだけを見る（何も入れない）。"""
    if not shutil.which("flatpak"):
        return "no-flatpak"
    try:
        r = subprocess.run(["flatpak", "info", BOTTLES_APP], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return "no-bottles"
    return "ok" if r.returncode == 0 else "no-bottles"


def env_report(home: Path, bottle: str, bstatus: str | None = None) -> list:
    """必要なものの確認結果。[{"key", "ok", "msg"}]。入れ方の案内つき（このツールは何も入れない）。"""
    bs = bstatus or bottles_status()
    rep = [
        {"key": "flatpak", "ok": bs != "no-flatpak",
         "msg": "Flatpak" if bs != "no-flatpak" else "Flatpak が入っていません。お使いの Linux の手順で入れてください: https://flatpak.org/setup/"},
        {"key": "bottles", "ok": bs == "ok",
         "msg": "Bottles（Flatpak 版）" if bs == "ok" else
         f"Bottles が入っていません。入れ方: flatpak install flathub {BOTTLES_APP}（入れたら Bottles を一度起動して、最初の設定を終えてください）"},
        {"key": "7z", "ok": bool(shutil.which(sevenzip())) or Path(sevenzip()).exists(),
         "msg": "7z" if (shutil.which(sevenzip()) or Path(sevenzip()).exists()) else
         "7z が見つかりません。p7zip-full（Debian/Ubuntu）、p7zip（Fedora/Arch）などを入れてください"},
        {"key": "bottle", "ok": (bottle_dir(home, bottle) / "bottle.yml").exists(),
         "msg": f"ボトル {bottle}" if (bottle_dir(home, bottle) / "bottle.yml").exists() else f"ボトル {bottle} がまだありません"},
    ]
    return rep


def create_bottle(bottle: str, log, home: Path | None = None) -> tuple:
    """Bottles の公式コマンドでゲーム用のボトルを作る。Bottles が必要な部品をダウンロードするので、数分かかることがある。
    (成功?, メッセージ) を返す。"""
    try:
        r = subprocess.run(["flatpak", "run", "--command=bottles-cli", BOTTLES_APP, "new",
                            "--bottle-name", bottle, "--environment", "gaming"],
                           capture_output=True, text=True, timeout=1800, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"ボトルを作れませんでした: {e}"
    if r.returncode != 0:
        return False, "ボトルを作れませんでした: " + (r.stderr or r.stdout)[-300:]
    if not (bottle_dir(home or Path.home(), bottle) / "bottle.yml").exists():
        return False, "コマンドは終わりましたが、ボトルが見つかりません。Bottles を開いて確認してください"
    log(f"ボトル {bottle} を作りました")
    return True, f"ボトル {bottle} を作りました"


def apply_setup(home: Path, root: Path) -> None:
    """ライブラリの置き場（root）を設定ファイルに書く。作品は root/Game、取り込み前は root/inbox。"""
    save_config_key(home, "games_dir", str(root / "Game"))
    save_config_key(home, "inbox_dir", str(root / "inbox"))
    save_config_key(home, "setup_done", True)
    (root / "Game").mkdir(parents=True, exist_ok=True)
    (root / "inbox").mkdir(parents=True, exist_ok=True)


def flatpak_sees(path: Path, timeout: float = 90) -> bool | None:
    """Flatpak 版の Bottles から path が見えるか。見える True / 見えない False / 調べられない None。
    （標準の Bottles は、ホームの中でも、許可されていないフォルダは読めない。見えないと、起動が黙って失敗する）"""
    try:
        r = subprocess.run(["flatpak", "run", "--command=ls", BOTTLES_APP, str(path)], capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.returncode == 0


def access_dir(games: Path, home: Path) -> Path:
    """Bottles に見せるフォルダ。作品の置き場の親（取り込み前・RTP などもまとめて）。ホームそのものを渡すことはしない。"""
    return games if games.parent == home else games.parent


def grant_access_cmd(path: Path) -> list:
    return ["flatpak", "override", "--user", f"--filesystem={path}", BOTTLES_APP]


def grant_access(path: Path) -> tuple:
    """Bottles（Flatpak）に path を読む許可を、このユーザーだけに追加する。(成否, メッセージ)"""
    try:
        r = subprocess.run(grant_access_cmd(path), capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"許可を追加できませんでした: {e}"
    return (True, "許可を追加しました") if r.returncode == 0 else (False, "許可を追加できませんでした: " + (r.stderr or r.stdout).strip()[-300:])


def library_move_plan(items: list, new_root: Path) -> dict:
    """置き場の引っ越しの計画。items は [(今のフォルダ, 新しい置き場での名前), ...]（今ある物だけ）。
    {"moves": [(元, 先)], "problems": [理由]}。先に何かあるとき・自分の中へ入れるとき・同じ場所のときは problems に入れる（何も動かさない）。"""
    moves, problems = [], []
    new_root = Path(new_root)
    for src, name in items:
        src = Path(src)
        if not src.exists():
            continue
        dst = new_root / name
        if src.resolve() == dst.resolve():
            continue
        if dst.exists() and any(dst.iterdir()):
            problems.append(f"移し先に、すでに中身のあるフォルダがあります: {dst}")
        elif str(dst.resolve()).startswith(str(src.resolve()) + os.sep):
            problems.append(f"移し先が、移すフォルダの中になっています: {dst}")
        else:
            moves.append((src, dst))
    return {"moves": moves, "problems": problems}


def _tree_stats(p: Path) -> tuple:
    n = size = 0
    for r, _d, files in os.walk(p):
        for f in files:
            n += 1
            try:
                size += (Path(r) / f).lstat().st_size
            except OSError:
                pass
    return n, size


def move_library(moves: list, log=print) -> None:
    """計画どおりに移す。同じドライブなら名前の付け替えだけ。別のドライブなら、コピー→件数と容量を確かめる→元を消す。
    途中で失敗したら例外（元は消していない）。"""
    for src, dst in moves:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            dst.rmdir()  # 中身が空のときだけ（計画で確認済み）
        try:
            os.rename(src, dst)
            log(f"移しました: {src} → {dst}")
            continue
        except OSError:
            pass
        log(f"別のドライブへコピーします（時間がかかります）: {src}")
        shutil.copytree(src, dst, symlinks=True)
        if _tree_stats(src) != _tree_stats(dst):
            shutil.rmtree(dst, ignore_errors=True)
            raise OSError(f"コピーの件数か容量が合いませんでした。元は消していません: {src}")
        shutil.rmtree(src)
        log(f"移しました: {src} → {dst}")


def set_bottles_dir_override(p: Path | None) -> None:
    global _BOTTLES_OVERRIDE
    _BOTTLES_OVERRIDE = p


def bottles_root(home: Path) -> Path:
    """ボトルの置き場。指定があればそれ、無ければ Bottles 自身の設定（custom_bottles_path）、無ければ Flatpak 版の標準の場所。"""
    if _BOTTLES_OVERRIDE:
        return _BOTTLES_OVERRIDE
    try:
        m = re.search(r"^custom_bottles_path:\s*(.+?)\s*$", (home / BOTTLES_FLATPAK / "data.yml").read_text(encoding="utf-8"), re.M)
        if m and m.group(1).strip("'\""):
            return Path(m.group(1).strip("'\""))
    except OSError:
        pass
    return home / BOTTLES_FLATPAK / "bottles"


def bottle_dir(home: Path, bottle: str) -> Path:
    return bottles_root(home) / bottle


# ---------------------------------------------------------------- ボトルの後片づけ・ランナー・フォント
def bottle_leftovers(bottle: str, home: Path, own_pids: set, prefixes: list | None = None) -> list:
    """ボトルの Wine プロセスと、その箱（bwrap/bottles-cli）の残りを探す。
    prefixes を渡したとき（umu 版）は、その WINEPREFIX を持つ Wine だけを探す（Bottles の箱は見ない）。"""
    prefs = {f"WINEPREFIX={p}".encode() for p in prefixes} if prefixes is not None else {f"WINEPREFIX={bottle_dir(home, bottle)}".encode()}
    out = []
    for e in Path("/proc").iterdir():
        if not e.name.isdigit() or int(e.name) in own_pids:
            continue
        try:
            cmd = (e / "cmdline").read_bytes().split(b"\0")
            env = (e / "environ").read_bytes().split(b"\0")
            comm = (e / "comm").read_text().strip()
            state = (e / "stat").read_text().rsplit(")", 1)[1].split()[0]
        except (OSError, IndexError):
            continue
        if state == "Z":
            continue
        is_box = prefixes is None and b"bottles-cli" in cmd and bottle.encode() in cmd
        if is_box or any(x.rstrip(b"/") in prefs for x in env if x.startswith(b"WINEPREFIX=")):  # Proton は末尾に / を付けて渡す
            out.append({"pid": int(e.name), "comm": comm, "cmd": b" ".join(cmd)[:120].decode("utf-8", "replace")})
    return out


def own_pid_chain() -> set:
    pids, pid = set(), os.getpid()
    while pid > 1:
        pids.add(pid)
        try:
            pid = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            break
    return pids


def kill_pids(pids: list, wait: float = 5.0) -> None:
    for p in pids:
        try:
            os.kill(p, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
    deadline = time.time() + wait
    while time.time() < deadline and any(Path(f"/proc/{p}").exists() for p in pids):
        time.sleep(0.3)
    for p in pids:
        if Path(f"/proc/{p}").exists():
            try:
                os.kill(p, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


def bottle_runner(bottle_dir: Path) -> str | None:
    try:
        m = re.search(r"^Runner:\s*(\S+)\s*$", (bottle_dir / "bottle.yml").read_text(encoding="utf-8"), re.M)
        return m.group(1) if m else None
    except OSError:
        return None


def installed_runners(home: Path) -> list:
    d = home / BOTTLES_FLATPAK / "runners"
    return sorted(p.name for p in d.iterdir() if p.is_dir()) if d.is_dir() else []


def set_runner(bottle: str, runner: str, log) -> bool:
    log(f"ボトルのランナーを {runner} に切り替えます（Bottles の公式の方法）")
    r = subprocess.run(["flatpak", "run", "--command=bottles-cli", "com.usebottles.bottles",
                        "edit", "-b", bottle, "--runner", runner],
                       capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        log("ランナーの切り替えに失敗: " + (r.stderr or r.stdout)[-200:])
        return False
    return True


def _vkey(name: str) -> list:
    """ランナー名の版番号の並べ替え用（soda-9.0-1 < soda-11.0-10）。"""
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.findall(r"\d+|[A-Za-z]+", name)]


def standard_runner(installed: list, current: str | None = None) -> str | None:
    """Bottles の標準の版（soda の一番新しいもの）。無ければ今のボトルの版、それも無ければ入っている中で一番新しいもの。
    新しい版のダウンロードはしない（ボトルが持っているものだけから選ぶ）。"""
    soda = sorted((r for r in installed if r.startswith("soda-")), key=_vkey)
    if soda:
        return soda[-1]
    if current in installed:
        return current
    return sorted(installed, key=_vkey)[-1] if installed else None


def plan_runner(want: str | None, default: str | None, installed: list, current: str | None) -> tuple:
    """起動に使うランナーを決める。(目標のランナー or None, 利用者に見せる説明) を返す。
    作品の指定 → 既定 → Bottles標準 の順で、ボトルに入っているものだけを使う。None は「切り替えない」。"""
    if want and want in installed:
        return want, ""
    note = f"指定のランナー {want} がボトルに無いので、" if want else ""
    if default and default in installed:
        return default, (note + f"既定の {default} を使います") if note else ""
    if not want and not default and current in installed:
        return current, ""
    fb = standard_runner(installed, current)
    if fb is None:
        return None, "ボトルにランナーが1つも見つからないので、切り替えずに起動します"
    why = f"既定のランナー {default} がボトルに無い" if default else "既定のランナーが決まっていない"
    return fb, note + f"{why}ので、Bottles標準の {fb} を使います"


def align_runner(bottle: str, bottle_dir: Path, home: Path, want: str | None, default: str | None, log,
                 set_fn=None, leftovers_fn=None) -> bool:
    """起動前にボトルのランナーを、作品の指定（無ければ既定）へ揃える。揃った（または切り替え不要）なら True。
    ボトルの Wine が動いている間は切り替えを断る（動いているゲームの足元を変えないため）。"""
    set_fn = set_fn or set_runner
    leftovers_fn = leftovers_fn or bottle_leftovers
    cur = bottle_runner(bottle_dir)
    target, note = plan_runner(want, default, installed_runners(home), cur)
    if note:
        log(note)
    if target is None or target == cur:
        return True
    left = leftovers_fn(bottle, home, own_pid_chain())
    if left:
        log(f"ボトル {bottle} で Wine が動いているので、ランナーを {cur} から {target} へは切り替えません"
            f"（動いているゲームを壊さないため）。ゲームを終えて、残りを片づけてからやり直してください")
        return False
    log(f"ランナーを {cur} から {target} に切り替えます")
    try:
        ok = set_fn(bottle, target, log)
    except Exception as e:  # noqa: BLE001  タイムアウトなど
        log(f"ランナーの切り替えで例外: {e}")
        return False
    if ok and bottle_runner(bottle_dir) != target:
        log(f"切り替えたはずですが、ボトルの設定が {bottle_runner(bottle_dir)} のままです")
        return False
    return ok


def load_settings(data: Path) -> dict:
    try:
        d = json.loads((data / "settings.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_setting(data: Path, key: str, value) -> None:
    st = load_settings(data)
    st[key] = value
    data.mkdir(parents=True, exist_ok=True)
    tmp = data / "settings.json.tmp"
    tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, data / "settings.json")


FONT_KEY = r"HKEY_CURRENT_USER\Software\Wine\Fonts\Replacements"
FONT_NAMES = ("MS UI Gothic", "MS Gothic", "MS PGothic", "MS Mincho", "MS PMincho",
              "Meiryo", "Meiryo UI", "Yu Gothic", "Yu Gothic UI", "MS Shell Dlg")
FONT_TO = "Noto Sans CJK JP"


BUNDLED_FONT_FILE = "NotoSansJP-VF.ttf"
BUNDLED_FONT_FAMILY = "Noto Sans JP"


def bundled_font(app_dir: Path) -> Path | None:
    """AppImage に同梱している日本語フォント（Noto Sans JP、SIL OFL）。ソースから動かしているときは無い。"""
    p = app_dir / "fonts" / BUNDLED_FONT_FILE
    return p if p.is_file() else None


def install_bundled_font(bottle_dir: Path, font_file: Path, log=print) -> bool:
    """同梱フォントをボトルの C:\\windows\\Fonts へ置く（Wine は起動時にここを読む）。ゲームの実行中でなければ安全。"""
    try:
        dest = bottle_dir / "drive_c" / "windows" / "Fonts"
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(font_file, dest / font_file.name)
    except OSError as e:
        log(f"フォントを置けませんでした: {e}")
        return False
    log(f"日本語フォント（{BUNDLED_FONT_FAMILY}）をボトルに入れました")
    return True


def font_status(bottle_dir: Path, family: str | None = None) -> bool:
    family = family or FONT_TO
    try:
        txt = (bottle_dir / "user.reg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    m = re.search(r"\[Software\\\\Wine\\\\Fonts\\\\Replacements\][^\n]*\n(.*?)(?:\n\[|\Z)", txt, re.S)
    return bool(m) and all(f'"{n}"="{family}"' in m.group(1) for n in FONT_NAMES if n != "MS Shell Dlg")


def apply_fonts(bottle: str, bottle_dir: Path, log, family: str | None = None) -> bool:
    """ボトルに日本語フォントの代替を入れる。user.reg / system.reg を先に控える。"""
    family = family or FONT_TO
    stamp = now_stamp()
    for f in ("user.reg", "system.reg"):
        shutil.copy2(bottle_dir / f, bottle_dir / f"{f}.bak-{stamp}")
    log(f"レジストリを控えました（*.bak-{stamp}）")
    for name in FONT_NAMES:
        r = subprocess.run(["flatpak", "run", "--command=bottles-cli", "com.usebottles.bottles", "reg", "add",
                            "-b", bottle, "-k", FONT_KEY, "-v", name, "-d", family, "-t", "REG_SZ"],
                           capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)
        if r.returncode != 0:
            log(f"{name} の設定に失敗: " + (r.stderr or r.stdout)[-200:])
            return False
    ok = font_status(bottle_dir, family)
    log("日本語フォントの代替を設定しました" if ok else "設定後の確認で反映が見えませんでした")
    return ok


# ---------------------------------------------------------------- セーブ
SAVE_DIR_RE = re.compile(r"^(save|saves|savedata|save_data|savefile|savefiles|userdata|user_data|セーブ|セーブデータ)$", re.I)
SAVE_FILE_RE = re.compile(r"^((save|sav)\w*\.(rvdata2?|rxdata|rpgsave|sav|dat|sdt|ksd|json|bin|rsv)|"
                          r"(global|config|file\d+)\.rpgsave)$", re.I)
BOTTLE_SKIP = {"microsoft", "temp", "packages", "crashdumps", "d3dscache", "wine", "mono", "gecko", "fontconfig",
               "cache", "programs", "history", "inetcache", "connecteddevicesplatform", "comms", "mozilla"}


def _n(s: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s)).lower()


def save_tokens(game_dir: Path, title: str, exe_stem: str) -> set:
    toks = {title, exe_stem, re.split(r"[～〜~\-–—\s]", title)[0]}
    for info in game_dir.glob("*_Data/app.info"):  # Unity: 1 行目=会社名 2 行目=製品名
        try:
            toks.update(x.strip() for x in info.read_text(encoding="utf-8", errors="replace").splitlines()[:2])
        except OSError:
            pass
    return {t for t in (_n(x) for x in toks if x) if len(t) >= 3}


def find_save_candidates(game_dir: Path, bottle_dir: Path, tokens: set) -> list:
    out = []
    # ゲームのフォルダの中（深さ 3 まで）
    base = game_dir.resolve()
    for dp, dns, fns in os.walk(base):
        depth = len(Path(dp).relative_to(base).parts)
        keep = []
        for d in dns:
            p = Path(dp) / d
            if SAVE_DIR_RE.match(d) and not os.path.islink(p):
                out.append({"where": "game", "rel": str(p.relative_to(base)), "size": dir_size(p), "dir": True})
            elif depth < 2 and not os.path.islink(p):
                keep.append(d)
        dns[:] = keep
        for f in fns:
            p = Path(dp) / f
            if SAVE_FILE_RE.match(f) and depth <= 3 and not os.path.islink(p):
                out.append({"where": "game", "rel": str(p.relative_to(base)), "size": p.stat().st_size, "dir": False})
    # ボトルのユーザーフォルダ（AppData と Documents）
    users = bottle_dir / "drive_c" / "users"
    roots = ("AppData/Roaming", "AppData/Local", "AppData/LocalLow", "Documents", "Saved Games", "My Documents")
    if users.is_dir():
        for u in sorted(p for p in users.iterdir() if p.is_dir() and not p.is_symlink() and p.name != "Public"):  # Proton は <ユーザー名> を steamuser への別名にする。二重に拾わない
            for r in roots:
                rd = u / r
                if not rd.is_dir() or os.path.islink(rd):
                    continue
                for e in sorted(rd.iterdir()):
                    if e.name.lower() in BOTTLE_SKIP or os.path.islink(e):
                        continue
                    n = _n(e.name)
                    hit = n and any(t in n or (n in t and len(n) >= 3) for t in tokens)
                    if hit:
                        out.append({"where": "bottle", "rel": str(e.relative_to(bottle_dir)), "size": dir_size(e) if e.is_dir() else e.stat().st_size, "dir": e.is_dir()})
                    elif e.is_dir() and r != "Documents":  # 会社名/製品名 の 2 段目（Unity の LocalLow など）
                        for c in sorted(e.iterdir()):
                            m = _n(c.name)
                            if m and not os.path.islink(c) and any(t in m or (m in t and len(m) >= 3) for t in tokens):
                                out.append({"where": "bottle", "rel": str(c.relative_to(bottle_dir)),
                                            "size": dir_size(c) if c.is_dir() else c.stat().st_size, "dir": c.is_dir()})
    return out


def _target(c: dict, game_dir: Path, bottle_dir: Path) -> Path:
    root = game_dir if c["where"] == "game" else bottle_dir
    p = (root / c["rel"])
    real = p.resolve()
    if root.resolve() not in real.parents and real != root.resolve():
        raise RuntimeError("範囲外のパスです: " + c["rel"])
    return p


def backup_saves(cands: list, game_dir: Path, bottle_dir: Path, dest: Path, label: str) -> dict:
    dest.mkdir(parents=True, exist_ok=True)
    entries = []
    for i, c in enumerate(cands):
        src = _target(c, game_dir, bottle_dir)
        if not src.exists():
            continue
        to = dest / "data" / str(i) / src.name
        to.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, to, symlinks=True)
        else:
            shutil.copy2(src, to)
        entries.append({"where": c["where"], "rel": c["rel"], "dir": src.is_dir(), "idx": i, "name": src.name})
    m = {"label": label, "time": datetime.now(JST).isoformat(timespec="seconds"), "entries": entries,
         "note": "Unity の PlayerPrefs（レジストリに入るセーブ）は含みません"}
    write_manifest(dest, m)
    return m


def restore_saves(backup: Path, game_dir: Path, bottle_dir: Path, log) -> int:
    m = json.loads((backup / "manifest.json").read_text(encoding="utf-8"))
    safety = backup.parent / f"{backup.name}-restore前の控え-{now_stamp()}"
    n = 0
    for e in m["entries"]:
        tgt = _target(e, game_dir, bottle_dir)
        src = backup / "data" / str(e["idx"]) / e["name"]
        if not src.exists():
            continue
        if tgt.exists():  # 上書き前の今のセーブを別に控える
            keep = safety / str(e["idx"]) / tgt.name
            keep.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(tgt, keep, symlinks=True) if tgt.is_dir() else shutil.copy2(tgt, keep)
            shutil.rmtree(tgt) if tgt.is_dir() else tgt.unlink()
        tgt.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, tgt, symlinks=True) if e["dir"] else shutil.copy2(src, tgt)
        n += 1
    log(f"セーブを復元しました（{n} か所）。復元前の状態は {safety.name} に控えています" if safety.exists()
        else f"セーブを復元しました（{n} か所）")
    return n


# ---------------------------------------------------------------- 分割ファイル・パスワード（2026-12-20 追加）
class NeedPassword(Exception):
    """展開にパスワードが要る（wrong=True なら、渡したパスワードが違った）。"""

    def __init__(self, wrong: bool = False):
        super().__init__("パスワードが違います" if wrong else "パスワードが必要です")
        self.wrong = wrong


PW_WORDS = re.compile(r"(wrong password|enter password|encrypted|password)", re.I)
MISSING_WORDS = re.compile(r"(cannot find volume|missing volume|unexpected end of archive|"
                           r"headers error|there are some data after the end|is not supported archive)", re.I)


def seven_zip(args: list, timeout: int = 3600) -> subprocess.CompletedProcess:
    return subprocess.run([sevenzip(), *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout)


def multipart_ready(first: Path) -> tuple:
    """分割ファイルの最初のパーツを 7z で開いて、次のパーツが全部そろっているかを確かめる。(そろっている?, 説明)"""
    r = seven_zip(["l", "-slt", "-p-", str(first)], timeout=300)
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0 and is_password_failure(out):
        return True, "パスワード付きです（展開のときに聞きます）"  # 名前まで暗号化されていて、中身は見えない
    if r.returncode != 0 or MISSING_WORDS.search(out):
        line = next((x for x in out.splitlines() if MISSING_WORDS.search(x) or "ERROR" in x), "")
        return False, "パーツが足りないか、壊れています" + (f"（{line.strip()[:80]}）" if line else "")
    return True, "全パーツがそろっています"


def is_password_failure(out: str) -> bool:
    return bool(re.search(r"(wrong password|enter password|can not open encrypted archive|cannot open encrypted archive)", out, re.I))


def multipart_family_key(name: str) -> str | None:
    """分割ファイルの「同じ作品のパーツ」を見分ける鍵（拡張子まわりを取った名前）。分割でなければ None。"""
    n = name
    for pat in (r"\.part0*\d+\.(exe|rar)$", r"\.(7z|zip)\.0*\d+$", r"\.r\d\d$"):
        if re.search(pat, n, re.I):
            return unicodedata.normalize("NFC", re.sub(pat, "", n, flags=re.I)).lower()
    return None


# ---------------------------------------------------------------- 作品ごとのロケール
LOCALES = {
    "": ("既定（今のまま）", {}),
    "ja": ("日本語を強制（LANG と LC_ALL などを ja_JP.UTF-8 に）",
           {"LANG": "ja_JP.UTF-8", "LC_ALL": "ja_JP.UTF-8", "LC_CTYPE": "ja_JP.UTF-8", "LC_MESSAGES": "ja_JP.UTF-8"}),
}


def locale_env_args(locale: str | None) -> list:
    """flatpak run に渡す --env= の並び。Bottles が Wine へ引き継ぐ変数（LANG, LC_ALL, LC_CTYPE, LC_MESSAGES）だけを使う。"""
    return [f"--env={k}={v}" for k, v in LOCALES.get(locale or "", LOCALES[""])[1].items()]


# ---------------------------------------------------------------- RPGツクールの RTP（公式配布のものだけ）
RTP_HOST = "cdn.tkool.jp"
RTP_PAGE = "https://rpgmakerofficial.com/support/rtp/"
RTP_SOURCES = {  # 公式ページ（rpgmakerofficial.com/support/rtp/）に載っているものだけ。サイズは 2026-12-20 に確認
    "vxace": {"name": "RPGツクール VX Ace RTP", "url": f"https://{RTP_HOST}/updata/rtp/vxace_rtp100.zip", "mb": 195,
              "reg": r"enterbrain\\\\rgss3\\\\rtp", "ini": ("RTP", "RPGVXAce")},
    "vx": {"name": "RPGツクール VX RTP", "url": f"https://{RTP_HOST}/updata/rtp/vx_rtp202.zip", "mb": 37,
           "reg": r"enterbrain\\\\rgss2\\\\rtp", "ini": ("RTP", "RPGVX")},
    "xp": {"name": "RPGツクール XP RTP", "url": f"https://{RTP_HOST}/updata/rtp/xp_rtp103.zip", "mb": 22,
           "reg": r"enterbrain\\\\rgss\\\\rtp", "ini": ("RTP1", "Standard")},
    "2003": {"name": "RPGツクール 2003 RTP", "url": f"https://{RTP_HOST}/updata/rtp/2003rtp.zip", "mb": 15,
             "reg": r"enterbrain\\\\rpg2003", "ini": None},
    "2000": {"name": "RPGツクール 2000 RTP", "url": f"https://{RTP_HOST}/updata/rtp/2000rtp.zip", "mb": 12,
             "reg": r"ascii\\\\rpg2000", "ini": None},
}


def rtp_url_allowed(url: str) -> bool:
    """公式の配布元（https の cdn.tkool.jp の RTP の置き場）以外からは落とさない。"""
    from urllib.parse import urlparse
    u = urlparse(url)
    return u.scheme == "https" and u.hostname == RTP_HOST and u.path.startswith("/updata/rtp/") and ".." not in u.path


def rtp_installed(bottle_dir: Path) -> dict:
    """ボトルのレジストリ（system.reg）に、各 RTP の登録があるか。{'vxace': True, ...}"""
    try:
        txt = (bottle_dir / "system.reg").read_text(encoding="utf-8", errors="replace").lower()
    except OSError:
        return {k: False for k in RTP_SOURCES}
    return {k: bool(re.search(r"\[software\\\\(wow6432node\\\\)?" + v["reg"], txt)) for k, v in RTP_SOURCES.items()}


def rtp_needed(game_dir: Path) -> str | None:
    """作品が必要とする RTP の種類。Game.ini の RTP= / RTP1= から分かる分だけ（2000/2003 は区別できないので None）。"""
    for ini in list(game_dir.glob("Game.ini")) + list(game_dir.glob("game.ini")):
        try:
            txt = ini.read_bytes().decode("cp932", errors="replace")
        except OSError:
            continue
        for key, val in re.findall(r"^\s*(RTP\d?)\s*=\s*(.*?)\s*$", txt, re.M | re.I):
            for k, v in RTP_SOURCES.items():
                if v["ini"] and key.upper() == v["ini"][0] and v["ini"][1].lower() == val.lower():
                    return k
    return None


def fetch_rtp(kind: str, dest_dir: Path, log, opener=urllib.request.urlopen) -> tuple:
    """公式の RTP を dest_dir に落として (パス, sha256) を返す。公式の配布元以外は拒否する。"""
    import hashlib
    url = RTP_SOURCES[kind]["url"]
    if not rtp_url_allowed(url):
        raise RuntimeError("公式の配布元ではないので落としません: " + url)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / url.rsplit("/", 1)[1]
    h = hashlib.sha256()
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with opener(req, timeout=60) as r:
        if getattr(r, "geturl", None) and not rtp_url_allowed(r.geturl()):
            raise RuntimeError("別の場所に転送されたので止めました: " + r.geturl())
        with open(dest.with_suffix(".part"), "wb") as f:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                h.update(b)
                f.write(b)
    dest.with_suffix(".part").replace(dest)
    log(f"ダウンロード完了: {dest.name}（{human(dest.stat().st_size)} / SHA-256 {h.hexdigest()[:16]}…）")
    return dest, h.hexdigest()

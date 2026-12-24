#!/usr/bin/env python3
"""DL Shelf: DLsite向けの非公式ツール。ブラウザでDL → 展開 → 配置 → ライブラリ → 起動 を1つにまとめる。

配置: ~/Games/Game/<サークル名>/<作品名>/   取り込み前の置き場: ~/Games/inbox/
起動: Bottles (Flatpak版) のボトルで exe を実行する（ボトル名は既定で "Games"）。
ログイン情報はこのアプリ専用のプロファイル (~/.local/share/dl-shelf/profile) に残る。
パスやボトル名は ~/.config/dl-shelf/config.json か環境変数 DLSHELF_* で変えられる（README 参照）。
"""
import atexit
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from PyQt6.QtCore import QObject, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QDesktopServices, QFont, QGuiApplication, QIcon, QPainter, QPixmap
from PyQt6.QtWebEngineCore import QWebEngineDownloadRequest, QWebEnginePage, QWebEngineProfile
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QProgressDialog, QPushButton, QTabWidget, QToolButton, QVBoxLayout, QWidget,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gamepad  # noqa: E402  コントローラ（SDL2）の入力。無い環境では何もしない
import addons  # noqa: E402  追加機能（AntiMicroX など）の取得・更新・削除
import padmap  # noqa: E402  作品ごとの「ボタン→キー」割り当て（AntiMicroX）
import vulkan  # noqa: E402  Vulkan が使えるかの確認
import winicon  # noqa: E402  X11 の窓にアイコンを持たせる（_NET_WM_ICON）
import shelf_core as core  # noqa: E402  パッチ・更新確認・セーブ・ボトルの後片づけ（画面を持たない部分）
import umu_runtime as umu  # noqa: E402  umu + Proton の取得・起動（画面を持たない部分）

HOME = Path.home()
APP_DIR = Path(__file__).resolve().parent
APP_VERSION = core.app_version(APP_DIR)
START_URL = "https://www.dlsite.com/maniax/"
BOUGHT_URL = "https://www.dlsite.com/maniax/mypage/userbuy"


def configure() -> None:
    """設定（優先順位: 環境変数 DLSHELF_* > 設定ファイル > 既定値）を読んで、パス類の変数を決める。初回の案内のあとにも呼ぶ。"""
    global CFG, GAMES, INBOX, DATA, BOTTLE, BACKEND, LIB_JSON, COVERS, BOTTLE_DIR, PATCH_BACKUPS, SAVE_BACKUPS, UPDATE_STATE, RTP_DIR
    CFG = core.load_config(HOME)
    GAMES = core.cfg_path(CFG, "games_dir", "DLSHELF_GAMES", HOME / "Games" / "Game")
    INBOX = core.cfg_path(CFG, "inbox_dir", "DLSHELF_INBOX", HOME / "Games" / "inbox")
    DATA = core.cfg_path(CFG, "data_dir", "DLSHELF_DATA", HOME / ".local" / "share" / "dl-shelf")
    BOTTLE = os.environ.get("DLSHELF_BOTTLE") or CFG.get("bottle") or "Games"
    bd = os.environ.get("DLSHELF_BOTTLES_DIR") or CFG.get("bottles_dir")
    core.set_bottles_dir_override(Path(str(bd)).expanduser() if bd else None)
    LIB_JSON = DATA / "library.json"
    COVERS = DATA / "covers"
    BOTTLE_DIR = core.bottle_dir(HOME, BOTTLE)
    # 動かす土台。設定 backend（umu / bottles）> 旧ボトルがあれば bottles（更新で勝手に環境を変えない）> umu
    BACKEND = os.environ.get("DLSHELF_BACKEND") or CFG.get("backend") or ("bottles" if (BOTTLE_DIR / "bottle.yml").exists() else "umu")
    if BACKEND == "umu":
        BOTTLE_DIR = umu.prefix_dir(DATA)  # Wine の中身（drive_c・user.reg など）の場所。セーブ探し・フォント・RTP がここを見る
    PATCH_BACKUPS = core.cfg_path(CFG, "backups_dir", "DLSHELF_BACKUPS", GAMES.parent / "patch-backups")  # 上書き前の退避
    SAVE_BACKUPS = core.cfg_path(CFG, "saves_dir", "DLSHELF_SAVES", GAMES.parent / "save-backups")
    UPDATE_STATE = DATA / "update-check.json"
    RTP_DIR = core.cfg_path(CFG, "rtp_dir", "DLSHELF_RTP", GAMES.parent / "rtp")  # 公式 RTP のダウンロードと展開先


configure()
LIB_LOCK = threading.RLock()
PATCH_WORDS = re.compile(r"(パッチ|アップデート|更新|修正|追加DLC|DLC|patch|update)", re.I)
ARCHIVE_EXT = (".zip", ".rar", ".7z", ".exe", ".lzh")
JUNK_EXE = re.compile(
    r"(UnityCrashHandler|notification_helper|unins\d*|crashpad|vc_?redist|dxwebsetup|"
    r"dotnetfx|ndp\d|vcredist|setup_?helper|nwjc|chromedriver)", re.I)
INSTALLER_EXE = re.compile(r"(^|[^a-z])(setup|install)", re.I)
SITES = ("maniax", "home", "soft", "girls", "bl", "pro", "books")


def safe(name: str, limit: int = 80) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .")
    return (name or "_")[:limit].rstrip(" .")


def load_lib() -> dict:
    try:
        return json.loads(LIB_JSON.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_lib(lib: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    LIB_JSON.write_text(json.dumps(lib, ensure_ascii=False, indent=1), encoding="utf-8")


def datetime_jst() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() + 9 * 3600))


def update_entry(key: str, **fields) -> None:
    """ライブラリの 1 作品の項目だけを、他の処理とぶつからないように書き換える。"""
    with LIB_LOCK:
        lib = load_lib()
        lib.setdefault(key, {}).update(fields)
        save_lib(lib)


def fetch_meta(rj: str) -> dict | None:
    """作品コードから作品名・サークル名・表紙URLを DLsite の公開情報で取る。取れなければ None。"""
    for site in SITES:
        url = f"https://www.dlsite.com/{site}/api/=/product.json?workno={rj}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                data = json.loads(r.read().decode("utf-8"))
        except Exception:
            continue
        if isinstance(data, list) and data and isinstance(data[0], dict) and data[0].get("work_name"):
            x = data[0]
            img = (x.get("image_main") or {}).get("url") if isinstance(x.get("image_main"), dict) else None
            if img and img.startswith("//"):
                img = "https:" + img
            return {"title": x["work_name"], "maker": x.get("maker_name") or "不明", "cover": img}
    return None


def fetch_cover(rj: str, url: str | None) -> None:
    if not url:
        return
    COVERS.mkdir(parents=True, exist_ok=True)
    dest = COVERS / f"{rj}.jpg"
    if dest.exists():
        return
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            dest.write_bytes(r.read())
    except Exception:
        pass


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKC", t).lower()
    return re.sub(r"[\s\u3000～〜~!！?？・:：\-_【】\[\]()（）]", "", t)


def search_candidates(title: str) -> list[str]:
    """作品名でDLsiteを検索して、作品コードの候補を返す（公開の検索ページを読む）。"""
    words = re.split(r"[～〜~\-―:：]", title)[0].strip() or title
    url = ("https://www.dlsite.com/maniax/fsr/=/language/jp/keyword/" + urllib.parse.quote(words[:40])
           + "/order%5B0%5D/trend/options_and_or/and/per_page/30/page/1/from/fs.header")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Cookie": "adultchecked=1",
                                                   "Accept-Language": "ja"})
        with urllib.request.urlopen(req, timeout=20) as r:
            html = r.read().decode("utf-8", "replace")
    except Exception:
        return []
    return list(dict.fromkeys(re.findall(r'data-product_id="((?:RJ|VJ|BJ)\d{6,8})"', html)))[:8]


def match_rj(maker: str, title: str):
    """フォルダのサークル名・作品名に合う作品コードを探す。自信が持てなければ None。"""
    best = None
    for rj in search_candidates(title):
        meta = fetch_meta(rj)
        if not meta:
            continue
        t_score = difflib.SequenceMatcher(None, _norm(title), _norm(meta["title"])).ratio()
        contains = _norm(title)[:12] and _norm(title)[:12] in _norm(meta["title"])
        maker_ok = _norm(maker) != "" and (_norm(maker) == _norm(re.sub(r"[（(][^（）()]*[）)]", "", meta["maker"]))
                                           or _norm(maker) in _norm(meta["maker"]))
        score = t_score + (0.5 if maker_ok else 0) + (0.2 if contains else 0)
        if (maker_ok and (t_score >= 0.45 or contains)) or t_score >= 0.9:
            if not best or score > best[0]:
                best = (score, rj, meta)
    return best


def find_covers(log) -> int:
    """作品コード不明の作品について、コードと表紙を探して library.json に書く。"""
    lib = load_lib()
    found = 0
    for it in scan_library():
        info = lib.get(it["key"], {})
        if info.get("rj") or info.get("rj_tried"):
            continue
        time.sleep(1.5)  # DLsite に負担をかけない
        res = match_rj(it["maker"], it["title"])
        ent = lib.setdefault(it["key"], {})
        if res:
            _, rj, meta = res
            ent["rj"] = rj
            fetch_cover(rj, meta.get("cover"))
            found += 1
            log(f"見つかりました: {it['title']} → {rj}（{meta['title'][:30]}）")
        else:
            ent["rj_tried"] = True
            log(f"見つかりません: {it['title']}")
        save_lib(lib)
    return found


def extract(archive: Path, dest: Path, password: str | None = None) -> None:
    """zip は cp932 の名前に対応して展開し、ほかは 7z（rar・分割・パスワード付きも）で展開する。
    パスワードが要る／違うときは core.NeedPassword を投げる。"""
    if archive.suffix.lower() == ".zip" and not password:
        try:
            with zipfile.ZipFile(archive, metadata_encoding="cp932") as z:
                # Windows で作られた zip は区切りが "\\" のことがある。"/" に直して、外へ出る名前は捨てる
                for info in z.infolist():
                    name = info.filename.replace("\\", "/")
                    if name.startswith("/") or ".." in Path(name).parts:
                        continue
                    target = dest / name
                    if name.endswith("/") or info.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(info) as src, open(target, "wb") as out:
                        shutil.copyfileobj(src, out, 1 << 20)
            return
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError):
            pass
    cmd = [core.sevenzip(), "x", "-y", f"-o{dest}"] + ([f"-p{password}"] if password else []) + [str(archive)]
    r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        out = (r.stderr or "") + (r.stdout or "")
        if core.is_password_failure(out):
            raise core.NeedPassword(wrong=bool(password))
        raise RuntimeError("展開に失敗: " + out[-300:])


def extract_asking(archive: Path, dest: Path, ask_password) -> None:
    """extract に、パスワードの聞き直し（最大 4 回）を付けたもの。ask_password(名前, 前回違った?) → 文字列 / None。"""
    pw = None
    for _ in range(4):
        try:
            extract(archive, dest, pw)
            return
        except core.NeedPassword as e:
            if ask_password is None:
                raise RuntimeError("パスワード付きです（取り込みの画面から開くと、パスワードを聞きます）")
            pw = ask_password(archive.name, e.wrong)
            if not pw:
                raise RuntimeError("パスワードが入力されなかったので、やめました")
            for child in dest.iterdir():  # 途中まで出たものを消して、最初からやり直す
                shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink(missing_ok=True)
    raise RuntimeError("パスワードが合いませんでした（4 回）")


def multipart_kind(name: str) -> str | None:
    """'first' = 分割の最初のパーツ / 'other' = 2つ目以降 / None = 単独ファイル"""
    n = name.lower()
    m = re.search(r"\.part0*(\d+)\.(exe|rar)$", n)
    if m:
        return "first" if int(m.group(1)) == 1 else "other"
    m = re.search(r"\.(7z|zip)\.0*(\d+)$", n)
    if m:
        return "first" if int(m.group(2)) == 1 else "other"
    m = re.search(r"\.r(\d\d)$", n)
    if m:
        return "other"
    return None


def pick_exe(folder: Path) -> tuple[Path | None, bool]:
    """起動する exe を選ぶ。戻り値: (exe, インストーラーだけか)"""
    cands = []
    for p in folder.rglob("*.exe"):
        if len(p.relative_to(folder).parts) > 3 or JUNK_EXE.search(p.name):
            continue
        cands.append(p)
    if not cands:
        return None, False
    games = [p for p in cands if not INSTALLER_EXE.search(p.stem)]
    pool = games or cands
    pool.sort(key=lambda p: (len(p.relative_to(folder).parts), -p.stat().st_size))
    return pool[0], not games


def ingest(archive: Path, log, ask_password=None) -> Path | None:
    kind = multipart_kind(archive.name)
    if kind == "other":
        log(f"{archive.name}: 分割の2つ目以降なので、最初のパーツの取り込み時に使います")
        return None
    if kind == "first" or (kind is None and archive.suffix.lower() == ".rar" and archive.with_suffix(".r00").exists()):
        # 全パーツがそろってから展開する（旧式の .rar + .r00 … もここ）
        ok, msg = core.multipart_ready(archive)
        if not ok:
            log(f"{archive.name}: {msg}。残りをダウンロードしたら、もう一度取り込みます（今回は何も変えません）")
            return None
    rjm = re.search(r"(RJ|BJ|VJ|RE)\d{6,8}", archive.name, re.I)
    rj = rjm.group(0).upper() if rjm else None
    meta = fetch_meta(rj) if rj else None
    title = safe(meta["title"]) if meta else safe(re.sub(r"\.(part0*1\.)?(zip|rar|7z|exe|lzh)$", "", archive.name, flags=re.I))
    maker = safe(re.sub(r"[（(][^（）()]*@[^（）()]*[）)]", "", meta["maker"])) if meta else "不明"
    log(f"取り込み: {archive.name} → {maker} / {title}" + ("" if meta else "（作品情報が取れなかったのでファイル名を使います）"))
    GAMES.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="shelf-", dir=GAMES.parent))
    try:
        extract_asking(archive, tmp, ask_password)
        root = tmp
        entries = [e for e in tmp.iterdir() if e.name != "__MACOSX"]
        if len(entries) == 1 and entries[0].is_dir():
            root = entries[0]
        target = GAMES / maker / title
        n = 2
        while target.exists():
            target = GAMES / maker / f"{title} ({n})"
            n += 1
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(root), str(target))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    exe, installer_only = pick_exe(target)
    lib = load_lib()
    key = str(target.relative_to(GAMES))
    lib[key] = {"rj": rj, "exe": str(exe.relative_to(target)) if exe else None,
                "installer": installer_only, "args": lib.get(key, {}).get("args", [])}
    save_lib(lib)
    if meta and rj:
        fetch_cover(rj, meta.get("cover"))
    done = INBOX / "done"
    done.mkdir(parents=True, exist_ok=True)
    try:
        shutil.move(str(archive), str(done / archive.name))
    except OSError:
        pass
    if kind == "first":
        for sib in archive.parent.glob(re.sub(r"\.part0*1\.(exe|rar)$|\.(7z|zip)\.0*1$", "", archive.name, flags=re.I) + "*"):
            if sib != archive and sib.is_file() and multipart_kind(sib.name) == "other":
                try:
                    shutil.move(str(sib), str(done / sib.name))
                except OSError:
                    pass
    if kind is None and archive.suffix.lower() == ".rar":  # 旧式の分割（.rar + .r00 …）の残りのパーツも片づける
        for sib in archive.parent.iterdir():
            if re.fullmatch(re.escape(archive.stem) + r"\.r\d\d", sib.name, re.I):
                try:
                    shutil.move(str(sib), str(done / sib.name))
                except OSError:
                    pass
    log("完了: " + str(target) + ("  ※インストーラー形式です。ライブラリで選んで『インストーラーを実行』" if installer_only else ""))
    return target


def badge_icon(cover: Path | None, update: bool) -> QIcon:
    """表紙（無ければ灰色の板）を作り、更新ありなら右上の角に目立つ『更新』のバッジを描く。"""
    pm = QPixmap(str(cover)) if cover else QPixmap()
    if pm.isNull():
        pm = QPixmap(180, 135)
        pm.fill(QColor("#cfd3d7"))
    if update:
        pm = pm.scaled(180, 135, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QBrush(QColor("#e53935")))
        p.setPen(QColor("#ffffff"))
        r = pm.rect().adjusted(pm.width() - 64, 4, -4, 0)
        r.setHeight(24)
        p.drawRoundedRect(r, 6, 6)
        f = QFont()
        f.setBold(True)
        f.setPixelSize(15)
        p.setFont(f)
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, "更新")
        p.end()
    return QIcon(pm)


SIZES: dict = {}  # フォルダ容量の記憶（並べ替え用。起動中だけ）


def dir_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return f"{n} B"


def related_zips(rj: str) -> list:
    done = INBOX / "done"
    return sorted(done.glob(f"*{rj}*")) if rj and done.is_dir() else []


def delete_work(it: dict, remove_zip: bool) -> str:
    """作品のフォルダを消す。GAMES/サークル/作品 の形のものだけを対象にする。"""
    d = Path(it["dir"])
    if d.parent.parent != GAMES or not d.is_dir():
        raise RuntimeError(f"安全のため削除しません: {d}")
    shutil.rmtree(d)
    try:
        d.parent.rmdir()  # サークルのフォルダが空になったら消す
    except OSError:
        pass
    lib = load_lib()
    lib.pop(it["key"], None)
    save_lib(lib)
    SIZES.pop(it["key"], None)
    removed = 0
    if remove_zip:
        for z in related_zips(it.get("rj", "")):
            try:
                z.unlink()
                removed += 1
            except OSError:
                pass
    return f"削除しました: {it['title']}" + (f"（zip {removed} 件も削除）" if removed else "")


def scan_library() -> list[dict]:
    """GAMES/<サークル>/<作品>/ を走査して、ライブラリの一覧を作る。"""
    lib = load_lib()
    items = []
    if not GAMES.is_dir():
        return items
    for maker in sorted(p for p in GAMES.iterdir() if p.is_dir()):
        for work in sorted(p for p in maker.iterdir() if p.is_dir()):
            key = str(work.relative_to(GAMES))
            info = lib.get(key, {})
            exe = work / info["exe"] if info.get("exe") else None
            installer = info.get("installer", False)
            if not exe or not exe.exists():
                found, installer = pick_exe(work)
                exe = found
            cover = COVERS / f"{info['rj']}.jpg" if info.get("rj") else None
            mtime = work.stat().st_mtime
            items.append({"key": key, "maker": maker.name, "title": work.name, "dir": work,
                          "rj": info.get("rj") or "", "mtime": mtime,
                          "exe": exe, "installer": installer, "args": info.get("args", []),
                          "runner": info.get("runner") or "", "locale": info.get("locale") or "", "own_env": bool(info.get("own_env")), "proton": info.get("proton") or "", "pad": info.get("pad") or "",
                          "site": info.get("site"),
                          "latest": info.get("latest"), "seen": info.get("seen"),
                          "update": core.update_flag(info.get("latest"), info.get("seen"), mtime),
                          "cover": cover if cover and cover.exists() else None})
    return items


def base_game_env() -> dict:
    """ゲーム（Wine）へ渡す環境変数の土台。"""
    env = core.env_without(dict(os.environ), CFG.get("env_remove") or [])  # 設定 env_remove: ゲームへ渡さない環境変数（例: リモートデスクトップの音の設定）
    env["LANG"] = "ja_JP.UTF-8"  # 日本語の作品が前提。作品ごとの指定は起動設定のロケールで
    # 日本語入力（fcitx）は、環境に指定が無いときだけ使う
    for k, v in {"GTK_IM_MODULE": "fcitx", "QT_IM_MODULE": "fcitx", "XMODIFIERS": "@im=fcitx"}.items():
        env.setdefault(k, v)
    return env


def run_in_bottle(exe: Path, args: list[str], cwd: Path | None = None, locale: str | None = None, env_name: str | None = None,
                  proton: str | None = None):
    env = base_game_env()
    if BACKEND == "umu":
        env.update(core.LOCALES.get(locale or "", core.LOCALES[""])[1])  # 作品ごとのロケール（Wine へそのまま渡る）
        env = umu.launch_env(env, DATA, [GAMES, GAMES.parent, RTP_DIR, Path(exe).parent], name=env_name, proton=proton)
        cmd = umu.launch_cmd(DATA, str(exe), args)
    else:
        # 作品ごとのロケール指定は flatpak の --env= で箱の中へ渡す（Bottles が LANG・LC_ALL などを Wine へ引き継ぐ設定）
        cmd = ["flatpak", "run", *core.locale_env_args(locale), "--command=bottles-cli", "com.usebottles.bottles",
               "run", "-b", BOTTLE, "-e", str(exe)]
        if args:
            cmd += ["--", *args]
    # 失敗の理由が残るように、出力は DATA/last-launch.log に残す（直近の1回分）
    try:
        out = open(DATA / "last-launch.log", "wb")
    except OSError:
        out = subprocess.DEVNULL
    proc = subprocess.Popen(cmd, env=env, cwd=str(cwd or exe.parent), stdin=subprocess.DEVNULL,
                            stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
    if out is not subprocess.DEVNULL:
        out.close()
    RUNNING.append(proc)
    return proc


def wine_prefixes() -> list:
    """このアプリが使う Wine の WINEPREFIX の候補（umu は prefix と prefix/pfx の両方が環境変数に現れる。専用環境もすべて含む）。"""
    if BACKEND != "umu":
        return [BOTTLE_DIR]
    return [x for r in umu.all_prefix_roots(DATA) for x in (r, r / "pfx")]


def default_proton() -> str:
    """作品ごとに指定が無いときの Proton。メニューで変えていなければ、固定した既定の版。"""
    return core.load_settings(DATA).get("default_proton") or umu.PROTON_NAME


def proton_for(it: dict | None) -> str:
    return (it.get("proton") if it else None) or default_proton()


def env_name_for(it: dict | None) -> str | None:
    """作品が専用環境を使うなら、その環境の名前。共通の環境なら None（umu 版だけ）。
    既定と違う Proton を選んだ作品は、共通の環境を（既定の版のまま）守るため、専用環境で動かす。"""
    if BACKEND != "umu" or not it:
        return None
    return umu.env_name(it["key"]) if it.get("own_env") or proton_for(it) != default_proton() else None


def env_kwargs(it: dict | None) -> dict:
    """run_in_bottle に渡す、作品の環境と Proton の指定（umu 版だけ）。"""
    return {"env_name": env_name_for(it), "proton": proton_for(it)} if BACKEND == "umu" else {}


def work_prefix_dir(it: dict | None = None) -> Path:
    """作品が使う Wine の中身（drive_c・user.reg など）の場所。セーブ探し・RTP の確認はここを見る。"""
    return umu.prefix_dir(DATA, env_name_for(it)) if BACKEND == "umu" else BOTTLE_DIR


def ensure_own_env(name: str, log, proton: str | None = None) -> tuple:
    """専用環境が無ければ作る（Wine の初期化と日本語フォント）。作品の最初の起動の前に呼ぶ。(成否, メッセージ)"""
    if umu.status(DATA, name)["prefix"]:
        return True, ""
    log("専用の環境を作っています…")
    ok, msg = umu.init_prefix(DATA, base_game_env(), log, name=name, proton=proton)
    if not ok:
        return False, msg
    font = core.bundled_font(APP_DIR)
    if font:
        core.install_bundled_font(umu.prefix_dir(DATA, name), font, log)
    umu.apply_fonts(DATA, base_game_env(), log, core.BUNDLED_FONT_FAMILY if font else None, name=name, proton=proton)
    return True, ""


def leftovers() -> list:
    """前回の Wine（と Bottles の箱）の残り。"""
    return core.bottle_leftovers(BOTTLE, HOME, core.own_pid_chain(), prefixes=wine_prefixes() if BACKEND == "umu" else None)


RUNNING: list = []  # このアプリが起動したゲーム（flatpak の箱ごとのプロセス）


def running_games() -> list:
    RUNNING[:] = [p for p in RUNNING if p.poll() is None]
    return list(RUNNING)


def stop_games() -> int:
    """このアプリが起動したゲームを、箱ごと終了する（まず穏やかに、残れば強制）。"""
    procs = running_games()
    for p in procs:
        try:
            os.killpg(os.getpgid(p.pid), 15)
        except (ProcessLookupError, PermissionError):
            pass
    deadline = time.time() + 6
    while time.time() < deadline and any(p.poll() is None for p in procs):
        time.sleep(0.3)
    for p in procs:
        if p.poll() is None:
            try:
                os.killpg(os.getpgid(p.pid), 9)
            except (ProcessLookupError, PermissionError):
                pass
    # 箱を失ったあとに残る Wine のプロセス（このボトルのもの）を片づける
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            env = (entry / "environ").read_bytes().split(b"\0")
            if any(e.rstrip(b"/") == f"WINEPREFIX={d}".encode() for e in env for d in wine_prefixes()):  # Proton は末尾に / を付けて渡す
                os.kill(int(entry.name), 9)
        except (OSError, ValueError):
            continue
    RUNNING.clear()
    return len(procs)


class WebPage(QWebEnginePage):
    """target=_blank や window.open で開く新しい窓（DLsite Play など）を受け付けるページ。"""

    def __init__(self, profile, parent, owner):
        super().__init__(profile, parent)
        self.owner = owner

    def createWindow(self, _type):
        return self.owner.open_popup()


class Bus(QObject):
    log = pyqtSignal(str)
    refresh = pyqtSignal()
    call = pyqtSignal(object)  # 別スレッドから「画面の側でこの関数を動かして」と頼む


class Shelf(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("DL Shelf（DLsite向け・非公式）")
        self.resize(1280, 860)
        self.bus = Bus()
        self.bus.log.connect(self.append_log)
        self.bus.refresh.connect(self.reload_library)
        self.bus.call.connect(lambda fn: fn())
        self.items: list[dict] = []
        self.checking_updates = False
        self.update_hint = None  # 右クリックの『更新』で開いた作品（落ちてきたファイルの持ち主の第一候補）
        self.active_dl = 0  # ダウンロード中の数（分割ファイルは、全部終わってから取り込む）
        tabs = QTabWidget()
        self.setCentralWidget(tabs)
        tabs.addTab(self.build_library(), "ライブラリ")
        tabs.addTab(self.build_browser(), "DLsite")
        tabs.addTab(self.build_inbox(), "取り込み")
        self.tabs = tabs
        self.reload_library()
        self.pad = gamepad.Gamepad(self.pad_action)  # コントローラで、一覧の移動と起動ができる
        if self.pad.ok:
            self.pad_timer = QTimer(self)
            self.pad_timer.timeout.connect(lambda: self.pad.poll(time.monotonic()))
            self.pad_timer.start(16)
        self.amx: padmap.AntiMicroX | None = None  # このアプリが起動した AntiMicroX（作品が終わったら止める）
        self.launched: list[tuple] = []  # (プロセス, 作品) このアプリが起動したゲーム。いま動いている作品を知るため
        self.amx_timer = QTimer(self)
        self.amx_timer.timeout.connect(self.pad_map_watch)
        self.amx_timer.start(2000)
        if CFG.get("app_update_check", True) and os.environ.get("DLSHELF_NO_APP_UPDATE") != "1":  # GitHub の Release だけを見る。失敗は黙って無視
            QTimer.singleShot(6000, self.check_app_update_bg)
        if CFG.get("auto_update_check", False):  # 既定はオフ（DLsiteへの問い合わせは手動の「更新を確認」で）
            QTimer.singleShot(4000, lambda: self.check_updates_ui(auto=True))  # 起動の 4 秒後に、裏で 1 日 1 回だけ

    # --- ライブラリ ---
    def build_library(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("作品名・サークル名で検索")
        self.search.textChanged.connect(self.reload_library)
        bar.addWidget(self.search, 1)
        self.sort = QComboBox()
        self.sort.addItems(["並び: 作品名", "並び: サークル名", "並び: 新しい順", "並び: 古い順", "並び: 容量が大きい順"])
        self.sort.currentIndexChanged.connect(self.reload_library)
        bar.addWidget(self.sort)
        for text, fn in (("起動", self.launch_selected), ("インストーラーを実行", self.run_installer),
                         ("起動オプション", self.edit_args), ("ゲームを終了", self.stop_ui), ("exeを選ぶ", self.choose_exe), ("表紙を探す", self.find_covers_ui),
                         ("フォルダを開く", self.open_folder), ("削除", self.delete_ui), ("更新", self.reload_library),
                         ("更新を確認", lambda: self.check_updates_ui(auto=False))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            bar.addWidget(b)
        self.only_updates = QCheckBox("更新ありだけ")
        self.only_updates.toggled.connect(self.reload_library)
        bar.addWidget(self.only_updates)
        self.app_update = None
        self.app_btn = QPushButton("")
        self.app_btn.setStyleSheet("color:#e53935;font-weight:bold")
        self.app_btn.setVisible(False)
        self.app_btn.clicked.connect(self.app_update_ui)
        bar.addWidget(self.app_btn)
        self.update_label = QLabel("")
        self.update_label.setStyleSheet("color:#e53935;font-weight:bold")
        bar.addWidget(self.update_label)
        tool = QToolButton()
        tool.setText("ボトル")
        tool.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        tmenu = QMenu(tool)
        tmenu.addAction("日本語フォントを設定（ダイアログの四角文字対策）", self.fonts_ui)
        tmenu.addAction("作品の置き場を変える…（今ある作品を移せます）", self.change_library_ui)
        tmenu.addAction("初期設定をやり直す…（作品の置き場・必要なものの確認）", self.redo_setup_ui)
        tmenu.addAction("追加機能…（AntiMicroX など。入れる・更新・消す）", self.addons_ui)
        tmenu.addAction("診断情報をコピー…（困ったときに AI などへ貼る用）", self.diagnostics_ui)
        if BACKEND == "bottles":
            tmenu.addAction("既定のWineの版を選ぶ…", self.default_runner_ui)
        else:
            tmenu.addAction("既定のWineの版（Proton）を選ぶ…", self.default_proton_ui)
            tmenu.addAction("部品を入れる…（Visual C++・.NET・動画再生など）", self.parts_ui)
        auto = tmenu.addAction("起動時に自動で更新を確認する（次の起動から）")
        auto.setCheckable(True)
        auto.setChecked(bool(CFG.get("auto_update_check", False)))
        auto.toggled.connect(lambda on: (core.save_config_key(HOME, "auto_update_check", bool(on)),
                                         self.say("起動時の更新確認を" + ("オン" if on else "オフ") + "にしました（次の起動から）")))
        tmenu.addAction("残りのWineを片づける", lambda: self.cleanup_ui(ask_launch=False))
        tmenu.addAction("RPGツクールのRTPを入れる…", lambda: self.rtp_ui(None))
        tool.setMenu(tmenu)
        bar.addWidget(tool)
        lay.addLayout(bar)
        self.list = QListWidget()
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.show_context_menu)
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(QSize(180, 135))
        self.list.setGridSize(QSize(210, 200))
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setWordWrap(True)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.itemDoubleClicked.connect(lambda _: self.launch_selected())
        lay.addWidget(self.list, 1)
        self.status = QPlainTextEdit()
        self.status.setReadOnly(True)
        self.status.setMaximumHeight(70)
        lay.addWidget(self.status)
        return w

    def reload_library(self) -> None:
        self.items = scan_library()
        q = self.search.text().strip().lower()
        self.list.clear()
        mode = self.sort.currentIndex() if hasattr(self, "sort") else 0
        if mode == 4:
            self.ensure_sizes()
        keyfun = {0: lambda i: i["title"].lower(), 1: lambda i: (i["maker"].lower(), i["title"].lower()),
                  2: lambda i: -i["mtime"], 3: lambda i: i["mtime"],
                  4: lambda i: -SIZES.get(i["key"], 0)}[mode]
        n_update = sum(1 for i in self.items if i["update"])
        only = getattr(self, "only_updates", None) is not None and self.only_updates.isChecked()
        for it in sorted(self.items, key=keyfun):
            if q and q not in (it["title"] + it["maker"] + it["rj"]).lower():
                continue
            if only and not it["update"]:
                continue
            li = QListWidgetItem(badge_icon(it["cover"], it["update"]), f'{it["title"]}\n[{it["maker"]}]')
            li.setData(Qt.ItemDataRole.UserRole, it["key"])
            tip = str(it["dir"])
            if it["update"]:
                tip += f'\n公開の更新日 {it["latest"]}（目安です。作品ページの変更でも変わることがあります）'
            li.setToolTip(tip)
            self.list.addItem(li)
        if getattr(self, "update_label", None) is not None:
            self.update_label.setText(f"更新あり {n_update} 件" if n_update else "")
        if getattr(self, "tabs", None) is not None:
            self.tabs.setTabText(0, f"ライブラリ（更新 {n_update}）" if n_update else "ライブラリ")

    def pad_action(self, name: str) -> None:
        """コントローラの操作。Shelf が手前にあるときだけ効く（ゲーム中や他の窓の上では無視）。
        ただし config（SELECT+START の長押し）は、ゲーム中でも効く。AntiMicroX が動いていれば設定画面を前へ出し、
        動いていなければ、いま動いているゲームの割り当てで AntiMicroX を起動する。"""
        if name == "config":
            if self.amx is not None and self.amx.running():
                self.pad_map_show()
            elif not padmap.antimicrox_running():
                self.pad_map_now()  # 動いていないときの長押しは、いま動いているゲームの割り当てで起動する
            return
        if not self.isActiveWindow() or self.tabs.currentIndex() != 0 or QApplication.activeModalWidget():
            return
        lst = self.list
        n = lst.count()
        if n == 0:
            return
        cur = lst.currentRow()
        if name == "accept":
            if cur >= 0:
                self.launch_selected()
            return
        if name == "back":
            return
        if cur < 0:
            lst.setCurrentRow(0)
            return
        if name in ("left", "right"):
            new = cur + (-1 if name == "left" else 1)
        else:  # 上下は、実際に並んでいる1行の枚数ぶん動く（画面の幅から計算せず、アイコンの位置を数える）
            y0 = lst.visualItemRect(lst.item(0)).y()
            per_row = max(1, sum(1 for i in range(n) if lst.visualItemRect(lst.item(i)).y() == y0))
            new = cur + (per_row if name == "down" else -per_row)
            if new >= n and cur // per_row < (n - 1) // per_row:  # 最後の行が短いとき、真下が無ければ最後の1枚へ
                new = n - 1
        if 0 <= new < n:
            lst.setCurrentRow(new)
            lst.scrollToItem(lst.currentItem())

    def current(self) -> dict | None:
        li = self.list.currentItem()
        if not li:
            self.say("作品を選んでください")
            return None
        key = li.data(Qt.ItemDataRole.UserRole)
        return next((i for i in self.items if i["key"] == key), None)

    def say(self, msg: str) -> None:
        self.status.appendPlainText(msg)

    def launch_selected(self) -> None:
        it = self.current()
        if not it:
            return
        if not it["exe"]:
            self.say("起動するexeが見つかりません。『exeを選ぶ』で指定してください")
            return
        if it["installer"]:
            self.say("インストーラーしか見つかりません。『インストーラーを実行』を使ってください")
            return
        if running_games():
            self.say("すでにゲームを起動中です。窓が出るまで待つか、『ゲームを終了』を押してください")
            return
        self.launch_work(it)

    def launch_work(self, it: dict) -> None:
        """起動前の後片づけ → 作品のランナー（Wine の版）に合わせる → 起動 → Shelf を最小化。"""
        if BACKEND == "umu" and not (umu.runtime_ready(DATA) and umu.status(DATA)["prefix"]):
            setup_umu_ui()  # 部品が無ければ、落とすか聞く（初回の案内を通っていない人向け）
            if not (umu.runtime_ready(DATA) and umu.status(DATA)["prefix"]):
                self.say("ゲームを動かす部品がまだ無いので、起動しませんでした（『ボトル → 初期設定をやり直す』でも用意できます）")
                return
        if not self.cleanup_ui(ask_launch=True):
            return
        if not self.vulkan_ok():
            return
        self.with_runner(it.get("runner"), lambda: self.start_game(it), "起動しませんでした")

    def vulkan_ok(self) -> bool:
        """起動の前に Vulkan を確かめる（umu/Proton だけ）。使えないときは分かるように伝えて、続けるか聞く。"""
        if BACKEND != "umu":
            return True
        if getattr(self, "_vk", None) is None:
            self._vk = vulkan.check()
        state, msg = self._vk
        if state == "ok":
            return True
        self.say(f"Vulkan が使えません: {msg}")
        r = QMessageBox.warning(self, "Vulkan が使えません",
                                f"{msg}\n\nゲーム（Proton）は Vulkan で画面を描くので、このままだと画面が出ないか、すぐ終わることがあります。\n"
                                "お使いの Linux の手順で、GPU のドライバ（Vulkan 対応）を入れてください。\n\nそれでも起動しますか？",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        return r == QMessageBox.StandardButton.Yes

    def with_runner(self, want: str | None, go, what: str) -> None:
        """画面側から呼ぶ。作品の指定（無ければ既定）へボトルのランナーを揃えてから go() を動かす。
        切り替えに時間がかかるので別スレッドで行う。揃えられなければ go() は動かさない。"""
        if BACKEND == "umu":  # umu は固定した 1 つの Wine を使うので、切り替えは要らない
            go()
            return
        default = self.default_runner()

        def work():
            ok = core.align_runner(BOTTLE, BOTTLE_DIR, HOME, want, default, self.bus.log.emit)
            self.bus.call.emit(lambda: go() if ok else self.say(f"ランナーを揃えられなかったので、{what}"))
        threading.Thread(target=work, daemon=True).start()

    def align_runner_blocking(self, want: str | None) -> bool:
        """作業用スレッドから呼ぶ版（パッチャー・RTP）。揃った（切り替え不要を含む）なら True。"""
        if BACKEND == "umu":
            return True
        return core.align_runner(BOTTLE, BOTTLE_DIR, HOME, want, self.default_runner(), self.bus.log.emit)

    def start_game(self, it: dict) -> None:
        if BACKEND != "umu":
            self._launch(it)
            return
        name, proton = env_name_for(it), proton_for(it)

        def work():
            """Proton が無ければ落とす → 専用環境が無ければ作る → 版が変わるなら環境を控える。そのあとで起動する。"""
            try:
                last = [0]

                def prog(d, t):
                    if d - last[0] >= 100 << 20:
                        last[0] = d
                        self.bus.log.emit(f"  {proton}: {d >> 20}/{t >> 20} MB")
                umu.ensure_proton(DATA, proton, self.bus.log.emit, prog)
                if name:
                    ok, msg = ensure_own_env(name, self.bus.log.emit, proton)
                    if not ok:
                        raise RuntimeError("専用環境を作れませんでした: " + msg)
                changed, prev = umu.proton_change(DATA, name, proton)
                if changed:
                    umu.backup_prefix(DATA, name, self.bus.log.emit)
                    self.bus.log.emit(f"Proton を {prev} から {proton} に変えて動かします（控えは環境のフォルダの隣の .bak-… です。要らなければ消してください）")
                umu.mark_proton(DATA, name, proton)
            except Exception as e:  # noqa: BLE001  通信・ハッシュ不一致・ディスク不足など。理由をそのまま見せる
                self.bus.call.emit(lambda: self.say(f"起動しませんでした: {e}"))
                return
            self.bus.call.emit(lambda: self._launch(it))
        if name and not umu.status(DATA, name)["prefix"]:
            self.say("この作品用の専用環境を作ります（初回のみ。少し待ってください）")
        if umu.proton_location(DATA, proton) is None:
            self.say(f"{proton} を落とします（初めて使うとき。約 500〜600MB。落とし終わると起動します）")
        threading.Thread(target=work, daemon=True).start()

    def _launch(self, it: dict) -> None:
        proc = run_in_bottle(it["exe"], it["args"], locale=it.get("locale"), **env_kwargs(it))
        QTimer.singleShot(10000, lambda: self.check_launch_failure(proc))
        self.say(f'起動しました: {it["title"]}（窓が出るまで数十秒かかることがあります）')
        self.launched = [(p, i) for p, i in self.launched if p.poll() is None] + [(proc, it)]
        self.pad_map_start(it)
        self.showMinimized()  # 起動した窓や小窓が Shelf の裏に隠れないように

    def pad_map_start(self, it: dict) -> None:
        """作品の「ボタン→キー」割り当てがあり、コントローラがつながっているときだけ、AntiMicroX をその割り当てで立ち上げる。AntiMicroX が無ければ入れるか聞く。"""
        try:
            prof = padmap.profile_for(it, APP_DIR, HOME)
            if prof is None:
                return
            if not padmap.controller_present(self.pad):  # コントローラが無いときは、AntiMicroX を立ち上げない（聞きもしない）
                self.say("コントローラがつながっていないので、ボタンの割り当て（AntiMicroX）は使いません")
                return
            cmd = padmap.find_antimicrox(CFG, HOME, DATA)
            if cmd is None:
                self.pad_map_offer(it, prof)
                return
            self.pad_map_run(cmd, prof)
        except Exception as e:  # noqa: BLE001  割り当ての失敗でゲームの起動は止めない
            self.say(f"コントローラの割り当てを始められませんでした: {e}")

    def running_launched(self) -> list[dict]:
        """いま動いている作品（新しい起動が後ろ）。"""
        self.launched = [(p, i) for p, i in self.launched if p.poll() is None]
        return [i for _, i in self.launched]

    def pad_map_now(self, it: dict | None = None) -> None:
        """いますぐ、動いているゲームの割り当てで AntiMicroX を使う（本人の操作なので、コントローラの有無は見ない）。
        it が無いときは、いま動いている作品のうち、割り当てのある一番新しいもの。"""
        try:
            if it is None:
                for cand in reversed(self.running_launched()):
                    if padmap.profile_for(cand, APP_DIR, HOME) is not None:
                        it = cand
                        break
                if it is None:
                    self.say("いま動いている作品に、割り当てを使うものがありません")
                    return
            prof = padmap.profile_for(it, APP_DIR, HOME)
            if prof is None:
                self.say("この作品は割り当てを使わない設定です。起動設定で、ひな形か専用を選んでください")
                return
            cmd = padmap.find_antimicrox(CFG, HOME, DATA)
            if cmd is None:
                self.say("AntiMicroX が見つかりません。「ボトル → 追加機能…」から入れてください")
                return
            self.pad_map_run(cmd, prof)
        except Exception as e:  # noqa: BLE001
            self.say(f"コントローラの割り当てを始められませんでした: {e}")

    def pad_map_run(self, cmd: list, prof: Path) -> None:
        if self.amx is None or (self.amx.proc is None and self.amx.cmd != cmd):
            self.amx = padmap.AntiMicroX(cmd)
            atexit.register(self.amx.stop)  # Shelf を閉じたときに、自分が起動した分を残さない
        threading.Thread(target=self.amx.start, args=(prof,), daemon=True).start()
        self.say(f'コントローラの割り当てを使います（{prof.stem}）。SELECT+START の長押しで設定画面が出ます')

    def pad_map_offer(self, it: dict, prof: Path) -> None:
        """AntiMicroX が無いとき。コントローラがつながっているときだけ、入れるか聞く（追加機能ページからもいつでも入れられる）。"""
        if not (self.pad.ok and self.pad.pads) or CFG.get("pad_prompt") is False:
            return
        a = addons.ADDONS["antimicrox"]
        box = QMessageBox(self)
        box.setWindowTitle("コントローラの割り当て")
        box.setText(f"『{it['title']}』は、ボタンをキーに割り当てるとコントローラで遊べます。\n\n"
                    f"そのために {a['name']} {a['version']}（約{core.human(a['size'])}、{a['license']}）が要ります。入れますか？\n"
                    "GitHub から落として SHA-256 を確かめます。あとから「ボトル → 追加機能…」で消せます。")
        b_yes = box.addButton("入れて使う", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("今回は使わない", QMessageBox.ButtonRole.ActionRole)
        b_no = box.addButton("もう聞かない", QMessageBox.ButtonRole.ActionRole)
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)  # 起動したゲームの窓のうしろに隠れないように
        box.exec()
        c = box.clickedButton()
        if c is b_no:
            CFG["pad_prompt"] = False
            core.save_config_key(HOME, "pad_prompt", False)
            self.say("割り当ては使いません。使いたくなったら「ボトル → 追加機能…」から入れてください")
        elif c is b_yes:
            def done(path):
                if path and running_games():  # 入れている間にゲームが終わっていたら、立ち上げない
                    self.pad_map_run([str(path)], prof)
            self.addon_install("antimicrox", done)
        else:
            self.say("今回は割り当てを使いません（「ボトル → 追加機能…」からいつでも入れられます）")

    def addon_install(self, key: str, done=None) -> None:
        """追加機能を入れる・更新する（別スレッド）。終わったら done(実行ファイルの path か None) を画面側で呼ぶ。"""
        a = addons.ADDONS[key]
        self.say(f"{a['name']} {a['version']} を落としています…")

        def work():
            path = None
            try:
                last = [0]

                def prog(d, t):
                    if d - last[0] >= 10 << 20:
                        last[0] = d
                        self.bus.log.emit(f"  {a['name']}: {d >> 20}/{t >> 20} MB")
                path = addons.install(DATA, key, prog)
                self.bus.log.emit(f"{a['name']} {a['version']} を入れました")
            except Exception as e:  # noqa: BLE001
                self.bus.log.emit(f"{a['name']} を入れられませんでした: {e}")
            if done:
                self.bus.call.emit(lambda: done(path))
        threading.Thread(target=work, daemon=True).start()

    def addons_ui(self) -> None:
        """追加機能のページ。各行: 名前・できること・入っているか（版）・入れる／更新／消す。"""
        dlg = QDialog(self)
        dlg.setWindowTitle("追加機能")
        dlg.resize(860, 200)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("なくても Shelf は動きます。版は固定して SHA-256 を確かめるので、勝手に最新にはなりません。"))
        rows = QVBoxLayout()
        lay.addLayout(rows)
        busy = {"on": False}

        def clear(l):
            while l.count():
                w = l.takeAt(0)
                if w.widget():
                    w.widget().deleteLater()
                elif w.layout():
                    clear(w.layout())

        def draw():
            clear(rows)
            for key, a in addons.ADDONS.items():
                st = addons.status(DATA, key, HOME)
                row = QHBoxLayout()
                info = QLabel(f"<b>{a['name']}</b>（{a['license']}）<br>{a['does']}")
                info.setWordWrap(True)
                row.addWidget(info, 1)
                label = {"none": "入っていません", "ok": f"入っています（{st['version']}）",
                         "update": f"入っています（{st['version']}。この Shelf が推す版は {a['version']}）",
                         "external": f"自分で入れたものを使っています（{st['path']}）"}[st["state"]]
                row.addWidget(QLabel(label))
                if st["state"] in ("none", "update"):
                    b = QPushButton("入れる" if st["state"] == "none" else "更新")
                    b.setEnabled(not busy["on"])
                    b.clicked.connect(lambda _=False, k=key: go_install(k))
                    row.addWidget(b)
                if st["state"] in ("ok", "update"):
                    b = QPushButton("消す")
                    b.setEnabled(not busy["on"])
                    b.clicked.connect(lambda _=False, k=key: go_remove(k))
                    row.addWidget(b)
                rows.addLayout(row)

        def go_install(k):
            busy["on"] = True
            draw()
            self.addon_install(k, lambda p: (busy.update(on=False), draw()))

        def go_remove(k):
            if self.amx is not None and self.amx.proc is not None:
                self.say("ゲームの割り当てが動いているあいだは消せません")
                return
            if QMessageBox.question(dlg, "追加機能", f"{addons.ADDONS[k]['name']} を消しますか？（作品ごとの割り当てのファイルは残ります）") \
                    == QMessageBox.StandardButton.Yes:
                addons.remove(DATA, k)
                self.say(f"{addons.ADDONS[k]['name']} を消しました")
                draw()
        draw()
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(dlg.reject)
        bb.accepted.connect(dlg.accept)
        lay.addWidget(bb)
        dlg.exec()

    def pad_map_watch(self) -> None:
        """ゲームが全部終わったら、自分が起動した AntiMicroX を止める。"""
        if self.amx is not None and self.amx.proc is not None and not running_games():
            amx = self.amx
            threading.Thread(target=amx.stop, daemon=True).start()

    def pad_map_show(self) -> None:
        """割り当ての設定画面（AntiMicroX）を前へ出す。"""
        if self.amx is not None and self.amx.running():
            threading.Thread(target=self.amx.show, daemon=True).start()

    def check_launch_failure(self, proc) -> None:
        """起動してすぐ終わり、理由が「Flatpak から見えない場所」なら、許可の追加を案内する。"""
        if proc.poll() is None or BACKEND != "bottles":
            return
        try:
            tail = (DATA / "last-launch.log").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        if "not accessible by the Flatpak" in tail:
            self.say("起動に失敗しました: Bottles（Flatpak）から作品のフォルダが見えません")
            offer_flatpak_access(self)

    def default_runner(self) -> str | None:
        """作品ごとに指定が無いときのランナー。最初に見たボトルの設定を覚えておく。"""
        st = core.load_settings(DATA)
        if not st.get("default_runner"):
            cur = core.bottle_runner(BOTTLE_DIR)
            if cur:
                core.save_setting(DATA, "default_runner", cur)
            return cur
        return st["default_runner"]

    # --- アプリ自身の更新（GitHub Releases だけを見る） ---
    def check_app_update_bg(self) -> None:
        repo = CFG.get("app_update_repo") or core.APP_REPO_DEFAULT

        def work():
            found = core.check_app_update(APP_VERSION, str(repo))
            if found:
                self.bus.call.emit(lambda: self.show_app_update(found))
        threading.Thread(target=work, daemon=True).start()

    def show_app_update(self, found: dict) -> None:
        self.app_update = found
        self.app_btn.setText(f"アプリの更新あり: v{found['version']}")
        self.app_btn.setVisible(True)
        self.say(f"DL Shelf の新しい版 v{found['version']} があります（今は v{APP_VERSION}）。右上の『アプリの更新あり』ボタンで入れ替えられます")

    def app_update_ui(self) -> None:
        found = self.app_update
        if not found:
            return
        target = os.environ.get("APPIMAGE")
        if not (target and found.get("appimage") and found.get("sums")):
            QMessageBox.information(self, "アプリの更新", f"新しい版 v{found['version']} があります。配布ページを開きます。\n"
                                    "（AppImage で起動していないので、自動の入れ替えはできません）")
            QDesktopServices.openUrl(QUrl(found["page"]))
            return
        app = found["appimage"]
        if QMessageBox.question(
                self, "アプリの更新", f"DL Shelf を v{APP_VERSION} から v{found['version']} に入れ替えます。\n\n"
                f"{app['name']}（約{core.human(app['size'])}）を GitHub から落として、SHA-256 を確かめてから、今のファイルと入れ替えます。\n"
                "今のファイルは「.prev」を付けて残します（戻せます）。入れ替えたあと、開き直してください。\n\n続けますか？") != QMessageBox.StandardButton.Yes:
            return
        self.app_btn.setEnabled(False)

        def work():
            log = self.bus.log.emit
            tgt = Path(target)
            tmp = tgt.with_name(tgt.name + ".new")
            try:
                want = core.fetch_sums(found["sums"]["url"]).get(app["name"])
                if not want:
                    raise ValueError("SHA256SUMS に、この AppImage の記載がありません")
                last = [-1]

                def prog(done, total):
                    pct = done * 100 // total
                    if pct // 10 != last[0]:
                        last[0] = pct // 10
                        log(f"アプリの更新を落としています… {pct}%")
                core.download_verified(app["url"], want, tmp, prog)
                core.replace_appimage(tmp, tgt)
                log(f"入れ替えました（元のファイルは {tgt.name}.prev）。アプリを開き直してください")
                self.bus.call.emit(lambda: self.app_btn.setVisible(False))
            except Exception as e:  # noqa: BLE001
                tmp.unlink(missing_ok=True)
                log(f"アプリの更新に失敗しました（何も入れ替えていません）: {e}")
            finally:
                self.bus.call.emit(lambda: self.app_btn.setEnabled(True))
        threading.Thread(target=work, daemon=True).start()

    # --- 診断情報 ---
    def diagnostic_info(self) -> dict:
        def run(cmd):
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
                return (r.stdout or r.stderr).strip()
            except (OSError, subprocess.SubprocessError):
                return ""
        osr = ""
        try:
            m = re.search(r'^PRETTY_NAME="?([^"\n]+)"?', Path("/etc/os-release").read_text(encoding="utf-8"), re.M)
            osr = m.group(1) if m else ""
        except OSError:
            pass
        import platform
        from PyQt6.QtCore import PYQT_VERSION_STR, QT_VERSION_STR
        bver = re.search(r"Version:\s*(\S+)", run(["flatpak", "info", core.BOTTLES_APP])) if BACKEND == "bottles" else None
        flags = {k: bool(CFG.get(k, d)) for k, d in (("auto_update_check", False), ("app_update_check", True), ("hide_qtwebengine_ua", False))}
        return {
            "DL Shelf の版": APP_VERSION,
            "起動方法": "AppImage" if os.environ.get("APPIMAGE") else "ソースから",
            "OS": f"{osr} / {platform.machine()} / kernel {platform.release()}",
            "デスクトップ": os.environ.get("XDG_CURRENT_DESKTOP", "?") + " / " + os.environ.get("XDG_SESSION_TYPE", "?"),
            "Python / Qt / PyQt": f"{platform.python_version()} / {QT_VERSION_STR} / {PYQT_VERSION_STR}",
            **({"ゲームを動かす土台": f"umu {umu.UMU_VERSION} + {umu.PROTON_NAME}（固定）",
                "取得済み": ", ".join(f"{k}={'あり' if v else 'なし'}" for k, v in umu.status(DATA).items()),
                "既定のProton": default_proton(), "使えるProton": ", ".join(umu.installed_protons(DATA)) or "なし"}
               if BACKEND == "umu" else {
                "Flatpak": run(["flatpak", "--version"]) or "なし",
                "Bottles": bver.group(1) if bver else "なし",
                "ボトル": f"{BOTTLE}（ランナー: {core.bottle_runner(BOTTLE_DIR) or '?'}、既定: {self.default_runner() or '?'}）",
                "入っているランナー": ", ".join(core.installed_runners(HOME)) or "なし"}),
            "7z": next((l.strip()[:40] for l in run([core.sevenzip(), "-h"]).splitlines() if "7-Zip" in l), "なし"),
            "設定（真偽のみ）": ", ".join(f"{k}={v}" for k, v in flags.items()),
            "作品数 / 動作中のゲーム": f"{len(self.items)} / {len(running_games())}",
        }

    def diagnostics_ui(self) -> None:
        try:
            tail = "\n".join((DATA / "shelf.log").read_text(encoding="utf-8", errors="replace").splitlines()[-80:])
        except OSError:
            tail = ""
        try:
            tail += "\n\n## 直近の起動の出力\n" + "\n".join((DATA / "last-launch.log").read_text(encoding="utf-8", errors="replace").splitlines()[-25:])
        except OSError:
            pass
        terms = set()
        for i in self.items:
            terms.update(x for x in (i.get("title"), i.get("maker"), i.get("dir").name if i.get("dir") else None) if x)
        text = core.build_diagnostics(self.diagnostic_info(), tail, HOME,
                                      {"<games>": GAMES, "<inbox>": INBOX, "<data>": DATA, "<bottle>": BOTTLE_DIR}, sorted(terms))
        QApplication.clipboard().setText(text)
        dlg = QDialog(self)
        dlg.setWindowTitle("診断情報（コピー済み）")
        dlg.resize(820, 560)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("次の内容をクリップボードにコピーしました。個人が分かりそうなものは伏せてありますが、貼る前に目を通してください。\n"
                             "ChatGPT や Claude などに貼って、「DL Shelf で困っています」と聞いてみてください。"))
        box = QPlainTextEdit()
        box.setReadOnly(True)
        box.setPlainText(text)
        lay.addWidget(box)
        bb = QDialogButtonBox()
        copy = bb.addButton("もう一度コピー", QDialogButtonBox.ButtonRole.ActionRole)
        copy.clicked.connect(lambda: QApplication.clipboard().setText(text))
        bb.addButton("閉じる", QDialogButtonBox.ButtonRole.RejectRole)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.exec()

    def change_library_ui(self) -> None:
        """作品の置き場を、画面から変える。今ある作品を新しい場所へ移すかも聞く。"""
        if running_games():
            QMessageBox.information(self, "作品の置き場", "ゲームが動いている間は変えられません。終了してからもう一度どうぞ。")
            return
        if os.environ.get("DLSHELF_GAMES") or os.environ.get("DLSHELF_INBOX"):
            QMessageBox.information(self, "作品の置き場", "環境変数 DLSHELF_GAMES / DLSHELF_INBOX が指定されているので、画面からは変えられません。")
            return
        d = QFileDialog.getExistingDirectory(self, "新しい置き場にするフォルダを選んでください（その中に Game と inbox を作ります）", str(GAMES.parent))
        if not d:
            return
        new_root = Path(d)
        # 移す対象: 作品・取り込み前。退避・RTP は、場所を個別に決めていなければ、一緒に動く（置き場の親の下にあるため）
        items = [(GAMES, "Game"), (INBOX, "inbox")]
        for key, env, cur, name in (("backups_dir", "DLSHELF_BACKUPS", PATCH_BACKUPS, "patch-backups"), ("saves_dir", "DLSHELF_SAVES", SAVE_BACKUPS, "save-backups"),
                                    ("rtp_dir", "DLSHELF_RTP", RTP_DIR, "rtp")):
            if not (CFG.get(key) or os.environ.get(env)):
                items.append((cur, name))
        plan = core.library_move_plan(items, new_root)
        if plan["problems"]:
            QMessageBox.warning(self, "作品の置き場", "この場所には移せません。\n\n" + "\n".join(plan["problems"]))
            return
        if not plan["moves"]:
            core.apply_setup(HOME, new_root)
            configure()
            self.reload_library()
            self.say(f"作品の置き場を {new_root} にしました（今ある作品は無かったので、移すものはありません）")
            offer_flatpak_access(self)
            return
        total = sum(core._tree_stats(s)[1] for s, _ in plan["moves"])
        box = QMessageBox(QMessageBox.Icon.Question, "作品の置き場",
                          f"置き場を次に変えます。\n    {new_root}\n\n今ある作品など（約{core.human(total)}）も、新しい場所へ移しますか？\n\n"
                          "・移す: 同じドライブならすぐ終わります。別のドライブだと、コピーのあとに元を消すので、時間がかかります。\n"
                          "・移さない: 設定だけ変えます。今ある作品は古い場所に残り、一覧には出なくなります。", parent=self)
        yes = box.addButton("移す", QMessageBox.ButtonRole.AcceptRole)
        no = box.addButton("移さない（設定だけ変える）", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("やめる", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() not in (yes, no):
            return
        if box.clickedButton() is yes:
            dlg = QProgressDialog("作品を移しています…（そのままお待ちください）", None, 0, 0, self)
            dlg.setWindowTitle("DL Shelf")
            dlg.setCancelButton(None)
            dlg.show()
            res: dict = {}

            def work():
                try:
                    core.move_library(plan["moves"], self.bus.log.emit)
                    res["ok"] = True
                except Exception as e:  # noqa: BLE001
                    res["err"] = str(e)
            th = threading.Thread(target=work, daemon=True)
            th.start()
            while th.is_alive():
                QApplication.processEvents()
                time.sleep(0.05)
            dlg.close()
            if res.get("err"):
                QMessageBox.warning(self, "作品の置き場", f"移せませんでした。設定は変えていません。\n{res['err']}")
                return
        core.apply_setup(HOME, new_root)
        configure()
        self.reload_library()
        self.say(f"作品の置き場を {new_root} にしました")
        offer_flatpak_access(self)

    def redo_setup_ui(self) -> None:
        if first_run_setup(force=True):
            self.say("初期設定を保存しました。アプリを開き直すと、新しい置き場で始まります")

    def default_runner_ui(self) -> None:
        """既定のランナー（作品ごとの指定が無いときの版）を、ボトルに入っているものから選ぶ。"""
        installed = core.installed_runners(HOME)
        if not installed:
            self.say("ボトルに Wine の版（ランナー）が見つかりません")
            return
        cur = self.default_runner()
        if cur and cur not in installed:
            self.say(f"今の既定 {cur} はボトルに無いので、起動のときは Bottles標準の版を使っています")
        labels = [r + ("  ← 今の既定" if r == cur else "") for r in installed]
        sel, ok = QInputDialog.getItem(
            self, "既定のWineの版", "作品ごとに指定が無いときに使う版を選んでください\n"
            "（ボトルに入っている版だけ。新しい版のダウンロードはしません）:",
            labels, installed.index(cur) if cur in installed else 0, False)
        if not ok:
            return
        pick = installed[labels.index(sel)]
        core.save_setting(DATA, "default_runner", pick)
        self.say(f"既定のランナーを {pick} にしました。指定の無い作品は、次の起動のときにこの版へ揃います")

    def cleanup_ui(self, ask_launch: bool = True) -> bool:
        """ボトルの Wine や箱（bwrap）の残りを確認して、片づける。続けてよければ True。"""
        if running_games():
            if not ask_launch:
                self.say("このアプリから起動したゲームが動いています。先に『ゲームを終了』を押してください")
            return ask_launch
        left = leftovers()
        if not left:
            if not ask_launch:
                self.say("残りのプロセスはありません")
            return True
        box = QMessageBox(self)
        box.setWindowTitle("前回の残り")
        box.setIcon(QMessageBox.Icon.Question)
        names = ", ".join(sorted({x["comm"] for x in left}))
        box.setText(f"ボトル {BOTTLE} に前回の Wine や箱の残りが {len(left)} 件あります。\n（{names}）\n\n"
                    "別の方法で起動中のゲームでなければ、片づけてから起動するのがおすすめです。")
        yes = box.addButton("片づけて続ける" if ask_launch else "片づける", QMessageBox.ButtonRole.AcceptRole)
        keep = box.addButton("そのまま続ける", QMessageBox.ButtonRole.DestructiveRole) if ask_launch else None
        box.addButton("やめる", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is yes:
            core.kill_pids([x["pid"] for x in left])
            self.say(f"残りを片づけました（{len(left)} 件）")
            return True
        return bool(keep is not None and clicked is keep)

    def run_installer(self) -> None:
        it = self.current()
        if it and it["exe"]:
            if not self.cleanup_ui(ask_launch=True):
                return
            exe = it["exe"]

            def go():
                run_in_bottle(exe, [], **env_kwargs(it))
                self.say(f"インストーラーを実行: {exe.name}")
            self.with_runner(it.get("runner"), go, "インストーラーは実行しませんでした")
            self.showMinimized()

    def edit_args(self) -> None:
        it = self.current()
        if not it:
            return
        text, ok = QInputDialog.getText(self, "起動オプション", "この作品の起動オプション（空欄で無し）:",
                                        text=" ".join(it["args"]))
        if ok:
            lib = load_lib()
            lib.setdefault(it["key"], {})["args"] = text.split()
            save_lib(lib)
            self.reload_library()

    def choose_exe(self) -> None:
        it = self.current()
        if not it:
            return
        exes = sorted(str(p.relative_to(it["dir"])) for p in it["dir"].rglob("*.exe"))
        if not exes:
            self.say("exeがありません")
            return
        sel, ok = QInputDialog.getItem(self, "exeを選ぶ", "起動するexe:", exes, 0, False)
        if ok:
            lib = load_lib()
            ent = lib.setdefault(it["key"], {})
            ent["exe"] = sel
            ent["installer"] = False
            save_lib(lib)
            self.reload_library()

    def ensure_sizes(self) -> None:
        todo = [i for i in self.items if i["key"] not in SIZES]
        if not todo or getattr(self, "sizing", False):
            return
        self.sizing = True
        self.say("容量を数えています（初回だけ少しかかります）")

        def work():
            for i in todo:
                SIZES[i["key"]] = dir_size(i["dir"])
            self.sizing = False
            self.bus.refresh.emit()
        threading.Thread(target=work, daemon=True).start()

    def delete_ui(self) -> None:
        it = self.current()
        if not it:
            return
        if running_games():
            self.say("ゲームが動いています。先に『ゲームを終了』を押してください")
            return
        size = SIZES.get(it["key"]) or dir_size(it["dir"])
        zips = related_zips(it["rj"])
        box = QMessageBox(self)
        box.setWindowTitle("作品を削除")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"『{it['title']}』を削除します。\n場所: {it['dir']}\n容量: {human(size)}\n\nこの操作は元に戻せません。")
        cb = None
        if zips:
            cb = QCheckBox(f"ダウンロード済みのzipも消す（{human(sum(z.stat().st_size for z in zips))}）")
            box.setCheckBox(cb)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        box.button(QMessageBox.StandardButton.Yes).setText("削除する")
        box.button(QMessageBox.StandardButton.No).setText("やめる")
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        remove_zip = bool(cb and cb.isChecked())

        def work():
            try:
                self.bus.log.emit(delete_work(it, remove_zip))
            except Exception as e:
                self.bus.log.emit(f"削除に失敗: {e}")
            self.bus.refresh.emit()
        threading.Thread(target=work, daemon=True).start()

    def stop_ui(self) -> None:
        n = stop_games()
        self.say(f"ゲームを終了しました（{n} 件）" if n else "このアプリから起動したゲームはありません")

    def find_covers_ui(self) -> None:
        def work():
            n = find_covers(self.bus.log.emit)
            self.bus.log.emit(f"表紙探し完了: {n} 件")
            self.bus.refresh.emit()
        self.say("作品名で DLsite を検索して、表紙を探します（少し時間がかかります）")
        threading.Thread(target=work, daemon=True).start()

    def open_folder(self) -> None:
        it = self.current()
        if it:
            # Dolphin で開く（無ければ既定のファイルマネージャー）
            prog = shutil.which("dolphin") or shutil.which("xdg-open")
            subprocess.Popen([prog, str(it["dir"])], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)

    # --- 右クリックメニュー ---
    def show_context_menu(self, pos) -> None:
        li = self.list.itemAt(pos)
        if not li:
            return
        self.list.setCurrentItem(li)
        it = self.current()
        if not it:
            return
        m = QMenu(self)
        m.addAction("起動", self.launch_selected)
        playing = any(i["key"] == it["key"] for i in self.running_launched())
        use_pad = m.addAction("割り当てを今すぐ使う（コントローラのボタン→キー）", lambda: self.pad_map_now(it))
        use_pad.setEnabled(playing and padmap.effective_mode(it.get("pad"), it["dir"]) != "none")  # 動いているときだけ
        m.addAction("フォルダを開く（Dolphin）", self.open_folder)
        m.addAction("DLsiteの作品ページを開く", lambda: self.open_work_page(it)).setEnabled(bool(it["rj"]))
        m.addAction("更新（DLsiteで新しい版をダウンロード）…", lambda: self.update_work_ui(it)).setEnabled(bool(it["rj"]))
        m.addSeparator()
        m.addAction("パッチを当てる…", lambda: self.patch_ui(it))
        has_bk = bool(core.list_backups(PATCH_BACKUPS, it["key"]))
        m.addAction("パッチを元に戻す…", lambda: self.patch_backups_ui(it, "undo")).setEnabled(has_bk)
        m.addAction("パッチの退避を消す…", lambda: self.patch_backups_ui(it, "drop")).setEnabled(has_bk)
        m.addSeparator()
        m.addAction("起動設定（Wineの版・exe・オプション）…", lambda: self.launch_settings_ui(it))
        m.addAction("RPGツクールのRTPを入れる…", lambda: self.rtp_ui(it))
        m.addAction("セーブをバックアップ…", lambda: self.saves_backup_ui(it))
        m.addAction("セーブを復元…", lambda: self.saves_restore_ui(it))
        m.addSeparator()
        m.addAction("表紙を探す", lambda: self.find_cover_one(it))
        if it["update"]:
            m.addAction("更新ありを消す", lambda: (update_entry(it["key"], seen=it["latest"]), self.reload_library()))
        m.addAction("削除", self.delete_ui)
        m.exec(self.list.viewport().mapToGlobal(pos))

    def open_work_page(self, it: dict) -> None:
        site = it.get("site") or "maniax"
        view = self.new_view()
        self.add_tab(view)
        view.setUrl(QUrl(f"https://www.dlsite.com/{site}/work/=/product_id/{it['rj']}.html"))
        self.tabs.setCurrentIndex(1)

    def update_work_ui(self, it: dict) -> None:
        """Shelf のブラウザで作品ページと購入済みページを開く。ダウンロードのボタンは本人が押す（自動操作はしない）。
        落ちてきたファイルは、取り込みの流れで新しい本体かパッチかを判定して、一覧を見せてから当てる。"""
        site = it.get("site") or "maniax"
        self.update_hint = it["key"]
        first = self.new_view()
        self.add_tab(first)
        first.setUrl(QUrl(f"https://www.dlsite.com/{site}/work/=/product_id/{it['rj']}.html"))
        second = self.new_view()
        self.add_tab(second, focus=False)
        second.setUrl(QUrl(BOUGHT_URL.replace("/maniax/", f"/{site}/")))
        self.tabs.setCurrentIndex(1)
        self.say(f"DLsiteで『{it['title']}』の新しい版（本体やパッチ）のダウンロードボタンを押してください。"
                 "落ちたら、本体かパッチかを判定して、上書きされるファイルの一覧を見せてから当てます（ボタンは自動では押しません）")

    def record_applied(self, it: dict) -> None:
        """当てた時点の DLsite の更新日を『当てた日』として記録する。次の確認でそれより新しくなければ、更新ありの印は消える。"""
        info = core.fetch_update_info(it["rj"], it.get("site")) if it.get("rj") else None
        fields = {"seen": (info or {}).get("update_date") or it.get("latest") or datetime_jst()}
        if info and info.get("update_date"):
            fields.update(latest=info["update_date"], site=info.get("site"))
        update_entry(it["key"], **fields)

    def find_cover_one(self, it: dict) -> None:
        if not it["rj"]:
            self.find_covers_ui()  # 作品コードが無い作品は、名前で検索する
            return

        def work():
            meta = fetch_meta(it["rj"])
            if meta and meta.get("cover"):
                (COVERS / f"{it['rj']}.jpg").unlink(missing_ok=True)
                fetch_cover(it["rj"], meta["cover"])
                self.bus.log.emit(f"表紙を取り直しました: {it['title']}")
            else:
                self.bus.log.emit(f"表紙が取れませんでした: {it['title']}")
            self.bus.refresh.emit()
        threading.Thread(target=work, daemon=True).start()

    def ask_password_ui(self, name: str, wrong: bool = False):
        """作業用スレッドから呼ぶ。パスワードを聞く（入力は伏せ字。保存しない）。やめたら None。"""
        def ask():
            text, ok = QInputDialog.getText(
                self, "パスワード", f"{name}\nはパスワード付きです。" + ("\n（前に入力したパスワードは違いました）" if wrong else "") +
                "\nパスワードを入力してください（保存はしません）:", QLineEdit.EchoMode.Password)
            return text if ok and text else None
        return self.ask_main(ask)

    def ask_main(self, fn):
        """作業用スレッドから呼ぶ。画面の側で fn を動かして、答えが出るまで待つ。"""
        box, ev = {}, threading.Event()

        def run():
            try:
                box["v"] = fn()
            except Exception as e:  # noqa: BLE001
                box["e"] = e
            ev.set()
        self.bus.call.emit(run)
        ev.wait()
        if "e" in box:
            raise box["e"]
        return box.get("v")

    # --- 作品ごとの起動設定 ---
    def pad_map_edit(self, it: dict, mode: str) -> None:
        """この作品の割り当てを AntiMicroX の画面で編集する（ゲームの外から）。"""
        m = padmap.effective_mode(mode, it["dir"])
        if m == "none":
            self.say("この作品は割り当てを使わない設定です。ひな形か専用を選んでください")
            return
        prof = padmap.profile_for({**it, "pad": m}, APP_DIR, HOME)
        cmd = padmap.find_antimicrox(CFG, HOME, DATA)
        if prof is None or cmd is None:
            self.say("AntiMicroX が見つかりません（~/Applications に置くか、設定 antimicrox で指定）")
            return
        try:
            subprocess.Popen([*cmd, "--profile", str(prof)], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            self.say(f"AntiMicroX を開けませんでした: {e}")

    def launch_settings_ui(self, it: dict) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(f"起動設定: {it['title']}")
        form = QFormLayout(dlg)
        runner = QComboBox()
        default = self.default_runner() or "ボトルの設定"
        have = core.installed_runners(HOME)
        eff = core.plan_runner(None, self.default_runner(), have, core.bottle_runner(BOTTLE_DIR))[0]
        runner.addItem(f"既定（{default}）" if eff == default or not eff else f"既定（{default} は無いので {eff}）", "")
        for r in have:
            runner.addItem(r, r)
        runner.setCurrentIndex(max(0, runner.findData(it["runner"])))
        exe = QComboBox()
        exes = sorted(str(p.relative_to(it["dir"])) for p in it["dir"].rglob("*.exe"))
        exe.addItems(exes)
        if it["exe"] and str(it["exe"].relative_to(it["dir"])) in exes:
            exe.setCurrentText(str(it["exe"].relative_to(it["dir"])))
        args = QLineEdit(" ".join(it["args"]))
        loc = QComboBox()
        for k, (label, _env) in core.LOCALES.items():
            loc.addItem(label, k)
        loc.setCurrentIndex(max(0, loc.findData(it["locale"])))
        if BACKEND == "bottles":
            form.addRow("Wineの版（ランナー）", runner)
        form.addRow("起動するexe", exe)
        form.addRow("ロケール（文字化けする作品用）", loc)
        form.addRow("起動オプション", args)
        pcombo = QComboBox()
        if BACKEND == "umu":
            have_p = umu.installed_protons(DATA)
            pcombo.addItem(f"既定（{default_proton()}）", "")
            for nm in have_p:
                pcombo.addItem(nm + ("" if nm in umu.proton_catalog() or (umu.runtime_root(DATA) / nm).is_dir() else "（自分で入れたもの）"), nm)
            for nm in umu.proton_catalog():
                if nm not in have_p:
                    pcombo.addItem(f"{nm}（未取得。初めて使うときに落とします）", nm)
            pcombo.setCurrentIndex(max(0, pcombo.findData(it.get("proton") or "")))
        own = QCheckBox("この作品だけの専用の環境にする（共通の環境で動かない作品用。次の起動で作ります）")
        own.setChecked(bool(it.get("own_env")))
        if BACKEND == "umu":
            form.addRow("Wineの版（Proton）", pcombo)
            form.addRow(QLabel("※既定と違う版を選ぶと、その作品専用の環境で動かします。環境の版が変わるときは、先に環境を控えます"))
            form.addRow(own)
            pb = QPushButton("部品を入れる…（動かない・DLLが無いと出るとき）")
            pb.clicked.connect(lambda: self.parts_ui(it))
            form.addRow(pb)
        if BACKEND == "bottles":
            form.addRow(QLabel("※ランナーを変えると、次の起動のときにボトルの設定が切り替わります"))
        padc = QComboBox()  # キーしか受け付けない作品用に、ボタン→キーの割り当て（AntiMicroX）を持つ
        for k, label in padmap.MODES:
            padc.addItem(label, k)
        padc.setCurrentIndex(max(0, padc.findData(it.get("pad") or "auto")))
        form.addRow("コントローラの割り当て（キー用）", padc)
        pad_btn = QPushButton("割り当てを編集…（AntiMicroX を開く）")
        pad_btn.clicked.connect(lambda: self.pad_map_edit(it, padc.currentData()))
        form.addRow(pad_btn)
        form.addRow(QLabel("※ツクール系のひな形は、ツクール系の全作品で共通です。この作品だけ変えたいときは「この作品専用」を選びます。"
                           "編集したら AntiMicroX の画面で保存してください。遊んでいる最中は SELECT+START の長押しで同じ画面が出ます"))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            fields = {"runner": (runner.currentData() or None) if BACKEND == "bottles" else it["runner"] or None, "args": args.text().split(),
                      **({"own_env": own.isChecked(), "proton": pcombo.currentData() or None} if BACKEND == "umu" else {}),
                      "locale": loc.currentData() or None, "pad": (padc.currentData() if padc.currentData() != "auto" else None)}
            if exe.currentText():
                fields.update(exe=exe.currentText(), installer=False)
            update_entry(it["key"], **fields)
            self.reload_library()

    # --- パッチ ---
    def patch_ui(self, it: dict) -> None:
        if running_games():
            self.say("ゲームが動いています。先に『ゲームを終了』を押してください")
            return
        box = QMessageBox(self)
        box.setWindowTitle("パッチを当てる")
        box.setText(f"『{it['title']}』に当てるパッチを選んでください。\n当てる前に、上書きされるファイルを一覧で確認できます。")
        b_file = box.addButton("ファイルを選ぶ（zip/rar/7z/exe）", QMessageBox.ButtonRole.AcceptRole)
        b_dir = box.addButton("フォルダを選ぶ", QMessageBox.ButtonRole.AcceptRole)
        b_lib = box.addButton("ライブラリの別の作品を使う", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("やめる", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        c = box.clickedButton()
        src = None
        if c is b_file:
            f, _ = QFileDialog.getOpenFileName(self, "パッチのファイル", str(INBOX / "done"),
                                               "パッチ (*.zip *.rar *.7z *.exe *.lzh);;すべて (*)")
            src = Path(f) if f else None
        elif c is b_dir:
            d = QFileDialog.getExistingDirectory(self, "パッチのフォルダ", str(GAMES))
            src = Path(d) if d else None
        elif c is b_lib:
            others = [i for i in self.items if i["key"] != it["key"]]
            labels = [f'{i["title"]}  [{i["maker"]}]' for i in others]
            sel, ok = QInputDialog.getItem(self, "パッチとして使う作品", "ライブラリから選ぶ（中身は読むだけで、変えません）:",
                                           labels, 0, False)
            src = others[labels.index(sel)]["dir"] if ok else None
        if src:
            threading.Thread(target=self.patch_flow, args=(it, src), daemon=True).start()

    def patch_flow(self, it: dict, src: Path) -> bool:
        """作業用スレッドで動かす。確認の画面は ask_main で出す。成功したら True。"""
        log = self.bus.log.emit
        tmp = None
        try:
            if not src.exists():
                raise RuntimeError(f"パッチが見つかりません: {src}")
            staged, patcher = src, None
            if src.is_file():
                tmp = Path(tempfile.mkdtemp(prefix="shelf-patch-", dir=GAMES.parent))
                try:
                    extract_asking(src, tmp, self.ask_password_ui)
                    staged = tmp
                except Exception:
                    if src.suffix.lower() == ".exe":
                        staged, patcher = None, src  # 展開できない exe は、パッチャーとして実行する
                    else:
                        raise
            if patcher is None:
                plan = core.plan_patch(it["dir"], staged)
                if plan["hit"] == 0 and plan["anchor"] == 0 and plan["patcher_exes"]:
                    pe = plan["patcher_exes"][0]
                    if self.ask_main(lambda: QMessageBox.question(
                            self, "パッチャー？", f"ゲームの既存ファイルと一致するものがなく、{pe} という exe があります。\n"
                            "exe形式のパッチャーとして、ゲームのフォルダで実行しますか？\n（『いいえ』ならファイルのコピーとして続けます）")
                            == QMessageBox.StandardButton.Yes):
                        patcher = Path(plan["root"]) / pe
            if patcher is not None:
                return self.run_patcher(it, patcher, log)
            if not self.ask_main(lambda: self.preview_dialog(it, plan, src.name)):
                log("パッチは当てませんでした")
                return False
            backup = PATCH_BACKUPS / core.safe_key(it["key"]) / core.now_stamp()
            log(f"パッチを当てます: {it['title']}（退避先 {backup}）")
            core.apply_patch(it["dir"], plan, backup, src.name, log)
            self.record_applied(it)
            log(f"パッチを当てました: 上書き {plan['overwrite']} 件 / 新規 {plan['new']} 件。"
                "動作を確認したら、右クリックの『パッチの退避を消す…』で退避を消せます")
            return True
        except Exception as e:  # noqa: BLE001
            log(f"パッチに失敗: {e}")
            return False
        finally:
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)
            self.bus.refresh.emit()

    def run_patcher(self, it: dict, exe: Path, log) -> bool:
        game = it["dir"]
        size = core.dir_size(game)
        if not self.ask_main(lambda: QMessageBox.question(
                self, "exe形式のパッチャー",
                f"{exe.name} をゲームのフォルダで実行します（ゲームと同じボトル）。\n"
                f"何を書き換えるか事前に分からないので、先にゲーム全体（{core.human(size)}）を退避します。\n"
                "終わったあと、書き換えられたファイルだけを残して、元に戻せるようにします。\n\n続けますか？")
                == QMessageBox.StandardButton.Yes):
            return False
        if not self.ask_main(lambda: self.cleanup_ui(ask_launch=True)):
            return False
        if not self.align_runner_blocking(it.get("runner")):
            log("ランナーを揃えられなかったので、パッチャーは実行しませんでした（ゲームは何も変えていません）")
            return False
        backup = PATCH_BACKUPS / core.safe_key(it["key"]) / core.now_stamp()
        snap = core.snapshot(game)
        core.full_backup(game, backup, log)
        copied = game / exe.name
        if copied.exists():
            copied = game / f"_patcher_{exe.name}"
        shutil.copy2(exe, copied)
        try:
            run_in_bottle(copied, [], cwd=game, **env_kwargs(it))
            log(f"パッチャーを起動しました: {exe.name}")
            self.bus.call.emit(self.showMinimized)
            self.ask_main(lambda: QMessageBox.information(
                self, "パッチャー実行中", "パッチャーの操作が終わったら、このウィンドウの『OK』を押してください。\n"
                "（OKを押すと、変わったファイルを調べて退避を整理します）"))
        finally:
            running_games()
            copied.unlink(missing_ok=True)
        core.finish_patcher(game, snap, backup, exe.name, log)
        self.record_applied(it)
        return True

    def preview_dialog(self, it: dict, plan: dict, label: str) -> bool:
        dlg = QDialog(self)
        dlg.setWindowTitle("パッチを当てる前の確認")
        dlg.resize(860, 640)
        lay = QVBoxLayout(dlg)
        ow = [i for i in plan["items"] if i["exists"]]
        nw = [i for i in plan["items"] if not i["exists"]]
        head = (f"作品: {it['title']}\nパッチ: {label}\n{plan['note']}\n\n"
                f"上書きされるファイル: {len(ow)} 件（今の中身は退避して、あとで元に戻せます）\n"
                f"新しく増えるファイル: {len(nw)} 件（合計 {core.human(sum(i['size'] for i in nw))}）")
        lab = QLabel(head)
        lab.setWordWrap(True)
        lay.addWidget(lab)
        lines = []
        for title, rows, fmt in (("【上書き】", ow, lambda i: f"{i['dest']}  ({core.human(i['old_size'])} → {core.human(i['size'])})"),
                                 ("【新規】", nw, lambda i: f"{i['dest']}  ({core.human(i['size'])})")):
            lines.append(f"{title} {len(rows)} 件")
            lines += ["  " + fmt(i) for i in rows[:300]]
            if len(rows) > 300:
                lines.append(f"  … ほか {len(rows) - 300} 件")
            lines.append("")
        docs = [i["dest"] for i in plan["items"] if re.search(r"(readme|説明|はじめに)", i["dest"], re.I)]
        if docs:
            lines.append("【説明書らしきファイル】 " + ", ".join(docs[:5]))
        text = QPlainTextEdit("\n".join(lines))
        text.setReadOnly(True)
        lay.addWidget(text, 1)
        bb = QDialogButtonBox()
        go = bb.addButton("このパッチを当てる", QDialogButtonBox.ButtonRole.AcceptRole)
        cancel = bb.addButton("やめる", QDialogButtonBox.ButtonRole.RejectRole)
        cancel.setDefault(True)
        go.clicked.connect(dlg.accept)
        cancel.clicked.connect(dlg.reject)
        lay.addWidget(bb)
        return dlg.exec() == QDialog.DialogCode.Accepted

    def patch_backups_ui(self, it: dict, mode: str) -> None:
        if running_games():
            self.say("ゲームが動いています。先に『ゲームを終了』を押してください")
            return
        bks = core.list_backups(PATCH_BACKUPS, it["key"])
        if not bks:
            self.say("この作品に退避したパッチはありません")
            return
        labels = [f'{b["manifest"].get("time", "")[:16]} / {b["manifest"].get("label", "")} / 上書き{len(b["manifest"].get("overwritten", []))}件・'
                  f'追加{len(b["manifest"].get("added", []))}件 / 退避{core.human(b["size"])} / {b["manifest"].get("status", "")}' for b in bks]
        verb = "元に戻す" if mode == "undo" else "退避を消す"
        sel, ok = QInputDialog.getItem(self, f"パッチを{verb}", f"どのパッチを{verb}か選んでください:", labels, 0, False)
        if not ok:
            return
        b = bks[labels.index(sel)]
        if mode == "undo":
            msg = "このパッチで上書きされたファイルを元に戻し、新しく増えたファイルを消します。\n戻したあとは、同じ退避では二度戻せません。"
        else:
            msg = "退避した元のファイルを消します。消すと、このパッチは元に戻せなくなります。\n（パッチを当てたゲームの動作を確認したあとに使ってください）"
        if QMessageBox.question(self, f"パッチを{verb}", f"{sel}\n\n{msg}\n\n続けますか？") != QMessageBox.StandardButton.Yes:
            return

        def work():
            try:
                if mode == "undo":
                    core.undo_patch(it["dir"], b["dir"], self.bus.log.emit)
                else:
                    core.drop_backup(PATCH_BACKUPS, b["dir"])
                    self.bus.log.emit(f"退避を消しました（{core.human(b['size'])} 空きました）")
            except Exception as e:  # noqa: BLE001
                self.bus.log.emit(f"失敗: {e}")
            self.bus.refresh.emit()
        threading.Thread(target=work, daemon=True).start()

    # --- 取り込み時の同じ作品チェック ---
    def maybe_patch_ingest(self, f: Path) -> bool:
        """ダウンロードしたファイルが、ライブラリの作品のパッチ（または同じ作品）なら確認する。作業用スレッドで呼ぶ。
        パッチとして処理したら True。普通に取り込むなら False。"""
        if multipart_kind(f.name) == "other":
            return False
        if multipart_kind(f.name) == "first" and not core.multipart_ready(f)[0]:
            return False  # パーツが足りない間は、確認せずに ingest 側の「足りません」の案内に任せる
        m = re.search(r"(RJ|BJ|VJ|RE)\d{6,8}", f.name, re.I)
        if not m:
            return False
        rj = m.group(0).upper()
        items = scan_library()
        cand = [i for i in items if i["rj"] == rj]
        meta = fetch_meta(rj) if not cand else None
        if not cand and meta and PATCH_WORDS.search(meta["title"]):
            # パッチは作品コードが別なので、「元の作品名を含む題名」で持ち主を探す
            t = _norm(meta["title"])
            cand = [i for i in items if len(_norm(i["title"])) >= 4 and _norm(i["title"]) in t
                    and not PATCH_WORDS.search(i["title"])]
        if not cand:
            return False
        hinted = [i for i in cand if i["key"] == self.update_hint]
        if hinted:
            cand = hinted  # 『更新』で開いた作品のダウンロードなら、その作品を持ち主にする

        def ask():
            box = QMessageBox(self)
            box.setWindowTitle("同じ作品が見つかりました")
            names = "\n".join(f'・{i["title"]}' for i in cand[:5])
            box.setText(f"{f.name}\n\nライブラリに、関係がありそうな作品があります:\n{names}\n\n"
                        "パッチとして当てますか？ それとも別の作品として取り込みますか？")
            p = box.addButton("パッチとして当てる", QMessageBox.ButtonRole.AcceptRole)
            n = box.addButton("別の作品として取り込む", QMessageBox.ButtonRole.DestructiveRole)
            box.addButton("やめる", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            c = box.clickedButton()
            if c is p:
                if len(cand) == 1:
                    return "patch", cand[0]
                labels = [i["title"] for i in cand]
                sel, ok = QInputDialog.getItem(self, "どの作品に当てますか", "対象:", labels, 0, False)
                return ("patch", cand[labels.index(sel)]) if ok else ("skip", None)
            return ("new", None) if c is n else ("skip", None)
        kind, target = self.ask_main(ask)
        if kind == "new":
            return False
        if kind == "skip":
            self.bus.log.emit(f"取り込みをやめました: {f.name}（取り込みフォルダに残します）")
            return True
        if self.patch_flow(target, f):
            done = INBOX / "done"
            done.mkdir(parents=True, exist_ok=True)
            try:
                shutil.move(str(f), str(done / f.name))
            except OSError:
                pass
        return True

    # --- 更新確認 ---
    def check_updates_ui(self, auto: bool = False) -> None:
        """公開の product.json の更新日を、作品ごとに 1.5 秒あけて裏で確認する。自動ダウンロードはしない。"""
        if self.checking_updates or (auto and not core.should_auto_check(UPDATE_STATE)):
            return
        entries = [(i["key"], i["rj"], i["site"]) for i in self.items if i["rj"]]
        if not entries:
            return
        self.checking_updates = True
        self.bus.log.emit(f"更新を確認します（{len(entries)} 作品、1.5秒間隔。操作は続けられます）")

        def work():
            try:
                n = core.check_updates(entries, update_entry, self.bus.log.emit)
                if n:
                    core.mark_checked(UPDATE_STATE)
                flagged = sum(1 for i in scan_library() if i["update"])
                self.bus.log.emit(f"更新確認が終わりました（{n}/{len(entries)} 作品で取得、更新ありの印: {flagged} 件）")
            finally:
                self.checking_updates = False
            self.bus.refresh.emit()
        threading.Thread(target=work, daemon=True).start()

    # --- セーブ ---
    def saves_backup_ui(self, it: dict) -> None:
        toks = core.save_tokens(it["dir"], it["title"], it["exe"].stem if it["exe"] else "")
        cands = core.find_save_candidates(it["dir"], work_prefix_dir(it), toks)
        if not cands:
            self.say("セーブらしき場所が見つかりませんでした（まだ遊んでいないか、特別な場所に保存する作品かもしれません）")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"セーブのバックアップ: {it['title']}")
        dlg.resize(760, 420)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("バックアップする場所にチェックしてください（見つけた場所はすべて最初からチェック済みです）:"))
        lw = QListWidget()
        for c in cands:
            li = QListWidgetItem(f'[{"ゲームのフォルダ" if c["where"] == "game" else "ボトル"}] {c["rel"]}  ({core.human(c["size"])})')
            li.setFlags(li.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            li.setCheckState(Qt.CheckState.Checked)
            lw.addItem(li)
        lay.addWidget(lw, 1)
        lay.addWidget(QLabel("※Unity の PlayerPrefs（レジストリに入るセーブ）は含まれません"))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        chosen = [c for c, i in zip(cands, range(lw.count())) if lw.item(i).checkState() == Qt.CheckState.Checked]
        if not chosen:
            return
        dest = SAVE_BACKUPS / core.safe_key(it["key"]) / core.now_stamp()

        def work():
            try:
                m = core.backup_saves(chosen, it["dir"], work_prefix_dir(it), dest, it["title"])
                self.bus.log.emit(f"セーブをバックアップしました（{len(m['entries'])} か所）: {dest}")
            except Exception as e:  # noqa: BLE001
                self.bus.log.emit(f"セーブのバックアップに失敗: {e}")
        threading.Thread(target=work, daemon=True).start()

    def saves_restore_ui(self, it: dict) -> None:
        if running_games():
            self.say("ゲームが動いています。先に『ゲームを終了』を押してください")
            return
        root = SAVE_BACKUPS / core.safe_key(it["key"])
        bks = sorted((b for b in root.glob("*") if (b / "manifest.json").is_file()), reverse=True) if root.is_dir() else []
        if not bks:
            self.say("この作品のセーブのバックアップはありません")
            return
        labels = []
        for b in bks:
            m = json.loads((b / "manifest.json").read_text(encoding="utf-8"))
            labels.append(f'{m.get("time", "")[:16]} / {len(m.get("entries", []))}か所 / {core.human(core.dir_size(b))}')
        sel, ok = QInputDialog.getItem(self, "セーブを復元", "どの時点に戻しますか:", labels, 0, False)
        if not ok:
            return
        b = bks[labels.index(sel)]
        if QMessageBox.question(self, "セーブを復元", f"{sel} の状態に戻します。\n今のセーブは、上書きする前に別の場所へ控えます。\n\n続けますか？") \
                != QMessageBox.StandardButton.Yes:
            return

        def work():
            try:
                core.restore_saves(b, it["dir"], work_prefix_dir(it), self.bus.log.emit)
            except Exception as e:  # noqa: BLE001
                self.bus.log.emit(f"セーブの復元に失敗: {e}")
        threading.Thread(target=work, daemon=True).start()

    def default_proton_ui(self) -> None:
        """指定の無い作品が使う Proton（共通の環境の版）を選ぶ。既定は、固定した版。"""
        names = list(dict.fromkeys([*umu.installed_protons(DATA), *umu.proton_catalog()]))
        cur = default_proton()
        sel, ok = QInputDialog.getItem(self, "既定のWineの版（Proton）",
                                       "指定の無い作品が使う版を選んでください。\n"
                                       f"（初期値は {umu.PROTON_NAME}。落としていない版は、次の起動のときに落とします）", names,
                                       names.index(cur) if cur in names else 0, False)
        if not ok or sel == cur:
            return
        if QMessageBox.question(self, "既定の版を変える",
                                f"既定を {cur} から {sel} に変えます。\n共通の環境が {sel} で動くようになります。版が変わるときは、"
                                "最初の起動の前に環境を丸ごと控えます（戻せます）。\n続けますか？") != QMessageBox.StandardButton.Yes:
            return
        core.save_setting(DATA, "default_proton", None if sel == umu.PROTON_NAME else sel)
        self.say(f"既定のProtonを {sel} にしました。次の起動のときに切り替わります")
        self.reload_library()

    # --- 部品（Visual C++・.NET など。固定した Proton 同梱の winetricks で入れる） ---
    def parts_ui(self, it: dict | None = None) -> None:
        """動かない作品向けに、足りない部品を選んで入れる。GE-Proton が最初から持っているもの（DirectX 9〜11・XAudio など）は出さない。
        it があって専用環境の作品なら、その専用環境に入れる。無ければ全作品で共通の環境に入れる。"""
        if BACKEND != "umu":
            return
        name = env_name_for(it)
        if not (umu.runtime_ready(DATA) and umu.status(DATA, name)["prefix"] and umu.proton_location(DATA, proton_for(it))):
            self.say("ゲームを動かす部品がまだありません。先に『初期設定をやり直す』で用意してください")
            return
        if running_games() or leftovers():
            self.say("ゲームや Wine が動いている間は入れられません。『残りのWineを片づける』のあとにもう一度どうぞ")
            return
        have = umu.parts_installed(DATA, name)
        dlg = QDialog(self)
        dlg.setWindowTitle("部品を入れる" + (f"（{it['title']} の専用環境）" if name else "（全作品で共通の環境）"))
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("ふつうの作品には要りません。『DLLが無い』『.NET が必要』と出る、動画が出ない、などのときだけ選んでください。\n"
                             "DirectX 9〜11・XAudio・DirectPlay・mono は、最初から入っています。\n"
                             "選んだものは、部品の配布元（Microsoft など）から落として、" + ("この作品の専用環境" if name else "全作品で共通の環境") + "に入れます。"))
        boxes = {}
        for verb, (label, note) in umu.PARTS.items():
            cb = QCheckBox(f"{label} — {note}" + ("（入っています）" if verb in have else ""))
            cb.setChecked(verb in have)
            cb.setEnabled(verb not in have)
            boxes[verb] = cb
            lay.addWidget(cb)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        verbs = [v for v, cb in boxes.items() if cb.isChecked() and v not in have]
        if not verbs:
            return
        if QMessageBox.question(self, "部品を入れる", "次の部品を入れます。\n  " + "\n  ".join(umu.PARTS[v][0] for v in verbs)
                                + "\n\n落とすのに時間がかかることがあります。続けますか？") != QMessageBox.StandardButton.Yes:
            return

        def work():
            ok, msg = umu.install_parts(DATA, base_game_env(), verbs, self.bus.log.emit, name=name, proton=proton_for(it))
            self.bus.log.emit(("✓ " if ok else "✗ ") + msg)
        threading.Thread(target=work, daemon=True).start()
        self.say("部品を入れています。終わるとここに表示します（数分かかることがあります）")

    # --- 日本語フォント ---
    def fonts_ui(self) -> None:
        if running_games() or leftovers():
            self.say("ゲームや Wine が動いている間は設定できません。『残りのWineを片づける』のあとにもう一度どうぞ")
            return
        bundled = core.bundled_font(APP_DIR)
        family = core.BUNDLED_FONT_FAMILY if bundled else core.FONT_TO
        if core.font_status(BOTTLE_DIR, family):
            self.say("日本語フォントの代替は、すでに設定されています")
            return
        if QMessageBox.question(self, "日本語フォント", f"ボトル {BOTTLE} に、日本語フォントの代替（{family}）を設定します。\n"
                                + ("このアプリに同梱のフォント（Noto Sans JP、SIL OFL）をボトルに置きます。\n" if bundled else "")
                                + "設定の前に、レジストリを控えます。続けますか？") != QMessageBox.StandardButton.Yes:
            return

        def work():
            if bundled:
                core.install_bundled_font(BOTTLE_DIR, bundled, self.bus.log.emit)
            if BACKEND == "umu":
                umu.apply_fonts(DATA, base_game_env(), self.bus.log.emit, family, proton=default_proton())
            else:
                core.apply_fonts(BOTTLE, BOTTLE_DIR, self.bus.log.emit, family)
        threading.Thread(target=work, daemon=True).start()

    # --- RPGツクールの RTP（公式配布のものだけ） ---
    def rtp_ui(self, it: dict | None = None) -> None:
        """公式の RTP を選んで、ダウンロード → 展開 → このボトルでインストーラーを実行する。必ず先に内容を見せる。"""
        installed = core.rtp_installed(work_prefix_dir(it))
        need = core.rtp_needed(it["dir"]) if it else None
        kinds = list(core.RTP_SOURCES)
        labels = [f'{core.RTP_SOURCES[k]["name"]}（約{core.RTP_SOURCES[k]["mb"]}MB）' + ("  ←この作品に必要" if k == need else "") +
                  ("  [ボトルに入っています]" if installed[k] else "") for k in kinds]
        sel, ok = QInputDialog.getItem(self, "RPGツクールのRTP", "入れるRTPを選んでください\n"
                                       "（古いツクール製の作品で、起動しない・素材が無いと言われるとき用）:",
                                       labels, kinds.index(need) if need else 0, False)
        if not ok:
            return
        kind = kinds[labels.index(sel)]
        src = core.RTP_SOURCES[kind]
        if running_games():
            self.say("ゲームが動いています。先に『ゲームを終了』を押してください")
            return
        if QMessageBox.question(
                self, "RTPを入れる前の確認",
                f"次のことをします:\n\n"
                f"1. 公式の配布元からダウンロード\n    {src['url']}\n    （{src['name']} / 約{src['mb']}MB。公式ページ {core.RTP_PAGE} に載っているものです）\n"
                f"2. {RTP_DIR / kind} に展開\n"
                f"3. 中のインストーラーを、ボトル {BOTTLE} で実行（インストーラーの画面が出ます。画面の指示で進めてください）\n\n"
                "RTPの利用条件（公式ページより）: ツクール製のゲームを遊ぶ目的で使う／再配布は禁止。\n\n続けますか？") != QMessageBox.StandardButton.Yes:
            return

        def work():
            log = self.bus.log.emit
            try:
                zpath, digest = core.fetch_rtp(kind, RTP_DIR / "download", log)
                out = RTP_DIR / kind
                shutil.rmtree(out, ignore_errors=True)
                out.mkdir(parents=True, exist_ok=True)
                extract(zpath, out)
                exes = sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.suffix.lower() == ".exe" and len(p.relative_to(out).parts) <= 3)
                if not exes:
                    log(f"展開したフォルダにインストーラー(exe)が見つかりませんでした: {out}")
                    return
                exe = exes[0] if len(exes) == 1 else self.ask_main(
                    lambda: QInputDialog.getItem(self, "インストーラーを選ぶ", "実行するインストーラー:", exes, 0, False)[0])
                if not self.ask_main(lambda: self.cleanup_ui(ask_launch=True)):
                    return
                if not self.align_runner_blocking(it.get("runner") if it else None):
                    log("ランナーを揃えられなかったので、RTPのインストーラーは実行しませんでした")
                    return
                run_in_bottle(out / exe, [], **env_kwargs(it))
                log(f"RTPのインストーラーを起動しました: {exe}（画面の指示で進めてください。終わったら『ボトル → RTP』で入っているか確認できます）")
                self.bus.call.emit(self.showMinimized)
            except Exception as e:  # noqa: BLE001
                log(f"RTPの導入に失敗: {e}")
        threading.Thread(target=work, daemon=True).start()

    # --- ブラウザ ---
    def build_browser(self) -> QWidget:
        DATA.mkdir(parents=True, exist_ok=True)
        INBOX.mkdir(parents=True, exist_ok=True)
        self.profile = QWebEngineProfile("dl-shelf", self)
        self.profile.setPersistentStoragePath(str(DATA / "profile"))
        self.profile.setCachePath(str(DATA / "cache"))
        self.profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
        self.profile.setHttpAcceptLanguage("ja,en;q=0.8")
        # 名乗り（User-Agent）は標準のまま。設定 hide_qtwebengine_ua が true のときだけ "QtWebEngine/x.y.z" を外す
        ua = core.browser_user_agent(self.profile.httpUserAgent(), bool(CFG.get("hide_qtwebengine_ua", False)))
        self.profile.setHttpUserAgent(ua)
        self.bus.log.emit(f"[ブラウザ] 名乗り: {ua[:150]}")
        self.profile.downloadRequested.connect(self.on_download)
        self.zoom = 0.8
        w = QWidget()
        lay = QVBoxLayout(w)
        bar = QHBoxLayout()

        def zoom(delta):
            self.zoom = min(2.0, max(0.25, round(self.zoom + delta, 2)))
            for i in range(self.btabs.count()):
                self.btabs.widget(i).setZoomFactor(self.zoom)

        def go(url):
            self.cur().setUrl(QUrl(url))

        for text, fn in (("◀", lambda: self.cur().back()), ("▶", lambda: self.cur().forward()),
                         ("⟳", lambda: self.cur().reload()),
                         ("−", lambda: zoom(-0.1)), ("＋", lambda: zoom(0.1)),
                         ("トップ", lambda: go(START_URL)), ("購入済み", lambda: go(BOUGHT_URL))):
            b = QToolButton()
            b.setText(text)
            b.clicked.connect(fn)
            bar.addWidget(b)
        self.url = QLineEdit()
        self.url.returnPressed.connect(lambda: self.cur().setUrl(QUrl.fromUserInput(self.url.text())))
        bar.addWidget(self.url, 1)
        lay.addLayout(bar)
        self.btabs = QTabWidget()
        self.btabs.setTabsClosable(True)
        self.btabs.setDocumentMode(True)
        self.btabs.tabCloseRequested.connect(self.close_browser_tab)
        self.btabs.currentChanged.connect(lambda _: self.url.setText(self.cur().url().toString()) if self.cur() else None)
        lay.addWidget(self.btabs, 1)
        first = self.new_view()
        self.add_tab(first)
        self.btabs.tabBar().setTabButton(0, self.btabs.tabBar().ButtonPosition.RightSide, None)  # 最初のタブは閉じられない
        first.setUrl(QUrl(START_URL))
        return w

    def cur(self) -> QWebEngineView | None:
        return self.btabs.currentWidget()

    def new_view(self) -> QWebEngineView:
        view = QWebEngineView()
        view.setPage(WebPage(self.profile, view, self))
        view.setZoomFactor(self.zoom)
        view.urlChanged.connect(lambda u, v=view: self.url.setText(u.toString()) if v is self.cur() else None)
        view.titleChanged.connect(lambda t, v=view: self.set_tab_title(v, t))
        # 調査用: 読み込みの成否と移動先のアドレスだけを記録する（ページの中身やクッキーは記録しない）
        view.loadFinished.connect(
            lambda ok, v=view: self.bus.log.emit(f"[ブラウザ] 読み込み{'成功' if ok else '失敗'}: {v.url().toString()[:120]}"))
        view.page().renderProcessTerminated.connect(
            lambda st, code: self.bus.log.emit(f"[ブラウザ] 描画プロセスが終了: {st} {code}"))
        return view

    def add_tab(self, view: QWebEngineView, focus: bool = True) -> None:
        idx = self.btabs.addTab(view, "読み込み中…")
        if focus:
            self.btabs.setCurrentIndex(idx)

    def set_tab_title(self, view: QWebEngineView, title: str) -> None:
        idx = self.btabs.indexOf(view)
        if idx >= 0:
            self.btabs.setTabText(idx, (title or "DLsite")[:18])
            self.btabs.setTabToolTip(idx, title)

    def close_browser_tab(self, idx: int) -> None:
        if idx == 0:
            return
        view = self.btabs.widget(idx)
        self.btabs.removeTab(idx)
        view.deleteLater()

    def open_popup(self) -> QWebEnginePage:
        """新しい窓の要求（target=_blank など）は、ブラウザの新しいタブとして開く。"""
        view = self.new_view()
        self.add_tab(view)
        self.bus.log.emit("[ブラウザ] 新しいタブを開きました")
        return view.page()

    def on_download(self, dl: QWebEngineDownloadRequest) -> None:
        INBOX.mkdir(parents=True, exist_ok=True)
        name = safe(dl.downloadFileName() or "download", 200)
        dl.setDownloadDirectory(str(INBOX))
        dl.setDownloadFileName(name)
        dl.isFinishedChanged.connect(lambda d=dl: self.on_download_done(d))
        self.active_dl += 1
        dl.accept()
        self.bus.log.emit(f"ダウンロード開始: {name}")
        # ダウンロードを始めるためだけに開いた空のタブは、少し待ってから閉じる
        origin = QWebEngineView.forPage(dl.page()) if dl.page() else None
        if origin is not None:
            QTimer.singleShot(2500, lambda v=origin: self.close_if_blank(v))

    def close_if_blank(self, view: QWebEngineView) -> None:
        idx = self.btabs.indexOf(view)
        if idx > 0 and view.url().toString() in ("", "about:blank"):
            self.close_browser_tab(idx)

    def on_download_done(self, dl: QWebEngineDownloadRequest) -> None:
        path = Path(dl.downloadDirectory()) / dl.downloadFileName()
        self.active_dl = max(0, self.active_dl - 1)
        if dl.state() != QWebEngineDownloadRequest.DownloadState.DownloadCompleted:
            self.bus.log.emit(f"ダウンロード失敗: {path.name}")
            return
        self.bus.log.emit(f"ダウンロード完了: {path.name}")
        key = core.multipart_family_key(path.name)
        if key is None and path.suffix.lower() == ".rar" and path.with_suffix(".r00").exists():
            key = unicodedata.normalize("NFC", path.stem).lower()  # 旧式の分割（.rar + .r00 …）の最初のパーツ
        if key is not None:  # 分割ファイル: 全パーツがそろって、ほかのダウンロードも終わったら、自動で取り込む
            if self.active_dl:
                self.bus.log.emit("分割ファイルです。ほかのダウンロードが終わったら、パーツがそろっているか確認します")
                return
            firsts = [p for p in sorted(INBOX.glob("*")) if p.is_file() and (
                (multipart_kind(p.name) == "first" and core.multipart_family_key(p.name) == key) or
                (p.suffix.lower() == ".rar" and unicodedata.normalize("NFC", p.stem).lower() == key))]
            if not firsts:
                self.bus.log.emit("分割ファイルです。最初のパーツがまだ無いので、そろったら自動で取り込みます")
                return
            self.start_ingest(firsts[:1])
            return
        self.start_ingest([path])

    # --- 取り込み ---
    def build_inbox(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        b = QPushButton(f"取り込みフォルダ（{INBOX}）の中身をすべて処理")
        b.clicked.connect(self.ingest_all)
        lay.addWidget(b)
        self.logbox = QPlainTextEdit()
        self.logbox.setReadOnly(True)
        lay.addWidget(self.logbox, 1)
        return w

    def append_log(self, msg: str) -> None:
        for name in ("logbox", "status"):  # 画面の準備が終わる前に呼ばれても落ちないようにする
            box = getattr(self, name, None)
            if box is not None:
                box.appendPlainText(msg)
        try:  # 調査用: 同じ内容をファイルにも残す（ログイン情報は書かない）
            DATA.mkdir(parents=True, exist_ok=True)
            with open(DATA / "shelf.log", "a", encoding="utf-8") as f:
                f.write(time.strftime("%H:%M:%S ") + msg + "\n")
        except OSError:
            pass

    def ingest_all(self) -> None:
        files = sorted(p for p in INBOX.glob("*") if p.is_file() and p.suffix.lower() in ARCHIVE_EXT)
        files = [p for p in files if multipart_kind(p.name) != "other"]
        if not files:
            self.append_log("取り込むファイルはありません")
            return
        self.start_ingest(files)

    def start_ingest(self, files: list[Path]) -> None:
        def work():
            for f in files:
                try:
                    # ライブラリに同じ作品（またはその本体）があれば、パッチとして当てるか先に確認する
                    if not self.maybe_patch_ingest(f):
                        ingest(f, self.bus.log.emit, self.ask_password_ui)
                except Exception as e:  # 1件の失敗で止めない
                    self.bus.log.emit(f"失敗: {f.name}: {e}")
            self.bus.refresh.emit()
        threading.Thread(target=work, daemon=True).start()


def offer_flatpak_access(parent=None) -> bool:
    """作品の置き場が Bottles（Flatpak）から見えるか確かめ、見えなければ、許可の追加を確認してから行う。見える状態なら True。"""
    if BACKEND != "bottles":
        return True
    target = core.access_dir(GAMES, HOME)
    if core.flatpak_sees(GAMES) is not False:
        return True
    cmd = " ".join(core.grant_access_cmd(target))
    if QMessageBox.question(
            parent, "Bottles にフォルダの許可が要ります",
            f"Flatpak 版の Bottles は、許可されたフォルダしか読めません。\n今のままだと、作品は起動できません。\n\n"
            f"次のフォルダを Bottles が読めるように、許可を追加しますか？\n    {target}\n\n"
            f"（このユーザーだけの設定です。次のコマンドと同じです）\n    {cmd}") != QMessageBox.StandardButton.Yes:
        return False
    ok, msg = core.grant_access(target)
    ok = ok and core.flatpak_sees(GAMES) is not False
    QMessageBox.information(parent, "Bottles の許可", msg if ok else (msg if "できません" in msg else "許可を追加しましたが、まだ見えません。") )
    return ok


def setup_umu_ui() -> None:
    """umu と Proton（固定版）を落として保存し、ゲーム用の環境を作る。足りないものだけを行う。"""
    st = umu.status(DATA)
    if umu.runtime_ready(DATA) and st["prefix"]:
        return
    if QMessageBox.question(
            None, "ゲームを動かす部品を落とす",
            f"ゲームを動かす部品（umu {umu.UMU_VERSION} と {umu.PROTON_NAME}）を、公式の配布元から落として、このPCに保存します。\n"
            "落とすのは約 1.3GB で、数分から十数分かかります。落としたものは SHA-256 で確かめ、版は固定されます。\n"
            f"保存先: {DATA}\n\n落としますか？（あとから『ボトル → 初期設定をやり直す』でもできます）") != QMessageBox.StandardButton.Yes:
        return
    dlg = QProgressDialog("部品を落として、環境を作っています…（数分かかります）", None, 0, 0)
    dlg.setWindowTitle("DL Shelf")
    dlg.setCancelButton(None)
    dlg.show()
    box: dict = {}

    def work():
        try:
            umu.ensure_runtime(DATA, print)
            box["r"] = umu.init_prefix(DATA, base_game_env(), print)
        except Exception as e:  # 通信・ハッシュ不一致など。理由をそのまま見せる
            box["r"] = (False, f"部品を用意できませんでした: {e}")
    th = threading.Thread(target=work, daemon=True)
    th.start()
    while th.is_alive():
        QApplication.processEvents()
        time.sleep(0.05)
    dlg.close()
    ok, msg = box["r"]
    if ok and core.bundled_font(APP_DIR):
        core.install_bundled_font(BOTTLE_DIR, core.bundled_font(APP_DIR), print)
        if umu.apply_fonts(DATA, base_game_env(), print, core.BUNDLED_FONT_FAMILY):
            msg += "\n日本語フォントも設定しました。"
    QMessageBox.information(None, "ゲームを動かす部品", msg)


def first_run_setup(force: bool = False) -> bool:
    """最初の起動の案内。ライブラリの置き場をフォルダ選択で決め、必要なもの（Flatpak・Bottles・7z・ボトル）を確認して、
    ボトルが無ければ作るか聞く。設定ファイルは自動で書く。決めたら True。"""
    QMessageBox.information(
        None, "DL Shelf へようこそ",
        "最初に、作品を置く場所を決めます。\n\n"
        "次の画面でフォルダを選んでください。その中に Game（作品）と inbox（取り込み前）を作ります。\n"
        "あとから『ボトル → 初期設定をやり直す』で変えられます。")
    d = QFileDialog.getExistingDirectory(None, "作品の置き場にするフォルダを選んでください", str(HOME / "Games" if (HOME / "Games").exists() else HOME))
    if not d:
        QMessageBox.information(None, "DL Shelf", "場所を決めなかったので、今回は既定の " + str(HOME / "Games") + " を使います。\n次の起動で、もう一度おたずねします。")
        return False
    core.apply_setup(HOME, Path(d))
    configure()
    rep = umu.env_report(DATA) if BACKEND == "umu" else core.env_report(HOME, BOTTLE)
    lines = [("✓ " if r["ok"] else "✗ ") + r["msg"] for r in rep]
    missing = [r for r in rep if not r["ok"] and r["key"] not in ("bottle", "runtime")]
    QMessageBox.information(None, "必要なものの確認", "作品の置き場: " + d + "\n\n" + "\n".join(lines) +
                            ("\n\n足りないものを入れたあと、アプリを開き直してください。" if missing else ""))
    if BACKEND == "umu":
        if not missing:
            setup_umu_ui()
        return True
    bottle_ok = next(r["ok"] for r in rep if r["key"] == "bottle")
    bottles_ok = next(r["ok"] for r in rep if r["key"] == "bottles")
    if bottles_ok and not bottle_ok and QMessageBox.question(
            None, "ボトルを作る",
            f"ゲームを動かす入れ物（ボトル）「{BOTTLE}」を作ります。\n"
            "Bottles が必要な部品をダウンロードするので、数分かかることがあります。\n\n作りますか？") == QMessageBox.StandardButton.Yes:
        dlg = QProgressDialog("ボトルを作っています…（数分かかることがあります）", None, 0, 0)
        dlg.setWindowTitle("DL Shelf")
        dlg.setCancelButton(None)
        dlg.show()
        box: dict = {}
        th = threading.Thread(target=lambda: box.update(r=core.create_bottle(BOTTLE, print, HOME)), daemon=True)
        th.start()
        while th.is_alive():
            QApplication.processEvents()
            time.sleep(0.05)
        dlg.close()
        ok, msg = box["r"]
        if ok and core.bundled_font(APP_DIR):  # 作ったばかりのボトルへ、同梱の日本語フォントを入れて、代替を設定する（文字が四角にならないように）
            core.install_bundled_font(BOTTLE_DIR, core.bundled_font(APP_DIR), print)
            if core.apply_fonts(BOTTLE, BOTTLE_DIR, print, core.BUNDLED_FONT_FAMILY):
                msg += "\n日本語フォントも設定しました。"
        QMessageBox.information(None, "ボトル", msg)
    if bottles_ok:
        offer_flatpak_access(None)
    return True


def main() -> int:
    if len(sys.argv) > 2 and sys.argv[1] == "--ingest":  # 動作確認用: 画面なしで取り込む
        ingest(Path(sys.argv[2]), print)
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "--find-covers":
        print(f"{find_covers(print)} 件見つかりました")
        return 0
    if len(sys.argv) > 3 and sys.argv[1] == "--patch-plan":  # 予行: 何も変えずに、当てた場合の一覧だけを出す
        it = next((i for i in scan_library() if sys.argv[2] in (i["key"], i["rj"])), None)
        if not it:
            print("作品が見つかりません")
            return 1
        src = Path(sys.argv[3])
        plan = core.plan_patch(it["dir"], src)
        print(f'対象: {it["title"]}\nパッチ: {src}\n{plan["note"]}\n上書き {plan["overwrite"]} 件 / 新規 {plan["new"]} 件')
        for i in plan["items"]:
            print(("上書き " if i["exists"] else "新規   ") + f'{i["dest"]}  ({core.human(i["size"])})')
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "--leftovers":  # 予行: ボトルの残りを数えるだけ
        for x in leftovers():
            print(x)
        return 0
    if os.environ.get("DLSHELF_NO_SANDBOX") == "1":  # ユーザー名前空間が使えない環境用（Web 部品の安全装置が弱くなる）
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "") + " --no-sandbox").strip()
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":  # 配布物の動作確認用: Qt と Web 部品が読み込めるかだけを見る
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication(sys.argv[:1])
        QWebEngineProfile("selftest", app)
        print("selftest OK: Qt", __import__("PyQt6.QtCore", fromlist=["x"]).QT_VERSION_STR, "| 7z:", core.sevenzip())
        return 0
    app = QApplication(sys.argv)
    # アイコンは、デスクトップファイルの Icon で出す（X11 では QIcon だけだとウィンドウに付かないことがある）。ファイル名は環境変数で変えられる
    QGuiApplication.setDesktopFileName(os.environ.get("DLSHELF_DESKTOP_FILE") or "dl-shelf")
    for cand in (APP_DIR / "dl-shelf.png", APP_DIR / "packaging" / "appimage" / "dl-shelf.png"):  # 上が使えないときの保険
        if cand.is_file():
            app.setWindowIcon(QIcon(str(cand)))
            winicon.install(app, str(cand))  # X11 では、窓そのものにアイコンを持たせる（.desktop が無くても、窓とタスクバーに出る）
            break
    if core.needs_setup(HOME):
        first_run_setup()
    win = Shelf()
    win.showMaximized()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

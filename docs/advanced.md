# 詳しい情報（設定・環境変数・データの場所・ソースから動かす）

README の 8 項目に入らない、細かい情報です。

## 仕組み

- 作品は、[umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) と [GE-Proton](https://github.com/GloriousEggroll/proton-ge-custom)（Wine）で動かします。
- 版は固定です（umu 1.4.4 / GE-Proton11-17）。URL と SHA-256 は `umu_runtime.py` に書いてあります。
- 初回に公式の GitHub から落として、SHA-256 を確かめて、データフォルダの `runtime/` に保存します。以後は、保存したものだけを使います。
- umu が使う Steam の実行環境（約 700MB）は、`~/.local/share/umu` に入ります。
- 作品ごとに Proton の版を選べます（「起動設定」）。選べるのは、固定したカタログ（GE-Proton11-19・11-17・10-34・9-27。URL と SHA-256 は `umu_runtime.py`）と、利用者が Steam の互換ツール置き場（`~/.steam/root/compatibilitytools.d` など）に自分で入れた Proton です。初めて使う版は、そのとき落として `runtime/` に保存します。
- 既定と違う版を選んだ作品は、共通の環境（既定の版のまま）を守るため、その作品の専用環境で動かします。環境を動かす Proton の版が変わるときは、先に環境を丸ごと控えます（環境のフォルダの隣に `.bak-日時`。要らなければ消してください）。
- Wine の環境（WINEPREFIX）は、既定では全作品で共通の 1 つです（`<data_dir>/prefix`）。作品の「起動設定」で「専用の環境にする」を選ぶと、その作品だけ `<data_dir>/prefixes/w-<名前>` に別の環境を作ります。
- GE-Proton は、DirectX 9〜11（d3dx 各版）・XACT・XAudio・DirectPlay・dinput8・dsound・Wine 版の Visual C++・mono を最初から持っています。「部品を入れる…」には、それでも足りないときの本物の Visual C++・.NET・LAV Filters・PhysX だけを載せています。入れるのは、Proton に同梱の winetricks です。

## データのある場所

- 設定: `~/.config/dl-shelf/config.json`
- ライブラリ・表紙・ブラウザのログイン情報・ログ・保存した部品: `~/.local/share/dl-shelf`
- 作品: `~/Games/Game`（取り込み前は `~/Games/inbox`）。パッチの退避とセーブの退避も、その近くの `patch-backups`・`save-backups`
- Steam の実行環境: `~/.local/share/umu`

作品の置き場は、メニュー「ボトル」→「作品の置き場を変える…」で変えられます。今ある作品・取り込み前・退避も、新しい場所へ移すか聞かれます。ゲームが動いている間は変えられません。

## 設定

パスなどは、`~/.config/dl-shelf/config.json` で変えられます（`config.example.json` を参照）。
環境変数 `DLSHELF_GAMES` `DLSHELF_INBOX` `DLSHELF_DATA` `DLSHELF_BACKUPS` `DLSHELF_SAVES` `DLSHELF_RTP` `DLSHELF_BACKEND` で上書きもできます（優先順位: 環境変数 > 設定ファイル > 既定値）。

| 項目 | 既定値 |
|---|---|
| `games_dir` | `~/Games/Game`（`サークル名/作品名/` の下に置かれます） |
| `inbox_dir` | `~/Games/inbox`（取り込み前の置き場） |
| `data_dir` | `~/.local/share/dl-shelf`（ライブラリ・表紙・ブラウザのログイン情報・保存した部品） |
| `backend` | 空（`umu`。旧版の Bottles のボトルが見つかった環境だけ、勝手に切り替えないよう `bottles` のまま動きます） |
| `auto_update_check` | `false`（起動時の更新確認。メニューからも切り替えられます） |
| `hide_qtwebengine_ua` | `false`（`true` にすると、アプリ内ブラウザの User-Agent から `QtWebEngine` の文字を外します。ログインやダウンロードがうまくいかないときだけ試してください） |
| `app_update_check` | `true`（アプリ自身の更新確認。GitHub の Releases だけを見ます）。止めるには `false`、または環境変数 `DLSHELF_NO_APP_UPDATE=1` |
| `app_update_repo` | 空（更新確認の見る先。`所有者/リポジトリ名` の形で変えられます） |
| `env_remove` | 空（ゲームに渡さない環境変数の名前の一覧。`CHROME_REMOTE_DESKTOP_*` のように末尾 `*` で前方一致） |

## 旧版（Bottles）から来た人へ

v0.2.x までは、Flatpak 版の Bottles で作品を動かしていました。

- 旧ボトルが見つかる環境は、更新しても `backend` が `bottles` のままで、これまでどおり動きます。勝手には切り替わりません。
- umu 版へ切り替えるには、設定 `backend` を `umu` にします。新しい環境は空なので、セーブは自分で移します（旧ボトルの `drive_c/users/<ユーザー>/` の下にあるセーブを、新しい環境の `<data_dir>/prefix/pfx/drive_c/users/steamuser/` の同じ場所へコピーします）。旧ボトルは消えません。戻すときは `backend` を `bottles` に戻します。
- `backend` が `bottles` のときは、Flatpak 版の Bottles と、その中のボトル（既定の名前は `Games`）が要ります。

## ソースから動かす

- Linux（KDE で動かしています。ほかのデスクトップでは未確認です）
- Python 3.12 以上
- `pip install -r requirements.txt`（PyQt6、PyQt6-WebEngine）
- `7z`（p7zip-full など）
- フォルダを開くために `dolphin` か `xdg-open`

起動:

    ./run.sh

## AppImage について

- Python、PyQt6（Web 部品を含む）、7z は AppImage の中に入っています。
- ファイルは 200MB 前後です。x86_64 の Linux 用で、glibc 2.34 以上（Ubuntu 22.04 / Debian 12 / Fedora 36 以降が目安）が必要です。
- 起動しないときは、`libfuse2` が無い可能性があります。`./DL_Shelf-*.AppImage --appimage-extract-and-run` で、FUSE なしで起動できます。
- Ubuntu 24.04 など、ユーザー名前空間を制限している環境では、起動時に理由を伝えて、選んでもらいます。(1) 管理者のパスワードで、制限を**一時的に**緩める（`kernel.apparmor_restrict_unprivileged_userns=0`。再起動すると元に戻ります）。(2) 今回だけ、安全装置なしで起動する（自己責任。アプリ内ブラウザの守りが弱くなります）。画面を出せない環境では、同じ内容を端末に出して終了します（手で行うなら `sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`、または環境変数 `DLSHELF_NO_SANDBOX=1`）。
- 配布物は、GitHub Actions がタグから自動で作ります（`.github/workflows/release.yml`、手順は `packaging/appimage/build.sh`）。部品の版とハッシュは固定してあります。

## テスト

    python3 tests/test_runner.py
    python3 tests/test_config.py
    python3 tests/test_update.py
    python3 tests/test_umu.py

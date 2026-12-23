# DL Shelf

[English](README.en.md)

**DLsite 向けの非公式ツール**です。DLsite で買った作品のダウンロード・展開・整理・起動を、1つのアプリにまとめます。
Linux で、Flatpak 版の [Bottles](https://usebottles.com/)（Wine）を使って Windows 向けの作品を遊ぶ人向けです。

> ## 必ずお読みください
> - **DLsite やその運営会社とは無関係の、個人が作った非公式ツールです。** DLsite の公式サービスではありません。
> - **サポートはありません。** Issues は閉じています。質問や不具合の対応は約束できません。
> - **自己責任でお使いください。** 作品のファイル、セーブ、Wine のボトルを書き換えます。使う前に、大事なデータのバックアップを取ってください。ライセンス（MIT）のとおり、無保証です。
> - DLsite の利用規約は、利用者が自分で確認してください。このツールは、ダウンロードのボタンを自動では押しません（押すのは利用者です）。作品の再配布や共有のための機能はありません。
> - 作品やパッチのファイルは、このリポジトリに含まれていません。

## できること

- アプリ内のブラウザで DLsite にログインして、買った作品をダウンロード（ログイン情報はこのアプリ専用の場所に残ります）
- ダウンロードしたアーカイブ（zip・rar・7z、分割、パスワード付き）を展開して、`サークル名/作品名/` に整理
- 表紙つきのライブラリ。右クリックから、起動・フォルダを開く・DLsite のページを開く
- Bottles のボトルで exe を起動。作品ごとに、Wine の版（ランナー）・exe・ロケール・起動オプションを指定
- パッチの適用と取り消し（適用前の退避つき）、セーブのバックアップと復元
- 更新の確認（手動。自動にもできます。初期設定はオフ）
- 日本語フォントの設定、残った Wine プロセスの片づけ、RPG ツクールの RTP（公式配布元から）

## 最短手順（AppImage で使う）

1. **Flatpak と Bottles を入れる。** Flatpak は <https://flatpak.org/setup/> の手順で入れます。そのあと `flatpak install flathub com.usebottles.bottles` で Bottles を入れて、Bottles を一度起動し、最初の設定を終えます。
2. **AppImage をダウンロードする。** Releases ページの `DL_Shelf-<版>-x86_64.AppImage` を落として、実行できるようにします（`chmod +x DL_Shelf-*.AppImage`、またはファイルのプロパティで「実行を許可」）。
3. **ダブルクリックで起動する。** 最初の起動で、作品を置くフォルダをフォルダ選択で決めます。必要なものの確認が出て、ボトルが無ければ作るか聞かれます（設定ファイルは書かなくて大丈夫です）。
4. **DLsite にログインして、買った作品をダウンロードする。** 「DLsite」タブでログインします。ダウンロードしたものは「取り込み」を通って、ライブラリに並びます。
5. **ライブラリで作品を選んで「起動」を押す。**

うまく動かないときは、下の「注意点」と「AppImage について」を見てください。

## 必要な環境（ソースから動かす場合）

- Linux（KDE で動かしています。ほかのデスクトップでは未確認です）
- Python 3.11 以上
- `pip install -r requirements.txt`（PyQt6、PyQt6-WebEngine）
- `7z`（p7zip-full など）
- Flatpak 版の Bottles（`com.usebottles.bottles`）と、その中に作ったボトル（既定の名前は `Games`）
- フォルダを開くために `dolphin` か `xdg-open`

新しい Wine の版のダウンロードや、パッケージの追加は、このツールではしません。使う版は、Bottles の中に入っているものから選びます。

## 起動

    ./run.sh

## 設定

パスやボトル名は、`~/.config/dl-shelf/config.json` で変えられます（`config.example.json` を参照）。
環境変数 `DLSHELF_GAMES` `DLSHELF_INBOX` `DLSHELF_DATA` `DLSHELF_BOTTLE` `DLSHELF_BOTTLES_DIR` `DLSHELF_BACKUPS` `DLSHELF_SAVES` `DLSHELF_RTP` で上書きもできます（優先順位: 環境変数 > 設定ファイル > 既定値）。

| 項目 | 既定値 |
|---|---|
| `games_dir` | `~/Games/Game`（`サークル名/作品名/` の下に置かれます） |
| `inbox_dir` | `~/Games/inbox`（取り込み前の置き場） |
| `data_dir` | `~/.local/share/dl-shelf`（ライブラリ・表紙・ブラウザのログイン情報） |
| `bottle` | `Games`（Bottles のボトル名） |
| `bottles_dir` | 空（Bottles 自身の設定から自動で読みます） |
| `auto_update_check` | `false`（起動時の更新確認。メニューからも切り替えられます） |
| `hide_qtwebengine_ua` | `false`（`true` にすると、アプリ内ブラウザの User-Agent から `QtWebEngine` の文字を外します。ログインやダウンロードがうまくいかないときだけ試してください） |

## 注意点

- ボトルのランナー（Wine の版）は、起動のたびに、その作品の指定（無ければ既定）へ揃えます。ボトルは1つなので、揃えるとボトル全体の設定が変わります。ボトルの Wine が動いている間は、切り替えを断ります。
- アプリ内ブラウザの名乗り（User-Agent）は、QtWebEngine の標準のままです。サイト側の変更で、ログインやダウンロードが動かなくなることがあります。そのときは、設定 `hide_qtwebengine_ua` を試せますが、効く保証はありません。

## AppImage について

- Python、PyQt6（Web 部品を含む）、7z は AppImage の中に入っています。**Bottles だけは入っていません**（Flatpak 版を別に入れてください）。
- ファイルは 200MB 前後です。x86_64 の Linux 用で、glibc 2.34 以上（Ubuntu 22.04 / Debian 12 / Fedora 36 以降が目安）が必要です。
- 起動しないときは、`libfuse2` が無い可能性があります。`./DL_Shelf-*.AppImage --appimage-extract-and-run` で、FUSE なしで起動できます。
- Ubuntu 24.04 など、ユーザー名前空間を制限している環境では、「安全装置（サンドボックス）が使えない」というメッセージを出して終了します。制限を緩める方法（`sudo sysctl kernel.apparmor_restrict_unprivileged_userns=0`）か、環境変数 `DLSHELF_NO_SANDBOX=1` をつけて起動する方法があります。後者は、アプリ内ブラウザの安全装置が弱くなるので、自己責任で使ってください。
- 配布物は、GitHub Actions がタグから自動で作ります（`.github/workflows/release.yml`、手順は `packaging/appimage/build.sh`）。部品の版とハッシュは固定してあります。

## テスト

    python3 tests/test_runner.py
    python3 tests/test_config.py

## ライセンス

MIT（`LICENSE`）。

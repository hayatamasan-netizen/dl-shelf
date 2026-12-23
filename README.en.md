# DL Shelf

[日本語](README.md)

An **unofficial tool for DLsite**. It puts downloading, extracting, organizing and launching the works you bought on DLsite into one app.
It is meant for people on Linux who run Windows works with the Flatpak version of [Bottles](https://usebottles.com/) (Wine).

> ## Please read
> - **This is an unofficial hobby tool. It is not affiliated with DLsite or its operator.**
> - **No support.** Issues are disabled. There is no promise to answer questions or fix bugs.
> - **Use at your own risk.** It modifies work files, save data and Wine bottles. Back up anything you care about first. As the MIT license says, there is no warranty.
> - Check DLsite's terms of service yourself. The tool never presses download buttons for you. It has no feature meant for redistributing or sharing works.
> - No works or patch files are included in this repository.

## Screenshots

Taken with dummy sample works only.

![Library](docs/screenshots/library.png)

Right-click a work → "起動設定" (launch settings) to pick the Wine version, exe, locale and options per work.

![Launch settings](docs/screenshots/launch-settings.png)

(The app's interface is in Japanese.)

## Features

- Built-in browser to log in to DLsite and download your purchases (the login stays in this app's own profile folder)
- Extract downloaded archives (zip, rar, 7z, split, password-protected) and file them under `circle/work/`
- Library with covers. Right-click to launch, open the folder, or open the DLsite page
- Launch exe files in a Bottles bottle, with per-work Wine version (runner), exe, locale and launch options
- Apply and undo patches (with a backup before applying), back up and restore saves
- Update check (manual; can also run at startup. Off by default)
- Japanese font setup, cleanup of leftover Wine processes, RPG Maker RTP (from the official source)

## Quick start (AppImage)

**One-line install** (downloads the AppImage, verifies its SHA-256, makes it executable and adds it to your app menu; no admin rights needed; Flatpak and Bottles must be installed first, see step 1 below):

    curl -fsSL https://raw.githubusercontent.com/hayatamasan-netizen/dl-shelf/main/install.sh | sh

The script is [install.sh](install.sh) (short enough to read first). To install by hand, follow the steps:

1. **Install Flatpak and Bottles.** Set up Flatpak following <https://flatpak.org/setup/>, then run `flatpak install flathub com.usebottles.bottles`. Start Bottles once and finish its first-run setup.
2. **Download the AppImage.** Get `DL_Shelf-<version>-x86_64.AppImage` from the Releases page and make it executable (`chmod +x DL_Shelf-*.AppImage`, or "Allow executing" in the file properties).
3. **Double-click to start.** On the first start you pick the folder for your works with a folder chooser. It then shows a checklist and, if the bottle does not exist yet, offers to create it (no config file needed).
4. **Log in to DLsite and download what you bought.** Use the "DLsite" tab. Downloads go through "Import" and show up in the library.
5. **Select a work in the library and press "Launch".**

If it does not work, see "Notes" and "About the AppImage" below.

### Steam Deck (desktop mode)

1. Hold the power button and choose "Switch to Desktop".
2. Install Bottles (Flathub) from Discover, run it once and finish its first-time setup. Flatpak is already on the Deck.
3. Download the AppImage from the Releases page in a browser, then right-click → Properties → allow executing. Continue from step 3 above.
4. SteamOS allows user namespaces, so no extra setup should be needed.

**This has not been tested on a real Steam Deck.**

## Troubleshooting

First, use the menu item "診断情報をコピー…" (copy diagnostics). It copies your OS, Bottles and Wine versions and the tail of the log, with work titles, product codes, your user name and home paths masked (read it before pasting). Paste it into an AI assistant such as ChatGPT or Claude and ask for help with "DL Shelf". There is no support, but this is the quickest route.

- **Text shows as squares (□)** — no Japanese font. The AppImage bundles Noto Sans JP and installs it when it creates the bottle (re-install via menu "ボトル" → "日本語フォントを設定…"). When running from source, install e.g. Noto Sans CJK first, then use the same menu item. Note: some games bring their own fonts, and symbols missing from them (e.g. ⚙) can show as "a box with hex digits" (seen in a Godot game; not fixed by Wine settings).
- **"Launched" is shown but nothing happens** — Flatpak Bottles can only read folders it has been allowed to. If your library folder isn't allowed, launching fails silently. The first-run guide, and a failed launch, will offer to add the permission (same as `flatpak override --user --filesystem=<parent of your library> com.usebottles.bottles`); you can also run that yourself. The output of the latest launch is kept in `~/.local/share/dl-shelf/last-launch.log` (and included in the diagnostics).
- **A game won't start or exits immediately** — right-click the work → "起動設定" and try another Wine version (runner). Use "ゲームを終了" to clean up leftover Wine, then launch again. For garbled text, try another "ロケール" in the same dialog.
- **"Runtime missing" (RPG Maker works etc.)** — menu "ボトル" (or right-click a work) → "RPGツクールのRTPを入れる…". It downloads from the official source.
- **Applying a patch** — right-click a work → "パッチを当てる…" and pick the patch file from the work's distributor. Originals are backed up first; undo with "パッチを元に戻す…". Backups stay under `patch-backups`.
- **Can't log in / downloads don't start** — the site may have changed. You can try setting `hide_qtwebengine_ua` to `true` (no guarantee).

## Updating and uninstalling

- **App update** — at startup the app checks GitHub Releases. If there is a newer version a red "アプリの更新あり" button appears at the top right. Pressing it asks for confirmation, then downloads the new AppImage, verifies its SHA-256 and replaces the current file (the old one is kept with a `.prev` suffix). Restart the app afterwards. When not run as an AppImage, it only opens the release page. To turn the check off, set `app_update_check` to `false` or run with `DLSHELF_NO_APP_UPDATE=1`.
- **Where data lives**
  - Config: `~/.config/dl-shelf/config.json`
  - Library, covers, browser login, log: `~/.local/share/dl-shelf`
  - Works: `~/Games/Game` (`~/Games/inbox` before import); patch and save backups are in `patch-backups` and `save-backups` next to it
  - Wine bottle: inside Bottles (Flatpak default: `~/.var/app/com.usebottles.bottles/data/bottles/bottles/`)
- **Changing the library location** — menu "ボトル" → "作品の置き場を変える…" lets you pick a new folder (no config editing needed). It asks whether to move your existing works, the inbox and backups too. On the same drive that is instant; across drives it copies, verifies file count and size, then removes the original. Not available while a game is running.
- **Uninstall** — delete the AppImage file. Delete the config folder and the data folder above to remove everything the app itself stored. **Works, backups and the bottle remain until you delete them yourself** (check you don't need the saves first).

## Network

By default the only thing this app contacts on its own is **GitHub, for the update check** (it only asks whether a newer version exists and sends no personal information; see above to turn it off).

- DLsite is contacted when you browse in the built-in browser (same traffic as any browser), when importing a work to look up its cover and title (public product info only), and when you press "更新を確認" or enable the automatic check.
- RPG Maker RTP is downloaded from the official source only when you ask for it from the menu.
- When creating a bottle, Bottles downloads its own components (that is Bottles' traffic, not this app's).
- No analytics, ads or usage reporting.

## Requirements (running from source)

- Linux (developed on KDE; other desktops are untested)
- Python 3.11+
- `pip install -r requirements.txt` (PyQt6, PyQt6-WebEngine)
- `7z` (p7zip-full or similar)
- Flatpak Bottles (`com.usebottles.bottles`) and a bottle you created in it (default name: `Games`)
- `dolphin` or `xdg-open` to open folders

This tool does not download new Wine versions or add packages. It only uses runners already installed in Bottles.

## Run

    ./run.sh

## Configuration

Paths and the bottle name can be changed in `~/.config/dl-shelf/config.json` (see `config.example.json`).
Environment variables `DLSHELF_GAMES`, `DLSHELF_INBOX`, `DLSHELF_DATA`, `DLSHELF_BOTTLE`, `DLSHELF_BOTTLES_DIR`, `DLSHELF_BACKUPS`, `DLSHELF_SAVES`, `DLSHELF_RTP` override them (priority: environment > config file > defaults).

| Key | Default |
|---|---|
| `games_dir` | `~/Games/Game` (works go under `circle/work/`) |
| `inbox_dir` | `~/Games/inbox` (landing place before import) |
| `data_dir` | `~/.local/share/dl-shelf` (library, covers, browser login) |
| `bottle` | `Games` (Bottles bottle name) |
| `bottles_dir` | empty (read automatically from Bottles' own settings) |
| `auto_update_check` | `false` (check for updates at startup; also togglable from the menu) |
| `hide_qtwebengine_ua` | `false` (if `true`, removes `QtWebEngine` from the built-in browser's User-Agent. Try it only if login or downloads fail) |
| `app_update_check` | `true` (app self-update check; looks at GitHub Releases only) |
| `app_update_repo` | empty (where to look for updates, as `owner/repo`) |
| `env_remove` | empty (list of environment variable names not passed to games; a trailing `*` matches a prefix, e.g. `CHROME_REMOTE_DESKTOP_*`) |

## Notes

- Before every launch, the bottle's runner (Wine version) is set to the work's choice (or the default). There is one bottle, so this changes the whole bottle's setting. The switch is refused while a Wine process of the bottle is running.
- The built-in browser keeps QtWebEngine's standard User-Agent. A change on the site's side may break login or downloads. You can try the `hide_qtwebengine_ua` setting then, but there is no guarantee it helps.

## About the AppImage

- Python, PyQt6 (including the web engine) and 7z are bundled. **Bottles is not bundled**; install the Flatpak version separately.
- The file is around 200 MB, for x86_64 Linux with glibc 2.34 or newer (roughly Ubuntu 22.04 / Debian 12 / Fedora 36 or later).
- If it does not start, `libfuse2` may be missing. `./DL_Shelf-*.AppImage --appimage-extract-and-run` runs it without FUSE.
- On systems that restrict user namespaces (e.g. Ubuntu 24.04) it explains why and lets you choose: (1) relax the restriction **until the next reboot** with your admin password (`kernel.apparmor_restrict_unprivileged_userns=0`), or (2) start once without the sandbox (at your own risk; it weakens the built-in browser's safety net). Without a display it prints the same information and exits (manually: `sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`, or set `DLSHELF_NO_SANDBOX=1`).
- Release builds are made by GitHub Actions from tags (`.github/workflows/release.yml`; the steps are in `packaging/appimage/build.sh`). Component versions and hashes are pinned.


## Tests

    python3 tests/test_runner.py
    python3 tests/test_config.py
    python3 tests/test_update.py

## License

MIT (`LICENSE`).

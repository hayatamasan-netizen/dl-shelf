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

## Features

- Built-in browser to log in to DLsite and download your purchases (the login stays in this app's own profile folder)
- Extract downloaded archives (zip, rar, 7z, split, password-protected) and file them under `circle/work/`
- Library with covers. Right-click to launch, open the folder, or open the DLsite page
- Launch exe files in a Bottles bottle, with per-work Wine version (runner), exe, locale and launch options
- Apply and undo patches (with a backup before applying), back up and restore saves
- Update check (manual; can also run at startup. Off by default)
- Japanese font setup, cleanup of leftover Wine processes, RPG Maker RTP (from the official source)

## Requirements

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

## Notes

- Before every launch, the bottle's runner (Wine version) is set to the work's choice (or the default). There is one bottle, so this changes the whole bottle's setting. The switch is refused while a Wine process of the bottle is running.
- The built-in browser keeps QtWebEngine's standard User-Agent. A change on the site's side may break login or downloads. You can try the `hide_qtwebengine_ua` setting then, but there is no guarantee it helps.

## Tests

    python3 tests/test_runner.py
    python3 tests/test_config.py

## License

MIT (`LICENSE`).

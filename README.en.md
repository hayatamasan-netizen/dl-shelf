# DL Shelf

[日本語](README.md)

## 1. What this is

A tool that lets you buy, download and play the works you bought on DLsite, all in one app, on a Linux PC.

It is an **unofficial tool** made by an individual. It has no connection to DLsite or its operator.

![Library](docs/screenshots/library.png)

The screenshot uses dummy works (samples).

## 2. What it can do

- **Open DLsite in the app's built-in browser and buy works there.** Payment happens on the DLsite page itself. This app takes no part in payment.
- Download the works you bought. Downloads are extracted automatically and organized into `circle/work/` folders (split archives and password-protected ones are supported).
- Pick a work from a library with cover art and play it.
- Per-work launch settings (which Wine version runs it, fixes for garbled Japanese text, launch options, and so on).
- Apply and undo patches. Back up and restore saves.
- Check works for updates.
- **Browse the library and launch works with a game controller.** Pick a work with the D-pad or the left stick, and launch it with the A or START button (it only responds while the app is in front). I have confirmed this with a virtual gamepad, but **not yet with a real controller**. Controls inside a game depend on that game's own support.
- **Per-work button → key mapping for key-only games (via AntiMicroX; if a controller is connected and a work has a mapping, you are asked whether to install it, and Bottle menu → Add-ons lets you install, update or remove it at any time — version pinned, SHA-256 verified).** RPG Maker titles share one template; any work can have its own mapping. Launching a work with a controller connected starts AntiMicroX with that mapping, and it stops when the game ends (nothing is started when no controller is connected). If you connect the controller after launching, hold SELECT+START during the game, or right-click the work and choose "Use the mapping now", to start it with the running game's mapping. While AntiMicroX is running, holding SELECT+START brings up the mapping window in front. Verified with a virtual gamepad, but **not yet with a real controller**. Without AntiMicroX this feature is simply unused.
- Your login state and anything the browser remembered for you (form input) stay **only on this computer**. The app never sends them anywhere.

## 3. What it cannot do

- It cannot create a DLsite account or make payments for you.
- It never presses a download button automatically. You press it.
- It has no feature for sharing or distributing works.
- No works or patch files are included in this repository.
- It runs on x86_64 Linux only. It does not run on Windows or Mac.
- It is not a way to run DLsite's official apps themselves.
- Not every work is guaranteed to run.
- It does not guarantee that works using Soft Denchi or other DRM mechanisms will run.
- Works that are only available through DLsite Play (no download) cannot be imported.
- It has no feature to circumvent DRM.
- There is no support for questions or bug reports (Issues are closed).

## 4. Disclaimer

- **Use it at your own risk.** It rewrites work files and saves. Back up anything important before using it. As the license (MIT) says, there is no warranty.
- Read DLsite's terms of service yourself.
- **Where the app connects on its own:**
  - GitHub (to check whether a new app version exists, and to fetch the parts needed on first run). No personal information is sent.
  - DLsite (when you open it in the built-in browser, when it looks up covers and titles, when you check for updates).
  - RPG Maker's official download site and the parts' distribution sites (only when you ask for them).
  - There is no analytics, advertising or usage reporting.

## 5. Installation

You need: x86_64 Linux and an internet connection. AppImages open through FUSE (libfuse2); if double-clicking does nothing (e.g. recent Ubuntu), run `./DL_Shelf-*.AppImage --appimage-extract-and-run` (the one-line installer switches the menu entry to this mode when FUSE is missing). Games are drawn with Vulkan, so a Vulkan-capable GPU driver is required; Shelf checks before launching and says "Vulkan is not available" if it is missing.

**Install with one command** (downloads the AppImage, verifies its SHA-256, and registers it in your app menu; no admin rights needed):

    curl -fsSL https://raw.githubusercontent.com/hayatamasan-netizen/dl-shelf/main/install.sh | sh

The script is [install.sh](install.sh). It is short, so you can read it before running it.

To install by hand:

1. Download `DL_Shelf-<version>-x86_64.AppImage` from the Releases page.
2. Mark it executable in the file properties (or `chmod +x DL_Shelf-*.AppImage`).
3. Double-click to start.

**First start:**

1. Choose a folder for your works.
2. The app asks whether to download the parts that run games. Choose Yes. It is about 1.3 GB and takes a few minutes. The files come from their official sources, are verified, and are stored on this computer. They are not downloaded again.

**Updates:** When a new version is out, a red "App update available" button appears at the top right. Press it and choose Yes to replace the app.

**Uninstall:** Delete the AppImage file. Your works, saves and settings stay until you delete them yourself.

## 6. Downloading games

1. Log in to DLsite in the "DLsite" tab.
2. Open the page of a work you bought and press its download buttons (press every one for split downloads).
3. Downloaded files gather in "Import". They are extracted automatically and appear in the library.
4. For password-protected archives the app asks for the password (it is not saved).

## 7. Playing

1. Select a work in the library and press "Launch". The window can take tens of seconds to appear. With a controller you can also pick with the D-pad (or left stick) and launch with the A button.
2. To stop, quit inside the game or press "Stop games" in the app.
3. Right-click a work to:
   - Open its launch settings (which exe to start, the Wine version, settings for works with garbled text, launch options)
   - Apply or undo a patch
   - Back up or restore saves
   - Open its DLsite page or its folder
4. "Check for updates" looks for updated works. Updated works get a mark.

## 8. Troubleshooting

First press "Copy diagnostics…" in the menu. It copies the OS, versions and the end of the log with work titles, work codes, your user name and your home path masked. Read it before pasting. Pasting it into an AI such as ChatGPT or Claude and saying "I have a problem with DL Shelf" helps find the cause.

- **Won't start / exits at once** — Press "Stop games" to clear leftover Wine processes, then launch again. The output of the last launch is kept in `~/.local/share/dl-shelf/last-launch.log`.
- **Text shows as boxes (□)** — Use the menu "ボトル" → "日本語フォントを設定". If the game ships its own font and only symbols missing from it show as boxes, this cannot be fixed.
- **Garbled text** — Right-click the work → "起動設定" → change "ロケール" and try again.
- **"DLL not found" / ".NET required" / videos do not play** — Menu "ボトル" → "部品を入れる…" installs real Visual C++, .NET and video playback parts (DirectX 9–11 and similar are already included).
- **"Runtime missing" (RPG Maker works and similar)** — Menu "ボトル" → "RPGツクールのRTPを入れる…" installs the official RTP.
- **Only this one work fails** — In "起動設定", try these in order:
  1. Change "Wineの版（Proton）" to another version (a version used for the first time is downloaded at launch, about 500–600 MB).
  2. Choose "この作品だけの専用の環境にする" (a separate Wine environment is made for that work; parts can then be installed for it alone).
  The default version can be changed in the menu "ボトル" → "既定のWineの版（Proton）を選ぶ…".
- **The first parts download failed** — With a working connection, use the menu "ボトル" → "初期設定をやり直す…".
- **Asked about user namespaces at startup (Ubuntu 24.04 and similar)** — Follow the on-screen guidance.
- **Cannot log in / downloads do not start** — Site changes can break this. You can try `hide_qtwebengine_ua` in `docs/advanced.md` (no guarantee).

Settings, environment variables, data locations and running from source are in [docs/advanced.md](docs/advanced.md).

License: MIT ([LICENSE](LICENSE)).

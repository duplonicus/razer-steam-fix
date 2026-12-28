# razer-steam-fix

Makes Razer Synapse 4 and Razer Cortex find your Steam and Epic games again.

Unofficial. Not affiliated with Razer, Valve or Epic. It doesn't change any Razer files.

**The code was written with Claude (an AI) and has been tested on one PC.** Read the [risks](#risks) before you run it.

## What broke

**Steam.** In late 2026, Steam replaced the file `appcache\appinfo.vdf` with 256 small files in `appcache\appinfo\`. Razer's game scanner still opens the old file, so its Steam scan fails. Other people hit it too: [Razer Insider thread](https://insider.razer.com/razer-cortex-39/cortex-11-12-0-14-no-longer-detects-installed-steam-games-appinfo-vdf-removed-by-steam-93999).

**Epic.** Epic's new launcher keeps its install list in a new place, and Razer's Epic scan no longer finds those games.

As of December 28, 2026, no fix from Razer had turned up. Check for a Synapse or Cortex update first.

## What this does

- **`steam_appinfo_legacy.py`** rebuilds the old `appinfo.vdf` from Steam's new files, so Razer can read it.
- **`add_games.py`** adds your Epic games to Steam as "non-Steam games", which Razer's scanner still reads. It can also add games from plain folders.

## Before you start

- You need [Python](https://www.python.org/downloads/) 3.9 or newer. Nothing else to install.
- Download this repo (green **Code** button, then **Download ZIP**) and unzip it somewhere it can stay.
- Open a terminal in that folder.

The commands below are for Windows. In WSL, use `python3` and forward slashes.

## Fix Steam games

1. Close Steam (Steam menu > Exit).

2. Build the file:

   ```
   python src\steam_appinfo_legacy.py
   ```

3. In Synapse, go to **Linked Games** and choose **Scan for Games**. In Cortex, turn off **Auto-Boost** first, then use **Refresh** (see [risks](#risks)).

Steam can remove the file again, and Razer rescans by itself every 12 hours. If it scans while the file is missing, your Steam games go grey and you can get duplicates. So have it checked every 2 minutes:

**Windows**

```
powershell -ExecutionPolicy Bypass -File scripts\install-task.ps1
```

**WSL** (only runs while WSL is running)

```
bash scripts/install-timer.sh
```

If you move the folder, run the installer again.

## Fix Epic games

1. See what it would add. This changes nothing:

   ```
   python src\add_games.py
   ```

2. Close Steam, then add them:

   ```
   python src\add_games.py --write
   ```

3. Scan again in Synapse or Cortex.

It backs up your shortcuts first, and refuses to write while Steam is running.

## Settings (optional)

Steam, your Steam account and Epic's list are found automatically. To see what it found:

```
python src\winpaths.py
```

To change something, copy `config\config.example.json` to `config\config.json` and edit it:

- **`roots`**: folders that hold games, one game per subfolder.
- **`skip_folders`**: subfolders of those to ignore.
- **`exe_overrides`**: the right `.exe` for a game when it picks the wrong one.
- **`names`**: a nicer name for a game.
- **`steam_dir`**, **`steam_account`**, **`epic_installs`**: only if detection gets them wrong. `steam_account` is your folder name in `Steam\userdata`. If it can't tell which account is yours, it stops and asks for this.

Leave out anything you don't need, and write paths with `/`, like `D:/Games`.

## What was tested

All on one Windows 11 PC, in December 2026:

- Synapse and Cortex both list the installed Steam games again.
- A mouse profile switched when a Steam game started, and when an added Epic game started.

Not tested: other PCs, Python from the Microsoft Store, and other Razer devices.

## If the scan fails or profiles don't switch

Razer's scanner service can freeze. It did here, and profiles only switched again after this:

1. Open **Services** in Windows and restart **Razer Game Manager Service 3**.
2. Quit Synapse from the system tray and open it again.

If games are still missing, scan again.

## Risks

- **Steam reads the old file if it finds one.** According to the [format notes](https://github.com/SteamDatabase/SteamAppInfo) this is based on, Steam then turns it back into the new files and deletes it. The rebuilt file holds the same data. In one test start with it there, Steam lost no apps, and the scheduled check rebuilt the file a minute later.
- **Cortex can close your background programs.** It may list a program that isn't a game, such as your browser. With Auto-Boost on, it then boosts whenever that program starts, and can close other programs and Windows services. That happened in testing right after a **Refresh**.
- Synapse reportedly allows one linked game per `.exe` name, so a second game with the same one is skipped.
- Steam or Razer can change their files again and break this. The scripts check the format and stop if they don't recognise it.

## Undo

1. Remove the scheduled check:

   ```
   powershell -ExecutionPolicy Bypass -File scripts\install-task.ps1 -Uninstall
   ```

   or in WSL: `bash scripts/install-timer.sh --uninstall`

2. Delete `appinfo.vdf` from `Steam\appcache`. Leave the `appinfo` folder alone.

3. Remove the added games in Steam (right-click > Manage > Remove non-Steam game).

   Or, to undo one run of `add_games.py`: close Steam, go to `Steam\userdata\<your account>\config` and replace `shortcuts.vdf` with the `shortcuts.vdf.bak-...` file from that run. The date and time are in its name. Any shortcut you added after that run is lost.

## Reporting a problem

Say what you ran and what it printed, with your account number and user name removed.

**Don't post your Razer logs** (`C:\ProgramData\Razer\GameManager3\Logs`). They can record the full command lines of other programs you run, which may include private things.

## Tests

```
uv run pytest
```

They use made-up data and never touch your real Steam files.

## License

[MIT](LICENSE)

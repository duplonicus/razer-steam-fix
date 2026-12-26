# razer-steam-fix

Rebuilds Steam's old `appinfo.vdf` and adds Epic games as Steam shortcuts, so Razer Synapse and Cortex find them.

- `src/winpaths.py` finds Steam, the account and Epic's list. All Windows/WSL differences belong there.
- `src/steam_appinfo_legacy.py` converts v42 shards to one v41 file. Format: https://github.com/SteamDatabase/SteamAppInfo
- `src/add_games.py` edits `shortcuts.vdf`. Dry run by default.

Rules:

- Standard library only: people run these with plain Python on Windows.
- Paths are Windows paths until `winpaths.local()` turns them into something to open.
- Never guess the Steam account and never write to more than one.
- Check everything before writing. Keep the old file when anything looks wrong.
- Tests use made-up data. Never commit real `.vdf` files, account ids or logs.

Test: `uv run pytest`. Lint: `uvx ruff check .`. Hook, once per clone: `git config core.hooksPath .githooks`.

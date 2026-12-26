import json
import struct
import subprocess

import pytest

import add_games

SHORTCUTS = "Steam/userdata/222/config/shortcuts.vdf"


def field(t, k, v):
    return bytes([t]) + k + b"\0" + v


def shortcut(n, name, exe):
    """One entry as Steam writes it, with a field this script doesn't know about."""
    return field(0, str(n).encode(), field(2, b"appid", b"\1\2\3\x84") + field(1, b"AppName", name.encode() + b"\0")
                 + field(1, b"Exe", f'"{exe}"'.encode() + b"\0") + field(1, b"StartDir", b'"old"\0')
                 + field(1, b"SomethingNew", b"keep me\0") + field(0, b"tags", field(1, b"0", b"fav\0") + b"\x08") + b"\x08")


def shortcuts_file(*entries):
    return field(0, b"shortcuts", b"".join(entries) + b"\x08") + b"\x08"


def read(p):
    """[{lower-case field: value}] for each shortcut."""
    top, _ = add_games.read_map(p.read_bytes(), 0)
    return [{k.decode().lower(): v for _, k, v in e} for _, _, e in top[0][2]]


@pytest.fixture
def pc(drive, monkeypatch):
    drive.cfg = {"shortcuts": drive.path(SHORTCUTS), "epic_installs": drive.path("epic.jsonl"),
                 "roots": [drive.path("Games")]}
    (drive.disk / "Steam/userdata/222/config").mkdir(parents=True)
    (drive.disk / "Games").mkdir()
    monkeypatch.setattr(add_games.winpaths, "load_config", lambda: drive.cfg)
    monkeypatch.setattr(add_games, "steam_running", lambda: False)
    drive.saved = drive.disk / SHORTCUTS
    drive.backups = lambda: list(drive.saved.parent.glob("*.bak-*"))
    return drive


def test_dry_run_writes_nothing(pc, capsys):
    exe = pc.exe("Games/Space Farm/SpaceFarm.exe")
    add_games.main([])
    assert exe in capsys.readouterr().out
    assert not pc.saved.exists()


def test_first_ever_shortcut_creates_the_file(pc, capsys):
    exe = pc.exe("Games/Space Farm/SpaceFarm.exe")
    add_games.main(["--write"])
    entry, = read(pc.saved)
    assert (entry["appname"], entry["exe"]) == (b"Space Farm", f'"{exe}"'.encode())
    assert entry["startdir"] == f'"{pc.path("Games/Space Farm")}"'.encode()
    assert struct.unpack("<I", entry["appid"])[0] & 0x80000000
    assert pc.backups() == [] and "To undo" in capsys.readouterr().out


def test_existing_entries_are_kept_byte_for_byte_and_backed_up(pc):
    old = shortcut(0, "Mine", pc.exe("Elsewhere/mine.exe"))
    pc.file(SHORTCUTS, shortcuts_file(old))
    pc.exe("Games/Space Farm/SpaceFarm.exe")
    add_games.main(["--write"])
    assert old in pc.saved.read_bytes()
    assert [e["appname"] for e in read(pc.saved)[1:]] == [b"Space Farm"]
    backup, = pc.backups()
    assert backup.read_bytes() == shortcuts_file(old)


def test_second_run_changes_nothing(pc, capsys):
    pc.exe("Games/Space Farm/SpaceFarm.exe")
    add_games.main(["--write"])
    first = pc.saved.read_bytes()
    capsys.readouterr()
    add_games.main(["--write"])
    assert "Nothing to change" in capsys.readouterr().out
    assert pc.saved.read_bytes() == first and pc.backups() == []


def test_moved_game_is_repaired(pc):
    pc.file(SHORTCUTS, shortcuts_file(shortcut(0, "Farm", pc.path("Old/Space Farm/SpaceFarm.exe"))))
    new = pc.exe("Games/Space Farm/SpaceFarm.exe")
    add_games.main(["--write"])
    entry, = read(pc.saved)
    assert entry["exe"] == f'"{new}"'.encode()
    assert entry["startdir"] == f'"{pc.path("Games/Space Farm")}"'.encode()
    assert entry["somethingnew"] == b"keep me"


def test_moved_game_with_two_candidates_is_left_alone(pc):
    before = shortcuts_file(shortcut(0, "Farm", pc.path("Old/Farm/farm.exe")))
    pc.file(SHORTCUTS, before)
    pc.exe("Games/A/Farm/farm.exe")
    pc.exe("Games/B/Farm/farm.exe")
    add_games.main([])
    assert read(pc.saved)[0]["exe"] == f'"{pc.path("Old/Farm/farm.exe")}"'.encode()


@pytest.mark.parametrize("target", ["steam://open/bigpicture", "\\\\server\\share\\Space Farm\\SpaceFarm.exe"])
def test_shortcut_that_is_not_a_drive_path_is_not_repaired(pc, target):
    before = shortcut(0, "Odd", target)
    pc.file(SHORTCUTS, shortcuts_file(before))
    pc.exe("Games/Space Farm/SpaceFarm.exe")
    add_games.main(["--write"])
    assert before in pc.saved.read_bytes()


def test_same_exe_name_is_skipped_and_said(pc, capsys):
    pc.exe("Games/One/game.exe")
    pc.exe("Games/Two/game.exe")
    add_games.main(["--write"])
    assert [e["appname"] for e in read(pc.saved)] == [b"One"]
    assert "skip Two" in capsys.readouterr().out


@pytest.mark.parametrize("content", [b"", b"garbage", shortcuts_file()[:-1], shortcuts_file() + b"x",
                                     field(0, b"shortcuts", field(9, b"new", b"") + b"\x08") + b"\x08"])
def test_unknown_shortcuts_format_is_left_alone(pc, content):
    pc.file(SHORTCUTS, content)
    pc.exe("Games/Space Farm/SpaceFarm.exe")
    with pytest.raises(SystemExit, match="leaving it alone"):
        add_games.main(["--write"])
    assert pc.saved.read_bytes() == content


def tasklist(monkeypatch, code=0, out=b"", error=None):
    def run(*a, **k):
        if error:
            raise error
        return subprocess.CompletedProcess(a, code, out, b"")
    monkeypatch.setattr(add_games.subprocess, "run", run)


@pytest.mark.parametrize("answer,message", [
    ({"out": b"steam.exe    1234 Console"}, "Steam is running"),
    ({"code": 1}, "Can't check"),
    ({"error": FileNotFoundError("tasklist.exe")}, "Can't check"),
    ({"error": subprocess.TimeoutExpired("tasklist.exe", 30)}, "Can't check"),
])
def test_no_write_unless_steam_is_known_to_be_closed(pc, monkeypatch, answer, message):
    monkeypatch.undo()
    monkeypatch.setattr(add_games.winpaths, "load_config", lambda: pc.cfg)
    monkeypatch.setattr(add_games.winpaths, "mount_root", lambda: str(pc.disk.parent))
    pc.exe("Games/Space Farm/SpaceFarm.exe")
    tasklist(monkeypatch, **answer)
    with pytest.raises(SystemExit, match=message):
        add_games.main(["--write"])
    assert not pc.saved.exists()


def test_steam_closed_is_recognised(drive, monkeypatch):
    tasklist(monkeypatch, out=b"INFO: No tasks are running which match the specified criteria.")
    assert add_games.steam_running() is False


# ---------- picking the exe ----------
@pytest.mark.parametrize("files,want", [
    (["SpaceFarm.exe", "UnityCrashHandler64.exe"], "SpaceFarm.exe"),
    (["Launcher.exe", "Engine/Binaries/Win64/Farm-Win64-Shipping.exe"], "Engine/Binaries/Win64/Farm-Win64-Shipping.exe"),
    (["unins000.exe", "_Redist/vc.exe", "farm.exe"], "farm.exe"),
    (["setup.exe"], None),
])
def test_main_exe(drive, files, want):
    for f in files:
        drive.exe(f"Games/Space Farm/{f}")
    assert add_games.main_exe(drive.path("Games/Space Farm")) == (want and drive.path(f"Games/Space Farm/{want}"))


@pytest.mark.parametrize("name", ["Dispatch", "Observer", "Flame"])
def test_game_whose_name_looks_like_a_tool(drive, name):
    exe = drive.exe(f"Games/{name}/{name}-Win64-Shipping.exe")
    drive.exe(f"Games/{name}/UnityCrashHandler64.exe")
    assert add_games.main_exe(drive.path(f"Games/{name}")) == exe


def test_tiny_exe_is_not_a_game(drive):
    drive.exe("Games/Space Farm/SpaceFarm.exe", size=1000)
    assert add_games.main_exe(drive.path("Games/Space Farm")) is None


def test_config_names_overrides_and_skips(pc):
    pc.exe("Games/SFarm/big.exe", size=900_000)
    pin = pc.exe("Games/SFarm/bin/real.exe")
    pc.exe("Games/Tools/tool.exe")
    pc.cfg.update(names={"sfarm": "Space Farm"}, exe_overrides={"SFARM": "bin/real.exe"}, skip_folders=["tools"])
    assert add_games.find_games(pc.cfg) == [("Space Farm", pin)]


# ---------- Epic ----------
def epic_line(i, folder, exe="Game.exe", **more):
    return json.dumps({"installationId": i, "complete": True, "dir": folder, "launchExecutable": exe, **more})


def test_epic_list(pc):
    a = pc.exe("Epic/Alpha/Bin/Game.exe")
    pc.exe("Epic/Beta/Game.exe")
    pc.exe("Epic/Gamma/Game.exe")
    pc.exe("Epic/Moved/Game.exe")
    pc.file("epic.jsonl", "\n".join([
        json.dumps({"version": 1, "entries": 5}),
        "half a li",
        "[1, 2]",
        epic_line("a", pc.path("Epic/Alpha").replace("\\", "/") + "/", "Bin/Game.exe"),
        epic_line("b", pc.path("Epic/Beta"), complete=False),
        epic_line("c", pc.path("Epic/Gamma")),
        epic_line("c", pc.path("Epic/Gamma"), deleted=True),
        epic_line("d", pc.path("Epic/Moved")),
        epic_line("d", pc.path("Epic/Gone")),
        epic_line("e", pc.path("Epic/DlcOnly"), ""),
    ]))
    assert add_games.find_games({**pc.cfg, "roots": []}) == [("Alpha", a)]


def test_no_epic_list_is_fine_but_said(pc, capsys):
    assert add_games.find_games(pc.cfg) == []
    assert pc.path("epic.jsonl") in capsys.readouterr().out


def test_epic_game_with_a_missing_exe_is_said(pc, capsys):
    pc.file("epic.jsonl", epic_line("a", pc.path("Epic/Alpha")))
    assert add_games.find_games(pc.cfg) == []
    assert "Alpha" in capsys.readouterr().out


def test_exe_override_applies_to_epic_games(pc):
    pc.exe("Epic/Alpha/Game.exe")
    pin = pc.exe("Epic/Alpha/bin/real.exe")
    pc.file("epic.jsonl", epic_line("a", pc.path("Epic/Alpha")))
    pc.cfg["exe_overrides"] = {"alpha": "bin/real.exe"}
    assert add_games.find_games(pc.cfg) == [("Alpha", pin)]


@pytest.mark.parametrize("roots", [[], ["New"]])
def test_moved_epic_game_is_repaired_with_or_without_roots(pc, roots):
    pc.file(SHORTCUTS, shortcuts_file(shortcut(0, "Alpha", pc.path("Epic/Alpha/Game.exe"))))
    new = pc.exe("New/Alpha/Game.exe")
    pc.file("epic.jsonl", epic_line("a", pc.path("New/Alpha").upper() if roots and add_games.winpaths.ON_WINDOWS
                                    else pc.path("New/Alpha")))
    pc.cfg["roots"] = [pc.path(r) for r in roots]
    add_games.main(["--write"])
    entry, = read(pc.saved)
    assert entry["exe"].lower() == f'"{new}"'.lower().encode()


def test_dead_shortcut_does_not_block_the_game_in_a_renamed_folder(pc):
    pc.file(SHORTCUTS, shortcuts_file(shortcut(0, "Farm", pc.path("Games/Old Name/farm.exe"))))
    new = pc.exe("Games/New Name/farm.exe")
    add_games.main(["--write"])
    assert [e["exe"] for e in read(pc.saved)][1:] == [f'"{new}"'.encode()]

import json
import subprocess

import pytest

import winpaths

BASE = 76561197960265728


def login(drive, *users):
    body = "".join(f'\t"{BASE + i}"\n\t{{\n\t\t"AccountName"\t\t"{n}"\n\t\t"{flag}"\t\t"1"\n\t}}\n' for i, n, flag in users)
    drive.file("Steam/config/loginusers.vdf", '"users"\n{\n' + body + "}\n")


def accounts(drive, *ids):
    for i in ids:
        (drive.disk / "Steam" / "userdata" / str(i)).mkdir(parents=True)


def test_steam_from_the_registry_beats_the_default(drive, windows):
    (drive.disk / "Other Steam").mkdir()
    windows(steam=drive.path("Other Steam").replace("\\", "/"))
    assert winpaths.steam_dir({}) == drive.path("Other Steam")


def test_default_steam_folder_when_the_registry_is_silent_or_stale(drive, windows):
    windows()
    assert winpaths.steam_dir({}) == drive.path("Steam")
    windows(steam="C:/gone")
    assert winpaths.steam_dir({}) == drive.path("Steam")


def test_no_steam_anywhere_says_what_to_set(drive, windows, monkeypatch):
    monkeypatch.setattr(winpaths, "DEFAULT_STEAM", drive.path("nope"))
    windows()
    with pytest.raises(SystemExit, match="steam_dir"):
        winpaths.steam_dir({})


@pytest.mark.parametrize("active,auto,users,want", [
    (222, "", [], "222"),                                                                  # signed in now
    (0, "Bob", [(111, "alice", "x"), (222, "bob", "x")], "222"),                           # auto-login name
    (0, "", [(111, "alice", "x"), (222, "bob", "AutoLogin")], "222"),                      # newer flag
    (0, "", [(111, "alice", "x"), (222, "bob", "MostRecent")], "222"),                     # older flag
    (0, "", [(222, "bob", "x")], "222"),                                                   # only one known
    (222, "", [(111, "alice", "x"), (222, "bob", "x")], "222"),                            # active settles it
    (222, "bob", [(111, "alice", "x"), (222, "bob", "x")], "222"),                         # both agree
])
def test_active_account(drive, windows, active, auto, users, want):
    accounts(drive, 111, 222, 333)
    login(drive, *users)
    windows(active=active, auto=auto)
    assert winpaths.steam_account({}) == want
    assert winpaths.shortcuts({}) == drive.path(f"Steam/userdata/{want}/config/shortcuts.vdf")


@pytest.mark.parametrize("active,auto,users", [
    (0, "", []),                                                    # nothing to go on
    (0, "", [(111, "alice", "x"), (222, "bob", "x")]),              # two, neither marked
    (111, "bob", [(111, "alice", "x"), (222, "bob", "x")]),         # sources disagree
    (0, "alice", [(111, "alice", "x"), (222, "bob", "MostRecent")]),  # registry and file disagree
    (222, "alice", [(111, "alice", "x"), (222, "bob", "MostRecent")]),  # same, while one is signed in
    (444, "", []),                                                  # no such folder
])
def test_unclear_account_stops_instead_of_guessing(drive, windows, active, auto, users):
    accounts(drive, 111, 222)
    login(drive, *users)
    windows(active=active, auto=auto)
    with pytest.raises(SystemExit, match="steam_account"):
        winpaths.steam_account({})


def test_config_beats_detection_without_asking_windows(drive):
    # The drive fixture fails the test if anything asks Windows.
    cfg = {"steam_dir": "E:\\Steam", "steam_account": 555, "epic_installs": "E:\\list.jsonl"}
    assert winpaths.appcache(cfg) == "E:\\Steam\\appcache"
    assert winpaths.shortcuts(cfg) == "E:\\Steam\\userdata\\555\\config\\shortcuts.vdf"
    assert winpaths.shortcuts({"shortcuts": "E:\\s.vdf"}) == "E:\\s.vdf"
    assert winpaths.epic_installs(cfg) == "E:\\list.jsonl"


def test_epic_list_is_in_local_app_data(drive, windows):
    windows(local="C:\\Users\\someone\\AppData\\Local")
    assert winpaths.epic_installs({}) == (
        "C:\\Users\\someone\\AppData\\Local\\com.epicgames.eglv2\\installations.jsonl")


def test_config_paths_accept_forward_slashes(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"roots": ["D:/Games/", "D:\\Other"], "steam_dir": "D:/Steam"}), encoding="utf-8-sig")
    cfg = winpaths.load_config(str(p))
    assert (cfg["roots"], cfg["steam_dir"]) == (["D:\\Games", "D:\\Other"], "D:\\Steam")


def test_missing_config_is_fine_and_broken_config_is_explained(tmp_path):
    assert winpaths.load_config(str(tmp_path / "none.json")) == {}
    (tmp_path / "bad.json").write_text('{"roots": ["D:\\Games"]}')
    with pytest.raises(SystemExit, match="not valid JSON"):
        winpaths.load_config(str(tmp_path / "bad.json"))


def test_example_config_loads():
    cfg = winpaths.load_config(winpaths.CONFIG.replace("config.json", "config.example.json"))
    assert cfg["roots"] == ["C:\\Games", "D:\\Games"]
    assert not cfg["steam_account"] and not cfg["steam_dir"] and not cfg["epic_installs"]


@pytest.mark.skipif(winpaths.ON_WINDOWS, reason="WSL path mapping")
def test_wsl_paths(monkeypatch):
    monkeypatch.setattr(winpaths, "mount_root", lambda: "/win")
    assert winpaths.local("D:\\Games\\Big Game") == "/win/d/Games/Big Game"
    assert winpaths.local("D:") == "/win/d"
    assert winpaths.local("\\\\server\\share\\x.exe") == ""


@pytest.mark.skipif(winpaths.ON_WINDOWS, reason="WSL reads the registry through PowerShell")
def test_big_account_ids_survive_powershells_signed_numbers(monkeypatch):
    answer = '{"steam":null,"auto":"zoë","active":%d,"local":null}' % (4_000_000_000 - 2**32)
    monkeypatch.setattr(winpaths.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, answer.encode()))
    monkeypatch.setattr(winpaths, "mount_root", lambda: "/win")
    winpaths.facts.cache_clear()
    f = winpaths.facts()
    winpaths.facts.cache_clear()
    assert (f["active"], f["auto"]) == (4_000_000_000, "zoë")

"""Everything here runs on a pretend Windows drive in a temp folder. No test touches real Steam files."""
import os

import pytest

import winpaths


class Drive:
    """A temp folder that the scripts see as a Windows drive (on Windows it is a real path)."""

    def __init__(self, tmp_path):
        self.disk = tmp_path if winpaths.ON_WINDOWS else tmp_path / "c"
        self.disk.mkdir(exist_ok=True)
        self.win = str(tmp_path) if winpaths.ON_WINDOWS else "C:"

    def path(self, rel):
        return self.win + "\\" + rel.replace("/", "\\")

    def file(self, rel, data=b""):
        p = self.disk / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode())
        return p

    def exe(self, rel, size=200_000):
        self.file(rel, b"\0" * size)
        return self.path(rel)


@pytest.fixture
def drive(tmp_path, monkeypatch):
    winpaths.facts.cache_clear()
    monkeypatch.setattr(winpaths, "mount_root", lambda: str(tmp_path))
    monkeypatch.setattr(winpaths, "facts", lambda: pytest.fail("test asked the real Windows"))
    d = Drive(tmp_path)
    monkeypatch.setattr(winpaths, "DEFAULT_STEAM", d.path("Steam"))
    os.makedirs(d.disk / "Steam" / "appcache")
    return d


@pytest.fixture
def windows(monkeypatch):
    """Set what 'Windows' answers: windows(steam=..., active=..., auto=..., local=...)."""
    def set_facts(**kw):
        f = {"steam": None, "auto": None, "active": 0, "local": None, **kw}
        monkeypatch.setattr(winpaths, "facts", lambda: f)
    return set_facts

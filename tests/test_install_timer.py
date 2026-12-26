"""Runs the real WSL installer with a fake systemctl and a throwaway config folder."""
import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="systemd only")


@pytest.fixture
def box(tmp_path):
    home = tmp_path / "100% my repo"  # a space and a % both need care in a unit file
    for d in ("src", "scripts"):
        shutil.copytree(os.path.join(ROOT, d), home / d, ignore=shutil.ignore_patterns("__pycache__"))
    (home / "config").mkdir()
    (home / "config" / "config.json").write_text(json.dumps({"steam_dir": "C:/My Steam"}))
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "systemctl").write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/calls"\n')
    (fake / "wslpath").write_text("#!/bin/sh\necho /win/c/\n")
    for f in fake.iterdir():
        f.chmod(0o755)
    env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}", "XDG_CONFIG_HOME": str(tmp_path / "cfg")}

    def run(*args):
        subprocess.run([str(home / "scripts" / "install-timer.sh"), *args], env=env, check=True, capture_output=True)
        return tmp_path / "cfg" / "systemd" / "user", (tmp_path / "calls").read_text()
    run.home = home
    return run


def test_install_writes_units_and_starts_the_timer(box):
    units, calls = box()
    service = (units / "razer-steam-fix.service").read_text()
    script = str(box.home / "src" / "steam_appinfo_legacy.py").replace("%", "%%")
    assert f'"{script}" --if-needed "/win/c/My Steam/appcache"\n' in service
    assert "OnUnitActiveSec=2min" in (units / "razer-steam-fix.timer").read_text()
    assert "--user enable --now razer-steam-fix.timer" in calls


def test_uninstall_removes_both_units_and_nothing_else(box):
    units, _ = box()
    (units / "other.timer").write_text("keep")
    _, calls = box("--uninstall")
    assert [p.name for p in units.iterdir()] == ["other.timer"]
    assert "--user disable --now razer-steam-fix.timer" in calls

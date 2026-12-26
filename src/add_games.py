#!/usr/bin/env python3
"""Add non-Steam games to Steam's shortcut list so Razer Synapse finds them.

Razer's scanner still reads Steam's "non-Steam game" shortcuts, but its Epic scan is
broken (Epic's new launcher moved its install list) and it ignores plain game folders.
This finds games in Epic's new install list, plus any folders listed in
config/config.json, and adds the missing ones as Steam shortcuts. It also repairs
shortcuts whose game moved.

  python src/add_games.py          show what would change
  python src/add_games.py --write  do it (Steam must be closed)

A backup is saved next to shortcuts.vdf before every write.
"""
import json, os, re, shutil, struct, subprocess, sys, time, zlib

import winpaths
from winpaths import local, win_path

BAD = re.compile(r"unins|crash|setup|install|redist|dxsetup|dotnet|helper|report|updater|"
                 r"bootstrap|anticheat|organizer|restarter|editor|converter|browser|patch|"
                 r"easyanticheat|dpinst|7za|lame|enc\.exe|ptracker|server", re.I)


# ---------- binary VDF ----------
def read_map(d, p):
    out = []
    while True:
        t = d[p]; p += 1
        if t == 8:
            return out, p
        e = d.index(b"\0", p); key = d[p:e]; p = e + 1
        if t == 0:
            v, p = read_map(d, p)
        elif t == 1:
            e = d.index(b"\0", p); v = d[p:e]; p = e + 1
        elif t == 2:
            v = d[p:p + 4]; p += 4
        else:
            raise ValueError(f"unknown type {t} in shortcuts.vdf")
        out.append([t, key, v])


def write_map(m):
    b = b""
    for t, k, v in m:
        b += bytes([t]) + k + b"\0"
        b += write_map(v) if t == 0 else v + b"\0" if t == 1 else v
    return b + b"\x08"


def get(entry, name):
    for f in entry:
        if f[1].lower() == name.lower().encode():
            return f
    return None


def exe_of(entry):
    f = get(entry, "exe")
    return f[2].decode("utf-8", "replace").strip('"') if f else ""


def new_entry(name, exe):
    q = f'"{exe}"'
    appid = zlib.crc32((q + name).encode()) | 0x80000000
    s = lambda k, v="": [1, k.encode(), v.encode()]
    i = lambda k, v=0: [2, k.encode(), struct.pack("<I", v)]
    return [i("appid", appid), s("appname", name), s("exe", q),
            s("StartDir", f'"{exe.rsplit(chr(92), 1)[0]}"'), s("icon"), s("ShortcutPath"),
            s("LaunchOptions"), i("IsHidden"), i("AllowDesktopConfig", 1), i("AllowOverlay", 1),
            i("openvr"), i("Devkit"), s("DevkitGameID"), i("DevkitOverrideAppID"),
            i("LastPlayTime"), s("FlatpakAppID"), [0, b"tags", []]]


# ---------- finding games ----------
def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def exes(win_dir, depth=6):
    base = local(win_dir)
    for cur, dirs, files in os.walk(base):
        rel = os.path.relpath(cur, base).replace(os.sep, "\\")
        level = 0 if rel == "." else rel.count("\\") + 1
        if level >= depth:
            dirs[:] = []
        dirs[:] = [d for d in dirs if not re.search(r"redist|__installer|\btemp\b|_data$", d, re.I)]
        for f in files:
            if f.lower().endswith(".exe"):
                win = win_dir + "\\" + ("" if rel == "." else rel + "\\") + f
                try:
                    size = os.path.getsize(os.path.join(cur, f))
                except OSError:  # vanished or unreadable
                    continue
                yield win, size


def main_exe(win_dir):
    folder, best = norm(win_dir.rsplit("\\", 1)[1]), None
    for path, size in exes(win_dir):
        name = path.rsplit("\\", 1)[1]
        stem = norm(name[:-4])
        # A game named like its folder is the game, even if it looks like a tool ("Dispatch").
        named = re.sub("win64shipping$", "", stem) == folder
        if (BAD.search(name) and not named) or size < 150_000:
            continue
        score = 0
        if name.lower().endswith("-win64-shipping.exe"):
            score = 4
        elif stem and (stem == folder or folder.startswith(stem) or stem.startswith(folder)):
            score = 3
        if "launcher" in stem or "loader" in stem:
            score -= 3
        if "win32" in path.lower():
            score -= 1
        if best is None or (score, size) > best[0]:
            best = ((score, size), path)
    return best[1] if best else None


def epic(installs):
    """(folder, exe) for each finished install in Epic's list. The last line per install wins."""
    path = local(installs) if installs else ""
    if not os.path.isfile(path):
        print(f"  ??   Epic's install list not found: {installs}")
        return
    last = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("installationId"):
                last[r["installationId"]] = r
    for r in last.values():
        if r.get("complete") and not r.get("deleted") and r.get("dir") and r.get("launchExecutable"):
            folder = win_path(r["dir"])
            yield folder, folder + "\\" + win_path(r["launchExecutable"])


def find_games(cfg):
    skip = {s.lower() for s in cfg.get("skip_folders", [])}
    names = {k.lower(): v for k, v in cfg.get("names", {}).items()}
    pinned = {k.lower(): win_path(v) for k, v in cfg.get("exe_overrides", {}).items()}
    seen, out = set(), []

    def add(folder, exe=None):
        base = folder.rsplit("\\", 1)[1]
        if folder.lower() in seen:
            return
        pin = pinned.get(base.lower())
        if pin and os.path.isfile(local(folder + "\\" + pin)):
            exe = folder + "\\" + pin
        elif not exe:
            exe = main_exe(folder)
        if not exe:
            return
        if not os.path.isfile(local(exe)):
            print(f"  ??   {base}: Epic lists it, but there is no {exe}")
            return
        seen.add(folder.lower())
        out.append((names.get(base.lower(), base), exe))

    for folder, exe in epic(winpaths.epic_installs(cfg)):
        add(folder, exe)
    for root in cfg.get("roots", []):
        lr = local(root)
        if not os.path.isdir(lr):
            print(f"  ??   folder not found: {root}")
            continue
        for d in sorted(os.listdir(lr), key=str.lower):
            if d.lower() in skip or not os.path.isdir(os.path.join(lr, d)):
                continue
            add(root + "\\" + d)
    return out


def steam_running():
    """True or False. Stops if Windows won't say: a wrong 'no' would lose the change."""
    try:
        r = subprocess.run([winpaths.windows_tool("tasklist.exe"), "/FI", "IMAGENAME eq steam.exe"],
                           capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        raise SystemExit(f"Can't check whether Steam is running ({e}). Nothing written.")
    if r.returncode:
        raise SystemExit(f"Can't check whether Steam is running (tasklist exit {r.returncode}). Nothing written.")
    return b"steam.exe" in r.stdout.lower()


def load_shortcuts(path):
    if not os.path.exists(path):  # normal for someone who never added a non-Steam game
        return [[0, b"shortcuts", []]]
    with open(path, "rb") as f:
        raw = f.read()
    try:
        top, end = read_map(raw, 0)
        ok = write_map(top) == raw[:end] and not raw[end:] and top[0][0] == 0
    except (ValueError, IndexError):
        ok = False
    if not ok:
        raise SystemExit("shortcuts.vdf isn't in the format this script knows, leaving it alone")
    return top


def main(argv):
    if set(argv) - {"--write"}:
        print(__doc__)
        return
    if sys.stdout:  # an odd character in a game name must not stop the run
        sys.stdout.reconfigure(errors="replace")
    cfg = winpaths.load_config()
    win = winpaths.shortcuts(cfg)
    path = local(win)
    if not os.path.isdir(os.path.dirname(path)):
        raise SystemExit(f"No such folder: {win.rsplit(chr(92), 1)[0]}")
    print(f"Steam shortcuts: {win}")
    top = load_shortcuts(path)
    entries = top[0][2]
    games = find_games(cfg)
    changes = 0

    # Repair shortcuts whose game moved: same "folder\\file.exe", new drive or parent.
    everything, dead = None, set()
    for _, _, e in entries:
        exe = exe_of(e)
        if not winpaths.has_drive(exe) or os.path.isfile(local(exe)):
            continue  # fine, or not a plain path (a web link, a network share)
        tail = "\\".join(exe.lower().split("\\")[-2:])
        if everything is None:
            found = [p for _, p in games]
            found += [p for r in cfg.get("roots", []) if os.path.isdir(local(r)) for p, _ in exes(r, 4)]
            everything = list({p.lower(): p for p in found}.values())
        hits = [p for p in everything if p.lower().endswith("\\" + tail)]
        label = (get(e, "appname") or [0, 0, b"?"])[2].decode("utf-8", "replace")
        if len(hits) == 1:
            print(f"  fix  {label}: {exe} -> {hits[0]}")
            get(e, "exe")[2] = f'"{hits[0]}"'.encode()
            start = get(e, "StartDir")
            if start:
                start[2] = f'"{hits[0].rsplit(chr(92), 1)[0]}"'.encode()
            changes += 1
        else:
            print(f"  ??   {label}: missing, {exe}")
            dead.add(exe.lower())

    have = {exe_of(e).lower() for _, _, e in entries}
    have_names = {p.rsplit("\\", 1)[-1] for p in have - dead}
    for name, exe in games:
        if exe.lower() in have:
            print(f"  ok   {name}")
            continue
        if exe.lower().rsplit("\\", 1)[1] in have_names:
            # Synapse reportedly accepts only one linked game per .exe file name
            print(f"  skip {name}: another shortcut already uses {exe.rsplit(chr(92), 1)[1]}")
            continue
        print(f"  add  {name}: {exe}")
        entries.append([0, str(len(entries)).encode(), new_entry(name, exe)])
        have.add(exe.lower()); have_names.add(exe.lower().rsplit("\\", 1)[1])
        changes += 1

    if not changes:
        print("Nothing to change."); return
    if "--write" not in argv:
        print(f"{changes} change(s). Run again with --write to apply."); return
    if steam_running():
        raise SystemExit("Steam is running and would overwrite this. Close it and run again.")
    data = write_map(top)
    if read_map(data, 0)[0] != top:
        raise SystemExit("self-check failed, nothing written")
    undo = f"To undo: delete {win}"
    if os.path.exists(path):
        backup = path + time.strftime(".bak-%Y%m%d-%H%M%S")
        shutil.copyfile(path, backup)
        undo = f"Backup: {backup}"
    with open(path, "wb") as f:
        f.write(data)
    print(f"Wrote {changes} change(s). {undo}\nNow: Synapse > Linked Games > Scan for Games")


if __name__ == "__main__":
    main(sys.argv[1:])

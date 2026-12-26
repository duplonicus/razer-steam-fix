#!/usr/bin/env python3
"""Find Steam, the active Steam account and Epic's install list, on Windows or from WSL.

Run it directly to see what gets detected:  python src/winpaths.py
Anything set in config/config.json wins over detection.
"""
import functools, json, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(os.path.dirname(HERE), "config", "config.json")
ON_WINDOWS = os.name == "nt"
DEFAULT_STEAM = "C:\\Program Files (x86)\\Steam"
STEAM_ID_BASE = 76561197960265728  # SteamID64 minus this = the userdata folder name

# One PowerShell call for everything WSL can't read itself. Forced to UTF-8, because
# Windows user names and folders are not always plain ASCII.
PS_FACTS = (
    "[Console]::OutputEncoding = New-Object Text.UTF8Encoding $false;"
    "$s = Get-ItemProperty HKCU:\\Software\\Valve\\Steam -ErrorAction SilentlyContinue;"
    "$a = Get-ItemProperty HKCU:\\Software\\Valve\\Steam\\ActiveProcess -ErrorAction SilentlyContinue;"
    "@{steam = $s.SteamPath; auto = $s.AutoLoginUser; active = $a.ActiveUser;"
    " local = $env:LOCALAPPDATA} | ConvertTo-Json -Compress"
)


# ---------- paths ----------
def win_path(p):
    """Tidy a Windows path: backslashes, no trailing one."""
    return p.replace("/", "\\").rstrip("\\")


@functools.lru_cache(maxsize=None)
def mount_root():
    """Where WSL mounts the Windows drives (/mnt unless wsl.conf says otherwise)."""
    try:
        r = subprocess.run(["wslpath", "-u", "C:\\"], capture_output=True, text=True, timeout=10)
        out = r.stdout.strip().rstrip("/")
        if r.returncode == 0 and out.lower().endswith("/c"):
            return out[:-2]
    except (OSError, subprocess.SubprocessError):
        pass
    return "/mnt"


def has_drive(p):
    return bool(re.match(r"[A-Za-z]:([\\/]|$)", p))


def local(win):
    """Windows path -> path this script can open ('' for one it can't, like a network share in WSL)."""
    if ON_WINDOWS:
        return win + "\\" if re.fullmatch(r"[A-Za-z]:", win) else win
    if not has_drive(win):
        return ""
    return f"{mount_root()}/{win[0].lower()}{win[2:]}".replace("\\", "/")


def windows_tool(name):
    """A program from System32, callable from Windows or WSL."""
    return name if ON_WINDOWS else local("C:\\Windows\\System32\\" + name)


# ---------- config ----------
def load_config(path=None):
    path = path or CONFIG
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8-sig") as f:
        try:
            cfg = json.load(f)
        except ValueError as e:
            raise SystemExit(f"{path} is not valid JSON ({e}).\n"
                             'Windows paths need / or \\\\ in JSON, like "D:/Games".')
    for k in ("steam_dir", "shortcuts", "epic_installs"):
        if cfg.get(k):
            cfg[k] = win_path(cfg[k])
    cfg["roots"] = [win_path(r) for r in cfg.get("roots", [])]
    return cfg


# ---------- detection ----------
def _facts_windows():
    import winreg

    def read(key, name):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                return winreg.QueryValueEx(k, name)[0]
        except OSError:
            return None
    steam = "Software\\Valve\\Steam"
    return {"steam": read(steam, "SteamPath"), "auto": read(steam, "AutoLoginUser"),
            "active": read(steam + "\\ActiveProcess", "ActiveUser"), "local": os.environ.get("LOCALAPPDATA")}


def _facts_wsl():
    exe = local("C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe")
    try:
        r = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", PS_FACTS],
                           capture_output=True, timeout=60)
        return json.loads(r.stdout.decode("utf-8-sig"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


@functools.lru_cache(maxsize=None)
def facts():
    f = _facts_windows() if ON_WINDOWS else _facts_wsl()
    # PowerShell reads the registry's unsigned number as signed, so big ids come back negative.
    f["active"] = (f.get("active") or 0) & 0xFFFFFFFF
    return f


def steam_dir(cfg):
    if cfg.get("steam_dir"):
        return cfg["steam_dir"]
    found = None
    for p in (facts().get("steam"), DEFAULT_STEAM):
        if p and not found and os.path.isdir(local(win_path(p))):
            found = win_path(p)
    if not found:
        raise SystemExit('Steam not found. Set "steam_dir" in config/config.json.')
    return found


def appcache(cfg):
    return steam_dir(cfg) + "\\appcache"


def login_users(steam):
    """[(account id, account name, is the auto-login account)] from Steam's loginusers.vdf."""
    try:
        with open(local(steam + "\\config\\loginusers.vdf"), encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return []
    out = []
    for sid, body in re.findall(r'"(7656\d{13})"\s*\{(.*?)\}', text, re.S):
        kv = {k.lower(): v for k, v in re.findall(r'"(\w+)"\s+"((?:[^"\\]|\\.)*)"', body)}
        auto = kv.get("autologin") == "1" or kv.get("mostrecent") == "1"
        out.append((int(sid) - STEAM_ID_BASE, kv.get("accountname", ""), auto))
    return out


def steam_account(cfg):
    """The account whose shortcuts Steam uses. Stops when it isn't clear: never guesses."""
    if cfg.get("steam_account"):
        return str(cfg["steam_account"])
    steam = steam_dir(cfg)
    f, users = facts(), login_users(steam)
    auto_name = (f.get("auto") or "").lower()
    login = ({u[0] for u in users if auto_name and u[1].lower() == auto_name}
             or {u[0] for u in users if u[2]}
             or {u[0] for u in users})
    picks = login | ({f["active"]} if f["active"] else set())
    if f["active"] and len(login) != 1:
        picks = {f["active"]}  # nothing definite to disagree with
    picks = {str(p) for p in picks if os.path.isdir(local(f"{steam}\\userdata\\{p}"))}
    if len(picks) == 1:
        return picks.pop()
    why = f"it could be any of: {', '.join(sorted(picks))}" if picks else "no signed-in account found"
    raise SystemExit(f"Can't tell which Steam account is yours ({why}).\n"
                     f'Set "steam_account" in config/config.json to its folder name in {steam}\\userdata')


def shortcuts(cfg):
    return cfg.get("shortcuts") or f"{steam_dir(cfg)}\\userdata\\{steam_account(cfg)}\\config\\shortcuts.vdf"


def epic_installs(cfg):
    if cfg.get("epic_installs"):
        return cfg["epic_installs"]
    base = facts().get("local")
    return win_path(base) + "\\com.epicgames.eglv2\\installations.jsonl" if base else None


if __name__ == "__main__":
    cfg = load_config()
    if sys.argv[1:] == ["appcache"]:  # used by scripts/install-timer.sh
        print(local(appcache(cfg)))
        raise SystemExit(0)
    epic = epic_installs(cfg)
    print("Steam:    ", steam_dir(cfg))
    print("Shortcuts:", shortcuts(cfg))
    print("Epic list:", epic, "" if epic and os.path.isfile(local(epic)) else "(not there)")

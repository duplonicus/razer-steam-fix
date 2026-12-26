#!/usr/bin/env python3
"""Build a legacy single-file Steam appinfo.vdf (v41) from Steam's sharded cache (v42).

Why: in Dec 2026 Steam replaced appcache/appinfo.vdf with 256 shard files. Razer's
game scanner (Synapse / Cortex) only reads the old file, so it finds no Steam games.
Format reference: https://github.com/SteamDatabase/SteamAppInfo

How to use:
  1. Close Steam (it converts and deletes the old-style file when it starts).
  2. Run:  python src/steam_appinfo_legacy.py
  3. Synapse > Linked Games > Scan for Games.

Scanning WITHOUT the file in place greys out Steam games and adds duplicates.

usage: steam_appinfo_legacy.py [--if-needed] [appcache dir] [output file]
  --if-needed   do nothing when the file is already up to date (for the timer)
"""
import hashlib, os, struct, sys, time, zlib

import winpaths

V41, V42 = 0x07564429, 0x0756442A
FIXED = {2: 4, 3: 4, 4: 4, 6: 4, 7: 8, 10: 8}


def cstrings(blob):
    return blob.split(b"\0")[:-1]


def remap(vdf, keys, table, order):
    """Copy a binary VDF, swapping shard key indexes for global ones."""
    out, p, depth = bytearray(), 0, 0
    while True:
        t = vdf[p]; p += 1
        out.append(t)
        if t in (8, 11):
            depth -= 1
            if depth < 0:
                break
            continue
        k = keys[struct.unpack_from("<I", vdf, p)[0]]; p += 4
        if k not in table:
            table[k] = len(order); order.append(k)
        out += struct.pack("<I", table[k])
        if t == 0:
            depth += 1
        elif t == 1:
            e = vdf.index(b"\0", p) + 1
            out += vdf[p:e]; p = e
        elif t in FIXED:
            out += vdf[p:p + FIXED[t]]; p += FIXED[t]
        else:
            raise ValueError(f"unknown VDF type {t}")
    if p != len(vdf):
        raise ValueError(f"{len(vdf) - p} trailing bytes")
    return bytes(out)


def read_shard(path):
    with open(path, "rb") as f:
        d = f.read()
    magic, uni, _, _, napps, isz, nkeys, ksz, dsz, crc, _ = struct.unpack_from("<11I", d)
    if magic != V42:
        raise ValueError(f"{path}: magic {magic:#x}, expected v42 (Steam changed the format again?)")
    if len(d) != 44 + isz + ksz + dsz:
        raise ValueError(f"{path}: size mismatch (is Steam writing it?)")
    if zlib.crc32(d[44:44 + isz + ksz]) != crc:
        raise ValueError(f"{path}: index CRC mismatch")
    keys = cstrings(d[44 + isz:44 + isz + ksz])
    if len(keys) != nkeys:
        raise ValueError(f"{path}: {len(keys)} keys, expected {nkeys}")
    base, p = 44 + isz + ksz, 44
    for _ in range(napps):
        appid, off, size, rest, change, updated, token, pre = struct.unpack_from("<6IQB", d, p)
        sha = d[p + 33:p + 53]
        p += 16 + rest
        blob = d[base + off:base + off + size]
        if hashlib.sha1(blob[20:]).digest() != blob[:20]:
            raise ValueError(f"{path}: app {appid} checksum mismatch")
        yield uni, appid, change, updated, token, pre, sha, blob[20:], keys


def shard_files(appcache):
    d = os.path.join(appcache, "appinfo")
    if not os.path.isdir(d):
        return []
    return [os.path.join(d, n) for n in sorted(os.listdir(d))
            if n.startswith("appinfo_") and n.endswith(".vdf")]


def newest(paths):
    return max(os.stat(p).st_mtime_ns for p in paths)


def build(paths):
    table, order, body, count, uni = {}, [], bytearray(), 0, 1
    for path in paths:
        for universe, appid, change, updated, token, pre, sha, vdf, keys in read_shard(path):
            uni = universe
            v = remap(vdf, keys, table, order)
            rest = (struct.pack("<IIQ", 1 if pre else 2, updated, token) + sha
                    + struct.pack("<I", change) + hashlib.sha1(v).digest() + v)
            body += struct.pack("<II", appid, len(rest)) + rest
            count += 1
    body += struct.pack("<I", 0)
    head = struct.pack("<IIq", V41, uni, 16 + len(body))
    return head + bytes(body) + struct.pack("<I", len(order)) + b"".join(k + b"\0" for k in order), count


def write_whole(out, data):
    """Write beside the target, then swap it in, so Razer never reads half a file."""
    tmp = out + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        for left in (4, 3, 2, 1, 0):
            try:
                os.replace(tmp, out)
                return
            except PermissionError:  # Windows refuses while Razer or Steam has it open
                if not left:
                    raise
                time.sleep(0.5)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def main(argv):
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0
    if_needed = "--if-needed" in argv
    args = [a for a in argv if a != "--if-needed"]
    if any(a.startswith("-") for a in args) or len(args) > 2:
        raise SystemExit(__doc__)
    appcache = args[0] if args else winpaths.local(winpaths.appcache(winpaths.load_config()))
    out = args[1] if len(args) > 1 else os.path.join(appcache, "appinfo.vdf")
    shards = shard_files(appcache)
    if not shards:
        if os.path.isfile(out) and os.path.getsize(out):
            print("This Steam still uses the old file, so there is nothing to fix.")
            return 0
        raise SystemExit(f"No Steam app data found in {appcache}")
    before = newest(shards)
    if if_needed and os.path.exists(out) and os.path.getsize(out) and os.stat(out).st_mtime_ns >= before:
        return 0
    try:
        data, count = build(shards)  # built and checked fully before anything is written
        if shard_files(appcache) != shards or newest(shards) != before:
            raise ValueError("Steam changed its files during the read")
    except (ValueError, OSError, struct.error, IndexError) as e:
        raise SystemExit(f"Nothing written: {e}. If Steam is busy, try again in a minute.")
    write_whole(out, data)
    print(f"wrote {count} apps, {len(data):,} bytes -> {out}")
    if not if_needed:
        print("Now, with Steam closed: Synapse > Linked Games > Scan for Games")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

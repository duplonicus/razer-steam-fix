"""Made-up shards in, legacy file out, read back by a separate reader written from the format
reference (https://github.com/SteamDatabase/SteamAppInfo), not from the converter."""
import hashlib, io, os, struct, zlib

import pytest

import steam_appinfo_legacy as conv

# A key's value type decides how it is stored: dict, str, or (type byte, raw bytes).
APPS = {
    10: {"appinfo": {"appid": (2, struct.pack("<I", 10)),
                     "common": {"name": "Space Farm", "type": "game", "oslist": "windows"}}},
    266: {"appinfo": {"common": {"name": "Prüfung", "gameid": (7, b"\x01\2\3\4\5\6\7\x08"),
                                 "score": (3, struct.pack("<f", 1.5)), "empty": {}},
                      "config": {"launch": {"0": {"executable": "bin\\farm.exe", "type": "default"}}}}},
    999: {"appinfo": {"big": (10, b"\x08\0\x0b\0\0\0\0\x08"), "color": (6, b"\1\2\3\4"), "ptr": (4, b"\0\0\0\x08")}},
}
META = {10: (7001, 1_700_000_001, 11, 0), 266: (7002, 1_700_000_002, 2**63 + 5, 1), 999: (7003, 1_700_000_003, 0, 0)}


def text_sha(appid):
    return hashlib.sha1(b"text %d" % appid).digest()


def encode(tree, keys):
    out = b""
    for name, v in tree.items():
        t = 0 if isinstance(v, dict) else 1 if isinstance(v, str) else v[0]
        if name not in keys:
            keys.append(name)
        out += bytes([t]) + struct.pack("<I", keys.index(name))
        out += encode(v, keys) if t == 0 else v.encode() + b"\0" if t == 1 else v[1]
    return out + b"\x08"


def shard(number, appids, first_keys=()):
    keys, index, data = list(first_keys), b"", b""
    for a in appids:
        change, updated, token, pre = META[a]
        vdf = encode(APPS[a], keys)
        blob = hashlib.sha1(vdf).digest() + vdf
        extra = struct.pack("<IIBI", 1, 0, 0, 0) + struct.pack("<iiiB", 1, 0, 0, 0) + b"US CA\0"
        summary = struct.pack("<IIQB", change, updated, token, pre) + text_sha(a) + extra
        index += struct.pack("<4I", a, len(data), len(blob), len(summary)) + summary
        data += blob
    names = b"".join(k.encode() + b"\0" for k in keys)
    head = struct.pack("<10I", 0x0756442A, 1, number, 256, len(appids), len(index), len(keys), len(names),
                       len(data), zlib.crc32(index + names))
    return head + struct.pack("<I", zlib.crc32(head)) + index + names + data


def read_legacy(blob):
    """Independent v41 reader."""
    f = io.BytesIO(blob)
    u = lambda fmt: struct.unpack("<" + fmt, f.read(struct.calcsize("<" + fmt)))
    magic, universe, table_at = u("IIq")
    assert (magic, universe) == (0x07564429, 1)
    f.seek(table_at)
    count, = u("I")
    names = f.read().split(b"\0")
    assert names.pop() == b"" and len(names) == count == len(set(names))
    names = [n.decode() for n in names]

    def cstr():
        out = b""
        while (c := f.read(1)) != b"\0":
            out += c
        return out.decode()

    def tree():
        out = {}
        while (t := f.read(1)[0]) != 8:
            name = names[u("I")[0]]
            out[name] = tree() if t == 0 else cstr() if t == 1 else (t, f.read(8 if t in (7, 10) else 4))
        return out

    f.seek(16)
    apps = {}
    while (appid := u("I")[0]):
        size, = u("I")
        end = f.tell() + size
        state, updated, token = u("IIQ")
        sha, (change,), binary_sha = f.read(20), u("I"), f.read(20)
        assert hashlib.sha1(blob[f.tell():end]).digest() == binary_sha
        apps[appid] = (state, updated, token, sha, change, tree())
        assert f.tell() == end
    assert f.tell() == table_at
    return apps


@pytest.fixture
def cache(tmp_path):
    d = tmp_path / "appcache"
    (d / "appinfo").mkdir(parents=True)
    (d / "appinfo" / "appinfo_00.vdf").write_bytes(shard(0, []))
    (d / "appinfo" / "appinfo_0a.vdf").write_bytes(shard(10, [10, 999]))
    # Same names under different numbers, as in real shards.
    (d / "appinfo" / "appinfo_ff.vdf").write_bytes(shard(255, [266], ["unused", "type", "common"]))
    return d


def age(path, seconds):
    t = os.stat(path).st_mtime + seconds
    os.utime(path, (t, t))


def test_every_app_comes_through_unchanged(cache):
    assert conv.main([str(cache)]) == 0
    assert read_legacy((cache / "appinfo.vdf").read_bytes()) == {
        a: (1 if pre else 2, updated, token, text_sha(a), change, APPS[a])
        for a, (change, updated, token, pre) in META.items()}


def corrupt(at):
    def change(b):
        return b[:at] + bytes([b[at] ^ 1]) + b[at + 1:]
    return change


@pytest.mark.parametrize("damage", [
    corrupt(0),                 # unknown format version
    corrupt(50),                # index
    corrupt(-3),                # app data
    lambda b: b[:-5],           # cut short
    lambda b: b[:20],           # cut inside the header
    lambda b: b"",              # empty
], ids=["version", "index", "data", "short", "header", "empty"])
def test_damaged_shard_leaves_the_old_file_alone(cache, damage):
    (cache / "appinfo.vdf").write_bytes(b"previous")
    p = cache / "appinfo" / "appinfo_0a.vdf"
    p.write_bytes(damage(p.read_bytes()))
    with pytest.raises(SystemExit) as e:
        conv.main([str(cache)])
    assert str(e.value).startswith("Nothing written")
    assert (cache / "appinfo.vdf").read_bytes() == b"previous"


def test_failed_write_leaves_the_old_file_and_no_leftovers(cache, monkeypatch):
    (cache / "appinfo.vdf").write_bytes(b"previous")
    tries = []

    def locked(*a):
        tries.append(a)
        raise PermissionError("in use")
    monkeypatch.setattr(conv.os, "replace", locked)
    monkeypatch.setattr(conv.time, "sleep", lambda s: None)
    with pytest.raises(PermissionError):
        conv.main([str(cache)])
    assert len(tries) == 5
    assert (cache / "appinfo.vdf").read_bytes() == b"previous"
    assert sorted(p.name for p in cache.iterdir()) == ["appinfo", "appinfo.vdf"]


def test_steam_changing_files_mid_read_writes_nothing(cache, monkeypatch):
    real = conv.build

    def build(paths):
        out = real(paths)
        age(paths[0], 60)
        return out
    monkeypatch.setattr(conv, "build", build)
    with pytest.raises(SystemExit, match="Steam changed its files"):
        conv.main([str(cache)])
    assert not (cache / "appinfo.vdf").exists()


@pytest.mark.parametrize("state,rebuilt", [("missing", True), ("empty", True), ("older", True), ("current", False)])
def test_if_needed(cache, state, rebuilt):
    out = cache / "appinfo.vdf"
    if state != "missing":
        out.write_bytes(b"" if state == "empty" else b"previous")
        age(out, -600 if state == "older" else 600)
    assert conv.main(["--if-needed", str(cache)]) == 0
    assert (out.read_bytes()[:4] == b"\x29\x44\x56\x07") is rebuilt


@pytest.mark.parametrize("args", [[], ["--if-needed"]])
def test_steam_that_still_uses_the_old_file_is_left_alone(tmp_path, args):
    (tmp_path / "appinfo.vdf").write_bytes(b"steam's own file")
    assert conv.main([*args, str(tmp_path)]) == 0
    assert (tmp_path / "appinfo.vdf").read_bytes() == b"steam's own file"


def test_no_steam_data_at_all_is_an_error(tmp_path):
    with pytest.raises(SystemExit, match="No Steam app data"):
        conv.main([str(tmp_path)])


def test_unknown_option_is_refused(cache):
    with pytest.raises(SystemExit):
        conv.main(["--ifneeded", str(cache)])
    assert not (cache / "appinfo.vdf").exists()

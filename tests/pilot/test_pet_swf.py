import struct
import zlib

import pytest

from pilot.base import pet_swf as P
from pilot.run import pet_swf as cli


def tag(code, data):
    return struct.pack("<HI", code << 6 | 63, len(data)) + data


def swf(seed: bytes) -> bytes:
    """一个图形、一段脚本、一个声音的小 SWF。"""
    shape = tag(2, b"\x01\x00" + b"\x00" + b"\x01" + seed)
    body = b"\x00" + b"\x00\x18\x01\x00" + tag(82, b"script" + seed) + shape + tag(14, b"snd") + tag(0, b"")
    return b"CWS\x09" + struct.pack("<I", len(body) + 8) + zlib.compress(body)


def put(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def snapshot(res):
    return {f.relative_to(res).as_posix(): f.read_bytes() for f in res.rglob("*") if f.is_file()}


@pytest.fixture
def res(tmp_path):
    r = tmp_path / "NieoGame" / "NieoData" / "resource"
    for n in ("1", "10", "99999999", "npc"):
        put(r / f"pet/swf/{n}.swf", b"pet" + n.encode())
        put(r / f"groupFightResource/pet/{n}.swf", b"gpet" + n.encode())
    for n in ("50", "729", "483"):
        put(r / f"groupFightResource/flyPet/{n}.swf", b"fly" + n.encode())
    for n in ("001", "002"):
        put(r / f"fightResource/pet/swf/{n}.swf", swf(n.encode()))
    for i in range(1, 6):
        put(r / f"nono/super/nono_{i}.swf", b"nono%d" % i)
    for rel in P.HIDE:
        put(r / rel if rel.endswith(".swf") else r / rel / "a.bin", rel.encode())
    return r


def test_hide_pets(res, tmp_path, monkeypatch):
    s, logs = P.PetSwf(res), str(tmp_path / "logs")
    s.apply()
    before = snapshot(res)

    def hide(who, ids):
        monkeypatch.setenv("NIEO_INSTANCE", who)
        return P.hide_pets(ids, res, logs)

    assert hide("main", {10}) and not hide("main", {10})
    for d in ("pet/swf", "groupFightResource/pet"):
        assert not (res / d / "10.swf").exists() and (res / d / "10.swf.hide").exists()
    assert s.glance() == []
    assert hide("alt", {1})
    assert hide("main", set())                      # 小号还藏着 1，不能放回来
    assert (res / "pet/swf/10.swf").exists() and not (res / "pet/swf/1.swf").exists()
    assert hide("alt", set())
    assert snapshot(res) == before
    assert hide("main", {10})
    s.apply()                                       # 重新换一遍也不会留下两份
    assert hide("main", set()) and snapshot(res) == before
    monkeypatch.setattr(P.config, "resource_dir", lambda: str(res))     # 开模式时不给位置，用本机的
    assert P.hide_pets({10}, logs=logs) and P.hide_pets(set(), logs=logs)


def test_apply_check_restore(res):
    before = snapshot(res)
    s = P.PetSwf(res)
    assert s.check() and s.glance()
    s.apply()
    assert s.check() == s.glance() == []
    live = lambda p: (res / p).read_bytes()
    assert live("pet/swf/1.swf") == s.templates[s.colors["1"]]
    assert live("pet/swf/99999999.swf") == s.templates["红"]
    assert live("pet/swf/npc.swf") == s.templates["橙"]
    assert (live("groupFightResource/flyPet/50.swf"), live("groupFightResource/flyPet/483.swf")) == (b"fly729", b"fly50")
    assert live("nono/super/nono_1.swf") == b"nono5"
    assert (res / "newNpc/multi/4_og.swf").is_file() and (res / "fightResource/skill_og/26044.swf").is_file()
    s.restore()
    after = snapshot(res)
    assert {k: after.get(k) for k in before} == before


def test_apply_twice_keeps_originals(res):
    P.PetSwf(res).apply()
    first = snapshot(res)
    P.PetSwf(res).apply()
    assert snapshot(res) == first


def test_game_update_becomes_new_original(res):
    P.PetSwf(res).apply()
    put(res / "pet/swf/1.swf", b"new pet1")
    put(res / "nono/super/nono_5.swf", b"new5")
    put(res / "groupFightResource/flyPet/50.swf", b"newfly50")
    put(res / "pet/sound/a.bin", b"new sound")
    s = P.PetSwf(res)
    s.apply()
    assert s.check() == s.glance() == []
    assert (res / "pet/swf_og/1.swf").read_bytes() == b"new pet1"
    assert (s.old / "pet/swf_og/1.swf").read_bytes() == b"pet1"
    assert (res / "nono/super/nono_1.og.swf").read_bytes() == b"nono1"
    assert (res / "groupFightResource/flyPet/483.swf").read_bytes() == b"newfly50"
    assert (res / "groupFightResource/flyPet_og/483.swf").read_bytes() == b"fly483"
    assert (res / "pet/sound_og/a.bin").read_bytes() == b"new sound"


def test_refuses_dyed_files_without_originals(res):
    s = P.PetSwf(res)
    for f in (res / "pet/swf").glob("*.swf"):
        f.write_bytes(s.templates["红"])
    with pytest.raises(RuntimeError, match="没有原版"):
        s.apply()
    assert not (res / "pet/swf_og").exists()


def test_blank_keeps_script_and_drops_picture():
    src = swf(b"abc")
    out = P.blank(src)
    assert P.is_blank(out) and not P.is_blank(src)
    assert b"scriptabc" in P._body(out) and b"snd" not in P._body(out)


def test_cli_refuses_while_game_runs(monkeypatch, capsys):
    monkeypatch.setattr(cli, "game_running", lambda: True)
    monkeypatch.setattr(cli, "PetSwf", lambda: pytest.fail("不该动文件"))
    assert cli.main(["apply"]) == 2


def test_each_command_reports_while_working(res):
    said = []
    s = P.PetSwf(res, tell=said.append)
    for work, word in ((s.check, "核对"), (s.apply, "换"), (s.restore, "还原")):
        said.clear()
        work()
        assert said and all(w.startswith(f"正在{word} ") for w in said)

"""普通 PetSWF：把游戏资源换成日常使用的状态，也能一键还原。

每次都从原版算起，重复跑不会出错；游戏更新后把新文件当成新的原版，旧原版移到 petswf_old/。
只动 NieoData/resource 里的文件，不动客户端程序和资源清单。游戏只在启动时读这些文件，所以要先关游戏。
"""
import json
import os
import shutil
import struct
import subprocess
import time
import zlib
from collections import Counter
from pathlib import Path
from typing import Callable, Dict, List, Optional

from pilot.base import accounts, config
from pilot.base.stop import instance

COLOR_DIR = Path(config.DATA_DIR) / "colorcode"
COLOR_FILE = Path(config.DATA_DIR) / "furball_colors.json"
NEW_PET_COLOR = "红"     # 颜色表里没有的新编号
OLD_FILE_COLOR = "橙"    # npc.swf 这类不是编号的老文件

# 精灵染成 16 色：现用文件夹 → 原版文件夹
DYED = {"pet/swf": "pet/swf_og", "groupFightResource/pet": "groupFightResource/pet_og"}
# 坐骑：50 换成 729 的原版，其余换成 50 的原版。游戏按文件名解密，所以全都不显示。
FLY, FLY_OG = "groupFightResource/flyPet", "groupFightResource/flyPet_og"
# 对战模型：图形换成空的，动画时间轴不变
FIGHT, FIGHT_OG = "fightResource/pet/swf", "fightResource/pet/swf_og"
NONO = "nono/super"
NONO_SLOTS = ("nono_1", "nono_2", "nono_3", "nono_4")

# 改名成 _og，游戏就读不到
HIDE = {
    "pet/sound": "稀有叫声（缺文件的日志就是稀有信号）",
    "groupFightResource/skill": "技能特效",
    "fightResource/skill/26044.swf": "技能特效",
    "fightResource/skill/31871.swf": "技能特效",
    "fightResource/skill/31872.swf": "技能特效",
    "fightResource/skill/32076.swf": "技能特效",
    "nono/action": "普通 NoNo 动作",
    "nono/exp": "普通 NoNo 表情",
    "nono/super/action": "超能 NoNo 动作",
    "nono/super/exp": "超能 NoNo 表情",
    "newNpc/multi/4.swf": "NPC 4",
}

HIDDEN_MARK = ".hide"     # 临时藏起来的精灵：12.swf → 12.swf.hide

Content = Callable[[str], bytes]
Ours = Callable[[str, bytes], bool]


def resource_dir() -> Path:
    return Path(config.game_path()).parent / "NieoData" / "resource"


def game_running() -> bool:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Nieo.exe"], capture_output=True, check=True).stdout
    return b"nieo.exe" in out.lower()


def hidden_name(p: Path) -> Path:
    """X → X_og。fightResource/skill 里的散文件放进 skill_og 文件夹。"""
    if p.parent.name == "skill":
        return p.parent.with_name("skill_og") / p.name
    return p.with_name(f"{p.stem}_og{p.suffix}")


def hide_pets(ids, res: Optional[Path] = None, logs: Optional[str] = None) -> bool:
    """只把这些编号的精灵从地图上藏起来，这个号上次藏的放回来。返回文件动没动过，动了要重开游戏才生效。

    几个号共用游戏目录，所以各记各的，别的号正藏着的不放回来。没有原版备份的不藏。
    """
    res = Path(res) if res else resource_dir()
    logs = logs or accounts.LOGS_DIR
    os.makedirs(logs, exist_ok=True)
    (Path(logs) / f"swf_hide_{instance()}.json").write_text(json.dumps(sorted(ids)), encoding="utf-8")
    want = set()
    for f in Path(logs).glob("swf_hide_*.json"):
        want |= {f"{i}.swf" for i in json.loads(f.read_text(encoding="utf-8"))}
    changed = False
    for live, og in DYED.items():
        for h in (res / live).glob("*.swf" + HIDDEN_MARK):
            back = h.with_name(h.name[:-len(HIDDEN_MARK)])
            if back.name not in want:
                h.unlink() if back.exists() else h.rename(back)
                changed = True
        for name in want:
            f = res / live / name
            if f.is_file() and (res / og / name).is_file():
                os.replace(f, f.with_name(name + HIDDEN_MARK))
                changed = True
    return changed


# ---- 空白对战模型 ----

_SHAPES = {2, 22, 32, 83}
_BITMAPS = {6, 20, 21, 35, 36, 90}
_SOUNDS = {14, 15, 18, 19, 45}
_CLEAR_PIXEL = b"\x05\x01\x00\x01\x00" + b"x\x9cc```\x00\x00\x00\x04\x00\x01"


def _rect_len(b: bytes, pos: int) -> int:
    return (5 + 4 * (b[pos] >> 3) + 7) // 8


def _tag(code: int, data: bytes) -> bytes:
    if len(data) < 63 and code not in _SHAPES | _BITMAPS:
        return struct.pack("<H", code << 6 | len(data)) + data
    return struct.pack("<HI", code << 6 | 63, len(data)) + data


def _empty_shape(code: int, data: bytes) -> bytes:
    end = 2 + _rect_len(data, 2)
    if code == 83:
        end += _rect_len(data, end)
        return data[:end] + b"\x00" * 5
    return data[:end] + b"\x00" * 4


def _blank_tags(buf: bytes) -> bytes:
    out, pos = bytearray(), 0
    while pos < len(buf):
        head = struct.unpack_from("<H", buf, pos)[0]
        pos += 2
        code, size = head >> 6, head & 63
        if size == 63:
            size = struct.unpack_from("<I", buf, pos)[0]
            pos += 4
        data = buf[pos:pos + size]
        pos += size
        if code in _SHAPES:
            out += _tag(code, _empty_shape(code, data))
        elif code in _BITMAPS:
            out += _tag(36, data[:2] + _CLEAR_PIXEL)
        elif code == 39:
            out += _tag(39, data[:4] + _blank_tags(data[4:]))
        elif code not in _SOUNDS:
            out += _tag(code, data)
        if code == 0:
            break
    return bytes(out)


def _body(swf: bytes) -> bytes:
    if swf[:3] == b"CWS":
        return zlib.decompress(swf[8:])
    if swf[:3] == b"FWS":
        return swf[8:]
    raise ValueError(f"不是普通 SWF：{swf[:5]!r}")


def _blank_body(body: bytes) -> bytes:
    n = _rect_len(body, 0) + 4
    return body[:n] + _blank_tags(body[n:])


def blank(swf: bytes) -> bytes:
    """脚本、帧标签、时间轴照旧，图形换成空的，声音去掉。战斗照常走，只是看不见。"""
    body = _blank_body(_body(swf))
    return b"CWS" + swf[3:4] + struct.pack("<I", len(body) + 8) + zlib.compress(body, 9)


def is_blank(swf: bytes) -> bool:
    body = _body(swf)
    return _blank_body(body) == body


# ---- 备份和写入 ----

class PetSwf:
    def __init__(self, res: Optional[Path] = None, tell: Callable[[str], None] = lambda _words: None):
        self.tell = tell        # 每开始一个文件夹说一句，几分钟里不至于没动静
        self.res = Path(res) if res else resource_dir()
        self.old = self.res.parent.parent.parent / "petswf_old" / time.strftime("%Y%m%d_%H%M%S")
        self.colors: Dict[str, str] = json.loads(COLOR_FILE.read_text(encoding="utf-8"))
        self.templates = {p.stem: p.read_bytes() for p in COLOR_DIR.glob("*.swf")}
        lost = (set(self.colors.values()) | {NEW_PET_COLOR, OLD_FILE_COLOR}) - set(self.templates)
        if lost:
            raise FileNotFoundError(f"{COLOR_DIR} 缺颜色模板：{'、'.join(sorted(lost))}")

    def _stash(self, p: Path) -> None:
        dst = self.old / p.relative_to(self.res)
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.rename(p, dst)

    def _backup(self, live: Path, og: Path, ours: Ours) -> int:
        """现用文件里凡是原版的，都存进 og。返回新存了几个。"""
        files = sorted(live.glob("*.swf"))
        if files and not og.is_dir():
            n = sum(ours(f.name, f.read_bytes()) for f in files)
            if n > len(files) / 2:
                raise RuntimeError(f"{live} 已经是换过的，却没有原版 {og.name}，先从完整备份里拿回原版")
            og.mkdir()
        saved = 0
        for f in files:
            keep, data = og / f.name, f.read_bytes()
            if keep.is_file():
                if keep.read_bytes() == data or ours(f.name, data):
                    continue
                self._stash(keep)
            shutil.copy2(f, keep)
            saved += 1
        return saved

    @staticmethod
    def _write(live: Path, og: Path, content: Content) -> int:
        """og 里每个文件都在 live 里写成 content(文件名)。返回实际改了几个。"""
        changed = 0
        for keep in sorted(og.glob("*.swf")):
            f, data = live / keep.name, content(keep.name)
            if not f.is_file() or f.read_bytes() != data:
                f.write_bytes(data)
                changed += 1
        return changed

    # ---- 每一项该是什么内容 ----

    def dyed(self, name: str) -> bytes:
        stem = Path(name).stem
        return self.templates[self.colors.get(stem) or (NEW_PET_COLOR if stem.isdigit() else OLD_FILE_COLOR)]

    def fly(self, name: str) -> bytes:
        return (self.res / FLY_OG / ("729.swf" if name == "50.swf" else "50.swf")).read_bytes()

    def blanked(self, name: str) -> bytes:
        return blank((self.res / FIGHT_OG / name).read_bytes())

    # ---- 三个命令 ----

    def apply(self) -> List[str]:
        said = []
        templates = set(self.templates.values())
        for live, og in DYED.items():
            said.append(self._swap(live, og, lambda _n, d: d in templates, self.dyed))
        fly_ours = {p.read_bytes() for p in (self.res / FLY_OG / "50.swf", self.res / FLY_OG / "729.swf") if p.is_file()}
        said.append(self._swap(FLY, FLY_OG, lambda _n, d: d in fly_ours, self.fly))
        said.append(self._swap(FIGHT, FIGHT_OG, lambda _n, d: is_blank(d), self.blanked))
        said.append(self._apply_nono())
        said += [self._hide(rel) for rel in HIDE]
        return said

    def _swap(self, live: str, og: str, ours: Ours, content: Content) -> str:
        self.tell(f"正在换 {live}")
        saved = self._backup(self.res / live, self.res / og, ours)
        changed = self._write(self.res / live, self.res / og, content)
        return f"{live}：换了 {changed} 个，新存原版 {saved} 个"

    def _apply_nono(self) -> str:
        d = self.res / NONO
        same = (d / "nono_5.swf").read_bytes()
        now = {s: (d / f"{s}.swf").read_bytes() for s in NONO_SLOTS}
        swapped = {b for b, n in Counter(now.values()).items() if n > 1} | {same}
        changed = 0
        for s, data in now.items():
            live, og = d / f"{s}.swf", d / f"{s}.og.swf"
            if data not in swapped and not (og.is_file() and og.read_bytes() == data):
                if og.is_file():
                    self._stash(og)
                shutil.copy2(live, og)
            if not og.is_file():
                raise RuntimeError(f"{live} 已经换过，却没有原版 {og.name}")
            if data != same:
                live.write_bytes(same)
                changed += 1
        return f"{NONO}：nono_1~4 换成 nono_5，改了 {changed} 个"

    def _hide(self, rel: str) -> str:
        p = self.res / rel
        og = hidden_name(p)
        if not p.exists():
            return f"{rel}：{'早就隐藏了' if og.exists() else '游戏里没有'}"
        if og.exists():
            self._stash(og)
        og.parent.mkdir(exist_ok=True)
        os.rename(p, og)
        return f"{rel}：已隐藏"

    def restore(self) -> List[str]:
        """全部换回原版。原版文件夹留着，下次再换不用重新备份。"""
        both = [rel for rel in HIDE if (self.res / rel).exists() and hidden_name(self.res / rel).exists()]
        if both:
            raise RuntimeError(f"新旧两份都在，分不清该用哪份：{both}。先跑一次 apply 再还原")
        said = []
        for live, og in {**DYED, FLY: FLY_OG, FIGHT: FIGHT_OG}.items():
            self.tell(f"正在还原 {live}")
            keep = self.res / og
            n = self._write(self.res / live, keep, lambda name: (keep / name).read_bytes())
            said.append(f"{live}：还原 {n} 个")
        d = self.res / NONO
        for s in NONO_SLOTS:
            if (d / f"{s}.og.swf").is_file():
                shutil.copy2(d / f"{s}.og.swf", d / f"{s}.swf")
        said.append(f"{NONO}：nono_1~4 已还原")
        for rel in HIDE:
            og = hidden_name(self.res / rel)
            if og.exists():
                os.rename(og, self.res / rel)
                said.append(f"{rel}：已改回")
        return said

    def glance(self, each: int = 5) -> List[str]:
        """快看一眼，不到一秒：每个文件夹均匀抽 each 个。返回不对的地方；要全查用 check。"""
        bad = []
        for live, og, same in [(a, b, self.dyed) for a, b in DYED.items()] + [(FLY, FLY_OG, self.fly), (FIGHT, FIGHT_OG, None)]:
            names = sorted(f.name for f in (self.res / live).glob("*.swf"))
            for n in names[::max(1, len(names) // each)]:
                data = (self.res / live / n).read_bytes()
                if not (self.res / og / n).is_file() or not (data == same(n) if same else is_blank(data)):
                    bad.append(f"{live}/{n}")
                    break
        d = self.res / NONO
        bad += [f"{NONO}/{s}.swf" for s in NONO_SLOTS if (d / f"{s}.swf").read_bytes() != (d / "nono_5.swf").read_bytes()]
        return bad + [f"{rel} 没隐藏" for rel in HIDE if (self.res / rel).exists()]

    def check(self) -> List[str]:
        """只看不改。返回不对的地方，空的就是全部到位。"""
        bad = []
        for live, og, content in [(a, b, self.dyed) for a, b in DYED.items()] + [
                (FLY, FLY_OG, self.fly), (FIGHT, FIGHT_OG, None)]:
            self.tell(f"正在核对 {live}")
            names = sorted(f.name for f in (self.res / live).glob("*.swf"))
            lost = [n for n in names if not (self.res / og / n).is_file()]
            if lost:
                bad.append(f"{live}：{len(lost)} 个没有原版备份，如 {lost[0]}")
                continue
            if content:
                wrong = [n for n in names if (self.res / live / n).read_bytes() != content(n)]
            else:
                wrong = [n for n in names if not is_blank((self.res / live / n).read_bytes())]
            if wrong:
                bad.append(f"{live}：{len(wrong)} 个没换，如 {wrong[0]}")
        d = self.res / NONO
        same = (d / "nono_5.swf").read_bytes()
        bad += [f"{NONO}/{s}.swf：没换成 nono_5" for s in NONO_SLOTS if (d / f"{s}.swf").read_bytes() != same]
        bad += [f"{rel}：没隐藏（{why}）" for rel, why in HIDE.items() if (self.res / rel).exists()]
        return bad

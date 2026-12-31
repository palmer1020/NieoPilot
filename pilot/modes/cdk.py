"""兑换码（CDK）：把本号还没试过的码，拿到资料室的「分子频谱分析」里兑换。

命令行：python -m pilot.modes.cdk look          只列出还没试的码，不碰游戏
        python -m pilot.modes.cdk run [码 …]    兑换；不写码就试所有没试过的
        python -m pilot.modes.cdk add 码 …      把新码加进记录

记录在 logs/cdk_state.json：
  codes      [{code, seen, source, dead}]，从旧到新；dead = 对所有号都无效
  accounts   {号: {码: {status, msg, t}}}，status 是 ok / bad / skip / unknown
"""
import json
import os
import sys
import time

import numpy as np

from pilot.base.clock import beijing_now
from pilot.base.config import DATA_DIR, LOGS_DIR
from pilot.base.stop import Stopped, check_stop, instance
from pilot.modes import shared as D
from pilot.modes.monthly import read_json, write_json

with open(os.path.join(DATA_DIR, "cdk.json"), encoding="utf-8") as _f:
    DATA = json.load(_f)

STATE = os.path.join(LOGS_DIR, "cdk_state.json")
ROOM, PANEL, RESULT = DATA["资料室"], DATA["面板"], DATA["结果"]


# ---------- 记录 ----------

def _load() -> dict:
    return {"codes": [], "accounts": {}, **read_json(STATE)}


def _now() -> str:
    return f"{beijing_now():%Y-%m-%d %H:%M}"


def _key(c: str) -> str:
    """查重用。从图里认字分不清 1/I、0/O，空格会被游戏吞掉，都当成同一个码。"""
    return c.replace(" ", "").strip().upper().replace("1", "I").replace("0", "O")


def add_codes(codes, source: str = "手动") -> list:
    """把新码加到记录末尾，已有的跳过。codes 要从旧到新。返回真正新加的。"""
    s = _load()
    known, new = {_key(c["code"]) for c in s["codes"]}, []
    for c in codes:
        c = c.strip("\r\n\t")
        if _key(c) and _key(c) not in known:
            s["codes"].append({"code": c, "seen": _now(), "source": source})
            known.add(_key(c))
            new.append(c)
    write_json(STATE, s)
    return new


def pending(acct=None) -> list:
    """这个号还没试过、也没作废的码，从旧到新。"""
    s = _load()
    done = s["accounts"].get(acct or instance(), {})
    return [c["code"] for c in s["codes"] if c["code"] not in done and not c.get("dead")]


def _record(code: str, status: str, msg: str, acct=None) -> None:
    s = _load()
    s["accounts"].setdefault(acct or instance(), {})[code] = {"status": status, "msg": msg, "t": _now()}
    # 测试服没有新码，那边的结果不能拿来给所有号作废
    if status == "bad" and msg in RESULT["所有号都作废"] and os.environ.get("NIEO_SERVER") != "2":
        for c in s["codes"]:
            if c["code"] == code:
                c["dead"] = msg
    write_json(STATE, s)


def _record_older(code: str, msg: str, acct=None) -> list:
    """比 code 更早、这个号还没试过的码，全部记成不用试。返回这些码。"""
    s = _load()
    codes = [c["code"] for c in s["codes"]]
    if code not in codes:
        return []
    done = s["accounts"].setdefault(acct or instance(), {})
    older = [c for c in codes[:codes.index(code)] if c not in done]
    for c in older:
        done[c] = {"status": "skip", "msg": f"更新的码已经是「{msg}」", "t": _now()}
    write_json(STATE, s)
    return older


# ---------- 看画面 ----------

def input_open(a) -> bool:
    return D.match(a, "cdk_mol_title.png", 505, 372)


def has_text(a) -> bool:
    """输入框里有黑字。"""
    x0, y0, x1, y1 = PANEL["输入框文字范围"]
    c = a[y0 + 4:y1 - 4, x0 + 4:x1 - 4].astype(int)
    return int((c.max(2) < 90).sum()) >= 15


def classify(a) -> tuple:
    """结果框：(ok, 说明)、(bad, 哪种失败)，没见过的是 (unknown, 截图)。领到东西时奖励名是红字，失败的框全是黑字。"""
    x0, y0, x1, y1 = RESULT["红字范围"]
    r = a[y0:y1, x0:x1].astype(int)
    if int(((r[..., 0] > 200) & (r[..., 1] < 80) & (r[..., 2] < 80)).sum()) > 50:
        return "ok", "领到了"
    x0, y0, x1, y1 = RESULT["文字范围"]
    crop, best = a[y0:y1, x0:x1].astype(int), (6.0, None)
    for msg, name in RESULT["失败模板"].items():
        t = D.tpl(name)
        if t is not None and t.shape == crop.shape:
            best = min(best, (float(np.abs(crop - t).mean()), msg), key=lambda b: b[0])
    if best[1]:
        return "bad", best[1]
    return "unknown", str(D.save("cdk_unknown", a))


# ---------- 兑换 ----------

def open_input() -> bool:
    """去资料室打开分子密码面板，已经开着就直接用。"""
    if input_open(D.grab()):
        return True
    D.clear_dialogs(quiet=0.5)
    if D.last_map() != ROOM["地图"] and not D.goto_planet(ROOM["星球"], ROOM["地图"]):
        D.say("兑换码：进不了资料室")
        return False
    for _ in range(3):
        check_stop()
        D.click(*ROOM["分子频谱分析"])
        if D.wait(input_open, 8) is not None:      # 人要先走过去
            return True
    D.save("cdk_no_input")
    D.say("兑换码：分子密码面板没出来")
    return False


def _type(code: str) -> bool:
    """把码填进输入框：先粘贴，框里没字再一个个打。"""
    for fill in (D.paste_text, D.type_text):
        D.click(*PANEL["输入框"])
        time.sleep(0.25)
        fill(code, clear=24)
        if D.wait(has_text, 1.5) is not None:
            return True
    return False


def submit(code: str) -> tuple:
    """在开着的面板里试一个码，返回 (状态, 说明)。状态 none = 根本没试成，不该记录。"""
    if not _type(code):
        D.save("cdk_no_text")
        return "none", "码填不进输入框"
    D.click(*PANEL["提交"])
    if D.wait(lambda a: not input_open(a) and D.dlg(a), 8) is None:
        D.save("cdk_noresult")
        return "none", "没出结果框"
    time.sleep(0.3)             # 等文字画完
    a = D.grab()
    D.save("cdk_result", a)
    got = classify(a)
    D.clear_dialogs(quiet=1.5)  # 领到东西会连着弹几个框
    return got


def a_cdk(codes=None) -> bool:
    """兑换还没试过的码，没有就直接返回 True。

    从最新的试起；碰到「已领完」或「过期」，更早的就都不用试了。指定了 codes 就只试这些，每个都试。
    """
    todo = list(codes) if codes else pending()[::-1]
    if not todo:
        D.say("兑换码：没有新码")
        return True
    ok = True
    for code in todo:
        check_stop()
        if not open_input():
            return False
        status, msg = submit(code)
        D.say(f"兑换码 {code}：{status} {msg}")
        if status == "none":
            ok = False
            break
        _record(code, status, msg)
        if not codes and status == "bad" and msg in RESULT["更早的不用再试"]:
            older = _record_older(code, msg)
            D.say(f"兑换码：更早的 {len(older)} 个不用再试")
            break
    if input_open(D.grab()):
        D.click(*PANEL["关闭"])
        D.wait(lambda a: not input_open(a), 3)
    return ok


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["look"]:
        todo = pending()
        print(f"{instance()} 还有 {len(todo)} 个没试：{'、'.join(todo) or '无'}")
        return 0
    if len(argv) > 1 and argv[0] == "add":
        print("新加：", "、".join(add_codes(argv[1:])) or "无")
        return 0
    if argv[:1] != ["run"]:
        print("用法：python -m pilot.modes.cdk look | run [码 …] | add 码 …")
        return 2
    try:
        return 0 if a_cdk(argv[1:] or None) else 1
    except Stopped as e:
        D.say("有停止文件，停：", e)
        return 1


if __name__ == "__main__":
    D.run_main("cdk")

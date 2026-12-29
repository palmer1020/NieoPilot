"""元神赋形和孵化的计时。到点了，就在模式刷新登录、设好跟随之后顺带回基地做。只给大号用。

命令行：python -m pilot.modes.timers look            只看记录，不碰游戏
        python -m pilot.modes.timers run [--no-breed] 到点的现在就做；--no-breed 不花赛尔豆出蛋

记录在 logs/timers_<号>.json：
  hatch_start / hatch_claim    开始孵化 / 领取的时刻
  ys_start / ys_claim          开始赋形 / 领取的时刻
  ys_week / ys_n / ys_dur      哪个尼尔周、这周开始过几次、这次多长
  ys_pink / ys_pink_pending    吸满能可以放的粉珠 / 还没吸满的粉珠
  fail_ys / fail_hatch         连续几次没做成；做成就清零
  hatch_check                  设成 true：下次不管时间，先看一眼孵蛋器

时长：孵化固定 20 小时。元神每个尼尔周第一次 0.5 小时，之后每次多 1.5 小时，最多 11 小时，周一 06:00 重置。
周末尾：元神现在开始的话，要到下周一 06:30 以后才完成，就先不开始（新的一周只要 0.5 小时）。
到点就做，20–24 点的尼奥时段也一样。
"""
import datetime as dt
import os
import sys
import time

from pilot.base.clock import BEIJING, last_six_am
from pilot.base.config import ROOT
from pilot.base.stop import Stopped, instance
from pilot.modes import shared as D
from pilot.modes.monthly import read_json, write_json

HATCH_S = 20 * 3600
YS_FIRST, YS_STEP, YS_MAX = 0.5 * 3600, 1.5 * 3600, 11 * 3600
WEEK_S = 7 * 86400
WEEK_TAIL = 30 * 60
NO_TRIGGER_HOURS = range(8, 12)     # 等稀有时，北京这几个钟头不为它专门刷新
FAIL_MAX = 3                        # 连续没做成几次后，不再专门刷新，只在模式自己刷新时顺带试
KEYS = {"元神": "ys", "孵化": "hatch"}   # 顺序就是做的顺序：先元神再孵化

OFF = False                         # 设成 True 就完全不做


# ---------- 记录 ----------

def _path() -> str:
    return os.path.join(ROOT, "logs", f"timers_{instance()}.json")


def load() -> dict:
    return read_json(_path())


def save(d: dict) -> None:
    write_json(_path(), d)


def bj(t=None) -> str:
    """北京时间，给人看。"""
    return dt.datetime.fromtimestamp(time.time() if t is None else t, BEIJING).strftime("%m-%d %H:%M")


def stamp(key: str, **extra) -> None:
    """记下现在做了 key 这件事，并清掉这一类的连续失败次数。"""
    d = load()
    now = time.time()
    d[key] = now
    d[key + "_bj"] = bj(now)
    d.update(extra)
    kind = key.split("_")[0]
    if kind in KEYS.values():
        for k in (f"fail_{kind}", f"fail_{kind}_why", f"fail_{kind}_t"):
            d.pop(k, None)
    if key == "ys_start":
        d["ys_due_bj"] = bj(now + d.get("ys_dur", YS_MAX))
    elif key == "hatch_start":
        d["hatch_due_bj"] = bj(now + HATCH_S)
    save(d)


def note_fail(key: str, why: str, say=print) -> None:
    """key（ys / hatch）没做成，连续失败加一。仍算到点，下个检查点再试。"""
    d = load()
    n = int(d.get(f"fail_{key}", 0)) + 1
    d.update({f"fail_{key}": n, f"fail_{key}_why": why, f"fail_{key}_t": time.time()})
    save(d)
    say(f"[计时] {key}：{why}（连续第 {n} 次），下个检查点再试" + ("；不再为它专门刷新" if n >= FAIL_MAX else ""))


# ---------- 粉珠计数 ----------

def _bump(field: str, n: int, why: str) -> int:
    d = load()
    d[field] = max(0, int(d.get(field, 0)) + n)
    d["ys_pink_log"] = (d.get("ys_pink_log", []) + [f"{bj()} {field} {n:+d} {why}".strip()])[-20:]
    save(d)
    return d[field]


def pink_count() -> int:
    """已经吸满能、等着放进转化仪的粉珠有几颗。"""
    return int(load().get("ys_pink", 0))


def pink_add(n: int = 1, why: str = "") -> int:
    return _bump("ys_pink", n, why)


def pink_set(n: int, why: str = "") -> int:
    return pink_add(n - pink_count(), why)


def pink_pending() -> int:
    """融合刚出、还没吸满能的粉珠有几颗。吸满一颗：这里减一，pink_add(1)。"""
    return int(load().get("ys_pink_pending", 0))


def pink_pending_add(n: int = 1, why: str = "") -> int:
    return _bump("ys_pink_pending", n, why)


# ---------- 到点没有 ----------

def _beijing(t=None) -> dt.datetime:
    return dt.datetime.fromtimestamp(time.time() if t is None else t, BEIJING)


def nier_day_start(t=None) -> float:
    """t 所在尼尔日的开始（北京 06:00）。"""
    return last_six_am(_beijing(t)).timestamp()


def week_start(t=None) -> float:
    """t 所在尼尔周的开始（北京周一 06:00）。"""
    day = last_six_am(_beijing(t))
    return (day - dt.timedelta(days=day.weekday())).timestamp()


def ys_duration(n: int) -> float:
    """本周第 n 次（从 0 数）赋形要多少秒。"""
    return min(YS_FIRST + YS_STEP * n, YS_MAX)


def ys_n(d=None, t=None) -> int:
    """本周已经开始过几次。"""
    d = load() if d is None else d
    return int(d.get("ys_n", 0)) if d.get("ys_week") == week_start(t) else 0


def ys_can_start(d=None, now=None) -> bool:
    """现在开始赋形划不划算：下周一 06:30 以后才完成的不开始。"""
    now = time.time() if now is None else now
    return now + ys_duration(ys_n(d, now)) <= week_start(now) + WEEK_S + WEEK_TAIL


def ys_started() -> None:
    """刚开始了一次赋形：次数加一，记下这次多长。"""
    d, now = load(), time.time()
    n = ys_n(d, now)
    stamp("ys_start", ys_week=week_start(now), ys_n=n + 1, ys_dur=ys_duration(n))


def ys_due(d=None, now=None) -> bool:
    """正在赋形就看完成没有；空着就看能不能开始。"""
    d = load() if d is None else d
    now = time.time() if now is None else now
    start = d.get("ys_start")
    if start is not None and d.get("ys_claim", 0) < start:
        return now >= start + d.get("ys_dur", YS_MAX)
    return ys_can_start(d, now)


def hatch_due(d=None, now=None) -> bool:
    """孵满 20 小时，或者没记过、领完还没开始下一个。"""
    d = load() if d is None else d
    now = time.time() if now is None else now
    start = d.get("hatch_start")
    if d.get("hatch_check") or start is None or d.get("hatch_claim", 0) >= start:
        return True
    return now >= start + HATCH_S


def due(now=None) -> list:
    """到点的项目，按该做的顺序。"""
    if OFF or instance() != "main":
        return []
    d = load()
    return [name for name, f in (("元神", ys_due), ("孵化", hatch_due)) if f(d, now)]


def trigger_now(now=None) -> list:
    """等稀有时用：值得为哪些项目专门刷新一次。08–12 点不刷，连续失败 3 次的不刷。"""
    if _beijing(now).hour in NO_TRIGGER_HOURS:
        return []
    d = load()
    return [name for name in due(now) if int(d.get(f"fail_{KEYS[name]}", 0)) < FAIL_MAX]


# ---------- 做 ----------

def _hatch(say, breed) -> bool:
    """孵化前切背包二（出蛋的两只在里面），不管成不成都切回背包一。"""
    from pilot.modes import base_home

    if D.prep_pets(bag=2):
        ok = bool(base_home.a_hatch(breed=breed))
    else:
        say("[计时] 切不到背包二，这次不孵化")
        ok = False
    if not D.prep_pets(bag=1, lead="斯特尔", follow="鱼龙王"):
        say("[计时] 切不回背包一")
        ok = False
    return ok


def run_if_due(say=None, breed=None) -> bool:
    """到点就回基地做，做完由调用方接着原来的模式。没到点直接返回 True。

    要在刷新登录、设好鱼龙王跟随之后调用（NoNo 这时留在基地）。breed=False：不花赛尔豆出蛋。
    """
    from pilot.modes import base_home

    say = say or D.say
    todo = due()
    if not todo:
        return True
    t0 = time.time()
    say(f"[计时] 到点：{'、'.join(todo)}（{bj()}），回基地")
    ok = bool(base_home.a_base())
    if ok:
        if "元神" in todo:
            ok = bool(base_home.a_yuanshen(refresh=False))
        if "孵化" in todo:
            # 复形可能把人带到别的图；没回到基地就别去点孵蛋器
            ok = bool(base_home.a_base()) and _hatch(say, breed) and ok
    else:
        say("[计时] 回基地失败，这次跳过")
    still = [name for name in due() if name in todo]
    for name in still:
        if load().get(f"fail_{KEYS[name]}_t", 0) < t0:
            note_fail(KEYS[name], "这次没做成", say)
    say(f"[计时] 做完 {'、'.join(todo)}：{'成功' if ok else '有失败，看截图'}")
    return ok


def look(say=print) -> None:
    """只看记录，不碰游戏。"""
    d = load()
    n = ys_n(d)
    say(f"现在 {bj()}（北京）  号：{instance()}  到点：{'、'.join(due()) or '无'}")
    say(f"元神：本周开始过 {n} 次；上次开始 {d.get('ys_start_bj', '没记过')}，到点 {d.get('ys_due_bj', '-')}，"
        f"领取 {d.get('ys_claim_bj', '-')}；下一次要 {ys_duration(n) / 3600:g} 小时，"
        f"{'现在可以开始' if ys_can_start(d) else '等周一 06:00 再开始'}")
    say(f"孵化：上次开始 {d.get('hatch_start_bj', '没记过')}，到点 {d.get('hatch_due_bj', '-')}，"
        f"领取 {d.get('hatch_claim_bj', '-')}；最近一天出蛋 {d.get('breed_n', 0)} 次（{d.get('breed_day', '-')}）")
    say(f"粉珠：可以放 {pink_count()} 颗，没吸满 {pink_pending()} 颗")
    for name, k in KEYS.items():
        if d.get(f"fail_{k}"):
            say(f"{name} 连续 {d[f'fail_{k}']} 次没做成：{d.get(f'fail_{k}_why')}")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    words = [a for a in argv if not a.startswith("--")]
    if words == ["look"]:
        look()
        return 0
    if words != ["run"]:
        print("用法：python -m pilot.modes.timers look | run [--no-breed]")
        return 2
    try:
        return 0 if run_if_due(breed=False if "--no-breed" in argv else None) else 1
    except Stopped as e:
        D.say("有停止文件，停：", e)
        return 1


if __name__ == "__main__":
    D.run_main("timers")

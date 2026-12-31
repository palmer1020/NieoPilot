"""扭蛋：瞭望露台开扭蛋机，10 连扭到牌用完；以及「放生 → 买牌 → 扭蛋 → 放暗影系」整条链和收成记录。

命令行：python -m pilot.modes.gacha look            只开面板看状态和剩余牌数，不扭
       python -m pilot.modes.gacha pull <最多下数>   一下 = 10 张牌
       python -m pilot.modes.gacha chain <买几张>    整条链；0 = 不买。NIEO_NO_RELEASE=1 时不放生

面板上 10 连旁边是 100 连，绝不能点错：每次点之前都要认出两个按钮都在原位。
"""
import json
import os
import statistics
import sys
import time
from collections import deque

import numpy as np

from pilot.base.config import DATA_DIR, ROOT
from pilot.base.stop import Stopped, check_stop, instance
from pilot.modes import shared as D

with open(os.path.join(DATA_DIR, "gacha.json"), encoding="utf-8") as _f:
    G = json.load(_f)

LOG_DIR = os.path.join(ROOT, "logs")
SKIP_BUY_ONCE = os.path.join(LOG_DIR, "skip_buy_once.flag")     # 有这个文件：下一次不买牌，用一次就删
DEFAULT_PULLS = G["默认最多下数"]
FLAG_TRIES = 3

# 最近一次开面板：牌数；最近一次扭：下数和停下的原因
LAST = {"cards": None, "done": 0, "reason": None}


# ---------- 看画面 ----------

def is_on(a, key: str) -> bool:
    """gacha.json 里这块区域的平均颜色对得上。"""
    p = G[key]
    x0, y0, x1, y1 = p["box"]
    c = np.asarray(a)[y0:y1, x0:x1].reshape(-1, 3).astype(float).mean(0)
    return float(np.linalg.norm(c - p["rgb"])) <= p["tol"]


def panel_open(a) -> bool:
    return is_on(a, "百连")


def ten_ready(a) -> bool:
    """10 连按钮在，还没选上。"""
    return panel_open(a) and is_on(a, "十连没选")


def ten_selected(a) -> bool:
    return panel_open(a) and is_on(a, "十连选中")


def result_open(a) -> bool:
    """一下扭完的结果框。"""
    return is_on(a, "结果框")


def handle_ready(a) -> bool:
    return panel_open(a) and is_on(a, "把手可扭")


def read_cards():
    """剩余扭蛋牌数；连续两次读到一样才算，读不稳返回 None。"""
    from pilot.modes.box_items import read_digits

    last = None
    for _ in range(8):
        check_stop("读牌数")
        n = read_digits(D.grab(), tuple(G["牌数"]))
        if n is not None and n == last:
            return n
        last = n
        time.sleep(0.4)
    D.save("gacha_cards_unread")
    return None


# ---------- 开面板 ----------

def _select_ten() -> bool:
    """选上 10 连。面板刚出来时头一下常没反应，最多点 6 次。"""
    for _ in range(6):
        check_stop("选 10 连")
        a = D.grab()
        if ten_selected(a):
            return True
        if not ten_ready(a):
            time.sleep(0.5)
            continue
        D.click(*G["十连"])
        if D.wait(ten_selected, 1.5) is not None:
            return True
    D.save("gacha_ten_unselected")
    D.say("10 连没选上")
    return False


def clear_results(to: float = 6.0) -> bool:
    """关掉结果框和获得精灵框，直到把手能扭。"""
    end = time.time() + to
    while time.time() < end:
        check_stop("清扭蛋结果")
        a = D.grab()
        if handle_ready(a):
            return True
        if is_on(a, "精灵框"):
            D.click(*G["精灵确认"])
            time.sleep(0.4)
        elif result_open(a):
            D.click(*G["结果确认"])
            D.wait(lambda s: not result_open(s), 0.8)
        else:
            time.sleep(0.1)
    return handle_ready(D.grab())


def close_panel() -> None:
    D.click(*G["关闭"])
    time.sleep(0.8)


def open_panel(skip_refresh: bool = False, look: bool = False) -> str:
    """刷新 → 瞭望露台 → 开扭蛋机 → 选 10 连。返回 ok / fail / no_cards（牌不到 10 张）。

    skip_refresh：刚刷新过就不再刷。look：面板开了就算成，不选 10 连。
    """
    LAST["cards"] = None
    if not skip_refresh and not D.reconnect():
        return "fail"
    if D.last_map() != G["地图"] and not D.goto_planet("新地图.瞭望露台", G["地图"]):
        return "fail"
    if D.wait(lambda a: is_on(a, "招牌") or panel_open(a), 8) is None:
        D.save("gacha_no_sign")
        return "fail"
    # 人要走过去才开面板，头一下常被吞，所以每 2 秒补点。同一次登录第二次开不写日志，所以画面也看
    r, end = D.reader(), time.time() + 20
    while not panel_open(D.grab()):
        check_stop("开扭蛋机")
        if time.time() > end:
            D.save("gacha_no_panel")
            D.say("20 秒没开出扭蛋面板")
            return "fail"
        D.click(*G["扭蛋机"])
        if r.wait(lambda line: G["面板日志"] in line, 2.0):
            D.wait(panel_open, 8)
            break
    if look:
        return "ok" if D.wait(panel_open, 8) is not None else "fail"
    if D.wait(lambda a: ten_ready(a) or ten_selected(a), 8) is None:
        D.save("gacha_panel_unknown")
        D.say("扭蛋面板和认识的不一样，不点")
        return "fail"
    LAST["cards"] = cards = read_cards()
    if cards is not None and cards < 10:
        return "no_cards"
    return "ok" if _select_ten() else "fail"


# ---------- 扭 ----------

def _pull_once() -> int:
    """点把手并等结果框，最多点 2 次。返回点了几次；没出结果返回 0。"""
    for n in (1, 2):
        D.click(*G["把手"])
        if D.wait(lambda a: result_open(a) or is_on(a, "精灵框"), 4) is not None:
            return n
    return 0


def pull_until_done(f, done: int, round_no: int, max_pulls: int) -> tuple:
    """面板开着、10 连选着时一直扭。返回 (累计下数, 原因)。

    max 到上限；end 牌不到 10 张；slow 变慢了该刷新；recheck 画面不对或牌数读不出，要刷新再看；unselected 10 连选不上。
    """
    recent = deque(maxlen=G["看几下"])
    left = None if LAST["cards"] is None else LAST["cards"] // 10
    t_prev = None
    while True:
        check_stop("扭蛋")
        if done >= max_pulls:
            clear_results()
            return done, "max"
        t0 = time.time()
        if not clear_results():
            D.save("gacha_not_clear")
            return done, "recheck"
        if left is not None and left <= 0:
            cards = read_cards()
            if cards is None:
                return done, "recheck"
            if cards < 10:
                return done, "end"
            left = cards // 10
        if not ten_selected(D.grab()) and not _select_ten():
            return done, "unselected"
        ready = time.time() - t0
        clicks = _pull_once()
        if not clicks:
            cards = read_cards()
            D.save("gacha_no_result")
            return done, "end" if cards is not None and cards < 10 else "recheck"
        done += 1
        left = None if left is None else left - 1
        now = time.time()
        gap = 0.0 if t_prev is None else now - t_prev
        t_prev = now
        f.write(f"{done},{time.strftime('%H:%M:%S')},{gap:.3f},{ready:.3f},{clicks},{round_no}\n")
        f.flush()
        if gap:
            recent.append(gap)
        if len(recent) == recent.maxlen and statistics.median(recent) > G["变慢秒数"]:
            D.say(f"最近 {len(recent)} 下中位数 {statistics.median(recent):.2f} 秒，刷新")
            return done, "slow"
        if done % 50 == 0:
            D.say(f"已扭 {done} 下（第 {round_no} 轮）")


def run(max_pulls: int = DEFAULT_PULLS, skip_first_refresh: bool = False) -> bool:
    """扭到牌用完或到上限；变慢或画面不对就刷新接着扭。扭了至少一下、而且是正常停下的才返回 True。"""
    folder = os.path.join(LOG_DIR, "gacha")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{time.strftime('%Y%m%d_%H%M%S')}_{instance()}.csv")
    done, reason, stuck, t0 = 0, "rounds", 0, time.time()
    LAST.update(done=0, reason=None)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        f.write("pull,time,interval_s,wait_ready_s,clicks,round\n")
        for round_no in range(1, G["最多轮数"] + 1):
            check_stop("扭蛋")
            state = open_panel(skip_refresh=skip_first_refresh and round_no == 1)
            if state != "ok":
                reason = "end" if state == "no_cards" else "open_failed"
                break
            before = done
            done, reason = pull_until_done(f, done, round_no, max_pulls)
            LAST["done"] = done
            if reason not in ("slow", "recheck"):
                break
            stuck = 0 if done > before else stuck + 1
            if stuck >= 2:          # 刷新了两次还是一下都扭不动，别再刷了
                reason = "stuck"
                break
    if reason in ("end", "max"):
        close_panel()
    LAST.update(done=done, reason=reason)
    D.say(f"扭蛋停下（{reason}）：{done} 下，用时 {time.time() - t0:.0f} 秒")
    return done > 0 and reason in ("end", "max")


def look() -> dict:
    """只开面板，报 10 连状态和剩余牌数，再关掉。不扭。"""
    out = {"面板": open_panel(look=True) == "ok"}
    if out["面板"]:
        D.wait(lambda a: ten_ready(a) or ten_selected(a), 8)
        a = D.grab()
        out.update({"10连": "选中" if ten_selected(a) else "没选" if ten_ready(a) else "不认识", "牌": read_cards()})
        D.save("gacha_look", a)
        close_panel()
    D.say(f"扭蛋只看：{out}")
    return out


# ---------- 放生 → 买牌 → 扭蛋 ----------

def _file(name: str) -> str:
    """logs/ 下的文件；小号另存一份。"""
    base, ext = os.path.splitext(name)
    inst = instance()
    return os.path.join(LOG_DIR, name if inst == "main" else f"{base}_{inst}{ext}")


def _gacha_record(step: str, **kw) -> None:
    """往 logs/gacha_records.jsonl 加一行收成记录。"""
    os.makedirs(LOG_DIR, exist_ok=True)
    row = {"t": time.strftime("%m-%d %H:%M:%S"), "step": step, **kw}
    with open(_file("gacha_records.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def _minus(a, b):
    """a - b；有一个没读到就是 None。"""
    return None if a is None or b is None else a - b


def _look_box() -> dict:
    """储存箱赛尔豆数和胶囊页截图。读不出不影响扭蛋，记 None。"""
    from pilot.modes import dailies

    beans, shot = dailies.read_box_beans()
    found, page = dailies.scan_invincible_capsule()
    return {"豆": beans, "截图": [shot, page], "无敌胶囊": found}


def _count_nier():
    """超能系里闪光尼尔有几只（灰色毛球）。"""
    from pilot.modes import release

    n = release.count_color("超能系", "灰")
    D.close_storage()
    return n


def _clear_flag(ok: bool) -> None:
    """扭完就删掉「该扭蛋了」的标记。没扭成先留着，野外模式会再来；连着 3 次没成也删，免得一直来回跑。"""
    path = _file("gacha_flag.json")
    if not os.path.exists(path):
        return
    try:
        with open(path, encoding="utf-8") as f:
            mark = json.load(f)
    except (OSError, ValueError):
        mark = {}
    mark["没成"] = mark.get("没成", 0) + 1
    if ok or mark["没成"] >= FLAG_TRIES:
        os.remove(path)
        if not ok:
            D.save("gacha_give_up")
            D.say(f"扭蛋连着 {FLAG_TRIES} 次没成，先不扭了")
        return
    with open(path, "w", encoding="utf-8") as f:
        json.dump(mark, f, ensure_ascii=False)


def release_buy_gacha(**kw) -> dict:
    """放生 → 买牌 → 扭蛋一整条，做完处理「该扭蛋了」的标记。参数见 _chain。"""
    done = False
    try:
        out = _chain(**kw)
        done = bool(out["扭蛋"])
        return out
    except Stopped:
        done = None         # 人要求停的，标记不动
        raise
    finally:
        if done is not None:
            _clear_flag(done)


def _chain(buy=None, target=None, release=None, max_pulls: int = DEFAULT_PULLS,
                      absorber=None) -> dict:
    """刷新 → 记数 → 放生（暗影系除外）→ 买牌 → 扭蛋 → 放暗影系 → 记数。

    buy：None = 看一次性标记文件；True / False 强制。target：买几张，None = 买得起的一半，最多 5000。
    release=False 或 NIEO_NO_RELEASE=1：两次放生都跳过，其余照做。absorber：最后把扭出来的能量吸收器用掉，None = 大号用、别的号不用。
    """
    from pilot.modes import release as R
    from pilot.modes import weekly as W

    off = R.release_off(release)
    if buy is None:
        buy = not os.path.exists(SKIP_BUY_ONCE)
        if not buy:
            os.remove(SKIP_BUY_ONCE)
            D.say("按一次性标记，这次不买扭蛋牌")
    out = {"放生": "跳过", "买牌": 0, "扭蛋": False, "暗影系放生": "跳过"}
    if not D.mode_start():
        return {**out, "停下": "进不了游戏"}

    box0 = _look_box()
    if not off:
        out["放生"] = R.run_all(dry=False, refresh=False, cats=[c for c in R.PLAN if c != "暗影系"])
        if R.LAST["problem"]:
            return {**out, "停下": f"放生停下：{R.LAST['problem']}"}
    box1 = _look_box()
    nier0 = _count_nier()
    mx = W.lab_read_beans() if buy else None
    if buy:
        want = target if target is not None else min((mx or 0) // 2, W.CARD_CAP)
        out["买牌"] = W.lab_buy_cards(want) if want > 0 else 0
    _gacha_record("扭蛋前", **{
        "闪光尼尔": nier0, "买牌": out["买牌"], "最大可买": mx, "赛尔豆约": mx and mx * W.CARD_PRICE,
        "储存箱_放生前": box0["豆"], "储存箱_放生后": box1["豆"], "放生得豆": _minus(box1["豆"], box0["豆"]),
        "放生": out["放生"], "截图": box0["截图"] + box1["截图"]})

    out["扭蛋"] = run(max_pulls=max_pulls, skip_first_refresh=True)
    out["下数"], out["原因"] = LAST["done"], LAST["reason"]
    if not out["扭蛋"]:
        D.say(f"扭蛋没正常扭完：{LAST['reason']}")
    if not D.mode_start():
        _gacha_record("扭蛋后", 下数=out["下数"], 原因=out["原因"], 停下="扭完刷新失败")
        return {**out, "停下": "扭完刷新失败"}
    nier1 = _count_nier()
    box2 = _look_box()
    if not off:
        # 扭出来的暗影系放掉换豆，算进扭蛋收入
        R.LAST["problem"] = None
        out["暗影系放生"] = R.run_cat("暗影系", dry=False)
        D.close_storage()
    box3 = _look_box()
    _gacha_record("扭蛋后", **{
        "下数": out["下数"], "原因": out["原因"], "闪光尼尔": nier1, "闪光尼尔增加": _minus(nier1, nier0),
        "暗影系放生": out["暗影系放生"], "储存箱_扭蛋后": box2["豆"], "储存箱_最后": box3["豆"],
        "扭出豆": _minus(box2["豆"], box1["豆"]), "暗影系得豆": _minus(box3["豆"], box2["豆"]),
        "无敌胶囊": box3["无敌胶囊"], "截图": box2["截图"] + box3["截图"]})
    if out["扭蛋"]:
        # 胶囊数量要有人看图补数；「该扭蛋了」的标记用完删掉
        open(_file("capsule_count_pending.flag"), "w").close()
    if absorber if absorber is not None else instance() == "main":
        from pilot.modes import box_items

        out["能量吸收器"] = box_items.use_all("能量吸收器")      # 缺图标模板时一下也不点，只报出来
    D.say(f"放生→买牌→扭蛋：{out}")
    return out


def main(argv=None) -> int:
    """退出码：0 = 成，1 = 没做成，2 = 命令写错。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if argv == ["look"]:
            out = look()
            return 0 if out["面板"] and out["牌"] is not None and out["10连"] != "不认识" else 1
        if len(argv) == 2 and argv[1].isdigit():
            n = int(argv[1])
            if argv[0] == "pull" and n > 0:
                return 0 if run(max_pulls=n) else 1
            if argv[0] == "chain":
                return 0 if release_buy_gacha(buy=n > 0, target=n)["扭蛋"] else 1
    except Stopped as e:
        D.say(f"已停下：{e}")
        return 1
    D.say("用法：python -m pilot.modes.gacha look | pull <最多下数> | chain <买几张，0 不买>")
    return 2


if __name__ == "__main__":
    D.run_main("gacha")

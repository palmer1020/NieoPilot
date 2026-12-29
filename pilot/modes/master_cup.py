"""大师杯：每周按计划把每个系赢够场数。1v1，背包二诺姆首发。

命令行：python -m pilot.modes.master_cup week [秒数]
退出码：0 = 本周打满，1 = 没打满但赢了几场，2 = 一场没赢。胜场记在 logs 里，下次接着打。
"""
import datetime as dt
import json
import os
import sys
import time

from pilot.base.clock import BEIJING, beijing_now, nier_day
from pilot.base.config import DATA_DIR, ROOT
from pilot.base.stop import Stopped, check_stop, instance, soft_stop_requested
from pilot.modes import lanlan
from pilot.modes import shared as D
from pilot.see.battle_view import enemy_hp

PLAN_FILE = os.path.join(DATA_DIR, "master_cup_plan.json")
LOG_DIR = os.path.join(ROOT, "logs")

TYPES = ["水系", "火系", "草系", "电系", "战斗系", "飞行系", "机械系", "地面系", "冰系"]
CUP_MAP = 111
TO_CUP = (288, 473)             # 108 里去 111 的入口
NOMU_COLOR = "黄"               # 对方也是诺姆就逃跑
HP_LINE = 4 / 9                 # 对方低于这条线用技能 1，否则技能 4
ESCAPE_AFTER_ROUND = 5
WEEK_S = 7200


# ---------- 计划和记录 ----------

def _file(name: str) -> str:
    """logs 里的记录。小号另存一份，免得测试算进大号的胜场。"""
    inst = instance()
    base, ext = os.path.splitext(name)
    return os.path.join(LOG_DIR, name if inst == "main" else f"{base}_{inst}{ext}")


def _read(name: str) -> dict:
    try:
        with open(_file(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _write(name: str, data: dict) -> None:
    os.makedirs(LOG_DIR, exist_ok=True)
    path = _file(name)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def week_start(now=None) -> dt.date:
    """本周的周一；一周从北京周一 06:00 开始。"""
    day = nier_day(now)
    return day - dt.timedelta(days=day.weekday())


def week_plan(ws=None) -> dict:
    """这一周每个系要赢几场；没有计划是空的。"""
    ws = ws or week_start()
    with open(PLAN_FILE, encoding="utf-8") as f:
        p = json.load(f)
    if ws.isoformat() in p["weeks"]:
        return dict(p["weeks"][ws.isoformat()])
    since = (ws - dt.date.fromisoformat(p["cycle_start"])).days
    return dict(p["cycle"][since // 7 % len(p["cycle"])]) if since >= 0 else {}


def wins(ws=None) -> dict:
    """这一周每个系已经赢了几场。"""
    return _read("master_cup_wins.json").get((ws or week_start()).isoformat(), {})


def add_win(t: str, ws=None) -> None:
    """记一场胜利。ws = 开打时那一周，跨周一 06:00 的那场不会记错周。"""
    data = _read("master_cup_wins.json")
    week = data.setdefault((ws or week_start()).isoformat(), {})
    week[t] = week.get(t, 0) + 1
    _write("master_cup_wins.json", data)
    D.say(f"大师杯胜利 +1：{t} 这周 {week[t]} 场")


def remaining() -> dict:
    """本周还差哪些系、各几场，按固定顺序。"""
    p, w = week_plan(), wins()
    return {t: p[t] - w.get(t, 0) for t in TYPES if p.get(t, 0) > w.get(t, 0)}


def _pending(t, ws=None) -> None:
    """记下正在打的系；程序中途被停，下次能补记胜利。"""
    _write("master_cup_pending.json", {"type": t, "week": (ws or week_start()).isoformat()})


def catch_up_win() -> None:
    """上次停在结算框上没记：现在屏幕上还是胜利框才补记，看不出结果就不记。"""
    p = _read("master_cup_pending.json")
    if not p.get("type") or p.get("week") != week_start().isoformat():
        return
    if lanlan.result_probe(D.grab()) == "win":
        D.say(f"上次 {p['type']} 那场停在胜利框上 → 补记")
        add_win(p["type"])
        D.click(*lanlan.XY["结算确认"])
        D.clear_dialogs(quiet=1.0)
    else:
        D.say(f"上次 {p['type']} 那场看不出结果 → 不补记")
    _pending(None)


# ---------- 打法 ----------

def fighter_class():
    """大师杯打法类；对战代码到用时才引用。"""
    WF = D.WF

    class Cup(lanlan.fighter_class()):
        def fight(self, test_escape: bool = False, timeout: float = 300) -> str:
            """返回 "win" / "lose" / "escape" / "timeout" / "unknown"（没看到结算框）。"""
            self._pending_map, self._esc = None, False
            st = {"nomu": None}

            def on_dead(a):
                return True         # 1v1，没有别的可切，等结算

            def on_round(rnd):
                if st["nomu"] is None:
                    c, _ = WF.enemy_color_stable(self.grab, 2.0)
                    st["nomu"] = None if c is None else c == NOMU_COLOR
                if test_escape or st["nomu"]:
                    return self.flee("测试" if test_escape else "对方是诺姆")
                if rnd > ESCAPE_AFTER_ROUND:
                    return self.flee(f"打了 {ESCAPE_AFTER_ROUND} 回合还没结束")
                hp = enemy_hp(self.grab())
                n = 1 if hp < HP_LINE else 4
                self.emit(f"回合{rnd} 对方血量 {hp:.2f} → 技能{n}")
                return self.cast(n)[0]

            m = self.battle_loop(WF.enemy_color(self.grab()), on_dead, on_round, max_s=timeout)
            if m is None or isinstance(m, str):
                return "timeout"
            return "escape" if self._esc else self.settle() or "unknown"

    return Cup


# ---------- 走路、开打 ----------

def goto_cup_map() -> bool:
    if D.last_map() == CUP_MAP:
        return True
    if D.last_map() != 108 and not D.goto_home(108):
        D.save("cup_no108")
        return False
    return bool(D.goto_click(*TO_CUP, CUP_MAP))


def open_type(t: str):
    """蓝圈 → 系 → 开始，直到进战斗。返回 True / False（进不去）/ "unfit"（背包里的精灵不能出战）。

    连着两次点开始都弹单按钮提示框，就当成精灵不满足要求，不再点。
    """
    box = 0
    for k in range(6):
        check_stop("大师杯进战斗")
        for name in ("1", t):
            D.ck(f"大师杯.{name}")
            time.sleep(0.8)
        D.ck("大师杯.开始")
        a = D.wait(lambda a: D.in_battle_panel(a) or D.dialog_kind(a) == "one", 6)
        if a is not None and D.in_battle_panel(a):
            return True
        D.save(f"cup_enter_fail{k}", D.grab() if a is None else a)
        box = box + 1 if a is not None else 0
        D.clear_dialogs(quiet=0.8)
        if box >= 2:
            D.say("点开始一直弹提示框 → 背包二的精灵不满足出战要求")
            return "unfit"
    return False


def follow_only() -> bool:
    """只设鱼龙王跟随（背包一）。"""
    return bool(D.prep_pets(bag=1, follow="鱼龙王"))


def ready_to_fight() -> bool:
    """到 111，背包二诺姆首发。"""
    return goto_cup_map() and bool(D.prep_pets(bag=2, lead="诺姆"))


def recover(why: str) -> bool:
    """断线、卡住或过了 06:00：截图 → 重新登录 → 回 111 接着打。"""
    D.save(f"cup_break_{why}")
    D.say(f"大师杯中断（{why}）→ 重新登录接着打")
    return bool(D.reconnect()) and ready_to_fight()


def run(test_escape: bool = False, max_battles=None, max_recover: int = 5, max_s: float = WEEK_S) -> bool:
    """按本周剩余场数打。打满、到场数上限、到时间、软停都返回 True；进不去或恢复失败返回 False。"""
    end = time.time() + max_s
    catch_up_win()
    D.say(f"大师杯：{week_start()} 这周已胜 {wins()}，还差 {remaining()}")
    if not remaining():
        return True
    if not (follow_only() and ready_to_fight()) and not recover("开局"):
        return False
    n = rec = restarts = 0
    while remaining() and (max_battles is None or n < max_battles):
        check_stop("大师杯")
        if soft_stop_requested() or time.time() > end:
            D.say("大师杯：到时间或要求停，不再开下一场")
            break
        if D.nier_restart_due():
            restarts += 1
            if restarts > 3 or not recover("过了6点"):
                return False
            continue                    # 跨周一时要重新看还差哪些
        t, ws = next(iter(remaining())), week_start()
        problem = None
        entered = open_type(t)
        if entered == "unfit":
            return False
        if not entered:
            problem = "进不了战斗"
        else:
            _pending(t, ws)
            res = lanlan.new_fight(fighter_class()).fight(test_escape)
            n += 1
            D.say(f"大师杯第 {n} 场 {t}：{res}")
            if res == "win":
                add_win(t, ws)
            _pending(None)
            if res in ("timeout", "unknown"):
                problem = f"战斗{res}"
            else:
                D.map_ready()
                if not goto_cup_map():
                    problem = "回不到111"
        if problem:
            rec += 1
            if rec > max_recover or not recover(problem):
                return False
    D.say(f"大师杯停：这周已胜 {wins()}，还差 {remaining()}")
    return True


def week_session(max_s: float = WEEK_S) -> dict:
    """打一段时间，最后切回背包一并让鱼龙王跟随。返回 {"won": 这次赢了几场, "left": 这周还差几场}。"""
    ws = week_start()
    before = sum(wins(ws).values())
    ok = run(max_s=max_s)
    out = {"won": sum(wins(ws).values()) - before, "left": sum(remaining().values())}
    if not follow_only():
        D.save("cup_follow_fail")
    line = {"time": beijing_now().astimezone(BEIJING).isoformat(timespec="seconds"), "week": ws.isoformat(),
            "ok": ok, **out}
    os.makedirs(LOG_DIR, exist_ok=True)
    with open(_file("cup_sessions.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    return out


def exit_code(result: dict) -> int:
    if result["left"] == 0:
        return 0
    return 1 if result["won"] else 2


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] != "week" or (len(argv) > 1 and not argv[1].isdigit()):
        D.say("用法：python -m pilot.modes.master_cup week [秒数]")
        return 2
    before = sum(wins().values())
    try:
        return exit_code(week_session(int(argv[1]) if len(argv) > 1 else WEEK_S))
    except Stopped as e:
        D.say("有停止文件，停：", e)
        return exit_code({"won": sum(wins().values()) - before, "left": sum(remaining().values())})


if __name__ == "__main__":
    D.run_main("master_cup")

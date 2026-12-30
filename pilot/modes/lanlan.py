"""岚岚（山风岚）：108 → 岚岚 → 心游万仞，按星期几的打法打到赢为止。

命令行：python -m pilot.modes.lanlan today | deferred
today = 按今天的打法打；deferred = 周六没打赢时，周日 0–6 点按周日打法补跑。
打法数据在 pilot/data/lanlan.json。这里只给 WildFight.battle_loop 传钩子，没有自己的战斗循环。
"""
import datetime as dt
import json
import os
import sys
import time

import numpy as np

from pilot.base.clock import BEIJING, beijing_now, nier_day
from pilot.base.config import DATA_DIR, ROOT
from pilot.base.stop import Stopped, check_stop, instance
from pilot.modes import dailies
from pilot.modes import shared as D
from pilot.see.battle_view import hp_healthy, own_hp

with open(os.path.join(DATA_DIR, "lanlan.json"), encoding="utf-8") as _f:
    DATA = json.load(_f)

XY = DATA["坐标"]
SEQ_PLANS = DATA["技能串打法"]
FISH_POTIONS = DATA["鱼龙王最多喝药"]
MAX_TRIES = 100
MAX_S = 3 * 3600
MAX_NO_ENTRY = 8        # 连续这么多次没进战斗就不再试

DAY_DONE_DIR = os.path.join(ROOT, "logs", "day_done")


# ---------- 日期 ----------

def lanlan_day(now=None) -> tuple:
    """返回 (尼尔日, 负责的自然日, 现在能不能打)。

    尼尔日 → 自然日：周日、周一 → 周一；周二 → 周二；周三、周四 → 周四；周五、周六 → 周六。
    只有北京自然日正好是那天时才能打。例外：周六的尼尔日在周日 0–6 点还能补跑，这时算周日。
    """
    now = (now or beijing_now()).astimezone(BEIJING)
    nier, today = nier_day(now), now.date()
    if nier.weekday() == 5 and today.weekday() == 6:
        return nier, today, True
    target = nier + dt.timedelta(days={2: 1, 4: 1, 6: 1}.get(nier.weekday(), 0))
    return nier, target, today == target


def lanlan_plan(target: dt.date) -> str:
    """负责的自然日用哪套打法；周日（只在补跑时出现）和周四同一套。"""
    return DATA["星期打法"][str(target.weekday())]


def lanlan_prep_key(now=None):
    """现在要打岚岚的话用哪套背包准备；今天不打或已经赢了返回 None。a_lanlan 和依卢之后的准备共用。"""
    nier, target, today = lanlan_day(now)
    if not today or won(nier):
        return None
    return DATA["准备"].get(lanlan_plan(target), DATA["准备"]["其它"])


def _done_file(day: dt.date) -> str:
    """当天完成记录。小号另存一份，免得小号测试把大号的算成做完。"""
    inst = instance()
    return os.path.join(DAY_DONE_DIR, f"{day}.json" if inst == "main" else f"{day}_{inst}.json")


def day_state(day: dt.date) -> dict:
    try:
        with open(_done_file(day), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def won(day: dt.date) -> bool:
    """这个尼尔日的岚岚赢过没有。"""
    return bool(day_state(day).get("lanlan"))


def mark_day(day: dt.date, **kw) -> None:
    """往这个尼尔日的记录里写几项，其它项不动。排程也用它。"""
    os.makedirs(DAY_DONE_DIR, exist_ok=True)
    path = _done_file(day)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump({**day_state(day), **kw}, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def mark_won(day: dt.date) -> None:
    """赢了马上记下，后面收尾失败也不会重打。"""
    mark_day(day, lanlan=beijing_now().strftime("%Y-%m-%d %H:%M:%S"))


def deferred_lanlan_due(now=None, state=None) -> bool:
    """要不要补跑：北京周日 0–6 点、尼尔日还是周六、这天的岚岚还没赢。"""
    now = (now or beijing_now()).astimezone(BEIJING)
    day = nier_day(now)
    state = day_state(day) if state is None else state
    return now.weekday() == 6 and now.hour < 6 and day.weekday() == 5 and not state.get("lanlan")


# ---------- 看画面 ----------

def victory_box(a) -> bool:
    """「胜」「利」两个字上的点都是纯黄。"""
    for x, y in XY["胜负字"]:
        p = a[y - 1:y + 2, x - 1:x + 2].astype(int)
        if not (np.abs(p - np.array([255, 255, 0])).sum(2) <= 10).any():
            return False
    return True


def result_probe(a):
    """结算框：黄字 "win"，同一位置白字 "lose"，没有结算框 None。"""
    if victory_box(a):
        return "win"
    x, y = XY["胜负字"][0]
    p = a[y - 1:y + 2, x - 1:x + 2].astype(int)
    return "lose" if (p.min(2) >= 245).any() else None


# ---------- 打法 ----------

def three_plan(name: str) -> dict:
    """三只打法：共用设置 + 这一天的不同。"""
    return {**DATA["三只打法"]["共用"], **DATA["三只打法"][name]}


def seq_of(plan: dict, color: str) -> list:
    """某只精灵的整串技能 = 开头 + 循环 × 遍数。"""
    loop = plan.get("循环", {}).get(color)
    return plan["技能"][color] + (loop["串"] * loop["遍数"] if loop else [])


def fighter_class():
    """打法类。对战代码到用时才引用，所以放在函数里建。"""
    WF = D.WF

    class LanLan(WF.WildFight):
        potion = True       # False = 不喝大血药、不用 PP 药

        def settle(self, wait: float = 6.0):
            """等结算框 → 点确认 → 奖励框一个个点掉。返回 "win" / "lose" / None（没等到）。

            「胜利」弹出来时会先闪白，看着像失败，所以连着两次认成一样才算。
            """
            res, last, end = None, None, time.time() + wait
            while time.time() < end and not res:
                check_stop("等结算")
                now = result_probe(self.grab())
                res = now if now == last else None
                last = now
                time.sleep(0 if res else 0.25)
            if res:
                self.emit(f"结算框：{'胜利' if res == 'win' else '失败'}")
                self.click(*XY["结算确认"])
                time.sleep(0.4)
                if result_probe(self.grab()) == res:        # 没点上
                    self.click(*XY["结算确认"])
            quiet, end = time.time(), time.time() + 20
            while time.time() - quiet < 1.5 and time.time() < end:
                check_stop("点奖励框")
                if D.dialog_kind(self.grab()) == "one":
                    self.click(*XY["奖励确认"])
                    quiet = time.time()
                    time.sleep(0.25)
                else:
                    time.sleep(0.08)
            return res

        def cast(self, n) -> tuple:
            """出技能 n，返回 (这回合动了没有, 技能算不算出掉)。skill 返回 "pp" = 只补了 PP，技能没出。"""
            r = self.skill(n)
            return bool(r), bool(r) and r != "pp"

        def flee(self, why: str) -> bool:
            self.emit(f"{why} → 逃跑")
            self._esc = True
            return bool(self.escape())

        def dead_flee(self, color, spares) -> bool:
            """最后一只阵亡：这时逃跑键打不开，先死切一只活的，下一回合再逃。切不上就等游戏自己派。"""
            self.emit(f"{color} 阵亡，打法里没有下一只 → 先切一只活的再逃跑")
            for sp in spares:
                if sp != color and self.switch_to(sp, dead=True):
                    break
            return True

        def play(self, on_dead, on_round, timeout: float) -> str:
            """跑统一战斗循环，返回 "win" / "lose" / "escape" / "timeout"。"""
            self._pending_map, self._esc = None, False
            m = self.battle_loop(WF.enemy_color(self.grab()), on_dead, on_round, max_s=timeout)
            if m is None or isinstance(m, str):
                return "timeout"
            if self._esc:
                return "escape"
            res = self.settle() or "lose"
            self.emit(f"战斗结束，地图 {m}，结果 {res}")
            return res

        def fight_seq(self, plan_name: str, timeout: float = 400) -> str:
            """每只精灵按自己的技能串打。

            阵亡 → 切下一只；串打完还活着 → 主动切下一只；最后一只没了 → 死切后逃跑。
            指定的技能前血量低于血线 → 先喝大血药。
            """
            p = SEQ_PLANS[plan_name]
            order, seqs = p["顺序"], {c: seq_of(p, c) for c in p["顺序"]}
            used, healed = {c: 0 for c in order}, {}
            st = {"flee": False}

            def next_of(c):
                i = order.index(c) + 1 if c in order else len(order)
                return order[i] if i < len(order) else None

            def on_dead(a):
                c = WF.own_color(a)
                if not st["flee"] and next_of(c) and self.switch_to(next_of(c), dead=True):
                    return True
                st["flee"] = True
                return self.dead_flee(c, p["打法外"])

            def on_round(rnd):
                a = self.grab()
                c = WF.own_color(a)
                if st["flee"] or c not in order:
                    return self.flee(f"回合{rnd} 上场的是 {c}")
                if not self.potion:
                    while used[c] < len(seqs[c]) and seqs[c][used[c]] == "pp":
                        used[c] += 1
                if used[c] >= len(seqs[c]):
                    if next_of(c) is None:
                        return self.flee(f"回合{rnd} {c} 技能串打完还没赢")
                    return self.switch_to(next_of(c), dead=False)
                n, heal = seqs[c][used[c]], p.get("喝大血药", {}).get(c)
                if (self.potion and heal and n == heal["在技能前"] and healed.get(c, 0) < heal["最多"]
                        and own_hp(a) < heal["血线分子"] / heal["血线分母"]):
                    healed[c] = healed.get(c, 0) + 1
                    self.emit(f"回合{rnd} {c} 血量 {own_hp(a):.0%} 低于血线 → 大血药")
                    return self.big_potion()
                acted, counted = (bool(self.pp_potion()),) * 2 if n == "pp" else self.cast(n)
                if counted:
                    used[c] += 1
                    self.emit(f"回合{rnd} {c} 第 {used[c]} 招 {n}")
                return acted

            return self.play(on_dead, on_round, timeout)

        def fight(self, plan_name: str = "thu", timeout: float = 400) -> str:
            """三只打法：首发、二号合计出够技能二 → 二号技能一自爆 → 三号强化再攻击。

            二号没自爆就阵亡时，三号强化前多出一次技能三（周一除外）。三号强化期和第一下攻击前低于血线就喝药。
            """
            p = three_plan(plan_name)
            lead, second, third = p["首发"], p["二号"], p["三号"]
            seq, potion_upto = p["强化"] + p["攻击"], len(p["强化"]) + 1
            st = {"flee": False, "lead2": 0, "sec2": 0, "pre": 0, "boom": False, "extra": False,
                  "i": 0, "potions": 0}

            def on_dead(a):
                nonlocal seq, potion_upto
                c = WF.own_color(a)
                if c == second and not st["boom"] and not st["extra"] and p["二号没自爆就加技能三"]:
                    st["extra"] = True
                    seq, potion_upto = [3] + seq, potion_upto + 1
                    self.emit("二号没自爆就阵亡 → 三号强化前加一次技能三")
                nxt = {lead: second, second: third}.get(c)
                if not st["flee"] and nxt and self.switch_to(nxt, dead=True):
                    return True
                st["flee"] = True
                return self.dead_flee(c, p["打法外"])

            def count(n, key) -> bool:
                acted, counted = self.cast(n)
                st[key] += counted
                return acted

            def on_round(rnd):
                a = self.grab()
                c = WF.own_color(a)
                if st["flee"] or c not in (lead, second, third):
                    return self.flee(f"回合{rnd} 上场的是 {c}")
                if c == lead:
                    if st["lead2"] >= p["首发技能二最多"]:
                        return self.switch_to(second, dead=False)
                    return count(2, "lead2")
                if c == second:
                    if st["lead2"] + st["sec2"] < p["技能二合计"]:
                        return count(2, "sec2")
                    if st["pre"] < len(p["二号自爆前"]):
                        return count(p["二号自爆前"][st["pre"]], "pre")
                    acted, counted = self.cast(1)
                    st["boom"] = st["boom"] or counted
                    return acted
                if st["i"] >= len(seq):
                    return self.flee(f"回合{rnd} 三号攻击打完还没赢")
                if (self.potion and st["i"] < potion_upto and st["potions"] < FISH_POTIONS
                        and not hp_healthy(a)):
                    st["potions"] += 1
                    self.emit(f"回合{rnd} 三号血量 {own_hp(a):.0%} 低于血线 → 大血药")
                    return self.big_potion()
                return count(seq[st["i"]], "i")

            return self.play(on_dead, on_round, timeout)

    return LanLan


def new_fight(cls=None):
    """按当前这场战斗建一个打法对象。要刚进战斗就建：从这时起日志里再出现地图号就是打完了。"""
    return (cls or fighter_class())()


# ---------- 一整块 ----------

def enter_battle(still_ok) -> bool:
    """108 点岚岚 → 对话框点「心游万仞」→ 进战斗。still_ok() 变 False 就不再往下点。"""
    b = D.grab()
    D.click(*XY["岚岚"])
    if D.wait_box_change(b, tuple(XY["对话框区"]), 5) is None or D.last_map() != 108:
        D.save("ll_nodlg")
        D.say("点岚岚没出对话框")
        return False
    time.sleep(0.5)
    if not still_ok():
        return False
    D.click(*XY["心游万仞"])
    if D.wait(D.in_battle_panel, 10) is None:
        D.save("ll_nobattle")
        D.say("10 秒没进战斗")
        return False
    return True


def a_lanlan(max_tries: int = MAX_TRIES, max_s: float = MAX_S, potion: bool = True) -> bool:
    """准备背包 → 进战斗 → 打；没赢就重新准备再打。potion=False 不喝药。

    赢了：记下来，把背包备成勇者之塔，返回 True。今天不该打或已经赢过也返回 True。
    打满次数或时间、连续进不去、过了能打的时间 → False。
    """
    first = nier, target, today = lanlan_day()
    if not today:
        D.say(f"岚岚：尼尔日 {nier} 由 {target} 负责，现在不在那天 → 跳过")
        return True
    if won(nier):
        D.say(f"岚岚：尼尔日 {nier} 已经赢过")
        return True
    plan = lanlan_plan(target)
    key = DATA["准备"].get(plan, DATA["准备"]["其它"])
    D.say(f"岚岚：尼尔日 {nier}，自然日 {target}，打法 {plan}")

    def still_ok() -> bool:
        if lanlan_day() == first:
            return True
        D.say("岚岚：过了能打的时间，不再开打")
        return False

    end, missed = time.time() + max_s, 0
    for k in range(max_tries):
        check_stop("岚岚")
        if time.time() > end or missed >= MAX_NO_ENTRY:
            D.say("岚岚：到总时限了" if missed < MAX_NO_ENTRY else f"岚岚：连续 {missed} 次没进战斗")
            break
        if not still_ok():
            return False
        if not dailies.prep_for(key):
            return False
        if D.last_map() != 108 and not D.goto_home(108):
            D.save("ll_no108")
            return False
        time.sleep(0.6)
        if not still_ok():
            return False
        if not enter_battle(still_ok):
            missed += 1
            continue
        missed = 0
        f = new_fight()
        f.potion = potion
        res = f.fight_seq(plan) if plan in SEQ_PLANS else f.fight(plan)
        D.say(f"岚岚第 {k + 1} 次：{res}")
        if res == "win":
            mark_won(nier)
            D.map_ready()
            return dailies.prep_for("岚岚胜后")
        if res == "timeout":
            D.save("ll_timeout")
        D.map_ready()
    dailies.prep_for("岚岚胜后")
    return False


def run_deferred_lanlan(potion: bool = True) -> bool:
    """周日 0–6 点补跑：刷新、跟随 → 按周日打法打。成功只看胜利有没有记上；不在窗口内直接返回 True。"""
    if not deferred_lanlan_due():
        D.say("岚岚补跑：不在周日 0–6 点，或者已经赢过")
        return True
    day = nier_day()
    if not D.mode_start():
        D.say("岚岚补跑：刷新/跟随失败")
        return False
    if not a_lanlan(potion=potion) and won(day):
        D.say("岚岚已经赢了，只是战后收尾没弄好")
    return won(day)


def main(argv=None) -> int:
    """退出码：0 = 赢了或不用打，1 = 没赢，2 = 命令写错。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    todo = {"today": a_lanlan, "deferred": run_deferred_lanlan}.get(argv[0] if argv else "")
    if todo is None:
        D.say("用法：python -m pilot.modes.lanlan today|deferred [--no-potion]")
        return 2
    try:
        return 0 if todo(potion="--no-potion" not in argv) else 1
    except Stopped as e:
        D.say("有停止文件，停：", e)
        return 1


if __name__ == "__main__":
    D.run_main("lanlan")

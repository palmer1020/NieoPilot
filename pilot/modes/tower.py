"""勇者之塔：108 → 塔门 → 选第 1 层 → 斯特尔打第 1、2 层 → 退出回 108。"""
import time

from pilot.base.stop import check_stop
from pilot.modes import dailies, lanlan
from pilot.modes import shared as D

STEL = "橄榄"                       # 斯特尔的毛球颜色
SPARES = ("黄", "粉", "亮蓝", "红", "亮紫")
PLAN = {1: 3, 2: 3}                # 第几层 → 每回合用技能几
MAX_MOVES = 15
TOTAL_S = 10 * 60

FROM_102 = (206, 473)
DOOR, SELECT, FLOOR1, BOSS, EXIT = (554, 127), (762, 385), (993, 333), (600, 340), (994, 546)
DLG_BOX, LIST_BOX = (300, 120, 920, 550), (935, 300, 1070, 545)


def to108() -> bool:
    if D.last_map() == 108:
        return True
    if D.last_map() != 102 and not D.goto_planet("新地图.精灵太空站", 102):
        return False
    r = D.reader()
    D.click(*FROM_102)
    return bool(r.wait_map(108, 8)) and bool(D.map_ready())


def enter_floor1() -> bool:
    """塔门 → 选择楼层 → 1，进到 500 图算成功。"""
    b = D.grab()
    D.click(*DOOR)
    if D.wait_box_change(b, DLG_BOX, 8, thr=20) is None:
        D.save("tw_nodlg")
        D.say("塔门没弹框")
        return False
    b = D.grab()
    D.click(*SELECT)
    if D.wait_box_change(b, LIST_BOX, 5, thr=20) is None:
        D.save("tw_nolist")
        D.say("楼层列表没出来")
        return False
    r = D.reader()
    D.click(*FLOOR1)
    if not r.wait_map(500, 10):
        D.save("tw_no500")
        D.say("没进 500 图")
        return False
    D.map_ready()
    return True


def fighter_class():
    """塔的打法：斯特尔每回合同一个技能；不是斯特尔在场、阵亡或出满 15 招就逃跑。"""
    WF = D.WF

    class Tower(lanlan.fighter_class()):
        def fight(self, n: int, timeout: float = 300) -> str:
            st = {"flee": False, "used": 0}

            def on_dead(a):
                st["flee"] = True
                return self.dead_flee(WF.own_color(a), SPARES)

            def on_round(rnd):
                c = WF.own_color(self.grab())
                if st["flee"] or c != STEL or st["used"] >= MAX_MOVES:
                    return self.flee(f"回合{rnd} 上场的是 {c}，已出 {st['used']} 招")
                acted, counted = self.cast(n)
                st["used"] += counted
                return acted

            return self.play(on_dead, on_round, timeout)

    return Tower


def fight(floor: int, n: int, timeout: float = 300):
    """点 boss → 打 → 结算。返回 "win" / "lose" / "escape" / "timeout"，没进战斗返回 None。"""
    D.click(*BOSS)
    if D.wait(D.in_battle_panel, 12) is None:
        D.save(f"tw_f{floor}_nobattle")
        D.say("点 boss 没进战斗")
        return None
    res = lanlan.new_fight(fighter_class()).fight(n, timeout)
    if res != "win":
        D.save(f"tw_f{floor}_bad")
    D.map_ready()
    return res


def run(do_exit: bool = True) -> bool:
    """两层都赢并且退回 108 算成功。没赢不重打。"""
    end = time.time() + TOTAL_S
    if not dailies.prep_for("勇者之塔") or not to108() or not enter_floor1():
        return False
    for floor, n in PLAN.items():
        check_stop("勇者之塔")
        left = end - time.time()
        if left <= 0:
            D.save("tw_time")
            D.say("勇者之塔到总时限了")
            return False
        res = fight(floor, n, min(300, left))
        D.say(f"勇者之塔第 {floor} 层：{res}")
        if res != "win":
            return False
    if not do_exit:
        return True
    r = D.reader()
    D.click(*EXIT)
    if not r.wait_map(108, 10):
        D.save("tw_exit_fail")
        D.say("点退出没回到 108")
        return False
    return True


def a_tower() -> bool:
    """日常用的入口。"""
    return run(do_exit=True)

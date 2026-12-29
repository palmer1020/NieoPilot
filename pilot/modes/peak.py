"""巅峰之战：大号和小号同时匹配，互相配上后打满场数。

命令行：python -m pilot.modes.peak [场数]       两个号各起一个进程，都打满才算成
       python -m pilot.modes.peak panel        只走到巅峰、打开面板截图，不匹配（看 NIEO_INSTANCE 是哪个号）
       python -m pilot.modes.peak restore      半路停了以后，把大号背包二换回原来的 6 只
退出码：0 = 打满，1 = 没打满，2 = 命令写错，3 = 点「多精灵」被拒（多半是赛季关了），今天不用再试。

两个进程靠 logs/peak/ 下的小文件互相通知。规则（用户定）：
- 两边都打开面板后，小号先点「多精灵」，大号看到了再点。
- 谁配到路人就马上刷新，并告诉另一边；另一边还在排队就取消。取消按钮没量过，先用刷新代替。
- 开头恢复一次体力，刷新后不再恢复。小号打完一场首发会阵亡，不恢复进不了下一场，所以打完整一场后再恢复。
- 大号：尤纳斯技能一自爆 → 换刹洛眼 → 技能四 5 次 → 技能三。小号：一直技能一，尤纳斯的技能一只能用一次，之后用技能二。
"""
import json
import os
import subprocess
import sys
import time

from pilot.base.config import DATA_DIR, ROOT
from pilot.base.stop import Stopped, check_stop, instance
from pilot.modes import lanlan
from pilot.modes import shared as D
from pilot.see.battle_view import battle_frame

with open(os.path.join(DATA_DIR, "peak.json"), encoding="utf-8") as _f:
    DATA = json.load(_f)

XY, LEAD = DATA["坐标"], DATA["首发"]
STATION, ARENA = 102, 433
SYNC = os.path.join(ROOT, "logs", "peak")
RESULTS = os.path.join(ROOT, "logs", "peak_results.jsonl")
QUEUE_S = 150           # 排队最多等多久
READY_S = 1200          # 等另一个号准备好
REFUSED_S = 6           # 点「多精灵」后这么久内弹提示框，就是被拒了
LOGIN_S = 90            # 小号最多等大号登录多久
MAX_REFRESH = 8


# ---------- 两个号互相通知 ----------

def _path(name: str) -> str:
    return os.path.join(SYNC, name + ".json")


def tell(name: str, val=True) -> None:
    os.makedirs(SYNC, exist_ok=True)
    with open(_path(name) + ".tmp", "w", encoding="utf-8") as f:
        json.dump(val, f)
    os.replace(_path(name) + ".tmp", _path(name))


def told(name: str):
    """没通知过返回 None。"""
    try:
        with open(_path(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def clear_sync() -> None:
    os.makedirs(SYNC, exist_ok=True)
    for name in os.listdir(SYNC):
        os.remove(os.path.join(SYNC, name))


# ---------- 一个号 ----------

def panel_open(a) -> bool:
    """选模式的面板：「多精灵」按钮的蓝框、按钮里的橙色火团、下面的深蓝说明框。"""
    if D.peak_panel_open(a):
        return True
    b = a[340:420, 550:630].reshape(-1, 3)
    blue = ((b[:, 2] > 180) & (b[:, 2] - b[:, 0] > 60)).mean()
    c = a[345:405, 550:630].reshape(-1, 3)
    orange = ((c[:, 0] > 200) & (c[:, 1] > 70) & (c[:, 1] < 180) & (c[:, 2] < 90)).mean()
    d = a[495:575, 270:930].reshape(-1, 3)
    dark = ((d[:, 2] - d[:, 0] > 40) & (d.mean(1) < 130)).mean()
    return bool(blue > 0.12 and orange > 0.2 and dark > 0.6)


def hover_click(x, y) -> None:
    """巅峰的按钮要先悬停再点。"""
    D.hover(x - 2, y - 2)
    time.sleep(0.12)
    D.hover(x, y)
    time.sleep(0.12)
    D.click(x, y, ui=True)


def goto_arena() -> bool:
    if D.last_map() == ARENA:
        return True
    if D.last_map() != STATION and not D.goto_planet("新地图.精灵太空站", STATION):
        return False
    return D.goto_click(*XY["太空站到巅峰"], ARENA)


def open_panel(to: float = 40.0) -> bool:
    end, k = time.time() + to, 0
    while time.time() < end:
        check_stop("开巅峰面板")
        if panel_open(D.grab()):
            return True
        if k % 25 == 0:
            if k:                               # 一直没开，可能误开了战绩板
                D.click(*XY["战绩板关闭"], ui=True)
                time.sleep(0.6)
            hover_click(*XY["中立点"])
        hover_click(*XY["蓝色圆台"])
        time.sleep(0.15)
        k += 1
    D.save("peak_no_panel")
    D.say("巅峰面板打不开")
    return False


def team_ok(colors) -> bool:
    """大号背包二是不是巅峰阵容。登录后顺序会乱，只数颜色；阵亡的读不出颜色，最多容 3 只。"""
    want = DATA["大号阵容颜色"]
    read = [c for c in colors if c is not None]
    return len(read) >= 3 and all(c in want and read.count(c) <= want[c] for c in read)


class Worker:
    def __init__(self, rounds: int):
        self.me = instance()
        self.other = "alt" if self.me == "main" else "main"
        self.rounds, self.finished = rounds, 0
        self.tries = 1                  # 第几次握手，两边一起往上加；每次用新的通知，不会读到上次的
        self.met = False                # 这次握手两边都准备好过
        self.heal = True                # 下次开打前要不要恢复

    def tell(self, what: str, val=True) -> None:
        tell(f"{self.me}_{what}_{self.tries}", val)

    def told(self, what: str):
        return told(f"{self.other}_{what}_{self.tries}")

    def wait_other(self, what: str, to: float) -> bool:
        end = time.time() + to
        while self.told(what) is None:
            check_stop("等另一个号")
            if told(f"{self.other}_quit") or time.time() > end:
                D.say(f"等不到另一个号（{what}）")
                return False
            time.sleep(0.05)
        return True

    # --- 登录和背包
    def login(self, together: bool) -> bool:
        """刷新登录。together：两个号多半同时在刷新，小号等大号登录完再来，免得一起停在选号页。"""
        t = time.time()
        if self.me == "alt" and together:
            while (told("main_login") or 0) < t and time.time() - t < LOGIN_S and not told("main_quit"):
                check_stop("等大号登录")
                time.sleep(0.5)
        ok = D.refresh_to_shield()
        if self.me == "main":
            tell("main_login", time.time())
        if not ok:
            return False
        if self.me == "main":
            return D.follow_fish() and self.prep_team()
        return D.follow(LEAD["alt"], None)

    def prep_team(self) -> bool:
        """大号：背包二换成巅峰阵容。已经是就不动。"""
        if not D.bag2_open():
            return False
        if D.wait(lambda a: team_ok(D.slot_colors(a)), 3) is None:
            D.say(f"背包二 {D.slot_colors()} 不是巅峰阵容，重新放")
            if not (D.bag2_empty_all() and D.take_team(DATA["大号阵容"]) and D.bag2_open()):
                return False
        colors = D.slot_colors()
        lead = LEAD["main"]
        ok = colors[0] in (None, lead) or D.set_first(colors.index(lead) + 1)
        return D.close_bag() and ok

    def put_back(self) -> bool:
        """收尾：大号背包二还原，两个号都切回背包一并设跟随。"""
        if self.me != "main":
            return D.follow(LEAD["alt"], None)
        return restore_team()

    # --- 一场
    def queue(self) -> str:
        """点「多精灵」排队，直到进战斗。返回 "in" / "refused" / "cancel"（另一边配到路人）/ "timeout"。"""
        t = time.time()
        while time.time() - t < QUEUE_S:
            check_stop("巅峰排队")
            a = D.grab()
            if battle_frame(a):
                return "in"
            if D.dialog_kind(a) == "one" and time.time() - t < REFUSED_S:
                D.save("peak_refused", a)
                D.say("点「多精灵」弹了提示框，进不去")
                D.clear_dialogs(quiet=0.8)
                return "refused"
            news = self.told("vs")
            if news is False or (news == "refused" and time.time() - t > REFUSED_S):
                D.say("另一个号配到了路人，或者进不去，不排了")
                return "cancel"
            time.sleep(0.1)
        D.save("peak_no_match")
        return "timeout"

    def is_partner(self) -> bool:
        """看对面首发是不是另一个号，两边都认了才算。认完马上告诉另一边。"""
        color = None
        end = time.time() + 30
        while color is None and time.time() < end:
            check_stop("认对手")
            color, _ = D.WF.enemy_color_stable(D.grab, 5.0)
        vs = color == LEAD[self.other]
        self.tell("vs", vs)
        D.say(f"对面首发 {color}，{'是另一个号' if vs else '是路人'}")
        return vs and self.wait_other("vs", 30) and self.told("vs") is True

    def fight(self) -> str:
        """已经进了战斗。返回 "win" / "lose" / "refresh" / "timeout"。"""
        if not self.is_partner():
            return "refresh"
        f = lanlan.fighter_class()()
        return Moves(self.me, f).fight()

    def round(self) -> str:
        """准备 → 握手 → 排队 → 打一场。返回 fight 或 queue 的结果；"lost" = 走不到或等不到人。"""
        if self.heal:
            if self.me == "main" and not D.bag2_open():
                return "lost"
            D.heal_page1(check_page=False)
            self.heal = False
        if not (goto_arena() and open_panel()):
            return "lost"
        self.tell("ready")
        if not self.wait_other("ready", READY_S):
            return "gone"
        self.met = True
        if self.me == "main" and not self.wait_other("entered", 60):     # 小号先进
            return "gone"
        hover_click(*XY["多精灵"])
        self.tell("entered")
        res = self.queue()
        if res != "in":
            if res == "refused":
                self.tell("vs", "refused")      # 让另一边也别排了
            return res
        return self.fight()

    def run(self) -> int:
        """打满场数。"""
        refreshed = refused = 0
        try:
            if not self.login(together=True):
                return 1
            while self.finished < self.rounds:
                D.say(f"===== 第 {self.finished + 1} 场（第 {self.tries} 次匹配）=====")
                self.met = False
                res = self.round()
                self.tries += self.met
                D.say(f"这一场：{res}")
                if res in ("win", "lose"):
                    self.finished += 1
                    self.heal = self.me == "alt"
                    self.note(res)
                elif res == "gone":
                    break
                elif res == "refused":
                    refused += 1
                    if refused >= 2:
                        return 3
                    self.heal = True            # 也可能是首发没血
                else:
                    refreshed += 1
                    if refreshed > MAX_REFRESH or not self.login(together=self.met):
                        D.say("刷新太多次或登录失败，不打了")
                        break
            return 0 if self.finished >= self.rounds else 1
        finally:
            tell(f"{self.me}_quit")

    def note(self, res: str) -> None:
        with open(RESULTS, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.strftime("%m-%d %H:%M:%S"), "inst": self.me, "result": res}, ensure_ascii=False) + "\n")


class Moves:
    """巅峰每回合做什么。底层循环用的是唯一那套 battle_loop。"""

    def __init__(self, me: str, f):
        self.me, self.f = me, f
        self.boomed = False             # 尤纳斯的技能一用过没有
        self.hits = 0
        self.order = list(DATA["小号换宠顺序"]) if me == "alt" else ["蓝绿", "灰"]
        self.seen = [LEAD["main"]]

    def on_enemy(self, old, new):
        """小号：对面第二只应该是大号的刹洛眼，不是就说明认错了。"""
        if self.me == "alt":
            self.seen.append(new)
            if len(self.seen) == 2 and new != "蓝绿":
                D.say(f"对面第二只是 {new}，不是大号，刷新")
                return "refresh"
        return None

    def on_dead(self, a):
        if D.WF.own_color(a) == "灰" and not self.boomed:
            return False                # 开局血条还没画出来，不是真的阵亡
        while self.order:
            if self.f.switch_to(self.order.pop(0), dead=True):
                break
        return True

    def on_round(self, _rnd):
        own, n = D.WF.own_color(D.grab()), 1
        if self.me == "main" and own == "蓝绿":
            n = 4 if self.hits < 5 else 3
        elif self.me == "alt" and own == "灰" and self.boomed:
            n = 2
        ok = self.f.skill(n)
        if ok is True:
            self.boomed = self.boomed or (own == "灰" and n == 1)
            self.hits += n in (3, 4)
        return ok

    def fight(self) -> str:
        m = self.f.battle_loop(LEAD["alt" if self.me == "main" else "main"], self.on_dead, self.on_round, self.on_enemy)
        if isinstance(m, str):
            return m
        if m is None:
            return "timeout"
        res = self.f.settle() or "lose"
        D.clear_dialogs(quiet=2.5)
        D.map_ready()
        return res


def restore_team() -> bool:
    """大号背包二换回原来的 6 只，切回背包一，鱼龙王跟随。"""
    ok = D.bag2_open() and D.bag2_empty_all() and D.restore_bag2()
    if not ok:
        D.save("peak_restore")
        D.say("背包二没还原好，请看截图")
    return D.prep_pets(bag=1, lead="斯特尔", follow="鱼龙王") and ok


# ---------- 命令行 ----------

def worker(rounds: int) -> int:
    w = Worker(rounds)
    code = w.run()
    return code if w.put_back() else max(code, 1)


def both(rounds: int) -> int:
    """两个号各起一个进程，等它们都结束。"""
    clear_sync()
    procs = []
    for inst in ("main", "alt"):
        log = open(os.path.join(ROOT, "logs", f"peak_{inst}_{time.strftime('%m%d_%H%M%S')}.txt"), "w", encoding="utf-8")
        with log:
            procs.append(subprocess.Popen([sys.executable, "-u", "-m", "pilot.modes.peak", "worker", str(rounds)], cwd=ROOT,
                                          env=dict(os.environ, NIEO_INSTANCE=inst), stdout=log, stderr=subprocess.STDOUT))
    codes = [p.wait() for p in procs]
    D.say(f"巅峰：大号 {codes[0]}，小号 {codes[1]}（0 是打满）")
    return 3 if 3 in codes else max(codes)


def panel() -> int:
    ok = D.mode_start() if instance() == "main" else D.refresh_to_shield()
    ok = ok and goto_arena() and open_panel()
    D.say(f"巅峰面板 {'开了' if ok else '没开'}，截图 {D.save('peak_panel')}")
    return 0 if ok else 1


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if argv == ["panel"]:
            return panel()
        if argv == ["restore"]:
            return 0 if instance() == "main" and restore_team() else 1
        if len(argv) == 2 and argv[0] == "worker" and argv[1].isdigit():
            return worker(int(argv[1]))
        if not argv or (len(argv) == 1 and argv[0].isdigit()):
            return both(int(argv[0]) if argv else DATA["场数"])
    except Stopped as e:
        D.say(f"已停下：{e}")
        return 1
    D.say("用法：python -m pilot.modes.peak [场数] | panel | restore")
    return 2


if __name__ == "__main__":
    D.run_main("peak")

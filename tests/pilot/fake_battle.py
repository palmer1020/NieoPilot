"""假的战斗：按 2.1.1 的样子画操作盘、倒计时、血条和面板，点了会有反应，时间由测试推进。"""
import os

import numpy as np

from pilot.act import screen
from pilot.base.points import point
from pilot.battle.rules import OURS
from pilot.see import battle_view as V
from pilot.see.colors import ENEMY_BOX, OWN_BOX, PAL
from pilot.see.probes import TEMPLATES_DIR, load_image
from tests.pilot.fake_game import draw_one, draw_two2

BLUE, GREY, WING = (19, 168, 214), (122, 126, 132), (200, 205, 215)
ROUND_S = 15


def icon(name):
    return load_image(os.path.join(TEMPLATES_DIR, "battle", f"{name}.png"))


class FakeBattle:
    """enemy 敌方颜色；catch_on 第几个胶囊抓到；kill_on 第几下技能打死对方。"""

    def __init__(self, game, monkeypatch, enemy="紫", catch_on=1, kill_on=1):
        self.game, self.enemy, self.catch_on, self.kill_on = game, enemy, catch_on, kill_on
        self.t = 1_000_000.0
        self.team = list(OURS.values())
        self.alive = [True] * 6
        self.own = 0
        self.panel = "skill"
        self.picked = None
        self.capsules = ["蓝", "紫", "绿", "橙", "黄"]
        self.no_pp = set()              # 没 PP 的技能
        self.no_pp_blue = False         # 没 PP 的格子还是蓝的
        self.turn_at = self.t           # 这回合从什么时候开始；None 是在等
        self.next = None                # (什么时候, 做什么)
        self.box = None
        self.over = False
        self.did = []                   # 实际发生的事
        self.eat_clicks = 0             # 吞掉接下来几下点击
        self.hold = None
        self.thrown = self.hits = 0
        self.on_turn = lambda: None
        monkeypatch.setattr("time.time", lambda: self.t)
        monkeypatch.setattr("time.sleep", self.sleep)
        monkeypatch.setattr(screen, "held_s", 0.0)
        monkeypatch.setattr(screen, "raw_grab", self.frame)
        monkeypatch.setattr(screen, "grab", self.grab)
        monkeypatch.setattr(screen, "last_map", lambda: 320)
        game.on_click = self.click
        game.mouse.hover_background = lambda x, y: None

    def sleep(self, s):
        self.t += s

    def grab(self):
        self.t += 0.05
        if self.hold and self.t > self.hold:
            self.hold = None
            self.t += 1000
            screen.held_s += 1000
            for k in ("turn_at",):
                setattr(self, k, getattr(self, k) and getattr(self, k) + 1000)
            self.next = self.next and (self.next[0] + 1000, self.next[1])
        return self.frame()

    # ------------------------------------------------ 规则
    def tick(self):
        if self.next and self.t >= self.next[0]:
            f, self.next = self.next[1], None
            f()
        if self.turn_at and self.t - self.turn_at > ROUND_S:
            self.did.append("超时")
            self.skill(1)

    def later(self, s, f):
        self.turn_at, self.next = None, (self.t + s, f)

    def new_turn(self):
        self.turn_at, self.panel = self.t, "skill"
        self.on_turn()

    def finish(self):
        self.over = True
        self.game.enter_map(320)

    def show(self, f):
        self.box = f

    def die(self):
        self.alive[self.own] = False
        self.turn_at, self.panel = self.t, "skill"

    def skill(self, n):
        who = self.team[self.own]
        self.did.append((who, n))
        if n == 1 and who in (OURS["斯特尔"], OURS["吉米丽娅"]):        # 自爆
            self.later(2, self.die)
        elif n > 1 and (hits := self.hits + 1):
            self.hits = hits
            self.later(2, self.finish if hits >= self.kill_on else self.new_turn)
        else:
            self.later(2, self.new_turn)

    def capsule(self, name):
        self.did.append(name)
        self.thrown += 1
        self.later(2, lambda: self.show("caught") if self.thrown >= self.catch_on else self.new_turn())

    def click(self, x, y):
        self.tick()
        if self.eat_clicks:
            self.eat_clicks -= 1
            return
        at = (x, y)
        if self.box == "caught" and at == (600, 440):
            self.box = None
            self.finish()
        elif self.box == "escape" and at == (512, 442):
            self.box = None
            self.did.append("逃跑")
            self.later(0.5, self.finish)
        elif self.box == "invite" and at == (698, 442):
            self.box = None
        if self.box or not self.turn_at or self.over:
            return
        dead = not self.alive[self.own]
        if at == point("对战.切换精灵.切换精灵面板"):
            self.panel = "switch"
        elif dead:
            pass
        elif at == point("对战.逃跑.切换逃跑面板"):
            self.box = "escape"
            return
        for key, name in (("切换战斗面板", "skill"), ("捕捉.切换捕捉面板", "capsule"), ("道具.切换道具面板", "item")):
            if at == point(f"对战.{key}") and not dead:
                self.panel = name
        if self.panel == "switch":
            for i, n in enumerate("一二三四五六"):
                if at == point(f"对战.切换精灵.切换精灵{n}"):
                    self.picked = i
            if at == point("对战.切换精灵.出战") and self.picked is not None and self.alive[self.picked]:
                self.did.append(("换", self.team[self.picked]))
                self.own, self.panel = self.picked, "skill"
                if not dead:
                    self.later(2, self.new_turn)
        elif self.panel == "skill":
            for i, n in enumerate("一二三四"):
                if at == point(f"对战.使用技能{n}") and i + 1 not in self.no_pp:
                    self.skill(i + 1)
        else:
            for name, (sx, sy) in self.slots().items():
                if abs(x - sx) < 12 and abs(y - sy) < 12:
                    if self.panel == "capsule":
                        self.capsule(name)
                    else:
                        self.did.append(name)
                        self.no_pp.clear()
                        self.later(2, self.new_turn)

    def slots(self):
        if self.panel == "item":
            return {"大血药": V.SLOTS[4], "活力药剂": V.SLOTS[8]}
        rows = [[n for n in self.capsules if n in r] for r in (V.CAPSULE_ROW1, V.CAPSULE_ROW2)]
        return {n: V.SLOTS[i + 5 * k] for k, r in enumerate(rows) for i, n in enumerate(r)}

    # ------------------------------------------------ 画面
    def frame(self):
        self.tick()
        g = self.game
        g.screen[:] = 0
        if self.over:
            return g.screen.copy()
        g.paint((400, 100, 800, 500), (90, 90, 90))
        for (x, y), c in V.BATTLE_FRAME.items():
            g.paint((x - 3, y - 3, x + 3, y + 3), c)
        g.paint(OWN_BOX, PAL[self.team[self.own]])
        g.paint(ENEMY_BOX, PAL[self.enemy])
        dead = not self.alive[self.own]
        g.paint((V.ENEMY_HP[0], 25, V.ENEMY_HP[1], 36), (255, 90, 20))
        if not dead:
            g.paint((V.OWN_HP[0], 25, V.OWN_HP[1], 36), (255, 90, 20))
        ready = self.turn_at is not None and not self.box
        g.paint(V.PAD_BOX, BLUE if ready and not dead else GREY)
        if self.turn_at is not None and not self.box:
            g.paint((560, 150, 630, 180), (220, 220, 220))
            if self.t - self.turn_at < 6:
                g.paint(V.ROUND_PROBE, (0, 0, 0))
            else:
                x, y = V.BACKUP_PROBES[0]
                g.paint((x, y, x + 2, y + 2), (0, 0, 0))
        if self.panel == "switch":
            for b in V.SWITCH_WINGS:
                g.paint(b, WING)
            for i, n in enumerate("一二三四五六"):
                x = point(f"对战.切换精灵.切换精灵{n}")[0]
                g.paint((x - 12, 538, x + 12, 553), PAL[self.team[i]])
        elif self.panel == "skill":
            for i, b in enumerate(V.SKILL_BOXES):
                g.paint(b, BLUE if ready and not dead and (self.no_pp_blue or i + 1 not in self.no_pp) else GREY)
        else:
            if self.panel == "item":
                g.paint((420, 575, 440, 595), (220, 60, 60))
            for name, (x, y) in self.slots().items():
                t = icon(name)
                g.screen[y - 18:y - 18 + t.shape[0], x - 16:x - 16 + t.shape[1]] = t
        if self.box:
            {"caught": draw_one, "escape": draw_two2, "invite": lambda g: draw_two2(g, invite=True)}[self.box](g)
        return g.screen.astype(np.int32).copy()

"""野外模式的走路：按 wild_maps 的步骤去某张图、回本图中立点。"""
import time

from pilot.act import screen as S
from pilot.act import walk
from pilot.modes import wild_maps as W
from pilot.modes.engage import upper_floor
from pilot.see import maps
from pilot.see.battle_view import in_battle_panel


def do_step(step: dict) -> bool:
    """走一步，返回有没有到 step["to"]。没写 to 的步骤只看确认框点没点成。"""
    to = step.get("to")
    if "world" in step:
        key = step["world"]
        parts = key.split(".")
        return bool(walk.goto_planet(key, to) or (len(parts) == 3 and walk.goto_other_galaxy(parts[1], parts[2], to)))
    if "interact" in step:
        from pilot.act import interact
        return bool(interact.run_step(*step["interact"], None))
    log = S.reader()
    if "loop" in step:
        *pre, a, b, _ = [tuple(p) for p in step["loop"]]
        return bool(walk.xxabb(b, a, pre=pre, done=lambda: log.poll_map() == to, to=60))
    for i, p in enumerate(step["click"]):
        if i:
            time.sleep(2.0)     # 前一下是走路，等人走到
        S.click(*p)
    if step.get("confirm"):
        from pilot.see import dialogs
        if S.wait(lambda a: dialogs.classify(a)[0], 3.0) is None:
            return False
        S.click(*step["confirm"])
        S.wait(lambda a: not dialogs.classify(a)[0], 2.0)
        time.sleep(1.0)
    if to is None:
        return True
    if log.wait_map(to, 8.0) is None:
        return False
    walk.map_ready()
    return True


def goto_home(home: int) -> bool:
    """走到主图。已经在主图就不动；在路线中途就从那一步接着走。每步最多试两次。"""
    cur = S.last_map()
    if cur == home:
        return True
    steps = W.route(home)
    if W.exits(cur, home):
        steps = W.switch_steps(cur, home)
    else:
        done = [i for i, st in enumerate(steps) if st.get("to") == cur]
        steps = steps[done[-1] + 1:] if done else steps
    if not steps:
        S.say(f"map{home} 没有路线")
        return False
    for step in steps:
        if not (do_step(step) or do_step(step)):
            S.say(f"去 {home}：没走到 {step.get('to') or '确认框'}")
            return False
    return S.last_map() == home


def walk_to(lp, mid, x, y, budget=4.0) -> bool:
    """点一个点走过去，停住没到就再点。"""
    end, still, last = lp.now() + budget, None, None
    lp.click(x, y)
    while lp.now() < end:
        time.sleep(0.04)
        a, me = lp.look(mid)
        if in_battle_panel(a):
            return False
        moved = bool(me and last and abs(me[0] - last[0]) + abs(me[1] - last[1]) > 2)
        still = None if moved else (still or lp.now())
        last = me or last
        if me and still and abs(me[0] - x) + abs(me[1] - (y - 30)) < 30:
            return True
        if still and lp.now() - still > 0.5:
            lp.click(x, y)
            still = None
    return False


def walk_neutral(lp, mid, budget=8.0, abort=None) -> bool:
    """走到本图中立点：A B B 一轮一轮连点，到了就停。

    abort(画面) 有返回值 = 路上刷出能打的，立刻停下去打。
    弹出人物面板说明点到了自己，也就是人已经在中立点。
    """
    stand = maps.load_stand_ok().get(mid) or []
    if not stand:
        return False
    x, y = stand[0]
    attr = maps.load_map_attr().get(mid) or {}
    a_point = attr.get("点", {}).get("中立A") or (stand[1] if len(stand) > 1 else (x + 60, y))
    _, me = lp.look(mid)
    for via in W.relay(mid).values():
        if me and upper_floor(me, via):
            walk_to(lp, mid, *via)
            break

    def near(p):
        return p is not None and abs(p[0] - x) + abs(p[1] - (y - 30)) < 30

    panels = lp.boxes["人物面板"]
    t0, path, first, last = lp.now(), 0.0, me, me
    arrived, found = near(me), None

    def spotted():
        nonlocal found
        a = lp.grab()       # 不管看不看刷新都截一帧，玩奖金框开着时就不会点下去
        found = found or (abort(a) if abort else None)
        return bool(found) or in_battle_panel(a)

    while not (arrived or found) and lp.now() - t0 < budget:
        walk.xxabb((x, y), tuple(a_point), rounds=1, gap=0.1, done=spotted)
        t, still = lp.now(), None
        while not found and lp.now() - t < 1.5:
            time.sleep(0.05)
            a, me = lp.look(mid)
            if in_battle_panel(a):
                return False
            if lp.boxes["人物面板"] > panels:
                arrived = True
                break
            found = abort(a) if abort else None
            if me and last:
                d = abs(me[0] - last[0]) + abs(me[1] - last[1])
                if d > 2:
                    path += d
                    still = None
                else:
                    still = still or lp.now()
            first, last = first or me, me or last
            if near(me) and still and lp.now() - still > 0.25:
                arrived = True
                break
            if still and lp.now() - still > 0.4 and lp.now() - t > 0.6:
                break
    lp.frozen_walk = bool(first) and path == 0 and not (arrived or found)
    lp.say(f"map{mid} " + (f"路上刷出 {found}，直接去打" if found else f"{'到达' if arrived else '没走到'}中立点 ({x},{y})"))
    return arrived

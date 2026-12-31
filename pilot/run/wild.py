"""野外和对战的启动命令。先开好游戏并登录。

    python -m pilot.run.wild look                看一眼战斗画面认得对不对，不点任何东西
    python -m pilot.run.wild fight               已经进了战斗：按敌方颜色自动打完这一场
    python -m pilot.run.wild escape              已经进了战斗：逃跑
    python -m pilot.run.wild rare 320 -n 3       在 320 图守稀有，打 3 场
    python -m pilot.run.wild nieo 10 -n 5        在 10 图打 5 场（普通精灵和尼奥）
    python -m pilot.run.wild ite                 抓伊特，北京 20 点到 21 点
    python -m pilot.run.wild resource            刷资源，每两小时换一张图，到 18 点
    python -m pilot.run.wild spots 43 -n 20      找 43 图的刷新点：进出 20 次，记下毛球出现在哪，不打

rare、nieo、ite、resource 开局都会刷新登录、核对背包、跟随；rare、nieo 加 --no-prepare 就跳过。
稀有模式会先把这张图的普通精灵藏起来。大号以外的号守稀有一律逃跑，要抓就加 --catch。
加 --any-hour：不在 20 点也试伊特。加 --dry：该扔胶囊时改成逃跑。加 --escape：进战斗一律逃跑。加 --minutes 30：最多跑 30 分钟。
"""
import argparse
import logging
import sys
import time

from pilot.act import screen
from pilot.base.capture import CaptureError
from pilot.base.pet_swf import hide_pets
from pilot.base.stop import Stopped, instance
from pilot.battle import wild_fight as WF
from pilot.modes.find_spots import find_spots
from pilot.modes.ite import run_ite
from pilot.modes.new_nieo_loop import NewNieoLoop, box_text, run_home
from pilot.modes.resource import run_resource
from pilot.see import battle_view as V
from pilot.see.colors import enemy_color, own_color


def look() -> None:
    a = screen.grab()
    panels = {"技能": V.skill_panel_open, "捕捉": V.capsule_panel_open, "道具": V.item_panel_open, "切换": V.switch_panel_open}
    screen.say(f"在战斗里={V.battle_frame(a)} 轮到我={V.in_battle_panel(a)} 灰盘={V.dead_panel(a)} 倒计时={V.countdown(a)}")
    screen.say(f"我方 {own_color(a)} 血 {V.own_hp(a):.2f}，敌方 {enemy_color(a)} 血 {V.enemy_hp(a):.2f}")
    screen.say(f"开着的面板 {[k for k, f in panels.items() if f(a)]}，技能格 {V.skill_states(a)}")
    screen.say(f"切换栏 {V.switch_icons(a)}，胶囊 {V.scan_capsule_slots(a) if V.capsule_panel_open(a) else '面板没开'}")
    screen.save("look", a)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=["look", "fight", "escape", "rare", "nieo", "ite", "resource", "spots"])
    p.add_argument("home", nargs="?", type=int, help="主图号")
    p.add_argument("-n", type=int, default=9999, help="打几场")
    p.add_argument("--minutes", type=float, default=0)
    p.add_argument("--dry", action="store_true")
    p.add_argument("--escape", action="store_true")
    p.add_argument("--catch", action="store_true", help="小号守稀有时也打也抓")
    p.add_argument("--any-hour", action="store_true", help="伊特不看钟点")
    p.add_argument("--no-prepare", action="store_true", help="开局不刷新登录、不开背包，直接去主图")
    o = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    if o.home is None and o.what in ("rare", "nieo", "spots"):
        p.error("要写主图号")
    try:
        run(o)
    except Stopped as e:
        screen.say(f"已停止（停在：{e}）")
        sys.exit(1)
    except CaptureError as e:
        sys.exit(f"{e}。先开好游戏并登录，窗口不要最小化。")


def run(o) -> None:
    if o.what == "look":
        look()
    elif o.what == "fight":
        f = WF.WildFight(dry=o.dry, home=screen.last_map())
        screen.say(f"返回 {f.run()}，{f.outcome}，要恢复 {f.recover}，卡死={f.stuck}")
    elif o.what == "escape":
        ok = WF.WildFight().escape()
        screen.say("逃了" if ok else "没逃成")
    elif o.what in ("ite", "resource"):
        lp = NewNieoLoop(box_text, hide_pets)
        lp.dry, lp.escape_only = o.dry, o.escape
        if o.what == "ite":
            lp.until = time.time() + o.minutes * 60 if o.minutes else 0.0
            run_ite(lp, o.any_hour)
        else:
            run_resource(lp, o.minutes * 60)
    else:
        lp = NewNieoLoop(box_text, hide_pets)
        lp.dry = o.dry
        lp.escape_only = o.escape or (o.what == "rare" and instance() != "main" and not o.catch)
        if o.what == "spots":
            find_spots(lp, o.home, min(o.n, 100))
            return
        run_home(lp, o.n, o.home, rare=o.what == "rare", prepare=not o.no_prepare, max_s=o.minutes * 60)


if __name__ == "__main__":
    main()

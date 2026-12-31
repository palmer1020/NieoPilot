"""走路和换图。"""
import time

from pilot.act import screen
from pilot.act.dialogs import clear_dialogs, handle_dialogs
from pilot.act.screen import ck, click, grab, last_map, reader, say, wait
from pilot.see.dialogs import dlg, loading_open
from pilot.see.maps import load_stand_ok
from pilot.see.probes import diff, mean_rgb, near

SCENE = (0, 0, 1200, 620)                       # 底栏以外的画面
WORLD_MAP_OPEN_BOX, WORLD_MAP_OPEN_RGB = (1052, 128, 1080, 152), (30, 102, 176)     # 世界地图的关闭按钮


def xxabb(b, a=None, pre=(), done=None, rounds=None, to=None, gap: float = 0.1, battle=None) -> bool:
    """统一走路，每轮点「pre… [a] b b」，直到 done() 成立、点满 rounds 轮或超过 to 秒。

    b 目标点。a 不写就直接连点目标（资源点、下一张图的入口）；写坐标是普通移动；写 "中立" 用本图中立点。
    pre 每轮先点的机关。battle 传一个函数，每轮结束调一次，用来处理撞进战斗。
    返回 done 有没有成立。
    """
    if done is None and rounds is None and to is None:
        raise ValueError("done、rounds、to 至少给一个，不然停不下来")
    if a == "中立":
        spots = load_stand_ok().get(last_map())
        a = spots[0] if spots else (b[0] + 20, b[1])
    seq = [*pre, *([a] if a is not None else []), b, b]
    t, k = time.time(), 0
    while (rounds is None or k < rounds) and (to is None or time.time() - t < to):
        grab()
        for xy in seq:
            if done is not None and done():
                return True
            click(*xy)
            time.sleep(gap)
        k += 1
        if battle is not None:
            battle()
    return bool(done is not None and done())


def crazy_click(x, y, reps: int = 3, gap: float = 0.1) -> None:
    """走到一个点：中立点、目标、目标，重复 reps 次。"""
    xxabb((x, y), a="中立", rounds=reps, gap=gap)


def map_arrived(target, log):
    """给 xxabb 当 done：log 是点击前开的 reader()，日志里加载了 target 就成立。"""
    seen = []

    def arrived() -> bool:
        if not seen and log.wait_map(target, 0) is not None:
            seen.append(target)
        return bool(seen)

    return arrived


def map_ready(to: float = 8.0, stable: float = 0.6) -> bool:
    """换图后日志先到、画面后到，刚进图就点会被吞掉。等加载面板消失、画面稳定 stable 秒。"""
    t, last = screen.Timer(to), None
    since = time.time()
    while t.left() > 0:
        a = grab()
        if loading_open(a):
            last = None
        elif last is not None and diff(a, last, SCENE) < 3.0:
            if time.time() - since >= stable:
                return True
            last = a
        else:
            last, since = a, time.time()
        time.sleep(0.1)
    say("等地图画面稳定超时")
    return False


def _arrive(target, log, to: float) -> bool:
    ok = log.wait_map(target, to) is not None
    if ok:
        map_ready()
    say(f"→ {target}：{'到了' if ok else '没到'}")
    return ok


def goto_click(x, y, target, to: float = 15) -> bool:
    """连点入口 (x, y) 进 target 图。6 秒没换图就清掉弹框重点，最多 3 轮。"""
    log = reader()
    arrived = map_arrived(target, log)
    for k in range(3):
        if dlg(grab()):
            clear_dialogs(quiet=0.5)
        if xxabb((x, y), rounds=3, done=arrived) or log.wait_map(target, to if k == 2 else 6) is not None:
            map_ready()
            say(f"→ {target}：到了")
            return True
    say(f"→ {target}：没到")
    return False


def walk(x, y, to: float = 6.0) -> bool:
    """点一下，等画面先变、再稳定。"""
    before = grab()
    click(x, y)
    return wait_change_settle(before, to)


def wait_change_settle(before, timeout: float = 5.0, settle: float = 0.4) -> bool:
    """等画面离开 before，再稳定 settle 秒。"""
    t, last, since = screen.Timer(timeout), None, time.time()
    box = (0, 0, 1200, 700)
    while t.left() > 0:
        a = grab()
        if last is None:
            if diff(a, before, box) > 4:
                last, since = a, time.time()
        else:
            if diff(a, last, box) >= 1.5:
                since = time.time()
            elif time.time() - since >= settle:
                return True
            last = a
        time.sleep(0.05)
    return False


def world_map_open(a=None) -> bool:
    return near(mean_rgb(grab() if a is None else a, WORLD_MAP_OPEN_BOX), WORLD_MAP_OPEN_RGB, 18)


def open_world_map() -> bool:
    if world_map_open():
        return True
    for _ in range(2):              # 刚进图时第一下会被吞掉，没开就再点一次
        ck("新系统.地图")
        if wait(world_map_open, 4) is not None:
            return True
    say("世界地图没打开")
    return False


def goto_planet(key: str, target: int) -> bool:
    """用世界地图去 target 图，key 例如「新地图.帕诺星系.海洋星」。已经在那张图就什么都不做。

    世界地图停在上次的星系页，所以先直接点星球；到不了再换星系。
    """
    if last_map() == target:
        return True
    handle_dialogs(two="cancel", quiet=0.3)         # 残留的框会挡住世界地图
    if not open_world_map():
        return False
    time.sleep(0.3)
    here = last_map()
    other = key.count(".") == 2         # 星系里的星球
    log = reader()
    ck(key)
    loaded = log.wait_map(target, 2) is not None        # 点对了 0.3 秒内就换图，地图面板也关了
    if loaded:
        map_ready()
        say(f"→ {target}：到了")
        return True
    # 停在别的星系页时，同一个位置可能是那一页的另一个星球，进了别的图也要换星系再点（实测从卡兰页去云霄星点进了艾迪星）
    if other and (world_map_open() or last_map() not in (here, target)):
        return goto_other_galaxy(*key.split(".")[1:], target)
    if world_map_open():
        ck(key)             # 首页上的地点：地图还开着就是刚才那一下被吞了
    if _arrive(target, log, 10):
        return True
    if other and last_map() not in (here, target):      # 走错的那张图进得慢，这时才看出来
        return goto_other_galaxy(*key.split(".")[1:], target)
    return False


def goto_other_galaxy(galaxy: str, planet: str, target: int) -> bool:
    """世界地图 → 返回 → 星系 → 星球。"""
    if not open_world_map():
        return False
    clear_dialogs(quiet=0.5)
    time.sleep(0.3)
    for key in ("新地图.返回", f"新地图.{galaxy}"):
        before = grab()
        ck(key)
        wait_change_settle(before)
    log = reader()
    key = f"新地图.{galaxy}.{planet}"
    ck(key)
    if log.wait_map(target, 2) is not None:
        map_ready()
        return True
    if world_map_open():
        ck(key)             # 星系页刚切过来，第一下会被吞：地图还开着就再点一次
    return _arrive(target, log, 12)

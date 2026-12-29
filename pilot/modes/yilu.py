"""依卢：108 图每小时前 10 分钟出现，一天抓一只；抓完一次开背包把后面的准备做好。

放生今天那只默认只看不点（dry=True）。只有明写 dry=False 才真放，环境变量 NIEO_NO_RELEASE=1 时也不放。
"""
from pilot.base.clock import BEIJING, beijing_now, nier_day
from pilot.modes import dailies, lanlan, release
from pilot.modes import shared as D
from pilot.see.colors import PET_COLORS

YILU = release.DATA["依卢"]
HOME = 108


def a_yilu(max_wait_min: float = 55, split: bool = False, do_release=None, dry: bool = True) -> bool:
    """在 102 ↔ 108 进出等依卢，抓到一只就停。

    抓到、今天已经抓过、等不到都返回 True（等不到不挡后面的日常）；只有背包没备好才是 False。
    split=True 只抓；否则接着做 after_yilu。
    """
    if not dailies.prep_for("依卢"):
        return False
    lp = D.NewNieoLoop(emit=D.say)
    # 不在这里恢复：并进 after_yilu 那一次开背包
    st = D.run_home(lp, 99, HOME, rare=True, prepare=False, final_recover=False, catch_n=1, max_s=max_wait_min * 60 + 15 * 60)
    if lp.daily_max:
        D.say("依卢：今天已经抓过")
    elif not st.get("caught"):
        D.save("yilu_none")
        D.say("依卢：时间到了没等到，先做后面的")
    return True if split else after_yilu(do_release, dry)


def a_yilu_step() -> bool:
    """日常用：只抓。"""
    return a_yilu(split=True)


def a_yilu_release(release=None, dry: bool = True) -> bool:
    """日常用：开一次背包，处理今天那只依卢，再备好岚岚。release=False 不看仓库，只做准备。"""
    return after_yilu(release, dry)


def after_yilu(do_release=None, dry: bool = True) -> bool:
    """看（放）今天那只依卢 → 恢复依卢用过的精灵 → 备好岚岚；今天不打岚岚就备好勇者之塔。

    do_release=False 时完全不开仓库。返回背包准备有没有做好；没放成不算失败，因为不影响后面。
    """
    if do_release is not False:
        if not release_today_yilu(dry):
            D.say("依卢没放（原因见上面）；接着做背包准备")
        if not D.close_storage():
            D.save("yilu_storage_open")
            return False
    key = lanlan.lanlan_prep_key() or "勇者之塔"
    used, nxt = dailies.DATA["准备"]["依卢"], dailies.DATA["准备"][key]
    if nxt["bag"] == used["bag"]:
        heal = list(dict.fromkeys(used["heal"] + nxt["heal"]))
        ok = dailies.prep(bag=nxt["bag"], heal=heal, lead=nxt["lead"], close=True)
    else:
        ok = (dailies.prep(bag=used["bag"], heal=used["heal"], close=False)
              and dailies.prep(**nxt, close=True))
    if ok:
        dailies.BAG["ready"] = key
    return bool(ok)


def crop_ids() -> set:
    """和依卢同色（蓝绿）的全部序号，去掉我方精灵。只看颜色分不开它们，所以放生还要核对序号和日期。"""
    return {pid for pid, color in PET_COLORS.items() if color == YILU["颜色"]} - release.KEEP


def today_dates(now=None) -> set:
    """今天抓的依卢，获得时间可能是哪天：尼尔日当天；过了零点还可能是第二天。"""
    now = (now or beijing_now()).astimezone(BEIJING)
    days = {nier_day(now), now.date()}
    return {d.strftime("%Y%m%d") for d in days}


def _caught_today() -> bool:
    got = release.read_twice(release.read_got_date)
    ok = got in today_dates()
    D.say(f"获得时间 {got}，{'是' if ok else '不是'}今天")
    return ok


def release_today_yilu(dry: bool = True) -> bool:
    """仓库 → 光系 → 第 1 格（刚抓的排最前）：蓝绿、序号 219、获得时间是今天，三样都对才放。

    只处理这一只。True = 核对通过（真放时：并且放完了）；背包留着开。
    """
    release.LAST["problem"] = None
    if YILU["序号"] not in crop_ids() or not release.open_cat(YILU["系"]):
        D.save("yilu_no_cat")
        return False
    cols = release.stable_colors()
    if not cols or cols[0] != YILU["颜色"]:
        D.say(f"光系第 1 格是 {cols and cols[0]}，不是依卢")
        D.save("yilu_not_first")
        return False
    if not release.release_one(0, {YILU["序号"]}, YILU["颜色"], dry=dry, extra=_caught_today):
        return False
    if not release.really(dry):
        return True
    after = release.stable_colors()
    if not after or not release.one_gone(cols, after, 0):
        D.save("yilu_grid_mismatch")
        D.say("放生后格子对不上")
        return False
    return True

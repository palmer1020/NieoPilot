"""普通 PetSWF 的命令。要先关掉游戏。

    python -m pilot.run.pet_swf check      只看：每一项有没有换好
    python -m pilot.run.pet_swf apply      一键换好：染色、坐骑、对战模型、NoNo、NPC、叫声、特效
    python -m pilot.run.pet_swf restore    一键还原成原版
"""
import argparse
import functools
import sys

from pilot.base.pet_swf import PetSwf, game_running


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("what", choices=["check", "apply", "restore"])
    what = p.parse_args(argv).what
    if what != "check" and game_running():
        print("游戏还开着，没有动任何文件。先关掉游戏。")
        return 2
    say = functools.partial(print, flush=True)
    s = PetSwf(tell=say)
    say(s.res)
    if what != "check":
        print("\n".join(getattr(s, what)()))
    if what == "restore":
        return 0
    bad = s.check()
    print("\n".join(bad) if bad else "全部到位")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

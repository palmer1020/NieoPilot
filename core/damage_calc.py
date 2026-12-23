"""Damage formula reproduced from NIEO工具箱 伤害计算器 (v2.2.0), verified 2026-12-19
against the calculator's own output (its 39-value damage list matches exactly).

NOT yet verified against real in-game battles. See NieoPilot/尼奥工具箱调研.md.

    base = ((Lv*0.4 + 2) * Power * Atk / Def / 50 + 2)
    dmg(r) = floor(base * STAB * type * mods * r / 255) + fixed,  r = 217..255 (uniform, 39 values)
    crit: multiply by 2 before the floor; default chance 1/16 (move CritRate n -> n/16)
    stage k (attack buff, or defence debuff on the target) multiplies the stat by (2+k)/2;
    an attack debuff, or a defence buff on the target, multiplies it by 2/(2+k); k = 0..6;
    the staged stat is floored to an integer before use
    mods: attacker 属性特性增伤 x1.05, defender 特性减伤 x0.95
"""
from __future__ import annotations

import math

R_MIN, R_MAX = 217, 255


def stage_mult(up: int = 0, down: int = 0) -> float:
    """Multiplier for one stat from its buff and debuff stages, as the calculator applies them."""
    return (2 + up) / 2 * 2 / (2 + down)


def stat(base: int, iv: int = 31, ev: int = 0, nature: float = 1.0, level: int = 100) -> int:
    """Non-HP stat at the given level (formula verified in game at Lv100)."""
    return math.floor((math.floor((2 * base + iv + ev // 4) * level / 100) + 5) * nature)


def hp_stat(base: int, iv: int = 31, ev: int = 0, level: int = 100) -> int:
    return math.floor((2 * base + iv + ev // 4) * level / 100) + level + 10


def damage_rolls(level: int, power: int, atk: float, dfn: float, *, stab: float = 1.0,
                 type_mult: float = 1.0, atk_up: int = 0, atk_down: int = 0,
                 def_up: int = 0, def_down: int = 0, trait_boost: bool = False,
                 trait_reduce: bool = False, fixed: int = 0, crit: bool = False) -> list[int]:
    a = math.floor(atk * stage_mult(atk_up, atk_down))
    d = math.floor(dfn * stage_mult(def_up, def_down))
    base = (level * 0.4 + 2) * power * a / d / 50 + 2
    m = stab * type_mult * (1.05 if trait_boost else 1) * (0.95 if trait_reduce else 1) * (2 if crit else 1)
    return [math.floor(base * m * r / 255) + fixed for r in range(R_MIN, R_MAX + 1)]


def ko_chance(hp: int, crit_rate16: int = 1, **kw) -> float:
    """Chance that one hit KOs: non-crit rolls weighted (16-n)/16, crit rolls n/16."""
    n = damage_rolls(crit=False, **kw)
    c = damage_rolls(crit=True, **kw)
    p_n = sum(x >= hp for x in n) / len(n)
    p_c = sum(x >= hp for x in c) / len(c)
    cr = crit_rate16 / 16
    return (1 - cr) * p_n + cr * p_c


if __name__ == "__main__":
    # Calculator default case: expect [302 .. 355] and crit [605 .. 710]
    r = damage_rolls(100, 150, 373, 200, stab=1.5)
    c = damage_rolls(100, 150, 373, 200, stab=1.5, crit=True)
    print(r[0], r[-1], c[0], c[-1], len(r))

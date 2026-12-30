"""性格和六项能力值的关系。不认字，靠能力值算。"""
from typing import Dict, Optional

# 性格 → (×1.1 的项, ×0.9 的项)。害羞、实干、坦率、浮躁、认真什么都不改，能力值上分不出来，统一叫「平衡」
NATURES = {
    "孤独": ("atk", "def"), "固执": ("atk", "satk"), "调皮": ("atk", "sdef"), "勇敢": ("atk", "sp"),
    "大胆": ("def", "atk"), "顽皮": ("def", "satk"), "无虑": ("def", "sdef"), "悠闲": ("def", "sp"),
    "保守": ("satk", "atk"), "稳重": ("satk", "def"), "马虎": ("satk", "sdef"), "冷静": ("satk", "sp"),
    "沉着": ("sdef", "atk"), "温顺": ("sdef", "def"), "慎重": ("sdef", "satk"), "狂妄": ("sdef", "sp"),
    "胆小": ("sp", "atk"), "急躁": ("sp", "def"), "开朗": ("sp", "satk"), "天真": ("sp", "sdef"),
    "平衡": (None, None),
}
FIVE = ("atk", "satk", "sp", "def", "sdef")      # 体力不受性格影响


def with_nature(raw4: int, nature: str, stat: str) -> int:
    """能力值乘上性格是多少。raw4 = 不带性格的能力值 × 4，因为学习力 ÷ 4 不先取整，乘完性格才取整。"""
    up, down = NATURES[nature]
    return raw4 * (11 if stat == up else 9 if stat == down else 10) // 40


def raw_stats(panel: Dict[str, int], nature: str) -> Dict[str, set]:
    """知道现在的性格，反推不带性格的能力值（× 4）。取整丢了零头，所以每项有好几个可能。"""
    return {s: {r for r in range(panel[s] * 3, panel[s] * 5) if with_nature(r, nature, s) == panel[s]} for s in FIVE}


def nature_of(panel: Dict[str, int], raw: Dict[str, set]) -> Optional[str]:
    """这组能力值是什么性格。对不上，或者不止一种，返回 None。等级、个体、学习力要和算 raw 时一样。"""
    fits = [n for n in NATURES if all(panel[s] in {with_nature(r, n, s) for r in raw[s]} for s in FIVE)]
    return fits[0] if len(fits) == 1 else None

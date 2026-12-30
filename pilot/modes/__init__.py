from pilot.act import bag


def _refill_bag1() -> bool:
    from pilot.modes import bag_two

    return bag_two.refill_bag1()


bag.refill_bag1 = _refill_bag1      # 背包一缺了精灵要开仓库补，仓库在这一层

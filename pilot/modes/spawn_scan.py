"""从地图画面里认：人物在哪、刷新点出了什么颜色、是不是在入战过场、有没有大面板挡着。"""
import cv2
import numpy as np

from pilot.see.colors import PAL

NEAR_COLOR = 12         # 和颜色码三通道差之和不超过它才算
PATCH_MIN_PX = 6
WANDER_MIN_PX = 20      # 会走动的图扫大框，要求多一些像素
UNDER_PLAYER = 60       # 人物离刷新点这么近就压着它，看不清
CHANGED_MEAN = 60       # 整屏平均差超过它 = 基线拍在了过场或加载画面上


def _blob(mask, kernel, width, height, min_px):
    """膨胀连起碎片，取尺寸合格、真像素最多的一块，返回它的中心。"""
    n, lab, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(mask.astype(np.uint8), np.ones(kernel, np.uint8)))
    best_k, best_i = min_px - 1, None
    for i in range(1, n):
        if width[0] <= st[i][2] <= width[1] and height[0] <= st[i][3] <= height[1]:
            k = int(((lab == i) & mask).sum())
            if k > best_k:
                best_k, best_i = k, i
    if best_i is None:
        return None
    ys, xs = np.nonzero((lab == best_i) & mask)
    return float(xs.mean()), float(ys.mean())


def player_pos(a, ring=None):
    """人物脚下绿色光圈的位置 (x, y)，认不出返回 None。

    ring：地图属性「人物光圈」{"排除": [框], "宽": [最小, 最大]}，给人物缩小的图（404）用。
    """
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    if ring:
        mask = (g > 150) & (g - r > 80) & (g - b > 80)
        for x0, y0, x1, y1 in ring.get("排除", []):
            mask[y0:y1, x0:x1] = False
    else:
        mask = (g > 225) & (r < 70) & (b < 70)
    mask[620:] = False
    mask[:200, 1100:] = False
    mask[:60] = False
    # 光圈常被脚和地面挡成左右几段，所以横向膨胀得宽
    p = _blob(mask, (5, 17), ring.get("宽", [18, 115]), (6, 44), 10) if ring else _blob(mask, (7, 25), (40, 115), (8, 44), 20)
    return (p[0], p[1] - 25) if p else None


def panel_cover(a) -> float:
    """大面板（仓库、背包、融合等）的蓝框占画面中部的比例。地图最高 0.08，精灵包 0.115 起。"""
    b = a[60:600:4, 60:1140:4]
    return float(((b[..., 2] > 180) & (b[..., 0] < 70) & (b[..., 1] > 90) & (b[..., 1] < 175)).mean())


def battle_flash(a, prev) -> bool:
    """入战过场第一帧：整屏突变，而且画面中部变黑。日志里没有入战信号，只能看画面。"""
    if prev is None or float(np.abs(a[::4, ::4] - prev[::4, ::4]).mean()) < 60:
        return False
    return float(a[300:400, 500:700].mean()) < 80


def scene_changed(a, base) -> bool:
    return float(np.abs(a[::8, ::8] - base[::8, ::8]).sum(2).mean()) > CHANGED_MEAN


def _count(px, color) -> int:
    return int((np.abs(px - np.array(PAL[color])).sum(2) <= NEAR_COLOR).sum())


def patch_color(a, base, scan, colors, min_px=PATCH_MIN_PX):
    """扫描框里新出现了哪种颜色：现在够 min_px 个像素，基线里没有。base=None 不比基线。"""
    best = (0, None)
    for x0, y0, x1, y1 in scan:
        for c in colors:
            n = _count(a[y0:y1, x0:x1], c)
            if n >= min_px and n > best[0] and (base is None or _count(base[y0:y1, x0:x1], c) < 3):
                best = (n, c)
    return best[1]


def scan_points(a, base, points, colors, me, wander=False):
    """这一帧各刷新点的颜色 {点号: 颜色}。人物压着的点不看。"""
    out = {}
    for n, p in points.items():
        x, y = p["click"]
        if not wander and me and abs(me[0] - x) < UNDER_PLAYER and abs(me[1] - y) < UNDER_PLAYER:
            continue
        # 没标过扫描框的点，看毛球中心一小块
        scan = p["scan"] or [(x - 18, y - 14, x + 18, y + 14)]
        c = patch_color(a, None if wander else base, scan, colors, WANDER_MIN_PX if wander else PATCH_MIN_PX)
        if c:
            out[n] = c
    return out


def color_center(a, box, color):
    """框里这种颜色的重心，像素太少返回 None。"""
    x0, y0, x1, y1 = box
    ys, xs = np.nonzero(np.abs(a[y0:y1, x0:x1] - np.array(PAL[color])).sum(2) <= NEAR_COLOR)
    return (int(xs.mean()) + x0, int(ys.mean()) + y0) if len(xs) >= WANDER_MIN_PX else None

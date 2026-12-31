"""认弹框。只看底色和按钮的颜色、位置，不认字。"""
from typing import Optional, Tuple

from pilot.see.probes import match, mean_rgb, near, px

ONE_OK = DIALOG_1AND1_CONFIRM = (600, 440)
TWO_OK, TWO_CANCEL = (517, 437), (683, 437)
TWO2_OK, TWO2_CANCEL = (512, 442), (693, 442)
TWO_LOW_OK, TWO_LOW_CANCEL = (498, 476), (689, 476)      # 高一点的左右框，按钮低 36 像素（苏克兑换次数）
TALL_OK = (600, 488)
TWO_KINDS = ("two", "two2", "two_low")
INVITE_CANCEL = (698, 442)
INVITE_EDGE = (450, 435, 455, 447)       # 邀请框的左按钮比「确认」靠左 12 像素，这里是按钮；别的框这里是白底
VICTORY_CONFIRM = (597, 450)
PERSON_PANEL_CLOSE = (735, 157)

DIALOG_1AND1_WHITE = ((440, 300), (760, 300))
DIALOG_1AND1_BODY = ((532, 404), (657, 404), (532, 462), (657, 462))     # 框里这几点至少一点是白的；商店里是商品卡之间的缝
PERSON_PANEL_PROBES = (
    ((722, 157), (27, 126, 226)),    # 关闭按钮外圈蓝
    ((700, 215), (255, 255, 255)),   # 昵称区白底
    ((560, 278), (26, 103, 158)),    # 「称号」深蓝条
    ((470, 380), (255, 255, 255)),   # 战绩白底
)
VICTORY_FRAME_PROBES = (((450, 380), (200, 243, 255)), ((750, 380), (200, 243, 255)),
                        ((562, 440), (151, 192, 248)), ((638, 460), (13, 105, 197)))     # 后两点在按钮上、避开「确认」两个字
PEAK_PANEL_PROBES = (((560, 340), (10, 95, 188), 40), ((620, 340), (9, 92, 182), 40), ((588, 380), (255, 102, 0), 60))


TALK_CORNERS = ((208, 440), (1016, 440), (208, 606), (1016, 606))


def talk_open(a) -> bool:
    """点人物弹出的对话面板：四个角都是蓝的。"""
    for x, y in TALK_CORNERS:
        r, g, b = mean_rgb(a, (x - 2, y - 2, x + 3, y + 3))
        if not (r < 60 and 80 < g < 170 and b > 160):
            return False
    return True


def dialog_1and1_open(a) -> bool:
    """中间一个「确认」的框。"""
    if not all(px(a, p).min() >= 240 for p in DIALOG_1AND1_WHITE):
        return False
    if not any(px(a, p).min() >= 235 for p in DIALOG_1AND1_BODY):
        return False
    for p in (ONE_OK, (565, 440)):       # 称号类的框，按钮正中是白字，要看按钮左半
        r, g, b = px(a, p, 3)
        if b > 150 and b > r + 40 and g > r:
            return True
    return False


dlg = dialog_1and1_open


def two_btn(a) -> bool:
    """左确认、右取消（采集、孵化、逃跑）。按钮里有白字，所以比区域平均色。"""
    return near(mean_rgb(a, (507, 434, 527, 440)), (170, 195, 220), 25) and \
        near(mean_rgb(a, (677, 434, 697, 440)), (124, 152, 182), 25)


def two2_btn(a) -> bool:
    """另一种左右框（仓库「确认要放生吗」、金豆确认）。"""
    def blue(x0, x1):
        p = a[425:460, x0:x1]
        return ((p[..., 2] > 200) & (p[..., 0] < 140)).mean() > 0.15

    white_between = px(a, (600, 440), 3).min() >= 240        # 单按钮框这里是按钮
    return bool(white_between and blue(478, 548) and blue(658, 728))


def two_low_btn(a) -> bool:
    """高一点的左右框：白底，按钮在 y=476，中间没有按钮。"""
    def blue(x0, x1):
        p = a[464:488, x0:x1]
        return float(((p[..., 2] > 150) & (p[..., 2] - p[..., 0] > 60)).mean())

    return bool(_white_body(a) and blue(470, 540) > 0.35 and blue(660, 730) > 0.3 and blue(575, 625) < 0.1)


def two_xy(kind: str, confirm: bool = True) -> Tuple[int, int]:
    """左右框该点哪：确认在左，取消在右。"""
    return {"two": (TWO_OK, TWO_CANCEL), "two2": (TWO2_OK, TWO2_CANCEL),
            "two_low": (TWO_LOW_OK, TWO_LOW_CANCEL)}[kind][0 if confirm else 1]


def _white_body(a) -> bool:
    return bool((a[285:300, 440:760].min(2) > 235).mean() >= 0.8)


def unknown_box(a) -> bool:
    """有白底蓝按钮的框，但不是认识的那几种。只用来存图，不点。"""
    if not _white_body(a) or classify(a)[0]:
        return False
    p = a[425:490, 440:760]
    return bool(((p[..., 2] > 200) & (p[..., 0] < 140)).mean() > 0.03)


def invite_open(a) -> bool:
    """别的玩家发来的邀请（接受、取消）。"""
    return two2_btn(a) and not near(mean_rgb(a, INVITE_EDGE), (255, 255, 255), 30)


def dialog_kind(a) -> Optional[str]:
    """'two'、'two2'、'two_low' 左右两个按钮（TWO_KINDS，点哪看 two_xy）；'invite' 玩家邀请；'one' 中间一个确认；'tall' 长条奖励清单；None 没有框。"""
    if two_btn(a):
        return "two"
    if two2_btn(a):
        return "invite" if invite_open(a) else "two2"
    if two_low_btn(a):
        return "two_low"
    if dlg(a):
        return "one"
    if match(a, "dlg_tall_ok.png", 560, 472, 12):
        return "tall"
    return None


def peak_panel_open(a) -> bool:
    """巅峰之战选模式的面板。它也有黄字，不能当成胜利结算。"""
    return all(near(a[y, x], ref, tol) for (x, y), ref, tol in PEAK_PANEL_PROBES)


def victory_open(a) -> bool:
    if peak_panel_open(a):
        return False
    b = a[270:320, 540:660]
    if int(((b[..., 0] > 220) & (b[..., 1] > 190) & (b[..., 2] < 90)).sum()) <= 500:
        return False
    return all(near(px(a, xy), ref, 40) for xy, ref in VICTORY_FRAME_PROBES)     # 黄色地图也有黄像素，要再看框体


def person_panel_open(a) -> bool:
    """点到人物时弹出的资料面板。"""
    return all(near(px(a, xy), ref, 45) for xy, ref in PERSON_PANEL_PROBES)


def loading_open(a) -> bool:
    """「加载地图」进度面板。会卡在 100% 不动，那时只能刷新。"""
    bar = mean_rgb(a, (490, 398, 690, 402))
    return bool((a[426:438, 492:520] > 235).all() and (a[426:438, 680:712] > 235).all()
                and bar[2] > 120 and bar[0] < 120)


def pet_card(a) -> bool:
    """误点到基地里走动的精灵弹出的信息卡。"""
    return match(a, "pet_info_btns.png", 480, 519)


def robot(a) -> bool:
    """资源点的黑机器人。"""
    return int(a[164:174, 332:340].sum(2).max()) <= 40


def classify(a) -> Tuple[Optional[str], Optional[Tuple[int, int]]]:
    """返回 (类型, 点哪)。没框是 (None, None)；两按钮框由各流程自己决定点哪边，这里点哪是 None。"""
    if victory_open(a):
        return "胜利结算", VICTORY_CONFIRM
    if person_panel_open(a):
        return "人物面板", PERSON_PANEL_CLOSE
    return {"two": ("两按钮", None), "two2": ("两按钮", None), "two_low": ("两按钮", None), "one": ("1and1", ONE_OK),
            "invite": ("邀请", INVITE_CANCEL), "tall": ("长条奖励", TALL_OK)}.get(dialog_kind(a), (None, None))

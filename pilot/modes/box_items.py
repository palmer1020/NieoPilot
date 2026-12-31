"""储存箱和精灵包道具页：找并使用金豆福袋、用能量吸收器、读储存箱数字。

命令行：python -m pilot.modes.box_items look            找福袋、读第 2 标签第 1 页的数字，什么都不用掉
       python -m pilot.modes.box_items fudai <最多几个>  真的用福袋
       python -m pilot.modes.box_items learn <图名> <12 个数，逗号隔开，空格写 0>
           教它认数字：look 会把原图存到 logs/box_digits，照着图从左到右、从上到下写数。多教几张才认得全
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np

from pilot.base.config import DATA_DIR, ROOT
from pilot.base.stop import Stopped, check_stop
from pilot.base.store import read_json, write_json
from pilot.modes import shared as D
from pilot.see.dialogs import TWO_KINDS, two_xy

with open(os.path.join(DATA_DIR, "weekly.json"), encoding="utf-8") as _f:
    _ALL = json.load(_f)
BOX, BAG = _ALL["储存箱"], _ALL["精灵包道具页"]
PANEL = tuple(BOX["面板"])
TPL_DIR = os.path.join(DATA_DIR, "templates")
SAMPLES = os.path.join(ROOT, "logs", "box_digits")
TESSERACT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"

# 最近一次用福袋：xy = 上次用掉的那格；not_found = 所有标签都翻过，确实没有
FUDAI_STATE = {"xy": None, "not_found": False}


# ---------- 模板和数字 ----------

def load_tpl(name: str):
    """读模板图成 RGB 数组；没有这个文件返回 None。"""
    path = os.path.join(TPL_DIR, name)
    if not os.path.isfile(path):
        D.say(f"缺模板图 {name}")
        return None
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB")).astype(np.float32)


def slide(win, t):
    """模板 t 在 win 里滑动，返回 (最小差, x, y)；差是 0–1，0 = 一模一样。"""
    import cv2
    win = np.ascontiguousarray(win).astype(np.float32)
    v, _, (x, y), _ = cv2.minMaxLoc(cv2.matchTemplate(win, t, cv2.TM_SQDIFF_NORMED))
    return float(v), x, y


def shifted_template(a, name: str, x: int, y: int, radius: int = 18, threshold: float = 15):
    """模板左上角应在 (x,y)，允许上下左右挪 radius 像素。返回位移 (dx,dy)；对不上或缺模板返回 None。"""
    t = load_tpl(name)
    if t is None:
        return None
    h, w = t.shape[:2]
    x0, y0 = max(0, x - radius), max(0, y - radius)
    win = a[y0:y + h + radius, x0:x + w + radius]
    _, px, py = slide(win, t)
    if np.abs(win[py:py + h, px:px + w] - t).mean() >= threshold:
        return None
    return x0 + px - x, y0 + py - y


def tesseract_path():
    """tesseract 程序的位置；没装返回 None。"""
    return shutil.which("tesseract") or (TESSERACT if os.path.isfile(TESSERACT) else None)


def _ocr_digits(img, psm: str, allow: str) -> str:
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "n.png")
        img.save(path)
        exe = tesseract_path()
        data = os.path.join(os.path.dirname(exe), "tessdata")       # 不指明的话，有的电脑会去别的文件夹找语言包
        r = subprocess.run([exe, path, "stdout", *(["--tessdata-dir", data] if os.path.isdir(data) else []),
                            "--psm", psm, "-c", f"tessedit_char_whitelist={allow}"],
                           capture_output=True, text=True, timeout=15)
    if r.returncode:
        raise OSError(r.stderr.strip()[-200:])
    return "".join(r.stdout.split())


def read_digits(a, box, raw: bool = False):
    """读一小块里的数字，返回整数；raw=True 返回原字串（可带 /）。读不出返回 None。"""
    if tesseract_path() is None:
        D.say("没装 tesseract，数字读不出")
        return None
    from PIL import Image
    x0, y0, x1, y1 = box
    im = Image.fromarray(np.asarray(a)[y0:y1, x0:x1].astype(np.uint8)).convert("L")
    big = np.asarray(im.resize((im.width * 3, im.height * 3), Image.LANCZOS))
    bw = np.where(big > 180, 255, 0).astype(np.uint8)
    for g, pad in ((big, dict(pad_width=15, mode="edge")),
                   (bw, dict(pad_width=40, mode="constant", constant_values=255))):
        img = Image.fromarray(np.pad(g, **pad))
        for psm in ("7", "10"):
            try:
                s = _ocr_digits(img, psm, "0123456789" + ("/" if raw else ""))
            except (OSError, subprocess.SubprocessError) as e:
                D.say(f"tesseract 出错：{e}")
                return None
            if raw and s:
                return s
            if s.isdigit():
                return int(s)
    return None


# ---------- 储存箱 ----------

def cells():
    """储存箱一页 12 格的中心，先行后列。"""
    return [(x, y) for y in BOX["行y"] for x in BOX["列x"]]


def _box_open(a) -> bool:
    """储存箱开着：左边人物白底 + 物品区顶边深蓝；或第 1 格旁是浅灰格底。"""
    a = np.asarray(a).astype(int)
    white = float((a[300:520, 290:530].min(2) > 235).mean()) > 0.45
    c = a[200:230, 630:670]
    gray = float(((c.min(2) > 195) & (c.max(2) - c.min(2) < 25)).mean()) > 0.5
    f = a[160:175, 585:880]
    blue = float(((f[..., 2] > 55) & (f[..., 2] - f[..., 0] > 30)).mean()) > 0.6
    return (white and blue) or gray


def open_tab(tab: int = 2) -> bool:
    """打开储存箱并切到第 tab 个标签（1–4）。"""
    if not _box_open(D.grab()):
        for _ in range(3):      # 刚登录时第一下会被吞掉
            D.ck("新系统.储存箱")
            if D.wait(_box_open, 3) is not None:
                break
        else:
            D.save("box_not_open")
            D.say("储存箱没开")
            return False
        time.sleep(1.0)
    for _ in range(5):          # 刚打开时连着几下都可能被吞掉
        D.click(BOX["标签x"], BOX["标签y"][tab - 1])
        if D.wait(lambda a: tab_on(a, tab), 1.5) is not None:
            time.sleep(0.8)
            return True
    D.save("box_tab")
    D.say(f"储存箱第 {tab} 个标签点不过去")
    return False


def tab_on(a, tab: int) -> bool:
    """第 tab 个标签选中了：它和物品区连成一片，中间没有深蓝分隔线。"""
    return int(np.asarray(a)[BOX["标签y"][tab - 1], 902][1]) > 120


def next_page() -> bool:
    """翻到下一页。点击常被吞，所以画面没变就再点，点 4 次都没变才算到底，返回 False。"""
    before = _thumb(D.grab())
    for _ in range(4):
        D.click(*BOX["下一页"])
        if D.wait(lambda a: np.abs(_thumb(a) - before).mean() >= 1.0, 1.5) is not None:
            time.sleep(0.5)
            return True
    return False


def close_box() -> None:
    D.click(*BOX["关闭"])
    time.sleep(0.8)


def _park() -> None:
    """鼠标挪到右下角空处，让提示框消失。"""
    D.hover(*BOX["空处"])
    time.sleep(0.4)


def empty_cell(a, x: int, y: int) -> bool:
    """格心颜色几乎不变 = 没有东西。"""
    return float(np.asarray(a)[y - 20:y + 20, x - 20:x + 20].std()) < 8


# ---------- 金豆福袋 ----------

def fudai_ready() -> bool:
    """福袋模板齐了才敢找；缺了就认不出，不能当成「没有福袋」。"""
    return os.path.isfile(os.path.join(TPL_DIR, BOX["福袋模板"][0]))


def fudai_at(a, x: int, y: int) -> bool:
    """这一格是金豆福袋。只认模板：按颜色认会把机械道具当成福袋。"""
    win = np.asarray(a)[y - 36:y + 16, x - 36:x + 36]
    for name in BOX["福袋模板"]:
        if os.path.isfile(os.path.join(TPL_DIR, name)) and slide(win, load_tpl(name))[0] < 0.03:
            return True
    return False


def _thumb(a):
    x0, y0, x1, y1 = PANEL
    return np.asarray(a)[y0:y1:4, x0:x1:4].astype(int)


def find_fudai(tabs=None, max_pages: int = 12):
    """逐标签逐页找福袋，返回 (标签, 页, (x, y))；都没有返回 None。"""
    for tab in tabs or BOX["福袋先找标签"]:
        if not open_tab(tab):
            return None
        for pg in range(1, max_pages + 1):
            check_stop("找福袋")
            _park()
            a = D.grab()
            if not _box_open(a):
                D.save("fudai_box_lost", a)
                return None
            for xy in cells():
                if not empty_cell(a, *xy) and fudai_at(a, *xy):
                    return tab, pg, xy
            if not next_page():
                break
    FUDAI_STATE["not_found"] = True
    return None


def use_fudai(max_n: int = 4, dry: bool = False, on_used=None) -> int:
    """用掉最多 max_n 个金豆福袋，返回用掉的个数。dry=True 走到确认框就点取消。每用掉一个调用 on_used()。"""
    FUDAI_STATE.update(xy=None, not_found=False)
    if not fudai_ready():
        D.say("缺福袋模板，不用福袋")
        return 0
    used = 0
    while used < max_n:
        check_stop("用福袋")
        a, xy = D.grab(), FUDAI_STATE["xy"]
        if not (xy and _box_open(a) and fudai_at(a, *xy)):
            if _box_open(a):
                close_box()
            found = find_fudai()
            if not found:
                break
            xy = found[2]
        D.click(*xy)
        a = D.wait(lambda s: D.dialog_kind(s) in TWO_KINDS, 3)
        if a is None:
            D.save("fudai_no_confirm")
            D.say("点了福袋没弹出确认框，停下")
            break
        kind = D.dialog_kind(a)
        if dry:
            D.click(*two_xy(kind, confirm=False))
            D.say("找到福袋，确认框正常；只看，已取消")
            break
        D.click(*two_xy(kind))
        if D.wait(lambda s: D.dialog_kind(s) == "one", 4) is None:
            D.save("fudai_no_result")
            D.say("点了使用没看到结果框，停下")
            break
        used += 1
        FUDAI_STATE["xy"] = xy
        if on_used:
            on_used()
        D.clear_dialogs(quiet=0.8)
        _park()
    if _box_open(D.grab()):
        close_box()
    D.say(f"用了 {used} 个金豆福袋")
    return used


# ---------- 精灵包道具页 ----------

def bag_cells(a):
    """道具页的格子中心：格子是浅灰方块，按行列投影找。"""
    x0, y0, x1, y1 = BAG["面板"]
    sub = np.asarray(a)[y0:y1, x0:x1].astype(int)
    light = (sub.min(2) > 195) & (sub.max(2) - sub.min(2) < 25)

    def runs(v, thr, minlen=30):
        out, s = [], None
        for i, on in enumerate([*(v > thr), False]):
            if on and s is None:
                s = i
            elif not on and s is not None:
                if i - s >= minlen:
                    out.append((s + i) // 2)
                s = None
        return out

    cols, rows = runs(light.sum(0), light.shape[0] * 0.12), runs(light.sum(1), light.shape[1] * 0.12)
    return [(x0 + c, y0 + r) for r in rows for c in cols
            if light[max(0, r - 25):r + 25, max(0, c - 25):c + 25].mean() > 0.2]


def open_items(timeout: float = 6.0) -> bool:
    """重新打开精灵包的道具页（开着时格子不会刷新，所以先关）。包里至少要有 1 只精灵，否则道具页点不开。"""
    D.clear_dialogs(quiet=1.0)
    if bag_cells(D.grab()):
        D.click(*BAG["关包"])
        D.wait(lambda a: not bag_cells(a), timeout)
    D.click(*BAG["开包"])
    D.wait(lambda a: D.match(a, "pet_info_btns.png", 480, 519), timeout)
    D.click(*BAG["道具标签"])
    if D.wait(lambda a: bool(bag_cells(a)), timeout) is None:
        D.save("bag_items_open_fail")
        return False
    return True


def find_item(name: str, max_pages: int = 6):
    """从当前页往后找道具图标，返回 (x, y)；没有返回 None。和相似道具比，更像本尊才算。"""
    item = BAG["可用"][name]
    t = load_tpl(item["模板"])
    if t is None:
        return None
    alike = load_tpl(item["混淆模板"])
    x0, y0, x1, y1 = BAG["面板"]
    last = None
    for _ in range(max_pages):
        check_stop("找道具")
        _park()
        part = D.grab()[y0:y1, x0:x1]
        if last is not None and np.abs(part.astype(int) - last).mean() < 1.0:
            return None
        v, x, y = slide(part, t)
        if v < 0.08:
            spot = part[max(0, y - 4):y + t.shape[0] + 4, max(0, x - 4):x + t.shape[1] + 4]
            if alike is None or slide(spot, alike)[0] > v:
                return x0 + x + t.shape[1] // 2, y0 + y + 30
        last = part.astype(int)
        D.click(*BAG["下一页"])
        time.sleep(0.8)
    return None


def use_all(name: str = "能量吸收器", limit: int = 60, dry: bool = False) -> dict:
    """把道具页里的 name 用到找不到为止（最多 limit 个）。返回 {"used": 个数, "left": 还有没有, "err": 原因}。"""
    item = BAG["可用"].get(name)
    if item is None:
        return {"used": 0, "left": None, "err": f"不许用「{name}」"}
    if not all(os.path.isfile(os.path.join(TPL_DIR, item[k])) for k in ("模板", "混淆模板")):
        return {"used": 0, "left": None, "err": f"缺「{name}」或相似道具的模板"}
    used, err, left = 0, None, None
    while used <= limit:
        check_stop(f"用{name}")
        if not open_items():        # 用掉一个后精灵包会自己关上，每次都重开
            err = "道具页没打开"
            break
        xy = find_item(name)
        left = xy is not None
        if not left or used == limit:
            break
        D.click(*xy)
        a = D.wait(lambda s: D.dialog_kind(s) in TWO_KINDS, 3)
        if a is None:
            D.save("item_no_confirm")
            err = "没弹出确认框"
            break
        kind = D.dialog_kind(a)
        if dry:
            D.save("item_confirm", a)
            D.click(*two_xy(kind, confirm=False))
            time.sleep(0.6)
            break
        D.click(*two_xy(kind))
        if D.wait(lambda s: D.dialog_kind(s) not in TWO_KINDS, 3) is None:
            D.save("item_confirm_stuck")
            err = "确认框没关"
            break
        used += 1
        D.clear_dialogs(quiet=1.0, first_to=1.5)
    if bag_cells(D.grab()):
        D.click(*BAG["关包"])
        time.sleep(0.8)
    D.say(f"{name}：用了 {used} 个" + (f"，停下：{err}" if err else ""))
    return {"used": used, "left": left, "err": err}


# ---------- 储存箱格子右下角的数字 ----------
# 数字笔画在 1200×700 里只剩 1 像素，要用原始分辨率。模板按物品区 404 像素宽做。

NAT_W = 404
SL = (53, 41, 28, 16, 3)        # 从个位往前，每位数字的左边。第 5 位是按间距推的，没对过真图
FIFTH = 0.15                    # 第 5 位贴着图标边，和哪个数字都不够像就当没有
GW, GH, GR0 = 12, 18, 11        # 一位数字的宽、高、上边
LR, LC = (9, 31), (52, 58)      # 个位的比对区（行、列）
DIGIT_FILE = os.path.join(TPL_DIR, "box_digits.npz")


def digit_templates():
    """储存箱数字模板；没有就返回 None，要先用 train_digits 做。"""
    if not os.path.isfile(DIGIT_FILE):
        return None
    with np.load(DIGIT_FILE) as z:
        return {k: z[k] for k in z.files}


def grab_native():
    """物品区的原始分辨率截图。"""
    g = D.game()
    a = g.capture.client()
    vx, vy, w, h = g.window.get_current_viewport()
    x0, y0, x1, y1 = (round(v * k + o) for v, k, o in zip(PANEL, (w / 1200, h / 700) * 2, (vx, vy) * 2))
    return a[y0:y1, x0:x1]


def native_panel(nat):
    """物品区原图统一到 404 像素宽。"""
    if nat.shape[1] == NAT_W:
        return np.asarray(nat).astype(int)
    from PIL import Image
    h = round(nat.shape[0] * NAT_W / nat.shape[1])
    return np.asarray(Image.fromarray(nat.astype(np.uint8)).resize((NAT_W, h), Image.LANCZOS)).astype(int)


def strip(nat, ci: int):
    """第 ci 格（先行后列）右下角的数字区，灰度。"""
    scale = NAT_W / (PANEL[2] - PANEL[0])
    x, y = cells()[ci]
    x0, y0 = round((x - 6 - PANEL[0]) * scale), round((y + 18 - PANEL[1]) * scale)
    g = nat.min(2).astype(float)[y0 - 6:y0 + 32, x0 - 3:x0 + 70]
    return np.pad(g, ((0, 46 - g.shape[0]), (0, 73 - g.shape[1])), constant_values=215)


def _digit(s, k: int, dx: int = 0, dy: int = 0):
    c = SL[k] + dx
    return np.clip((s[GR0 + dy:GR0 + dy + GH, c - 1:c - 1 + GW] - 228) / 22, 0, 1)


def _last(s, dx: int = 0, dy: int = 0):
    return s[LR[0] + dy:LR[1] + dy, LC[0] + dx:LC[1] + dx]


def _has(s, k: int) -> bool:
    c = SL[k]
    return int((s[GR0 + 1:GR0 + GH - 1, c:c + 8] > 246).sum()) >= 6


def read_cell(s, tpl, ci: int):
    """读一格 → (数字串, 个位的差)。'' = 空格；差越小越准，模板里没有这一格时是 None。"""
    best = None
    for i in np.nonzero(tpl["last_cell"] == ci)[0]:
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                d = float(np.abs(_last(s, dx, dy) - tpl["last_img"][i]).mean())
                if best is None or d < best[0]:
                    best = (d, str(tpl["last_digit"][i]))
    if best is None:
        return "?", None
    if best[1] == "E":
        return "", best[0]
    out = best[1]
    for k in range(1, len(SL)):
        if not _has(s, k):
            break
        if len(tpl["gen_digit"]) == 0:
            return "?", best[0]
        tries = [((tpl["gen_img"] - _digit(s, k, dx, dy)) ** 2).mean(axis=(1, 2))
                 for dx in (-1, 0, 1) for dy in (-2, -1, 0, 1, 2)]
        diff = np.min(tries, axis=0)
        if k == 4 and diff.min() > FIFTH:
            break
        out = str(tpl["gen_digit"][int(diff.argmin())]) + out
    return out, best[0]


def read_page(nat, tpl):
    """读一整页 12 格：每格是整数、0（空格）或 None（不确定）。"""
    nat = native_panel(nat)
    out = []
    for ci in range(12):
        s, dist = read_cell(strip(nat, ci), tpl, ci)
        sure = dist is not None and dist < 1.5
        out.append(None if not sure or s == "?" else int(s or 0))
    return out


def train_digits(samples, path: str = None) -> str:
    """按人工核对过的数字做模板。samples = [(物品区原图, [12 个数，空格写 0])…]。返回存到哪里。"""
    cell, last, img, digits, shapes = [], [], [], [], []
    for nat, counts in samples:
        nat = native_panel(nat)
        for ci, n in enumerate(counts):
            s, v = strip(nat, ci), str(n) if n else ""
            cell.append(ci)
            last.append(v[-1] if v else "E")
            img.append(_last(s))
            for k, d in enumerate(reversed(v[:-1]), start=1):
                digits.append(d)
                shapes.append(_digit(s, k))
    path = path or DIGIT_FILE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    np.savez(path, last_cell=np.array(cell), last_digit=np.array(last), last_img=np.array(img),
             gen_digit=np.array(digits), gen_img=np.array(shapes).reshape(-1, GH, GW))
    return path


def save_sample():
    """储存箱开着时，把物品区原图存到 logs/box_digits，等人写上数字。返回文件路径。"""
    from PIL import Image
    os.makedirs(SAMPLES, exist_ok=True)
    path = os.path.join(SAMPLES, time.strftime("%m%d_%H%M%S.png"))
    Image.fromarray(np.asarray(grab_native()).astype(np.uint8)).save(path)
    return path


def learn(name: str, counts) -> int:
    """给存过的一张原图写上 12 个数，再用所有写过数的图重做模板。返回用了几张。"""
    from PIL import Image
    book = os.path.join(SAMPLES, "counts.json")
    known = {**read_json(book), os.path.basename(name): list(counts)}
    pages = [(np.asarray(Image.open(os.path.join(SAMPLES, n)).convert("RGB")), c) for n, c in known.items()]
    train_digits(pages)
    write_json(book, known)
    return len(pages)


def read_box_page(tab: int = 2, close: bool = True):
    """打开储存箱某标签第 1 页，返回 12 格数字；没有数字模板时只留截图，返回 None。"""
    if not open_tab(tab):
        return None
    _park()
    D.save(f"box_t{tab}_p1")
    D.say(f"数字原图：{save_sample()}")
    tpl = digit_templates()
    out = read_page(grab_native(), tpl) if tpl else None
    if close:
        close_box()
    return out


def look() -> bool:
    """只看：福袋在哪、第 2 标签第 1 页的数字。"""
    if not D.mode_start():
        return False
    nums = read_box_page(2, close=False)
    D.say(f"第 2 标签第 1 页：{nums or '没有数字模板，已截图'}")
    if fudai_ready():
        D.say(f"福袋：{find_fudai() or '没找到'}")
    if _box_open(D.grab()):
        close_box()
    return True


def main(argv=None) -> int:
    """退出码：0 = 成，1 = 没做成，2 = 命令写错。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        if argv == ["look"]:
            return 0 if look() else 1
        if len(argv) == 2 and argv[0] == "fudai" and argv[1].isdigit() and int(argv[1]) > 0:
            return 0 if D.mode_start() and use_fudai(int(argv[1])) > 0 else 1
        if len(argv) == 3 and argv[0] == "learn":
            nums = argv[2].split(",")
            if len(nums) == 12 and all(n.isdigit() for n in nums):
                D.say(f"学好了，一共用了 {learn(argv[1], [int(n) for n in nums])} 张图")
                return 0
    except Stopped as e:
        D.say(f"已停下：{e}")
        return 1
    D.say("用法：python -m pilot.modes.box_items look | fudai <最多几个> | learn <图名> <12 个数>")
    return 2


if __name__ == "__main__":
    D.run_main("box_items")

"""QQ 群收兑换码：读群公告和聊天里的码，记进兑换码记录。只读，不点输入框，不发消息。

命令行：python -m pilot.modes.qq_reader          读一次群公告
        python -m pilot.modes.qq_reader watch    每分钟看一眼聊天，直到有 STOP_QQWATCH 文件

要先在 QQ 里把群聊单独开成一个窗口。群名写在 pilot/local.json：{"qq_group": "群名"}。
"""
import ctypes
import json
import os
import re
import subprocess
import sys
import tempfile
import time

from pilot.base import accounts, screens
from pilot.base.config import DATA_DIR, ROOT, load_local

OCR_PS = os.path.join(DATA_DIR, "scripts", "win_ocr.ps1")
STOP = os.path.join(ROOT, "STOP_QQWATCH")
CODE = re.compile(r"^[A-Za-z0-9]{15,17}$")
CODE_AT_END = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]{15,17}$")
KEYWORDS = ("维护", "停服", "更新", "补偿", "开服", "兑换", "重启")
CHAT_SIZE, NOTICE_SIZE = (1300, 1000), (880, 960)
CHAT_BOX = (10, 95, 1110, 785)      # 聊天内容那一块
NOTICE_BUTTON = (1150, 120)


def say(*words) -> None:
    print(time.strftime("%H:%M:%S"), "[QQ]", *words, flush=True)


# ---------- 窗口 ----------

def find(title: str) -> int:
    """标题里有这几个字的 QQ 窗口，没有返回 0。"""
    import win32gui
    import win32process

    out = []

    def visit(h, _):
        try:
            if (win32gui.IsWindowVisible(h) and title in win32gui.GetWindowText(h)
                    and accounts._process_name(win32process.GetWindowThreadProcessId(h)[1]).lower() == "qq.exe"):
                out.append(h)
        except Exception:
            pass        # 枚举途中窗口关掉了
        return True

    win32gui.EnumWindows(visit, None)
    return out[0] if out else 0


def place(h: int, size: tuple) -> None:
    """放到大号的 Pilot 屏上，大小固定，不抢焦点。点的位置都按这个大小量的。"""
    import win32con
    import win32gui

    displays = screens.monitors()
    x, y = displays[screens.slots_for("main", displays)[0]]["work"][:2]
    if win32gui.IsIconic(h):
        win32gui.ShowWindow(h, win32con.SW_SHOWNOACTIVATE)
    left, top, right, bottom = win32gui.GetWindowRect(h)
    if (right - left, bottom - top) != size:
        win32gui.SetWindowPos(h, 0, x + 40, y + 40, *size, win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
        time.sleep(0.8)


def shot(h: int):
    """整个窗口的图。QQ 不听普通的后台截图，要用 PW_RENDERFULLCONTENT。"""
    import win32gui
    import win32ui
    from PIL import Image

    left, top, right, bottom = win32gui.GetWindowRect(h)
    hdc = win32gui.GetWindowDC(h)
    dc = win32ui.CreateDCFromHandle(hdc)
    mem, bmp = dc.CreateCompatibleDC(), win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(dc, right - left, bottom - top)
    mem.SelectObject(bmp)
    try:
        ctypes.windll.user32.PrintWindow(h, mem.GetSafeHdc(), 2)
        info = bmp.GetInfo()
        return Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]), bmp.GetBitmapBits(True), "raw", "BGRX", 0, 1).copy()
    finally:
        mem.DeleteDC()
        dc.DeleteDC()
        win32gui.ReleaseDC(h, hdc)
        win32gui.DeleteObject(bmp.GetHandle())


def _render(h: int) -> int:
    """真正收鼠标消息的子窗口。"""
    import win32gui

    kids = []
    win32gui.EnumChildWindows(
        h, lambda c, _: kids.append(c) if win32gui.GetClassName(c) == "Chrome_RenderWidgetHostHWND" else None, None)
    return kids[0] if kids else h


def click(h: int, x: int, y: int) -> None:
    import win32api
    import win32con
    import win32gui

    target, at = _render(h), win32api.MAKELONG(int(x), int(y))
    for msg, key in ((win32con.WM_MOUSEMOVE, 0), (win32con.WM_LBUTTONDOWN, 1), (win32con.WM_LBUTTONUP, 0)):
        win32gui.PostMessage(target, msg, key, at)
        time.sleep(0.05)


def wheel_down(h: int, notches: int = 40) -> None:
    """滚到最新一条。滚轮消息要的是屏幕坐标。"""
    import win32api
    import win32con
    import win32gui

    target, (left, top, _, _) = _render(h), win32gui.GetWindowRect(h)
    for _ in range(notches):
        win32gui.PostMessage(target, win32con.WM_MOUSEWHEEL, win32api.MAKELONG(0, -120 & 0xFFFF),
                             win32api.MAKELONG(left + 560, top + 450))
        time.sleep(0.02)


# ---------- 认字 ----------

def ocr(im, lang: str, scale: int = 2) -> list:
    """用 Windows 自带的认字，返回 [{text, x, y, w, h}]。这里认的是 QQ 里的文字，不是游戏画面。"""
    from PIL import Image

    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        im.resize((im.width * scale, im.height * scale), Image.LANCZOS).save(path)
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", OCR_PS,
                            "-Path", path, "-Lang", lang], capture_output=True, timeout=60)
    finally:
        os.remove(path)
    if r.returncode:
        raise RuntimeError("认字失败：" + r.stderr.decode("utf-8", "ignore")[:200])
    rows = json.loads(r.stdout.decode("utf-8-sig") or "[]")
    return [{"text": d["text"], **{k: d[k] // scale for k in "xywh"}} for d in rows]


def norm_code(s: str) -> str:
    """几乎全大写的码里，小写 l 其实是 I。1 和 I、0 和 O 分不清，留原样。"""
    s = s.replace(" ", "")
    return s.replace("l", "I") if sum(c.isupper() for c in s) >= len(s) - 3 else s


def codes_from_notice(en_rows: list, zh_rows: list) -> list:
    """公告文字里的码，从上到下，也就是从旧到新。同一行中文写了「空格」的，码前面要加一个空格。"""
    spaces = [d["y"] for d in zh_rows if "空格" in d["text"].replace(" ", "")]
    out = []
    for d in sorted(en_rows, key=lambda d: d["y"]):
        words = d["text"].split()
        for s in (d["text"], words[-1] if words else ""):
            c = norm_code(s)
            if CODE.match(c):
                out.append((" " + c[-15:]) if any(abs(y - d["y"]) < 8 for y in spaces) else c)
                break
    return out


def codes_from_chat(en_rows: list) -> list:
    found = (CODE_AT_END.search(d["text"].replace(" ", "")) for d in en_rows)
    return [norm_code(m.group()) for m in found if m]


def new_lines(lines: list, seen: list) -> list:
    """这一屏里排在上次见过的最后一行之后的。第一次看只记下，不算新。"""
    if not seen:
        return []
    last = max((i + 1 for i, s in enumerate(lines) if s in seen[-40:]), default=0)
    return lines[last:]


# ---------- 收码 ----------

def add(codes: list) -> None:
    """记进兑换码记录。重复的由 cdk 自己跳过。"""
    if codes:
        subprocess.run([sys.executable, "-m", "pilot.modes.cdk", "add", *codes], cwd=ROOT, check=True)


def group_window() -> int:
    group = load_local().get("qq_group", "")
    if not group:
        say('没写群名。在 pilot/local.json 里加 "qq_group"')
        return 0
    h = find(group)
    if not h:
        say("没找到这个群的聊天窗口，请在 QQ 里把它单独打开")
    return h


def scan_notice() -> bool:
    """只看第一条公告，也就是置顶的兑换码汇总。"""
    g = group_window()
    if not g:
        return False
    place(g, CHAT_SIZE)
    n = find("群公告")
    if not n:
        click(g, *NOTICE_BUTTON)
        end = time.time() + 6
        while not n and time.time() < end:
            time.sleep(0.3)
            n = find("群公告")
    if not n:
        say("群公告窗口没打开")
        return False
    place(n, NOTICE_SIZE)
    im = shot(n)
    zh = ocr(im, "zh-Hans-CN")
    more = next((d for d in zh if d["text"].replace(" ", "") == "展开" and d["y"] < 300), None)
    if more:
        click(n, more["x"] + more["w"] // 2, more["y"] + more["h"] // 2)
        time.sleep(1.2)
        im = shot(n)
        zh = ocr(im, "zh-Hans-CN")
    bottom = next((d["y"] for d in zh if d["text"].replace(" ", "") == "收起"), im.height)
    box = im.crop((16, 100, im.width - 20, bottom))
    codes = codes_from_notice(ocr(box, "en-US", 3), ocr(box, "zh-Hans-CN", 2))
    say(f"公告里有 {len(codes)} 个码")
    add(codes)
    return True


def watch(every: float = 60) -> None:
    seen, sent = [], set()
    while not os.path.exists(STOP):
        g = group_window()
        if g:
            try:
                place(g, CHAT_SIZE)
                wheel_down(g)
                time.sleep(0.8)
                im = shot(g).crop(CHAT_BOX)
                rows = sorted(ocr(im, "zh-Hans-CN"), key=lambda d: d["y"])
                lines = [s for s in (d["text"].replace(" ", "") for d in rows) if s]
                fresh = new_lines(lines, seen)
                seen = (seen + fresh)[-400:] if seen else lines
                hits = [s for s in fresh if any(k in s for k in KEYWORDS)]
                if hits:
                    say("群里提到：", *hits)
                codes = [c for c in codes_from_chat(ocr(im, "en-US", 3)) if c not in sent]
                add(codes)
                sent.update(codes)
            except Exception as e:      # 窗口关了、认字超时，下一分钟再看
                say(f"这次没看成：{type(e).__name__} {e}")
        time.sleep(every)
    say("看到 STOP_QQWATCH，退出")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["watch"]:
        watch()
        return 0
    if argv:
        print(__doc__)
        return 2
    return 0 if scan_notice() else 1


if __name__ == "__main__":
    sys.exit(main())

"""把一场对战的连续截图拼成对照图：血条和伤害数字 + 文字战报 + 技能 PP，方便按回合读数。

截图由台式机 core/wild_fight.py 的 _film_battle 存（文件名 = 进战后的秒数，画布 1200×700）。
用法：python pvp_sim/tools/film_sheet.py <截图文件夹> <输出.png> [开始秒] [结束秒]
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw

COLS, W, H = 3, 600, 330


def sheet(folder, out, t0=0.0, t1=1e9):
    files = [f for f in sorted(Path(folder).glob("*.png")) if t0 <= float(f.stem) <= t1]
    page = Image.new("RGB", (COLS * W, -(-len(files) // COLS) * H))
    for i, f in enumerate(files):
        im = Image.open(f).convert("RGB")
        cell = Image.new("RGB", (W, H))
        cell.paste(im.crop((0, 0, 1200, 260)).resize((600, 130)), (0, 0))
        cell.paste(im.crop((0, 530, 370, 695)), (0, 145))
        cell.paste(im.crop((400, 540, 830, 695)).resize((230, 83)), (370, 145))
        ImageDraw.Draw(cell).text((375, 240), f.stem, fill="white")
        page.paste(cell, (i % COLS * W, i // COLS * H))
    page.save(out)


if __name__ == "__main__":
    sheet(sys.argv[1], sys.argv[2], *map(float, sys.argv[3:5]))

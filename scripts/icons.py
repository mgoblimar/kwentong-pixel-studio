"""Draws the placeholder icon sheet of the web page: .venv/Scripts/python scripts/icons.py

  kpstudio/web/static/ui/icons.png    one row of 13 icons, 16x16 each, so 208x16; no gaps, transparent background

Order, left to right. site.css finds an icon by this number (--i), so keep the grid and the order:
  0 YT letters    1 FB letters    2 TT letters
  3 outline: not sent    4 dot: uploaded    5 clock: scheduled    6 check: posted    7 cross: skipped or failed
  8 gear: Settings, in the header
  9 character    10 prop, a box    11 background, hills and sun    12 effect, sparks: the kinds on Art, Make

The page shows them at 2x, nearest neighbour, in the colour of the text around them: only the shape counts, not the
colour in the PNG. Redraw the PNG in Aseprite at the same
size. Running this again replaces the sheet with the placeholder, so it asks for --force when the file is there."""

from __future__ import annotations

import sys

from PIL import Image
from tools import ROOT

SHEET = ROOT / "kpstudio" / "web" / "static" / "ui" / "icons.png"
SIZE = 16
INK = (0x3A, 0x35, 0x35, 255)      # any solid colour does

LETTERS = {
    "Y": ("XX..XX", "XX..XX", "XX..XX", "XXXXXX", ".XXXX.", "..XX..", "..XX..", "..XX..", "..XX..", "..XX.."),
    "T": ("XXXXXX", "XXXXXX", "..XX..", "..XX..", "..XX..", "..XX..", "..XX..", "..XX..", "..XX..", "..XX.."),
    "F": ("XXXXXX", "XXXXXX", "XX....", "XX....", "XXXXX.", "XXXXX.", "XX....", "XX....", "XX....", "XX...."),
    "B": ("XXXXX.", "XXXXXX", "XX..XX", "XX..XX", "XXXXX.", "XXXXX.", "XX..XX", "XX..XX", "XXXXXX", "XXXXX."),
}
OUTLINE = ("...XXXX...", ".XX....XX.", ".X......X.", "X........X", "X........X", "X........X", "X........X", ".X......X.", ".XX....XX.", "...XXXX...")
DOT = ("..XXXX..", ".XXXXXX.", "XXXXXXXX", "XXXXXXXX", "XXXXXXXX", "XXXXXXXX", ".XXXXXX.", "..XXXX..")
CLOCK = ("....XXXX....", "..XX....XX..", ".X...XX...X.", ".X...XX...X.", "X....XX....X", "X....XX....X",
         "X....XXXX..X", "X....XXXX..X", ".X........X.", ".X........X.", "..XX....XX..", "....XXXX....")
CHECK = ("..........XX", ".........XXX", "........XXX.", "XX.....XXX..", "XXX...XXX...", ".XXX.XXX....", "..XXXXX.....", "...XXX......", "....X.......")
CROSS = ("XX......XX", "XXX....XXX", ".XXX..XXX.", "..XXXXXX..", "...XXXX...", "...XXXX...", "..XXXXXX..", ".XXX..XXX.", "XXX....XXX", "XX......XX")
GEAR = (".....XX.....", ".XX..XX..XX.", ".XXXXXXXXXX.", "..XXXXXXXX..", "..XXX..XXX..", "XXXX....XXXX",
        "XXXX....XXXX", "..XXX..XXX..", "..XXXXXXXX..", ".XXXXXXXXXX.", ".XX..XX..XX.", ".....XX.....")

CHARACTER = ("..XX....XX..", "..XXX..XXX..", "..XXXXXXXX..", "..X.XXXX.X..", "..XXXXXXXX..", "...XXXXXX...", ".....XX.....",
             "..XXXXXXXX..", ".XX.XXXX.XX.", ".X..XXXX..X.", "....XXXX....", "...XX..XX...", "...XX..XX...", "..XXX..XXX..")
PROP = ("....XXXX....", "..XXX..XXX..", "XXX......XXX", "XXXX....XXXX", "X..XXXXXX..X", "X....XX....X", "X....XX....X",
        "X....XX....X", "X....XX....X", "XXX..XX..XXX", "..XXXXXXXX..", "....XXXX....")
BACKGROUND = ("XXXXXXXXXXXXXX", "X............X", "X........XX..X", "X.......XXXX.X", "X...X....XX..X", "X..XXX.......X", "X.XXXXX..X...X",
              "XXXXXXXXXXX..X", "XXXXXXXXXXXX.X", "XXXXXXXXXXXXXX", "XXXXXXXXXXXXXX")
EFFECT = ("....X.......", "....X....X..", "...XXX..XXX.", ".XXXXXXX.X..", "...XXX......", "....X....X..", "....X....X..", ".X.....XXXXX", "XXX......X..", ".X.......X..")


def draw(sheet: Image.Image, place: int, rows: tuple[str, ...], x: int | None = None) -> None:
    """Rows of X and . in the middle of cell `place`, or at column x of it."""
    left = place * SIZE + ((SIZE - len(rows[0])) // 2 if x is None else x)
    top = (SIZE - len(rows)) // 2
    for dy, row in enumerate(rows):
        for dx, dot in enumerate(row):
            if dot == "X":
                sheet.putpixel((left + dx, top + dy), INK)


def main() -> int:
    if SHEET.exists() and "--force" not in sys.argv:
        print(f"{SHEET.relative_to(ROOT)} is there already; --force replaces it with the placeholder")
        return 1
    glyphs = (OUTLINE, DOT, CLOCK, CHECK, CROSS, GEAR, CHARACTER, PROP, BACKGROUND, EFFECT)
    words = ("YT", "FB", "TT")
    sheet = Image.new("RGBA", (SIZE * (len(words) + len(glyphs)), SIZE), (0, 0, 0, 0))
    for place, (first, second) in enumerate(words):
        draw(sheet, place, LETTERS[first], 1)
        draw(sheet, place, LETTERS[second], 9)
    for place, rows in enumerate(glyphs, len(words)):
        draw(sheet, place, rows)
    SHEET.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(SHEET)
    print(f"{SHEET.relative_to(ROOT)}: {sheet.width}x{sheet.height}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

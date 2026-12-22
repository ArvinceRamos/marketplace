"""Simple flat drawings for demo listings: one shape per category, no real product photos."""

import hashlib

from PIL import Image, ImageDraw

FULL_SIZE = (1200, 1500)  # 4:5, matches the frontend media frame

# Soft backgrounds and darker shape colors (pairs), chosen per listing.
PALETTE = [
    ("#eef0ff", "#4643d4"),
    ("#fdeef0", "#c2334a"),
    ("#e9f8ef", "#23794f"),
    ("#fff6e5", "#b7791f"),
    ("#eef1f2", "#4b5359"),
    ("#e6f4fb", "#1f6f99"),
]


class Pen:
    """Draws around the picture's centre, in pixels from it."""

    def __init__(self, d: ImageDraw.ImageDraw, cx: int, cy: int, fg: str, bg: str) -> None:
        self.d, self.cx, self.cy, self.fg, self.bg = d, cx, cy, fg, bg

    def _box(self, x0, y0, x1, y1):
        return (self.cx + x0, self.cy + y0, self.cx + x1, self.cy + y1)

    def rect(self, *box, r=0, cut=False):
        self.d.rounded_rectangle(self._box(*box), r, fill=self.bg if cut else self.fg)

    def oval(self, *box, cut=False):
        self.d.ellipse(self._box(*box), fill=self.bg if cut else self.fg)

    def arc(self, *box, start, end, width):
        self.d.arc(self._box(*box), start, end, fill=self.fg, width=width)

    def poly(self, *points, cut=False):
        self.d.polygon(
            [(self.cx + x, self.cy + y) for x, y in points], fill=self.bg if cut else self.fg
        )

    def line(self, *points, width, cut=False):
        self.d.line(
            [(self.cx + x, self.cy + y) for x, y in points],
            fill=self.bg if cut else self.fg,
            width=width,
            joint="curve",
        )


def _phone(p: Pen) -> None:
    p.rect(-210, -420, 210, 420, r=60)
    p.rect(-175, -370, 175, 370, r=30, cut=True)
    p.oval(-22, -345, 22, -301)


def _tablet(p: Pen) -> None:
    p.rect(-320, -420, 320, 420, r=40)
    p.rect(-275, -365, 275, 365, r=14, cut=True)


def _laptop(p: Pen) -> None:
    p.rect(-330, -270, 330, 170, r=28)
    p.rect(-290, -230, 290, 130, r=8, cut=True)
    p.poly((-330, 190), (330, 190), (430, 270), (-430, 270))


def _headphones(p: Pen) -> None:
    p.arc(-300, -330, 300, 270, start=180, end=360, width=60)
    p.rect(-340, -60, -200, 240, r=60)
    p.rect(200, -60, 340, 240, r=60)


def _gamepad(p: Pen) -> None:
    p.rect(-400, -220, 400, 220, r=90)
    p.rect(-220, -170, 220, 170, r=10, cut=True)
    p.oval(-360, -110, -270, -20, cut=True)
    p.oval(270, 20, 360, 110, cut=True)


def _camera(p: Pen) -> None:
    p.rect(-150, -290, 150, -170, r=24)
    p.rect(-390, -210, 390, 260, r=50)
    p.oval(-180, -155, 180, 205, cut=True)
    p.oval(-120, -95, 120, 145)


def _shirt(p: Pen) -> None:
    p.poly(
        (-300, -330),
        (-110, -420),
        (110, -420),
        (300, -330),
        (240, -170),
        (170, -200),
        (170, 420),
        (-170, 420),
        (-170, -200),
        (-240, -170),
    )
    p.oval(-90, -470, 90, -360, cut=True)


def _dress(p: Pen) -> None:
    p.poly((-130, -430), (130, -430), (110, -80), (320, 430), (-320, 430), (-110, -80))
    p.oval(-75, -500, 75, -350, cut=True)
    p.rect(-116, -100, 116, -72, cut=True)


def _shoe(p: Pen) -> None:
    p.poly((-380, -180), (-170, -180), (-60, -60), (260, 30), (380, 110), (380, 170), (-380, 170))
    p.rect(-400, 190, 400, 250, r=30)
    for x in (-60, 20, 100):
        p.line((x, -30), (x - 50, 60), width=20, cut=True)


def _bag(p: Pen) -> None:
    p.arc(-160, -400, 160, -40, start=180, end=360, width=44)
    p.poly((-300, -220), (300, -220), (360, 380), (-360, 380))


def _necklace(p: Pen) -> None:
    p.arc(-260, -400, 260, 200, start=0, end=180, width=22)
    p.poly((0, 190), (70, 290), (0, 400), (-70, 290))


def _table(p: Pen) -> None:
    p.rect(-400, -160, 400, -80, r=20)
    p.rect(60, -80, 340, 50)
    p.oval(185, -30, 215, 0, cut=True)
    for x in (-350, 300):
        p.rect(x, -80, x + 40, 330)


def _pot(p: Pen) -> None:
    p.rect(-60, -260, 60, -200, r=20)
    p.rect(-330, -200, 330, -130, r=30)
    p.rect(-300, -110, 300, 260, r=70)
    for x0, x1 in ((-390, -300), (300, 390)):
        p.rect(x0, -40, x1, 30, r=20)


def _fan(p: Pen) -> None:
    p.oval(-280, -430, 280, 130)
    p.oval(-240, -390, 240, 90, cut=True)
    for points in (
        ((0, -150), (-70, -360), (70, -360)),
        ((0, -150), (200, -80), (130, 30)),
        ((0, -150), (-200, -80), (-130, 30)),
    ):
        p.poly(*points)
    p.rect(-22, 130, 22, 370)
    p.rect(-180, 360, 180, 420, r=30)


def _plant(p: Pen) -> None:
    for dx, top in ((-150, -260), (0, -430), (150, -260)):
        p.poly((dx // 3 - 45, 80), (dx, top), (dx // 3 + 45, 80))
    p.poly((-200, 90), (200, 90), (150, 400), (-150, 400))


def _books(p: Pen) -> None:
    for x0, x1, top in ((-300, -160, -330), (-140, 20, -260), (40, 160, -360)):
        p.rect(x0, top, x1, 340, r=12)
        p.rect(x0 + 25, top + 70, x1 - 25, top + 100, cut=True)
    p.poly((180, -250), (290, -280), (400, 320), (290, 340))


def _guitar(p: Pen) -> None:
    p.rect(-32, -470, 32, 60)
    p.rect(-60, -500, 60, -400, r=14)
    p.oval(-170, -80, 170, 200)
    p.oval(-230, 80, 230, 450)
    p.oval(-65, 90, 65, 220, cut=True)


def _blocks(p: Pen) -> None:
    p.rect(-330, 60, -20, 370, r=20)
    p.rect(20, 60, 330, 370, r=20)
    p.rect(-155, -290, 155, 20, r=20)
    p.oval(-70, -205, 70, -65, cut=True)


def _dumbbell(p: Pen) -> None:
    p.rect(-240, -35, 240, 35)
    for side in (-1, 1):
        for near, far, h in ((190, 270, 230), (285, 355, 160)):
            p.rect(min(side * near, side * far), -h, max(side * near, side * far), h, r=24)


def _wheel(p: Pen) -> None:
    p.oval(-360, -360, 360, 360)
    p.oval(-250, -250, 250, 250, cut=True)
    for x, y in ((0, -300), (285, -93), (176, 243), (-176, 243), (-285, -93)):
        p.line((0, 0), (x, y), width=46)
    p.oval(-80, -80, 80, 80)


def _stroller(p: Pen) -> None:
    p.d.pieslice(p._box(-300, -330, 300, 270), 0, 180, fill=p.fg)
    p.d.pieslice(p._box(-300, -360, 300, 240), 180, 270, fill=p.fg)
    p.line((290, -30), (400, -210), width=36)
    for x in (-170, 170):
        p.oval(x - 75, 290, x + 75, 440)
        p.oval(x - 30, 335, x + 30, 395, cut=True)


SHAPES = {
    "mobile-phones": _phone,
    "tablets": _tablet,
    "laptops": _laptop,
    "audio": _headphones,
    "gaming": _gamepad,
    "cameras": _camera,
    "womens-fashion": _dress,
    "mens-fashion": _shirt,
    "kids-clothing": _shirt,
    "shoes": _shoe,
    "bags": _bag,
    "watches-jewelry": _necklace,
    "furniture": _table,
    "kitchen": _pot,
    "appliances": _fan,
    "decor": _plant,
    "books": _books,
    "music-instruments": _guitar,
    "toys-collectibles": _blocks,
    "sports": _dumbbell,
    "motorcycle-parts": _wheel,
    "car-accessories": _wheel,
    "baby-gear": _stroller,
}


def draw(title: str, category: str, variant: int) -> Image.Image:
    h = int(hashlib.sha256(title.encode()).hexdigest(), 16)
    bg, fg = PALETTE[(h + variant) % len(PALETTE)]
    img = Image.new("RGB", FULL_SIZE, bg)
    centre = FULL_SIZE[0] // 2 + (0, -50, 50)[variant % 3]
    SHAPES.get(category, _blocks)(Pen(ImageDraw.Draw(img), centre, FULL_SIZE[1] // 2, fg, bg))
    return img

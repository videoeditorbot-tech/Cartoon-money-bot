"""
يولّد شخصيات المهن (شرطة، إسعاف، دكاترة، مهندسين ...) بنفس ستايل الشخصيات الموجودة.

كل شخصية = 9 وضعيات PNG بخلفية شفافة (مقاس 350x600 زي شخصية hero):
  neutral, talk, happy, shock, angry, sad, thinking, walk_1, walk_2

الاستخدام:
  python tools/make_professions.py [assets_dir] [اسم_شخصية ...]
بدون أسماء = يولّد كل الشخصيات. الشخصيات بتتكتب في  <assets_dir>/characters/<name>/
"""
import math
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

SS = 3                       # supersampling للحواف الناعمة
INK = (36, 32, 52, 255)
LW = 4.5                     # سُمك الخط الخارجي
OUT_W, OUT_H = 350, 600      # مقاس الصورة النهائي (زي hero)
TOP_Y, BOT_Y = 24, 569       # أعلى/أسفل الشخصية جوه الصورة (زي hero)
POSES = ["neutral", "talk", "happy", "shock", "angry", "sad", "thinking", "walk_1", "walk_2"]

# ----------------------------------------------------------------- ألوان
SKIN_L = (255, 213, 168)
SKIN_M = (238, 190, 142)
SKIN_T = (214, 160, 112)
SKIN_D = (170, 112, 76)
BLACK = (38, 36, 44)
BROWN_D = (62, 40, 30)
BROWN = (110, 68, 40)
BLOND = (222, 178, 80)
GREY_H = (205, 205, 210)
WHITE = (250, 250, 252)
NAVY = (36, 62, 120)
NAVY_D = (24, 40, 82)
GOLD = (245, 196, 40)
RED = (214, 52, 56)
YELLOW = (255, 204, 36)
ORANGE = (244, 140, 36)
TEAL = (44, 160, 176)
GREEN = (62, 140, 86)
GREEN_D = (60, 84, 52)
GRAY = (150, 156, 168)
GRAY_D = (84, 90, 104)
BEIGE = (214, 190, 150)
PINK = (236, 110, 150)
PURPLE = (120, 82, 160)
BLUE = (66, 128, 220)
BLUE_L = (170, 210, 240)


def darker(c, k=0.78):
    return tuple(int(v * k) for v in c[:3])


def lighter(c, k=0.35):
    return tuple(int(v + (255 - v) * k) for v in c[:3])


# ----------------------------------------------------------------- لوحة الرسم
class Cv:
    """لوحة رسم بإحداثيات الشخصية (350x600) مع supersampling وإزاحة."""

    def __init__(self, w=560, h=760, ox=105, oy=70):
        self.w, self.h, self.ox, self.oy = w, h, ox, oy
        self.im = Image.new("RGBA", (w * SS, h * SS), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.im)

    def t(self, p):
        return ((p[0] + self.ox) * SS, (p[1] + self.oy) * SS)

    def box(self, b):
        return [*self.t((b[0], b[1])), *self.t((b[2], b[3]))]

    @staticmethod
    def col(c):
        return None if c is None else (tuple(c) + (255,) if len(c) == 3 else tuple(c))

    def _alpha_fill(self, shape, fill):
        """تعبئة شبه شفافة: بتتدمج مع اللي تحتها بدل ما تمسحه."""
        layer = Image.new("RGBA", self.im.size, (0, 0, 0, 0))
        shape(ImageDraw.Draw(layer), tuple(fill))
        self.im.alpha_composite(layer)

    @staticmethod
    def _semi(fill):
        return fill is not None and len(fill) == 4 and fill[3] < 255

    def ellipse(self, b, fill, ol=INK, w=LW):
        if self._semi(fill):
            self._alpha_fill(lambda d, f: d.ellipse(self.box(b), fill=f), fill)
            fill = None
        self.d.ellipse(self.box(b), fill=self.col(fill), outline=ol if ol else None, width=round(w * SS) if ol else 0)

    def rrect(self, b, r, fill, ol=INK, w=LW):
        if self._semi(fill):
            self._alpha_fill(lambda d, f: d.rounded_rectangle(self.box(b), radius=r * SS, fill=f), fill)
            fill = None
        self.d.rounded_rectangle(self.box(b), radius=r * SS, fill=self.col(fill),
                                 outline=ol if ol else None, width=round(w * SS) if ol else 0)

    def poly(self, pts, fill, ol=INK, w=LW):
        P = [self.t(p) for p in pts]
        if fill is not None:
            self.d.polygon(P, fill=self.col(fill))
        if ol:
            self.d.line(P + [P[0]], fill=ol, width=round(w * SS), joint="curve")
            for q in P:
                self._dot(q, w * SS / 2, ol)

    def _dot(self, q, r, col):
        self.d.ellipse([q[0] - r, q[1] - r, q[0] + r, q[1] + r], fill=col)

    def line(self, pts, col, w):
        P = [self.t(p) for p in pts]
        c = self.col(col)
        self.d.line(P, fill=c, width=round(w * SS), joint="curve")
        for q in (P[0], P[-1]):
            self._dot(q, w * SS / 2, c)

    def dot(self, p, r, col):
        q = self.t(p)
        self._dot(q, r * SS, self.col(col))

    def arc(self, b, a0, a1, col, w):
        self.d.arc(self.box(b), a0, a1, fill=self.col(col), width=round(w * SS))
        # أطراف مدوّرة
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        rx, ry = (b[2] - b[0]) / 2, (b[3] - b[1]) / 2
        for a in (a0, a1):
            p = (cx + rx * math.cos(math.radians(a)), cy + ry * math.sin(math.radians(a)))
            self.dot(p, w / 2, col)

    def chord(self, b, a0, a1, fill, ol=INK, w=LW):
        self.d.chord(self.box(b), a0, a1, fill=self.col(fill), outline=ol, width=round(w * SS))

    def limb(self, pts, width, fill, ol=INK, w=LW):
        """خط سميك بأطراف مدوّرة وبحد خارجي (دراع/رجل)."""
        P = [self.t(p) for p in pts]
        for color, wd in ((ol, width + 2 * w), (self.col(fill), width)):
            self.d.line(P, fill=color, width=round(wd * SS), joint="curve")
            for q in P:
                self._dot(q, wd * SS / 2, color)

    def clip_draw(self, mask_fn, draw_fn):
        """يرسم draw_fn(sub) جوه شكل mask_fn(mask_draw, t)."""
        sub = Cv(self.w, self.h, self.ox, self.oy)
        draw_fn(sub)
        mask = Image.new("L", self.im.size, 0)
        mask_fn(ImageDraw.Draw(mask), self)
        a = ImageChops.multiply(sub.im.getchannel("A"), mask)
        sub.im.putalpha(a)
        self.im.alpha_composite(sub.im)


def arc_pts(cx, cy, rx, ry, a0, a1, n=24):
    return [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
             cy + ry * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


# ----------------------------------------------------------------- وضعيات
def mirror(pts):
    return [(350 - x, y) for x, y in pts]


SH_L, SH_R = (122, 228), (228, 228)
ARMS = {
    "neutral":  ([SH_L, (100, 298), (95, 362)],  mirror([SH_L, (100, 298), (95, 362)])),
    "talk":     ([SH_L, (100, 298), (95, 362)],  [SH_R, (272, 292), (322, 262)]),
    "happy":    ([SH_L, (84, 206), (62, 148)],   mirror([SH_L, (84, 206), (62, 148)])),
    "shock":    ([SH_L, (74, 192), (50, 122)],   mirror([SH_L, (74, 192), (50, 122)])),
    "angry":    ([SH_L, (86, 296), (130, 350)],  mirror([SH_L, (86, 296), (130, 350)])),
    "sad":      ([SH_L, (108, 302), (116, 366)], mirror([SH_L, (108, 302), (116, 366)])),
    "thinking": ([SH_L, (100, 298), (95, 362)],  [SH_R, (268, 296), (212, 214)]),
    "walk_1":   ([SH_L, (92, 292), (82, 350)],   [SH_R, (246, 300), (250, 364)]),
    "walk_2":   ([SH_L, (104, 300), (100, 364)], [SH_R, (262, 296), (278, 350)]),
}
FEET = {
    "walk_1": ((120, 552), (224, 534)),
    "walk_2": ((126, 534), (230, 552)),
}
FEET_STAND = ((150, 552), (200, 552))
HIP_L, HIP_R = (150, 376), (200, 376)


# ----------------------------------------------------------------- أجزاء الجسم
def draw_back_hair(c, s):
    hs, hc = s.get("hair", ("short", BROWN_D))
    if hs == "long":
        c.rrect((94, 64, 256, 300), 62, hc)
    elif hs == "ponytail":
        c.ellipse((236, 120, 292, 250), hc)
        c.rrect((96, 60, 254, 160), 50, hc)
    elif hs == "bun":
        c.rrect((98, 62, 252, 150), 50, hc)
    if s.get("hijab"):
        sc = s["hijab"]
        # الطرحة (الجزء الخلفي + اللي نازل على الصدر)
        c.rrect((84, 40, 266, 250), 80, sc)
        c.poly([(100, 170), (250, 170), (284, 318), (66, 318)], sc)
        c.poly([(104, 250), (246, 250), (262, 300), (88, 300)], darker(sc, 0.9), ol=None)


def draw_legs(c, s, pose, shoes_only=False):
    pants = s.get("pants", NAVY)
    shoes = s.get("shoes", BLACK)
    fl, fr = FEET.get(pose, FEET_STAND)
    if not shoes_only:
        for hip, foot in ((HIP_L, fl), (HIP_R, fr)):
            c.limb([hip, (foot[0], foot[1] - 10)], 44, pants)
    for foot in (fl, fr):
        c.ellipse((foot[0] - 36, foot[1] - 8, foot[0] + 36, foot[1] + 26), shoes)
        c.ellipse((foot[0] - 26, foot[1] - 2, foot[0] + 10, foot[1] + 8), lighter(shoes, 0.25), ol=None)
        if s.get("pant_stripe") and not shoes_only:
            c.line([(foot[0], foot[1] - 120), (foot[0], foot[1] - 20)], s["pant_stripe"], 7)


def torso_shape(c, col, b=(110, 198, 240, 388), r=36):
    c.rrect(b, r, col)


def draw_torso(c, s, pose):
    t = s.get("outfit", "uniform")
    col = s.get("top", NAVY)
    col2 = s.get("top2", WHITE)
    acc = s.get("accent", GOLD)
    # رقبة
    c.rrect((158, 176, 192, 214), 8, s["skin"])

    if t == "galabeya":
        c.poly([(116, 204), (234, 204), (248, 548), (102, 548)], col)
        c.poly([(146, 202), (204, 202), (175, 262)], s["skin"])
        c.line([(175, 262), (175, 340)], INK, 3)
        for y in (278, 306, 334):
            c.dot((175, y), 4, acc)
        c.rrect((196, 380, 230, 420), 8, darker(col, 0.9))
        c.line([(104, 540), (246, 540)], darker(col, 0.85), 6)
        return

    if t == "overalls":
        c.rrect((110, 198, 240, 388), 36, col2)  # قميص
        c.rrect((132, 268, 218, 392), 14, col)    # صدر السالوبيت
        c.limb([(146, 204), (152, 272)], 16, col, w=3.5)
        c.limb([(204, 204), (198, 272)], 16, col, w=3.5)
        c.rrect((150, 292, 200, 330), 6, darker(col, 0.88), w=3.5)
        c.dot((148, 276), 5, acc)
        c.dot((202, 276), 5, acc)
        c.poly([(152, 198), (198, 198), (175, 222)], s["skin"])
        return

    if t == "coat":
        length = s.get("coat_len", 436)
        c.rrect((104, 198, 246, length), 30, col)
        c.poly([(152, 198), (198, 198), (175, 296)], s.get("shirt", col2), w=4)
        if s.get("tie"):
            c.poly([(168, 214), (182, 214), (186, 262), (175, 272), (164, 262)], s["tie"], w=3.5)
        c.line([(175, 296), (175, length - 4)], INK, 4)
        c.poly([(150, 198), (175, 296), (140, 262)], darker(col, 0.93), w=4)
        c.poly([(200, 198), (175, 296), (210, 262)], darker(col, 0.93), w=4)
        c.rrect((120, 356, 160, 384), 6, darker(col, 0.94), w=3.5)
        c.rrect((190, 356, 230, 384), 6, darker(col, 0.94), w=3.5)
        c.rrect((124, 268, 152, 292), 5, darker(col, 0.94), w=3.5)
        if s.get("pen"):
            c.line([(136, 262), (136, 278)], s["pen"], 4)
        if s.get("steth"):
            sc = (70, 74, 88)
            c.line([(150, 202), (140, 252), (158, 292), (192, 292), (210, 252), (200, 202)], sc, 6)
            c.ellipse((163, 288, 187, 312), (190, 196, 206), w=3.5)
        for y in (330, 380):
            if s.get("coat_buttons"):
                c.dot((167, y), 4.5, acc)
        if s.get("belt_coat"):
            c.rrect((104, 340, 246, 366), 6, darker(col, 0.82))
            c.rrect((163, 342, 187, 364), 4, acc, w=3.5)
        return

    if t == "trench":
        c.rrect((104, 198, 246, 450), 30, col)
        c.poly([(152, 198), (198, 198), (175, 290)], col2, w=4)
        c.poly([(136, 196), (176, 288), (122, 262), (110, 214)], darker(col, 0.92), w=4)
        c.poly([(214, 196), (174, 288), (228, 262), (240, 214)], darker(col, 0.92), w=4)
        c.line([(175, 290), (175, 446)], INK, 4)
        c.rrect((104, 340, 246, 366), 6, darker(col, 0.8))
        c.rrect((163, 342, 187, 364), 4, GRAY, w=3.5)
        for y in (306, 392, 420):
            c.dot((160, y), 4.5, darker(col, 0.6))
            c.dot((190, y), 4.5, darker(col, 0.6))
        return

    if t == "suit":
        c.rrect((106, 198, 244, 406), 32, col)
        c.poly([(150, 198), (200, 198), (175, 292)], col2, w=4)
        c.poly([(150, 198), (175, 292), (138, 262), (128, 214)], darker(col, 0.85), w=4)
        c.poly([(200, 198), (175, 292), (212, 262), (222, 214)], darker(col, 0.85), w=4)
        if s.get("tie"):
            c.poly([(168, 214), (182, 214), (186, 262), (175, 282), (164, 262)], s["tie"], w=3.5)
        c.line([(175, 292), (175, 402)], INK, 3.5)
        c.dot((165, 330), 4, darker(col, 0.5))
        c.rrect((124, 330, 152, 346), 4, darker(col, 0.9), w=3)
        return

    if t == "robe":
        c.rrect((100, 198, 250, 446), 26, col)
        c.poly([(146, 198), (204, 198), (175, 258)], s["skin"], w=4)
        c.rrect((156, 204, 172, 272), 5, WHITE, w=3.5)
        c.rrect((178, 204, 194, 272), 5, WHITE, w=3.5)
        c.line([(175, 272), (175, 440)], INK, 3)
        c.rrect((104, 400, 246, 420), 4, acc, ol=None)
        return

    if t == "scrubs":
        c.rrect((110, 198, 240, 388), 36, col)
        c.poly([(148, 198), (202, 198), (175, 250)], s.get("under", s["skin"]), w=4)
        c.line([(148, 198), (175, 250), (202, 198)], darker(col, 0.8), 5)
        c.rrect((196, 280, 228, 312), 6, darker(col, 0.9), w=3.5)
        if s.get("steth"):
            c.line([(152, 204), (146, 254), (170, 296), (192, 280), (204, 204)], (70, 74, 88), 6)
            c.ellipse((160, 292, 182, 314), (190, 196, 206), w=3.5)
        if s.get("id"):
            c.line([(158, 200), (166, 250)], s["id"], 4)
            c.line([(192, 200), (184, 250)], s["id"], 4)
            c.rrect((160, 250, 190, 284), 4, WHITE, w=3)
        return

    if t == "vest":
        c.rrect((110, 198, 240, 388), 36, col2)
        c.poly([(152, 198), (198, 198), (175, 226)], s["skin"], w=4)
        c.rrect((116, 204, 234, 384), 28, col)
        c.poly([(152, 198), (175, 232), (198, 198), (190, 198), (175, 218), (160, 198)], col, w=3.5)
        c.line([(175, 232), (175, 382)], darker(col, 0.7), 3.5)
        sv = (236, 240, 246)
        c.rrect((118, 300, 232, 318), 4, sv, w=3.5)
        c.rrect((118, 340, 232, 356), 4, sv, w=3.5)
        c.line([(142, 206), (142, 300)], sv, 9)
        c.line([(208, 206), (208, 300)], sv, 9)
        return

    if t == "chef":
        c.rrect((106, 198, 244, 396), 32, col)
        c.poly([(150, 198), (200, 198), (175, 236)], s["skin"], w=4)
        c.poly([(148, 200), (176, 240), (202, 200), (192, 196), (176, 222), (160, 196)], s.get("scarf", RED), w=3.5)
        c.line([(175, 240), (175, 392)], INK, 3)
        for x in (156, 194):
            for y in (270, 308, 346):
                c.dot((x, y), 5, GRAY)
        return

    if t == "fire":
        c.rrect((106, 198, 244, 400), 32, col)
        c.poly([(148, 198), (202, 198), (175, 236)], s["skin"], w=4)
        c.line([(175, 236), (175, 396)], INK, 3.5)
        sv = (225, 228, 235)
        c.rrect((108, 296, 242, 316), 4, sv, w=3.5)
        c.rrect((108, 346, 242, 366), 4, sv, w=3.5)
        c.poly([(126, 198), (150, 198), (148, 300), (130, 300)], darker(col, 0.8), w=3.5)
        c.poly([(224, 198), (200, 198), (202, 300), (220, 300)], darker(col, 0.8), w=3.5)
        return

    if t == "striped":
        c.rrect((110, 198, 240, 388), 36, WHITE)

        def mask_fn(md, cv):
            md.rounded_rectangle(cv.box((110, 198, 240, 388)), radius=36 * SS, fill=255)

        def draw_fn(sub):
            for y in range(204, 392, 34):
                sub.rrect((100, y, 250, y + 16), 0, BLACK, ol=None)
        c.clip_draw(mask_fn, draw_fn)
        c.rrect((110, 198, 240, 388), 36, None)
        c.poly([(150, 198), (200, 198), (175, 224)], s["skin"], w=4)
        return

    if t == "camo":
        c.rrect((110, 198, 240, 388), 36, col)

        def mask_fn(md, cv):
            md.rounded_rectangle(cv.box((110, 198, 240, 388)), radius=36 * SS, fill=255)

        def draw_fn(sub):
            for (x, y, rx, ry, k) in ((130, 240, 26, 16, 0.7), (200, 270, 30, 18, 0.55), (150, 320, 28, 16, 0.55),
                                      (216, 214, 20, 14, 0.7), (190, 350, 30, 16, 0.7), (126, 290, 14, 22, 0.6)):
                sub.ellipse((x - rx, y - ry, x + rx, y + ry), darker(col, k), ol=None)
        c.clip_draw(mask_fn, draw_fn)
        c.rrect((110, 198, 240, 388), 36, None)
        c.poly([(148, 198), (202, 198), (175, 232)], s["skin"], w=4)
        c.rrect((116, 202, 148, 216), 3, darker(col, 0.7), w=3)
        c.rrect((202, 202, 234, 216), 3, darker(col, 0.7), w=3)
        c.rrect((112, 360, 238, 384), 5, BROWN_D)
        c.rrect((163, 362, 187, 382), 4, acc, w=3)
        return

    if t == "space":
        c.rrect((108, 198, 242, 392), 38, col)
        c.rrect((138, 250, 212, 322), 12, GRAY, w=4)
        for x, cc in ((152, RED), (175, GREEN), (198, BLUE)):
            c.dot((x, 270), 6, cc)
        c.rrect((150, 290, 200, 306), 4, GRAY_D, w=3)
        c.ellipse((116, 292, 142, 318), BLUE, w=3.5)
        c.rrect((152, 198, 198, 218), 6, GRAY, w=3.5)
        c.rrect((112, 362, 238, 380), 6, GRAY)
        return

    # --- uniform (الافتراضي): قميص رسمي + ياقة + جيوب + حزام
    c.rrect((110, 198, 240, 388), 36, col)
    c.poly([(140, 198), (176, 244), (176, 198)], col2, w=4)
    c.poly([(210, 198), (174, 244), (174, 198)], col2, w=4)
    if s.get("tie"):
        c.poly([(168, 238), (182, 238), (188, 318), (175, 338), (162, 318)], s["tie"], w=3.5)
        c.poly([(167, 232), (183, 232), (180, 246), (170, 246)], darker(s["tie"], 0.8), w=3)
    else:
        c.line([(175, 244), (175, 384)], darker(col, 0.7), 3.5)
        for y in (262, 296, 330):
            c.dot((175, y), 3.8, acc if s.get("gold_buttons") else darker(col, 0.55))
    if s.get("pockets", True):
        c.rrect((124, 262, 158, 292), 5, darker(col, 0.92), w=3.5)
        c.rrect((192, 262, 226, 292), 5, darker(col, 0.92), w=3.5)
        c.line([(124, 270), (158, 270)], darker(col, 0.7), 3)
        c.line([(192, 270), (226, 270)], darker(col, 0.7), 3)
    if s.get("epaulettes"):
        for x0 in (110, 202):
            c.rrect((x0, 196, x0 + 38, 212), 4, acc, w=3.5)
    if s.get("badge"):
        c.poly([(130, 300), (154, 300), (154, 322), (142, 334), (130, 322)], s["badge"], w=3.5)
    if s.get("belt", True):
        c.rrect((110, 358, 240, 384), 6, s.get("belt_col", BLACK))
        c.rrect((164, 360, 186, 382), 4, acc, w=3.5)
    if s.get("radio"):
        c.rrect((196, 214, 216, 252), 5, GRAY_D, w=3.5)
        c.line([(206, 214), (208, 196)], INK, 3.5)
    if s.get("lanyard"):
        c.line([(152, 200), (166, 262)], s["lanyard"], 4)
        c.line([(198, 200), (184, 262)], s["lanyard"], 4)
        c.rrect((162, 262, 188, 292), 4, WHITE, w=3)
    if s.get("apron"):
        c.rrect((130, 252, 220, 392), 14, s["apron"])
        c.line([(130, 262), (110, 252)], s["apron"], 6)
        c.line([(220, 262), (240, 252)], s["apron"], 6)
        c.rrect((152, 300, 198, 336), 6, darker(s["apron"], 0.88), w=3.5)


def draw_skirt(c, s):
    sk = s["skirt"]
    c.poly([(116, 360), (234, 360), (258, 468), (92, 468)], sk)
    c.line([(116, 360), (234, 360)], darker(sk, 0.75), 8)


def draw_arms(c, s, pose):
    la, ra = ARMS[pose]
    sleeve = s.get("sleeve", s.get("top", NAVY))
    if s.get("outfit") in ("coat",) and "sleeve" not in s:
        sleeve = s.get("top", WHITE)
    skin = s["skin"]
    hand_col = s.get("glove", skin)
    short = s.get("short_sleeve", False)
    for arm in (la, ra):
        sh, el, ha = arm
        if short:
            c.limb([el, ha], 30, skin)
            c.limb([sh, el], 36, sleeve)
        else:
            c.limb([sh, el, ha], 34, sleeve)
            cuff = s.get("cuff")
            if cuff:
                dx, dy = ha[0] - el[0], ha[1] - el[1]
                L = math.hypot(dx, dy) or 1
                p0 = (ha[0] - dx / L * 26, ha[1] - dy / L * 26)
                p1 = (ha[0] - dx / L * 16, ha[1] - dy / L * 16)
                c.line([p0, p1], cuff, 9)
        c.ellipse((ha[0] - 17, ha[1] - 17, ha[0] + 17, ha[1] + 17), hand_col)
        if s.get("glove"):
            c.line([(ha[0] - 12, ha[1] + 6), (ha[0] + 12, ha[1] + 6)], darker(hand_col, 0.8), 3)


# ----------------------------------------------------------------- الرأس
HC = (175, 120)


def draw_head(c, s):
    skin = s["skin"]
    if not s.get("hijab"):
        c.ellipse((92, 112, 116, 148), skin)
        c.ellipse((234, 112, 258, 148), skin)
        c.ellipse((98, 118, 108, 140), darker(skin, 0.88), ol=None)
        c.ellipse((242, 118, 252, 140), darker(skin, 0.88), ol=None)
    if s.get("hijab"):
        c.ellipse((100, 52, 250, 200), s["hijab"])
        c.ellipse((110, 68, 240, 192), skin)
        # حدّ الطرحة على الجبهة
        pts = arc_pts(175, 100, 78, 56, 180, 360, 20)
        c.poly(pts + [(250, 104), (226, 92), (175, 88), (124, 92), (100, 104)], s["hijab"])
    else:
        c.ellipse((103, 54, 247, 188), skin)


def draw_hair_front(c, s):
    if s.get("hijab"):
        return
    hs, hc = s.get("hair", ("short", BROWN_D))
    if hs in ("bald", "none"):
        c.ellipse((130, 62, 160, 80), lighter(s["skin"], 0.4), ol=None)
        return
    dome = arc_pts(175, 112, 77, 66, 180, 360, 24)
    if hs == "short":
        low = [(252, 112), (240, 98), (220, 84), (198, 98), (172, 78), (148, 98), (126, 86), (110, 100), (98, 112)]
        c.poly(dome + low, hc)
    elif hs == "side":
        low = [(252, 112), (242, 104), (216, 96), (176, 78), (140, 92), (118, 92), (104, 104), (98, 112)]
        c.poly(dome + low, hc)
        c.line([(176, 50), (158, 78)], darker(hc, 0.7), 3)
    elif hs == "curly":
        for (x, y, r) in ((110, 100, 24), (140, 72, 26), (176, 62, 28), (212, 72, 26), (242, 100, 24), (126, 88, 20), (224, 88, 20)):
            c.ellipse((x - r, y - r, x + r, y + r), hc)
        c.poly(arc_pts(175, 104, 64, 36, 180, 360, 14) + [(236, 98), (176, 86), (114, 98)], hc, ol=None)
    elif hs in ("long", "ponytail", "bun"):
        low = [(252, 120), (240, 98), (212, 82), (176, 96), (150, 82), (120, 98), (98, 120)]
        c.poly(dome + low, hc)
        if hs == "long":
            c.poly([(98, 120), (112, 100), (116, 170), (104, 200)], hc, ol=None)
        if hs == "bun":
            c.ellipse((148, 14, 202, 66), hc)
            c.ellipse((160, 24, 180, 40), lighter(hc, 0.25), ol=None)
        if hs == "ponytail":
            c.rrect((236, 112, 262, 132), 6, RED, w=3.5)
    elif hs == "grey_side":
        low = [(252, 112), (236, 104), (210, 100), (176, 84), (140, 96), (118, 100), (98, 112)]
        c.poly(dome + low, hc)
    elif hs == "wild":
        pts = []
        for i, a in enumerate(range(180, 361, 12)):
            r = 1.0 if i % 2 == 0 else 0.8
            pts.append((175 + 92 * r * math.cos(math.radians(a)), 112 + 82 * r * math.sin(math.radians(a))))
        c.poly(pts + [(252, 112), (226, 98), (176, 84), (126, 98), (98, 112)], hc)


def draw_face(c, s, pose):
    skin = s["skin"]
    hc = s.get("hair", ("short", BROWN_D))[1]
    brow = s.get("brow", hc if not s.get("hijab") and s.get("hair", ("",))[0] not in ("bald",) else BROWN_D)
    if sum(brow) > 520:
        brow = (120, 120, 126)
    ex = (147, 203)
    ey = 126
    ink = INK
    emo = "neutral" if pose in ("walk_1", "walk_2") else pose

    if s.get("eyemask"):
        c.poly([(104, 106), (246, 106), (250, 140), (200, 148), (175, 138), (150, 148), (100, 140)], BLACK)

    # خدود
    if emo in ("happy", "angry", "shock") or s.get("blush"):
        pk = (255, 150, 150) if emo != "shock" else (255, 190, 190)
        for x in ex:
            cx = x + (-14 if x < 175 else 14)
            c.ellipse((cx - 14, 144, cx + 14, 160), (*pk, 150), ol=None)

    def eye(cx, rx=16, ry=18, pr=7, gx=0, gy=0):
        c.ellipse((cx - rx, ey - ry, cx + rx, ey + ry), WHITE, w=3.5)
        px, py = cx + gx, ey + gy
        c.ellipse((px - pr, py - pr, px + pr, py + pr), (34, 28, 40), ol=None)
        c.dot((px - pr * 0.35, py - pr * 0.4), max(2, pr * 0.32), WHITE)

    if emo == "happy":
        for x in ex:
            c.arc((x - 16, ey - 12, x + 16, ey + 18), 205, 335, ink, 5)
    elif emo == "shock":
        for x in ex:
            eye(x, 20, 24, 4.5)
    elif emo == "angry":
        for x in ex:
            eye(x, 16, 14, 6.5, gx=0, gy=2)
    elif emo == "sad":
        for x in ex:
            eye(x, 16, 18, 7, gy=3)
    elif emo == "thinking":
        for x in ex:
            eye(x, 16, 18, 7, gx=6, gy=-7)
    else:
        for x in ex:
            eye(x)

    if s.get("lashes"):
        for x, sg in ((ex[0], -1), (ex[1], 1)):
            if emo == "happy":
                continue
            c.line([(x + sg * 14, ey - 10), (x + sg * 24, ey - 18)], ink, 3.5)
            c.line([(x + sg * 16, ey - 3), (x + sg * 27, ey - 6)], ink, 3.5)

    # حواجب
    bw = 6
    if emo == "angry":
        c.line([(ex[0] - 22, ey - 24), (ex[0] + 14, ey - 10)], brow, bw + 1)
        c.line([(ex[1] + 22, ey - 24), (ex[1] - 14, ey - 10)], brow, bw + 1)
    elif emo == "sad":
        c.line([(ex[0] - 18, ey - 14), (ex[0] + 16, ey - 26)], brow, bw)
        c.line([(ex[1] + 18, ey - 14), (ex[1] - 16, ey - 26)], brow, bw)
    elif emo == "shock":
        c.line([(ex[0] - 16, ey - 36), (ex[0] + 16, ey - 38)], brow, bw)
        c.line([(ex[1] - 16, ey - 38), (ex[1] + 16, ey - 36)], brow, bw)
    elif emo == "thinking":
        c.line([(ex[0] - 16, ey - 26), (ex[0] + 14, ey - 25)], brow, bw)
        c.line([(ex[1] - 14, ey - 34), (ex[1] + 18, ey - 28)], brow, bw)
    elif emo == "happy":
        c.line([(ex[0] - 16, ey - 28), (ex[0] + 14, ey - 30)], brow, bw)
        c.line([(ex[1] - 14, ey - 30), (ex[1] + 16, ey - 28)], brow, bw)
    else:
        c.line([(ex[0] - 16, ey - 27), (ex[0] + 14, ey - 28)], brow, bw)
        c.line([(ex[1] - 14, ey - 28), (ex[1] + 16, ey - 27)], brow, bw)

    # أنف
    c.arc((166, 136, 184, 156), 20, 160, darker(skin, 0.74), 3.5)

    # لحية/شنب خلف الفم
    beard = s.get("beard")
    if beard:
        bc = s.get("beard_col", s.get("hair", ("", BROWN_D))[1])
        if beard == "full":
            outer = [(104, 132), (108, 166), (132, 204), (175, 218), (218, 204), (242, 166), (246, 132),
                     (226, 152), (204, 150), (200, 182), (175, 190), (150, 182), (146, 150), (124, 152)]
            c.poly(outer, bc)
        elif beard == "goatee":
            c.poly([(144, 176), (206, 176), (196, 212), (175, 220), (154, 212)], bc)
    if s.get("mustache"):
        mc = s.get("beard_col", s.get("hair", ("", BROWN_D))[1])
        c.poly([(175, 146), (192, 140), (214, 148), (204, 158), (186, 152), (175, 156), (164, 152), (146, 158), (136, 148), (158, 140)], mc, w=3.5)

    # فم
    if s.get("mask"):
        pass
    else:
        mouth_top = 163
        if beard == "full":
            pass
        if emo in ("neutral",):
            c.arc((154, 148, 196, 176), 25, 155, ink, 4.5)
        elif emo == "talk":
            c.ellipse((162, 150, 188, 178), (126, 34, 48), w=3.5)
            c.ellipse((167, 165, 183, 176), (232, 110, 120), ol=None)
        elif emo == "happy":
            c.chord((148, 138, 202, 190), 0, 180, (126, 34, 48), w=4)
            c.rrect((156, 140, 194, 151), 3, WHITE, ol=None)
        elif emo == "shock":
            c.ellipse((162, 148, 190, 190), (126, 34, 48), w=4)
        elif emo == "angry":
            c.rrect((154, 152, 196, 174), 5, WHITE, w=3.5)
            for x in (164, 175, 186):
                c.line([(x, 153), (x, 173)], ink, 2.5)
        elif emo == "sad":
            c.arc((154, 160, 196, 188), 205, 335, ink, 4.5)
        elif emo == "thinking":
            c.line([(160, 164), (176, 168), (192, 160)], ink, 4.5)

    if s.get("mask"):
        mk = s["mask"]
        c.poly([(122, 142), (228, 142), (222, 178), (175, 194), (128, 178)], mk, w=4)
        for y in (156, 168):
            c.line([(134, y), (216, y)], darker(mk, 0.88), 2.5)
        c.line([(122, 142), (104, 128)], darker(mk, 0.7), 3)
        c.line([(228, 142), (246, 128)], darker(mk, 0.7), 3)

    # دموع / عرق
    if emo == "sad":
        c.poly([(130, 150), (124, 164), (136, 164)], (90, 170, 240), w=2.5)
        c.ellipse((124, 160, 137, 172), (90, 170, 240), ol=None)
    if emo == "shock":
        c.poly([(246, 70), (238, 88), (254, 88)], (120, 190, 250), w=2.5)
        c.ellipse((238, 82, 255, 98), (120, 190, 250), w=2.5)

    # نضارة
    g = s.get("glasses")
    if g == "round" or g == "square":
        gc = s.get("glasses_col", INK)
        for x in ex:
            if g == "round":
                c.ellipse((x - 25, ey - 24, x + 25, ey + 24), (255, 255, 255, 45), ol=gc, w=4)
            else:
                c.rrect((x - 26, ey - 21, x + 26, ey + 23), 8, (255, 255, 255, 45), ol=gc, w=4)
        c.line([(ex[0] + 25, ey - 2), (ex[1] - 25, ey - 2)], gc, 4)
        c.line([(ex[0] - 25, ey - 4), (108, ey - 8)], gc, 4)
        c.line([(ex[1] + 25, ey - 4), (242, ey - 8)], gc, 4)
    elif g == "sun":
        for x in ex:
            c.rrect((x - 27, ey - 20, x + 27, ey + 20), 12, (28, 28, 34), w=3.5)
        c.line([(ex[0] + 27, ey - 4), (ex[1] - 27, ey - 4)], INK, 5)
        c.line([(ex[0] - 27, ey - 4), (106, ey - 8)], INK, 4)
        c.line([(ex[1] + 27, ey - 4), (244, ey - 8)], INK, 4)
        for x in ex:
            c.line([(x - 17, ey - 12), (x - 6, ey - 16)], (120, 124, 140), 3.5)


# ----------------------------------------------------------------- القبعات
def draw_hat(c, s):
    h = s.get("hat")
    if not h:
        return
    kind, col = h[0], h[1]
    acc = h[2] if len(h) > 2 else GOLD

    def dome(cy=92, rx=78, ry=56, extra=()):
        return arc_pts(175, cy, rx, ry, 180, 360, 24) + list(extra)

    if kind == "cap":
        c.poly(dome(extra=[(253, 94), (97, 94)]), col)
        c.line([(100, 88), (250, 88)], darker(col, 0.72), 6)
        c.ellipse((106, 84, 244, 108), s.get("visor", darker(col, 0.62)))
        c.rrect((175 - 7, 36, 175 + 7, 40), 2, darker(col, 0.7), ol=None)
        if s.get("cap_cross"):
            c.ellipse((159, 54, 191, 86), WHITE, w=3.5)
            c.line([(175, 59), (175, 81)], RED, 7)
            c.line([(164, 70), (186, 70)], RED, 7)
        elif s.get("cap_badge", True):
            c.poly([(165, 58), (185, 58), (185, 78), (175, 88), (165, 78)], acc, w=3.5)
    elif kind == "hardhat":
        c.poly(dome(cy=94, rx=76, ry=58, extra=[(251, 94), (99, 94)]), col)
        c.rrect((158, 38, 192, 92), 10, lighter(col, 0.28), w=3.5)
        c.ellipse((92, 84, 258, 108), darker(col, 0.9))
        c.rrect((166, 66, 184, 82), 4, WHITE, w=3)
    elif kind == "chef":
        for (x0, y0, x1, y1) in ((104, 18, 178, 94), (172, 18, 246, 94), (136, -6, 214, 70)):
            c.ellipse((x0, y0, x1, y1), col)
        c.rrect((112, 70, 238, 102), 8, col)
        c.line([(130, 86), (220, 86)], (220, 224, 232), 3)
    elif kind == "surgical":
        c.poly(dome(cy=96, rx=80, ry=60, extra=[(255, 96), (240, 108), (110, 108), (95, 96)]), col)
        c.line([(110, 100), (240, 100)], darker(col, 0.8), 4)
        c.poly([(238, 108), (262, 134), (250, 140), (230, 116)], col, w=3.5)
    elif kind == "nurse":
        c.rrect((138, 48, 212, 90), 8, col)
        c.line([(175, 54), (175, 82)], acc, 9)
        c.line([(161, 68), (189, 68)], acc, 9)
    elif kind == "firehelmet":
        c.poly(dome(cy=92, rx=76, ry=56, extra=[(251, 92), (99, 92)]), col)
        c.rrect((160, 34, 190, 90), 10, darker(col, 0.8), w=3.5)
        c.poly([(86, 90), (264, 90), (254, 112), (96, 112)], col)
        c.poly([(150, 60), (200, 60), (200, 86), (175, 98), (150, 86)], acc, w=3.5)
        c.line([(158, 72), (192, 72)], INK, 3)
    elif kind == "pilot":
        c.poly(dome(cy=92, rx=80, ry=58, extra=[(255, 94), (95, 94)]), col)
        c.rrect((96, 80, 254, 98), 5, darker(col, 0.8))
        c.ellipse((112, 90, 238, 112), s.get("visor", BLACK))
        c.ellipse((160, 56, 190, 82), acc, w=3.5)
        c.line([(150, 70), (200, 70)], acc, 5)
    elif kind == "straw":
        c.ellipse((84, 70, 266, 112), col)
        c.poly(arc_pts(175, 86, 62, 48, 180, 360, 20) + [(238, 88), (112, 88)], col)
        c.rrect((114, 70, 236, 88), 5, acc, w=3.5)
        for x in range(104, 250, 18):
            c.line([(x, 96), (x + 8, 104)], darker(col, 0.8), 2.5)
    elif kind == "fedora":
        c.ellipse((90, 76, 260, 112), col)
        c.poly([(124, 84), (132, 42), (150, 34), (200, 34), (218, 42), (226, 84)], col)
        c.rrect((124, 66, 226, 84), 3, acc, w=3.5)
        c.line([(150, 46), (200, 46)], darker(col, 0.7), 3)
    elif kind == "beret":
        c.poly([(104, 92), (120, 56), (170, 36), (222, 40), (256, 62), (250, 94)], col)
        c.rrect((102, 84, 250, 98), 6, darker(col, 0.8))
        c.rrect((166, 28, 180, 42), 4, darker(col, 0.8), w=3.5)
        c.poly([(120, 70), (136, 62), (138, 82), (122, 86)], acc, w=3)
    elif kind == "beanie":
        c.poly(dome(cy=92, rx=76, ry=54, extra=[(251, 94), (99, 94)]), col)
        c.rrect((98, 80, 252, 104), 8, darker(col, 0.8))
        c.ellipse((163, 26, 187, 50), darker(col, 0.8))
    elif kind == "turban":
        c.ellipse((96, 34, 254, 108), col)
        for (a, b) in (((118, 60), (232, 84)), ((112, 76), (238, 62)), ((124, 90), (226, 52))):
            c.line([a, (175, (a[1] + b[1]) / 2 - 12), b], darker(col, 0.88), 3)
        c.ellipse((100, 86, 250, 106), col, ol=None)
        c.line([(100, 96), (250, 96)], darker(col, 0.8), 3.5)
    elif kind == "headphones":
        c.arc((108, 44, 242, 150), 190, 350, col, 12)
        c.ellipse((92, 98, 120, 148), col)
        c.ellipse((230, 98, 258, 148), col)
    elif kind == "astro":
        layer = Cv(c.w, c.h, c.ox, c.oy)
        layer.ellipse((86, 30, 264, 214), (200, 230, 250, 70), ol=None)
        c.im.alpha_composite(layer.im)
        c.ellipse((86, 30, 264, 214), None, ol=(235, 240, 248, 255), w=7)
        c.ellipse((86, 30, 264, 214), None, ol=INK, w=1.5)
        c.arc((104, 48, 200, 120), 195, 255, (255, 255, 255, 220), 6)
        c.rrect((98, 196, 252, 226), 10, GRAY, w=4)
    elif kind == "scarf_band":
        c.rrect((100, 82, 250, 100), 6, col)
    elif kind == "goggles":
        c.line([(100, 88), (250, 88)], BLACK, 9)
        for x in (150, 200):
            c.ellipse((x - 19, 66, x + 19, 104), (170, 220, 240, 235), ol=INK, w=4.5)
            c.arc((x - 11, 72, x + 5, 92), 190, 260, WHITE, 3.5)
    elif kind == "flightcap":
        c.poly(dome(cy=94, rx=80, ry=56, extra=[(255, 96), (95, 96)]), col)
        c.rrect((96, 82, 254, 100), 6, darker(col, 0.8))
        c.poly([(168, 40), (200, 40), (214, 58), (182, 58)], acc, w=3.5)
        c.poly([(255, 96), (240, 130), (226, 96)], acc, w=3.5)


# ----------------------------------------------------------------- تجميع
def render_pose(s, pose):
    c = Cv()
    draw_back_hair(c, s)
    draw_legs(c, s, pose)
    if s.get("skirt"):
        draw_skirt(c, s)
    draw_torso(c, s, pose)
    if s.get("outfit") == "galabeya":
        draw_legs(c, s, pose, shoes_only=True)
    draw_head(c, s)
    draw_hair_front(c, s)
    draw_face(c, s, pose)
    draw_hat(c, s)
    draw_arms(c, s, pose)
    return c.im


def bbox_union(ims):
    bb = None
    for im in ims:
        b = im.getchannel("A").getbbox()
        if b:
            bb = b if bb is None else (min(bb[0], b[0]), min(bb[1], b[1]), max(bb[2], b[2]), max(bb[3], b[3]))
    return bb


def build_character(name, spec, out_dir: Path):
    spec = dict(spec)
    ims = {p: render_pose(spec, p) for p in POSES}
    bb = bbox_union(ims.values())
    uw, uh = (bb[2] - bb[0]) / SS, (bb[3] - bb[1]) / SS
    k = min((BOT_Y - TOP_Y) / uh, (OUT_W - 16) / uw)     # نفس ارتفاع hero لو العرض يسمح
    folder = out_dir / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ".auto").unlink(missing_ok=True)
    for p, im in ims.items():
        crop = im.crop(bb)
        w, h = max(1, round(crop.width * k / SS)), max(1, round(crop.height * k / SS))
        crop = crop.resize((w, h), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (OUT_W, OUT_H), (0, 0, 0, 0))
        x = (OUT_W - w) // 2
        y = BOT_Y - h
        canvas.alpha_composite(crop, (x, y))
        canvas.save(folder / f"{p}.png", "PNG", optimize=True)


# ----------------------------------------------------------------- المهن
def S(**kw):
    return kw


CHARACTERS = {
    # ------------- شرطة
    "policeman": S(skin=SKIN_M, hair=("short", BLACK), outfit="uniform", top=NAVY, top2=WHITE, tie=BLACK,
                   pants=NAVY_D, shoes=BLACK, hat=("cap", NAVY_D, GOLD), epaulettes=True, badge=GOLD, radio=True,
                   mustache=True, cuff=GOLD),
    "policewoman": S(skin=SKIN_L, hair=("ponytail", BROWN_D), outfit="uniform", top=NAVY, top2=WHITE, tie=BLACK,
                     pants=NAVY_D, shoes=BLACK, hat=("cap", NAVY_D, GOLD), epaulettes=True, badge=GOLD,
                     lashes=True, cuff=GOLD),
    "police_officer": S(skin=SKIN_T, hair=("short", BLACK), outfit="uniform", top=(238, 240, 245), top2=WHITE,
                        tie=BLACK, pants=(40, 44, 60), shoes=BLACK, hat=("cap", (238, 240, 245), GOLD),
                        visor=BLACK, epaulettes=True, badge=GOLD, belt_col=BROWN_D, cuff=None, mustache=True,
                        glasses="sun", pockets=True),
    "detective": S(skin=SKIN_L, hair=("side", BROWN), outfit="trench", top=BEIGE, top2=WHITE,
                   pants=(70, 66, 80), shoes=BROWN_D, hat=("fedora", (120, 96, 72), RED), mustache=True,
                   sleeve=BEIGE),
    "thief": S(skin=SKIN_M, hair=("short", BLACK), outfit="striped", top=WHITE, pants=(60, 60, 70), shoes=BLACK,
               hat=("beanie", BLACK), eyemask=True, sleeve=WHITE, cuff=BLACK),
    # ------------- إسعاف وطب
    "paramedic": S(skin=SKIN_M, hair=("short", BROWN_D), outfit="vest", top=(240, 90, 40), top2=GREEN,
                   pants=(40, 110, 70), shoes=BLACK, hat=("cap", GREEN, WHITE), cap_cross=True, sleeve=GREEN, mustache=False),
    "paramedic_woman": S(skin=SKIN_L, hair=("ponytail", BROWN), outfit="vest", top=(240, 90, 40), top2=GREEN,
                         pants=(40, 110, 70), shoes=BLACK, hat=("cap", GREEN, WHITE), cap_cross=True, sleeve=GREEN, lashes=True),
    "doctor": S(skin=SKIN_L, hair=("side", BROWN_D), outfit="coat", top=WHITE, shirt=BLUE_L, tie=NAVY,
                pants=(60, 70, 100), shoes=BLACK, steth=True, pen=RED, glasses="round", sleeve=WHITE),
    "doctor_woman": S(skin=SKIN_L, hair=("long", BROWN), outfit="coat", top=WHITE, shirt=PINK,
                      pants=(60, 70, 100), shoes=BLACK, steth=True, lashes=True, sleeve=WHITE, blush=True),
    "doctor_hijab": S(skin=SKIN_M, hijab=TEAL, outfit="coat", top=WHITE, shirt=BLUE_L,
                      pants=(60, 70, 100), shoes=BLACK, steth=True, lashes=True, sleeve=WHITE, blush=True),
    "nurse": S(skin=SKIN_M, hair=("bun", BROWN_D), outfit="scrubs", top=PINK, top2=WHITE,
               pants=PINK, shoes=WHITE, hat=("nurse", WHITE, RED), lashes=True, steth=True, sleeve=PINK,
               short_sleeve=True, blush=True),
    "nurse_male": S(skin=SKIN_T, hair=("short", BLACK), outfit="scrubs", top=TEAL, top2=WHITE, under=WHITE,
                    pants=TEAL, shoes=WHITE, steth=True, id=GRAY, sleeve=TEAL, short_sleeve=True),
    "surgeon": S(skin=SKIN_L, hair=("short", BROWN), outfit="scrubs", top=(60, 170, 150), top2=WHITE,
                 pants=(60, 170, 150), shoes=WHITE, hat=("surgical", (60, 170, 150)), mask=(190, 226, 240),
                 glove=(120, 190, 235), sleeve=(60, 170, 150), short_sleeve=False, glasses="square"),
    "dentist": S(skin=SKIN_T, hair=("short", BLACK), outfit="coat", top=(200, 235, 238), shirt=WHITE,
                 pants=(60, 90, 110), shoes=WHITE, mask=(190, 226, 240), glasses="square", sleeve=(200, 235, 238),
                 pen=BLUE, glove=(120, 190, 235)),
    "pharmacist": S(skin=SKIN_L, hair=("grey_side", GREY_H), outfit="coat", top=WHITE, shirt=(120, 200, 150),
                    tie=GREEN, pants=(70, 76, 90), shoes=BROWN_D, glasses="round", sleeve=WHITE, pen=GREEN,
                    beard="goatee", beard_col=GREY_H),
    "veterinarian": S(skin=SKIN_M, hair=("curly", BROWN_D), outfit="scrubs", top=(110, 70, 160), top2=WHITE,
                      pants=(110, 70, 160), shoes=WHITE, steth=True, id=ORANGE, sleeve=(110, 70, 160),
                      short_sleeve=True, beard="full", beard_col=BROWN_D),
    # ------------- هندسة وبناء وصيانة
    "engineer": S(skin=SKIN_M, hair=("short", BLACK), outfit="vest", top=(250, 140, 30), top2=(70, 130, 200),
                  pants=(50, 60, 90), shoes=BROWN_D, hat=("hardhat", YELLOW), sleeve=(70, 130, 200),
                  glasses="square", mustache=True),
    "engineer_woman": S(skin=SKIN_L, hair=("ponytail", BROWN_D), outfit="vest", top=(250, 140, 30),
                        top2=WHITE, pants=(50, 60, 90), shoes=BROWN_D, hat=("hardhat", WHITE), sleeve=WHITE,
                        lashes=True, blush=True),
    "builder": S(skin=SKIN_T, hair=("short", BROWN_D), outfit="overalls", top=(60, 110, 190), top2=(220, 80, 60),
                 pants=(60, 110, 190), shoes=BROWN, hat=("hardhat", ORANGE), sleeve=(220, 80, 60),
                 beard="goatee", beard_col=BROWN_D, mustache=True, accent=GOLD),
    "mechanic": S(skin=SKIN_M, hair=("side", BLACK), outfit="overalls", top=(60, 100, 170), top2=(200, 200, 205),
                  pants=(60, 100, 170), shoes=BLACK, hat=("cap", (200, 50, 50), WHITE), cap_badge=False,
                  sleeve=(200, 200, 205), short_sleeve=True, mustache=True, accent=YELLOW),
    "electrician": S(skin=SKIN_L, hair=("short", BLOND), outfit="vest", top=YELLOW, top2=(60, 60, 70),
                     pants=(50, 54, 70), shoes=BLACK, hat=("hardhat", WHITE), sleeve=(60, 60, 70),
                     glove=(240, 120, 40)),
    "carpenter": S(skin=SKIN_T, hair=("short", BROWN_D), outfit="uniform", top=(180, 130, 80), top2=(150, 100, 60),
                   pants=(90, 70, 60), shoes=BROWN_D, apron=(140, 96, 58), tie=None, pockets=False, belt=False,
                   hat=("cap", (150, 100, 60), WHITE), cap_badge=False, beard="full", beard_col=BROWN_D,
                   short_sleeve=True),
    # ------------- طوارئ وجيش
    "firefighter": S(skin=SKIN_M, hair=("short", BROWN_D), outfit="fire", top=(250, 190, 40), pants=(70, 60, 70),
                     shoes=BROWN_D, hat=("firehelmet", RED, GOLD), pant_stripe=(225, 228, 235),
                     glove=(70, 60, 70), mustache=True, sleeve=(250, 190, 40)),
    "soldier": S(skin=SKIN_M, hair=("short", BLACK), outfit="camo", top=(98, 118, 70), pants=(98, 118, 70),
                 shoes=BROWN_D, hat=("beret", (150, 40, 50), GOLD), sleeve=(98, 118, 70), mustache=True,
                 accent=GOLD),
    "security_guard": S(skin=SKIN_D, hair=("short", BLACK), outfit="uniform", top=(60, 66, 82), top2=WHITE,
                        tie=BLACK, pants=(40, 44, 58), shoes=BLACK, hat=("cap", (40, 44, 58), GRAY),
                        glasses="sun", badge=GRAY, radio=True, epaulettes=True, accent=GRAY),
    # ------------- سفر وطيران
    "pilot": S(skin=SKIN_L, hair=("side", BROWN), outfit="uniform", top=(30, 40, 80), top2=WHITE, tie=BLACK,
               pants=(24, 30, 60), shoes=BLACK, hat=("pilot", (30, 40, 80), GOLD), epaulettes=True, cuff=GOLD,
               glasses="sun", gold_buttons=True, pockets=False, badge=None),
    "flight_attendant": S(skin=SKIN_M, hair=("bun", BLACK), outfit="uniform", top=(180, 40, 60), top2=WHITE,
                          tie=(240, 200, 60), pants=(150, 30, 50), shoes=BLACK, hat=("flightcap", (180, 40, 60), GOLD),
                          lashes=True, pockets=False, belt=False, skirt=(150, 30, 50), blush=True),
    "captain": S(skin=SKIN_L, hair=("grey_side", GREY_H), outfit="uniform", top=WHITE, top2=NAVY, tie=NAVY,
                 pants=NAVY_D, shoes=BLACK, hat=("pilot", WHITE, GOLD), visor=BLACK, epaulettes=True, cuff=NAVY,
                 beard="full", beard_col=GREY_H, gold_buttons=True, pockets=False),
    "bus_driver": S(skin=SKIN_T, hair=("short", BLACK), outfit="uniform", top=(80, 140, 210), top2=WHITE,
                    tie=(40, 60, 110), pants=(40, 60, 110), shoes=BLACK, hat=("cap", (40, 60, 110), YELLOW),
                    mustache=True, badge=YELLOW),
    "postman": S(skin=SKIN_M, hair=("short", BROWN_D), outfit="uniform", top=(80, 130, 200), top2=WHITE,
                 pants=(50, 70, 110), shoes=BLACK, hat=("cap", (230, 60, 60), WHITE), lanyard=None,
                 glasses="round", badge=WHITE, cap_badge=True),
    "delivery_rider": S(skin=SKIN_M, hair=("short", BLACK), outfit="uniform", top=ORANGE, top2=WHITE,
                        pants=(50, 54, 70), shoes=WHITE, hat=("cap", ORANGE, WHITE), pockets=False, belt=False,
                        short_sleeve=True, sleeve=ORANGE, mustache=False),
    # ------------- تعليم وعلوم وقضاء
    "teacher_man": S(skin=SKIN_L, hair=("side", GREY_H), outfit="suit", top=(110, 96, 82), col2=WHITE,
                     top2=WHITE, tie=(170, 60, 60), pants=(80, 70, 66), shoes=BROWN_D, glasses="round",
                     mustache=True, beard_col=GREY_H),
    "teacher_woman": S(skin=SKIN_M, hijab=(210, 90, 130), outfit="suit", top=(80, 70, 130), top2=WHITE,
                       pants=(60, 54, 100), shoes=BLACK, glasses="round", lashes=True, blush=True),
    "scientist": S(skin=SKIN_L, hair=("wild", GREY_H), outfit="coat", top=WHITE, shirt=(110, 190, 120),
                   pants=(80, 86, 100), shoes=BLACK, hat=("goggles", None), glasses=None, pen=BLUE,
                   glove=(120, 200, 140), sleeve=WHITE, brow=GRAY),
    "astronaut": S(skin=SKIN_M, hair=("short", BROWN_D), outfit="space", top=(236, 238, 244), pants=(236, 238, 244),
                   shoes=GRAY, hat=("astro", None), glove=GRAY, sleeve=(236, 238, 244)),
    "judge": S(skin=SKIN_L, hair=("grey_side", GREY_H), outfit="robe", top=BLACK, pants=BLACK, shoes=BLACK,
               glasses="round", mustache=True, beard_col=GREY_H, accent=GOLD),
    "lawyer": S(skin=SKIN_T, hair=("side", BLACK), outfit="suit", top=(46, 50, 70), top2=WHITE, tie=RED,
                pants=(40, 44, 62), shoes=BLACK, mustache=True, beard="goatee", beard_col=BLACK, sleeve=(46, 50, 70)),
    "reporter": S(skin=SKIN_L, hair=("curly", BROWN), outfit="suit", top=(150, 70, 90), top2=WHITE, tie=None,
                  pants=(50, 56, 80), shoes=BLACK, lashes=True, sleeve=(150, 70, 90), blush=True),
    "programmer": S(skin=SKIN_M, hair=("curly", BLACK), outfit="scrubs", top=(60, 60, 78), top2=WHITE,
                    under=(60, 60, 78), pants=(80, 86, 110), shoes=WHITE, glasses="square", hat=("headphones", RED),
                    sleeve=(60, 60, 78), id=None, beard="goatee", beard_col=BLACK),
    # ------------- أكل وزراعة ورياضة وفن
    "chef": S(skin=SKIN_L, hair=("short", BROWN_D), outfit="chef", top=WHITE, pants=(60, 64, 80), shoes=BLACK,
              hat=("chef", WHITE), mustache=True, sleeve=WHITE, scarf=RED),
    "baker": S(skin=SKIN_M, hair=("short", BLACK), outfit="uniform", top=WHITE, top2=(240, 220, 190), pants=(180, 150, 110),
               shoes=BROWN_D, apron=(230, 200, 150), pockets=False, belt=False, hat=("chef", (250, 244, 232)),
               mustache=True, short_sleeve=True, sleeve=WHITE),
    "farmer": S(skin=SKIN_D, hair=("short", BLACK), outfit="galabeya", top=(120, 140, 160), pants=(120, 140, 160),
                shoes=BROWN, hat=("turban", WHITE), mustache=True, sleeve=(120, 140, 160), accent=WHITE),
    "coach": S(skin=SKIN_T, hair=("short", BLACK), outfit="uniform", top=(40, 160, 90), top2=WHITE,
               pants=(40, 160, 90), shoes=WHITE, hat=("cap", WHITE, GOLD), cap_badge=True, pockets=False, belt=False,
               mustache=True, lanyard=GRAY, sleeve=(40, 160, 90), pant_stripe=WHITE),
    "painter": S(skin=SKIN_L, hair=("curly", BROWN), outfit="overalls", top=(240, 240, 235), top2=(240, 240, 235),
                 pants=(120, 140, 170), shoes=BROWN_D, hat=("beret", (200, 70, 80), GOLD), sleeve=(240, 240, 235),
                 mustache=True, short_sleeve=True, accent=(230, 140, 40)),
}


def main():
    args = sys.argv[1:]
    root = Path(args[0] if args else "assets") / "characters"
    names = args[1:] or list(CHARACTERS)
    for n in names:
        build_character(n, CHARACTERS[n], root)
        print("ok", n, flush=True)


if __name__ == "__main__":
    main()

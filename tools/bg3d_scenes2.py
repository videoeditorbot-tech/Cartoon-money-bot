"""مشاهد 3D إضافية (مهن + خارجي)."""
import math
from rt3d import *
from bg3d_scenes import cam, room, ceiling_light, framed, window3d, desk3d, monitor3d, flag3d, chair3d, plant3d, scene3d, REG as _R

REG = {}


def sc3(name):
    def deco(fn):
        REG[name] = fn
        return fn
    return deco


def noisy(c1, c2, scale=0.7, **kw):
    c1, c2 = np.asarray(c1, F), np.asarray(c2, F)

    def fn(P, N):
        h = (np.sin(P[:, 0] / scale * 12.9 + P[:, 2] / scale * 78.2 + P[:, 1] * 3.1) * 43758.5453) % 1.0
        h2 = 0.5 + 0.5 * np.sin(P[:, 0] / scale * 0.8) * np.sin(P[:, 2] / scale * 0.8)
        k = (0.5 * h + 0.5 * h2)[:, None].astype(F)
        return c1 + (c2 - c1) * k
    return Mat(fn=fn, **kw)


def sky_clouds(sc, sun=(0.6, 0.35, 0.7), cloud=0.9):
    sd = np.array(sun, F)
    sd /= np.linalg.norm(sd)

    def fn(D, col):
        g = np.clip(np.sum(D * sd, axis=1), 0, 1)
        glow = (g ** 40) * 1.6 + (g ** 6) * 0.25
        disc = (g > 0.9985).astype(F) * 8.0
        u = D[:, 0] / np.maximum(D[:, 1] + 0.25, 0.05)
        v = D[:, 2] / np.maximum(D[:, 1] + 0.25, 0.05)
        cl = np.sin(u * 3.1) * np.sin(v * 2.3 + 1.0) + 0.5 * np.sin(u * 6.7 + v * 3.3)
        cl = np.clip((cl - 0.55) * 2.2, 0, 1) * np.clip(D[:, 1] * 4, 0, 1) * cloud
        out = col * (1 - cl[:, None] * 0.85) + cl[:, None] * 0.95
        return out + (glow + disc)[:, None] * np.array([1.0, 0.92, 0.7], F)
    sc.sky_fn = fn
    return sd


def outdoor(sc, sun=(0.6, 0.35, 0.7), key_power=3.0, top=(0.25, 0.52, 0.95), bot=(0.75, 0.88, 1.0)):
    sd = sky_clouds(sc, sun)
    sc.sky_top, sc.sky_bot = V(*top), V(*bot)
    sc.set_key(tuple(sd * 60 + np.array([0, 0, 0])), power=key_power, size=3.0, samples=6)
    sc.ambient_up, sc.ambient_dn = V(0.55, 0.68, 0.9), V(0.3, 0.3, 0.26)
    sc.fog_col, sc.fog_density = (0.78, 0.88, 1.0), 0.012


def grass(sc, z0=-8, z1=60, mat=None):
    sc.box((-80, -1, z0), (80, 0, z1), mat or noisy((0.28, 0.62, 0.22), (0.42, 0.74, 0.28), 0.9, spec=0.05))


def tree3d(sc, x, z, h=3.0, r=1.3, leaf=(0.2, 0.55, 0.25)):
    sc.cyl(x, z, 0.22 * h / 3, 0, h * 0.6, solid((0.42, 0.28, 0.18)))
    sc.sphere((x, h * 0.62 + r * 0.4, z), r, solid(leaf))
    sc.sphere((x - r * 0.6, h * 0.55 + r * 0.2, z + r * 0.2), r * 0.7, solid(tuple(c * 0.9 for c in leaf)))
    sc.sphere((x + r * 0.6, h * 0.58 + r * 0.2, z - r * 0.1), r * 0.7, solid(tuple(min(1, c * 1.1) for c in leaf)))


def car3d(sc, x, z, col=(0.8, 0.15, 0.15), length=3.4, w=1.6):
    m = solid(col, spec=0.7, gloss=80, refl=0.1)
    glass = solid((0.55, 0.75, 0.9), spec=0.8, gloss=90)
    sc.box((x - length / 2, 0.35, z - w / 2), (x + length / 2, 0.85, z + w / 2), m)
    sc.box((x - length * 0.28, 0.85, z - w / 2 + 0.06), (x + length * 0.2, 1.35, z + w / 2 - 0.06), m)
    sc.box((x - length * 0.26, 0.9, z - w / 2 + 0.03), (x + length * 0.18, 1.3, z + w / 2 - 0.03), glass)
    for dx in (-length * 0.3, length * 0.3):
        for dz in (-w / 2, w / 2):
            sc.cylz(x + dx, 0.35, 0.33, z + dz - 0.1, z + dz + 0.1, solid((0.1, 0.1, 0.12)))
            sc.cylz(x + dx, 0.35, 0.17, z + dz - 0.12, z + dz + 0.12, solid((0.8, 0.8, 0.85), spec=0.9))
    sc.box((x + length / 2 - 0.02, 0.5, z - w / 2 + 0.1), (x + length / 2 + 0.03, 0.65, z - w / 2 + 0.4), solid((1, 0.95, 0.7), emis=2))
    sc.box((x + length / 2 - 0.02, 0.5, z + w / 2 - 0.4), (x + length / 2 + 0.03, 0.65, z + w / 2 - 0.1), solid((1, 0.95, 0.7), emis=2))


def city_block(sc, z, x0=-30, x1=30, seed=1, night=False, depth=7.0):
    rnd = np.random.default_rng(seed)
    x = x0
    pal = [(0.82, 0.72, 0.62), (0.7, 0.78, 0.88), (0.88, 0.8, 0.66), (0.62, 0.68, 0.8), (0.9, 0.62, 0.55), (0.76, 0.82, 0.72)]
    while x < x1:
        w = float(rnd.uniform(4, 8))
        h = float(rnd.uniform(6, 13))
        c = pal[int(rnd.integers(0, len(pal)))]
        gl = (0.1, 0.12, 0.2) if night else (0.5, 0.72, 0.92)
        m = windows(c if not night else tuple(v * 0.35 for v in c), gl, cell=(1.3, 1.5), frac=(0.5, 0.55),
                    lit=0.45 if night else 0.0, seed=float(seed + x), axis="z", spec=0.1)
        sc.box((x, 0, z), (x + w, h, z + depth), m)
        sc.box((x - 0.1, h, z - 0.1), (x + w + 0.1, h + 0.35, z + depth), solid(tuple(v * 0.7 for v in c)))
        x += w + float(rnd.uniform(0, 0.8))


# ======================================================================
@sc3("bg3d_hospital_room")
def _(sc):
    cam(sc)
    sc.set_key((-2, 3.9, -2), power=2.4, size=1.3)
    room(sc, floor=tiles((0.88, 0.92, 0.93), (0.78, 0.86, 0.88), 0.8, refl=0.16, spec=0.5), wall=solid((0.78, 0.9, 0.9)),
         back=solid((0.72, 0.88, 0.9)), base=solid((0.3, 0.65, 0.7)), z1=10.5)
    for x in (-4, 3):
        ceiling_light(sc, x, 3)
        ceiling_light(sc, x, 7.5)
    window3d(sc, 2.6, 6.2, 1.5, 3.6, 10.35, glow=1.7)
    sc.box((2.3, 1.2, 10.3), (6.5, 1.35, 10.5), solid((0.95, 0.95, 0.97)))
    # سرير
    sm = solid((0.9, 0.93, 0.96), spec=0.4)
    sc.box((-6.0, 0.55, 6.5), (-2.2, 0.7, 8.9), solid((0.35, 0.4, 0.5), spec=0.5))
    sc.box((-6.0, 0.7, 6.5), (-2.2, 1.0, 8.9), solid((0.35, 0.7, 0.8)))
    sc.box((-6.0, 1.0, 6.6), (-2.3, 1.1, 8.8), sm)
    sc.box((-6.0, 1.1, 7.9), (-5.0, 1.3, 8.8), solid((1, 1, 1)))
    sc.box((-6.1, 0.5, 8.9), (-5.9, 1.8, 9.1), solid((0.3, 0.35, 0.45)))
    sc.box((-2.3, 0.5, 6.5), (-2.1, 1.3, 6.7), solid((0.3, 0.35, 0.45)))
    for x in (-5.8, -2.4):
        for z in (6.6, 8.8):
            sc.cyl(x, z, 0.07, 0, 0.55, solid((0.2, 0.2, 0.24)))
    # حامل محلول
    sc.cyl(-1.2, 8.2, 0.03, 0, 2.2, solid((0.7, 0.72, 0.78), spec=0.9))
    sc.box((-1.4, 1.6, 8.1), (-1.0, 2.2, 8.3), solid((0.75, 0.9, 0.98), emis=0.3))
    # شاشة مراقبة
    sc.box((-0.2, 0.0, 9.5), (0.9, 1.4, 10.1), solid((0.9, 0.92, 0.95)))
    sc.box((-0.1, 1.4, 9.5), (0.8, 2.0, 9.95), solid((0.1, 0.12, 0.14)))
    sc.box((-0.05, 1.45, 9.45), (0.75, 1.95, 9.5), solid((0.2, 0.95, 0.5), emis=1.6))
    # دولاب
    sc.box((6.0, 0, 5.5), (7.6, 1.4, 6.5), solid((0.9, 0.92, 0.95), spec=0.5))
    sc.box((6.05, 1.4, 5.45), (7.55, 1.45, 6.55), solid((0.6, 0.65, 0.72)))
    sc.sphere((6.8, 1.75, 6.0), 0.3, solid((0.8, 0.2, 0.25)))
    plant3d(sc, 7.0, 9.2, 1.0)
    # صليب أحمر
    sc.box((-0.5, 2.7, 10.45), (0.5, 3.7, 10.5), solid((0.97, 0.97, 0.97)))
    sc.box((-0.14, 2.8, 10.42), (0.14, 3.6, 10.46), solid((0.85, 0.15, 0.2)))
    sc.box((-0.4, 3.06, 10.42), (0.4, 3.34, 10.46), solid((0.85, 0.15, 0.2)))


@sc3("bg3d_operating_room")
def _(sc):
    cam(sc)
    sc.set_key((0, 4.1, 1), power=2.0, size=1.0)
    room(sc, floor=tiles((0.62, 0.78, 0.8), (0.55, 0.7, 0.74), 0.9, refl=0.2, spec=0.6), wall=solid((0.35, 0.72, 0.72)),
         back=solid((0.3, 0.68, 0.7)), ceil=solid((0.85, 0.92, 0.92)), z1=10.5, base=solid((0.85, 0.93, 0.93)))
    for x in (-5, 5):
        ceiling_light(sc, x, 5.5, 1.4, 0.6)
    # لمبة العمليات
    sc.cyl(0, 6.5, 0.06, 3.0, 4.4, solid((0.75, 0.78, 0.82), spec=0.9))
    sc.cyl(0, 6.5, 0.0001, 0, 0, solid((0, 0, 0))) if False else None
    sc.sphere((0, 3.0, 6.5), 0.95, solid((0.92, 0.94, 0.96), spec=0.8, gloss=60))
    sc.box((-1.0, 2.88, 5.5), (1.0, 2.96, 7.5), solid((1, 1, 0.9), emis=2.6))
    sc.point((0, 2.5, 6.5), (1, 0.97, 0.85), 1.6)
    # ترابيزة العمليات
    sc.box((-1.4, 0.95, 5.6), (1.4, 1.1, 7.4), solid((0.78, 0.85, 0.9), spec=0.9, gloss=80, refl=0.08))
    sc.cyl(0, 6.5, 0.14, 0, 0.95, solid((0.55, 0.6, 0.68), spec=0.8))
    sc.cyl(0, 6.5, 0.7, 0, 0.1, solid((0.5, 0.55, 0.62), spec=0.8))
    # شاشات
    for x, c in ((-6.0, (0.2, 0.95, 0.5)), (5.0, (0.3, 0.7, 1.0))):
        sc.box((x - 0.9, 0.0, 8.5), (x + 0.9, 1.6, 9.2), solid((0.85, 0.88, 0.9)))
        sc.box((x - 0.8, 1.6, 8.5), (x + 0.8, 2.5, 8.85), solid((0.1, 0.12, 0.14)))
        sc.box((x - 0.72, 1.68, 8.46), (x + 0.72, 2.42, 8.5), solid(c, emis=1.5))
    # دواليب
    sc.box((-7.6, 0, 3.0), (-6.4, 1.3, 6.5), solid((0.88, 0.92, 0.94), spec=0.5))
    sc.box((6.4, 0, 2.0), (7.6, 1.3, 5.0), solid((0.88, 0.92, 0.94), spec=0.5))
    sc.box((-1.5, 0, 9.8), (1.5, 2.0, 10.4), solid((0.85, 0.9, 0.92), spec=0.5))
    for x in (-1.0, 0, 1.0):
        sc.box((x - 0.4, 0.4, 9.75), (x + 0.4, 1.9, 9.8), solid((0.6, 0.8, 0.9), emis=0.2, spec=0.9))


@sc3("bg3d_courtroom")
def _(sc):
    cam(sc)
    sc.set_key((-3, 3.9, 0), power=2.2, size=1.4)
    wood = solid((0.55, 0.34, 0.18), spec=0.4, gloss=50)
    room(sc, floor=planks((0.5, 0.32, 0.18), (0.62, 0.42, 0.24), 0.3, 1.4, refl=0.1, spec=0.5), wall=solid((0.5, 0.31, 0.17)),
         back=solid((0.48, 0.29, 0.16)), ceil=solid((0.85, 0.82, 0.78)), z1=11.0, base=wood)
    for x in (-5, 0, 5):
        ceiling_light(sc, x, 4, 1.2, 0.5, power=0.9, col=(1, 0.9, 0.7))
    # بانوهات
    for x in range(-7, 8, 3):
        sc.box((x + 0.2, 0.8, 10.88), (x + 2.8, 3.8, 10.96), solid((0.42, 0.25, 0.13)))
    # منصة القاضي
    sc.box((-3.0, 0, 8.2), (3.0, 1.4, 10.4), wood)
    sc.box((-3.2, 1.4, 8.0), (3.2, 1.55, 10.6), solid((0.4, 0.24, 0.12), spec=0.5))
    sc.box((-3.0, 1.55, 8.0), (3.0, 2.3, 8.15), wood)
    for x in range(-2, 3):
        sc.box((x * 1.1 - 0.4, 0.3, 8.15), (x * 1.1 + 0.4, 1.2, 8.2), solid((0.45, 0.27, 0.14)))
    sc.box((-0.5, 1.55, 8.4), (0.5, 1.62, 8.9), solid((0.95, 0.92, 0.82)))
    sc.sphere((1.8, 1.65, 8.5), 0.12, solid((0.3, 0.2, 0.1)))
    # ميزان العدالة
    sc.cyl(0, 10.7, 0.06, 2.6, 4.2, solid((0.9, 0.72, 0.2), spec=0.9, gloss=90))
    sc.box((-1.1, 4.1, 10.64), (1.1, 4.17, 10.74), solid((0.9, 0.72, 0.2), spec=0.9))
    for x in (-1.0, 1.0):
        sc.cyl(x, 10.7, 0.45, 3.35, 3.4, solid((0.9, 0.72, 0.2), spec=0.9, gloss=90))
        sc.box((x - 0.01, 3.4, 10.69), (x + 0.01, 4.12, 10.71), solid((0.9, 0.72, 0.2)))
    sc.sphere((0, 4.35, 10.7), 0.12, solid((0.9, 0.72, 0.2), spec=0.9))
    flag3d(sc, -6.3, 10.4, ((0.8, 0.07, 0.15), (0.97, 0.97, 0.97), (0.08, 0.08, 0.08)))
    flag3d(sc, 5.0, 10.4, ((0.15, 0.25, 0.6), (0.97, 0.97, 0.97), (0.15, 0.25, 0.6)))
    # دكك
    for x in (-5.5, 5.5):
        for z in (3.6, 5.2):
            sc.box((x - 1.4, 0.4, z), (x + 1.4, 0.5, z + 0.7), wood)
            sc.box((x - 1.4, 0.5, z + 0.6), (x + 1.4, 1.1, z + 0.7), wood)
    sc.box((-2.2, 0, 5.2), (-0.6, 0.9, 6.0), wood)
    sc.box((0.6, 0, 5.2), (2.2, 0.9, 6.0), wood)


@sc3("bg3d_classroom")
def _(sc):
    cam(sc)
    sc.set_key((3, 3.9, -2), power=2.5, size=1.3)
    room(sc, floor=planks((0.72, 0.52, 0.32), (0.8, 0.6, 0.38), 0.3, 1.5, refl=0.08, spec=0.4), wall=solid((0.96, 0.9, 0.7)),
         back=solid((0.95, 0.89, 0.68)), z1=10.5, base=solid((0.3, 0.5, 0.75)))
    for x in (-4.5, 0, 4.5):
        ceiling_light(sc, x, 4)
        ceiling_light(sc, x, 8)
    # سبورة خضرا
    sc.box((-4.3, 1.1, 10.3), (4.3, 3.6, 10.45), solid((0.5, 0.35, 0.2)))
    sc.box((-4.15, 1.25, 10.25), (4.15, 3.45, 10.3), solid((0.1, 0.32, 0.26), spec=0.1))
    sc.line = None
    sc.box((-3.8, 2.8, 10.2), (-1.0, 2.84, 10.25), solid((0.95, 0.95, 0.95)))
    sc.box((-3.8, 2.4, 10.2), (-0.2, 2.44, 10.25), solid((0.95, 0.95, 0.95)))
    sc.box((0.8, 2.9, 10.2), (3.3, 2.94, 10.25), solid((0.95, 0.85, 0.4)))
    sc.sphere((2.0, 2.0, 10.15), 0.38, solid((0.95, 0.95, 0.95)))
    sc.box((-4.3, 1.1, 10.0), (4.3, 1.18, 10.3), solid((0.5, 0.35, 0.2)))
    # ساعة
    sc.cyl(0, 10.4, 0.01, 0, 0, solid((0, 0, 0))) if False else None
    sc.cylz(0, 4.0, 0.35, 10.3, 10.4, solid((0.97, 0.97, 0.97), spec=0.5))
    sc.box((-0.02, 4.0, 10.26), (0.02, 4.28, 10.3), solid((0.1, 0.1, 0.1)))
    sc.box((-0.02, 3.98, 10.26), (0.2, 4.02, 10.3), solid((0.1, 0.1, 0.1)))
    # شبابيك على الحيطة الشمال
    for z in (3.5, 7.5):
        sc.box((-7.95, 1.3, z - 1.2), (-7.8, 3.5, z + 1.2), solid((0.6, 0.82, 1.0), emis=1.5))
        sc.box((-7.9, 1.3, z - 0.03), (-7.75, 3.5, z + 0.03), solid((0.95, 0.95, 0.95)))
    # درجات + ترابيزة مدرس
    sc.box((-2.6, 0, 8.7), (-0.6, 0.85, 9.5), solid((0.62, 0.4, 0.22), spec=0.4))
    for r, z in enumerate((3.6, 5.6, 7.6)):
        for x in (-5.8, -3.4, 3.4, 5.8):
            sc.box((x - 0.7, 0.72, z), (x + 0.7, 0.78, z + 0.6), solid((0.88, 0.7, 0.45), spec=0.5))
            for dx in (-0.62, 0.62):
                sc.cyl(x + dx, z + 0.3, 0.03, 0, 0.72, solid((0.3, 0.3, 0.34)))
            sc.box((x - 0.3, 0.42, z - 0.6), (x + 0.3, 0.48, z - 0.1), solid((0.25, 0.45, 0.8)))
            sc.box((x - 0.3, 0.48, z - 0.6), (x + 0.3, 0.9, z - 0.55), solid((0.25, 0.45, 0.8)))


@sc3("bg3d_office")
def _(sc):
    cam(sc)
    sc.set_key((5, 3.9, 2), power=2.3, size=1.4)
    room(sc, floor=solid((0.55, 0.58, 0.66), refl=0.2, spec=0.5), wall=solid((0.9, 0.92, 0.96)),
         back=solid((0.85, 0.88, 0.95)), z1=10.5, base=solid((0.4, 0.45, 0.58)))
    for x in (-4.5, 0, 4.5):
        ceiling_light(sc, x, 3.5)
        ceiling_light(sc, x, 7.5)
    # شباك كبير بمنظر مدينة
    sc.box((-6.5, 1.0, 10.4), (6.5, 4.0, 10.5), solid((0.55, 0.78, 0.98), emis=1.7))
    rnd = np.random.default_rng(4)
    for x in np.arange(-6.3, 6.3, 0.9):
        h = float(rnd.uniform(0.6, 2.3))
        sc.box((x, 1.0, 10.3), (x + 0.75, 1.0 + h, 10.4), solid((0.45, 0.55, 0.72), emis=0.5))
    for x in np.arange(-6.5, 6.6, 3.25):
        sc.box((x - 0.05, 1.0, 10.15), (x + 0.05, 4.0, 10.3), solid((0.92, 0.93, 0.95)))
    sc.box((-6.6, 0.95, 10.15), (6.6, 1.05, 10.3), solid((0.92, 0.93, 0.95)))
    # مكاتب
    for (x, z) in ((-4.8, 6.5), (4.8, 6.5), (-4.8, 3.2), (4.8, 3.2)):
        desk3d(sc, x, z, 2.6, 1.1, top=solid((0.92, 0.92, 0.94), spec=0.6), body=solid((0.4, 0.45, 0.6)))
        monitor3d(sc, x, 0.95, z + 0.25)
        chair3d(sc, x, z - 1.0, (0.2, 0.25, 0.35))
    plant3d(sc, -0.8, 8.5, 1.3)
    plant3d(sc, 7.0, 9.5, 1.1)
    sc.box((0.9, 0.0, 8.6), (2.3, 1.7, 9.4), solid((0.8, 0.82, 0.86), spec=0.4))
    sc.box((1.0, 1.7, 8.65), (2.2, 1.75, 9.35), solid((0.5, 0.52, 0.58)))


@sc3("bg3d_fire_station")
def _(sc):
    cam(sc)
    sc.set_key((-5, 3.9, 3), power=2.3, size=1.4)
    room(sc, floor=solid((0.55, 0.57, 0.62), refl=0.22, spec=0.5), wall=solid((0.8, 0.22, 0.2)),
         back=solid((0.82, 0.8, 0.78)), ceil=solid((0.7, 0.7, 0.72)), z1=11.5, base=solid((0.25, 0.25, 0.3)), w=8.5)
    for x in (-5, 0, 5):
        ceiling_light(sc, x, 3.5, 1.8, 0.5)
        ceiling_light(sc, x, 8, 1.8, 0.5)
    # بوابات مطافي
    for x0 in (-7.6, -0.2):
        sc.box((x0, 0, 11.38), (x0 + 7.0, 3.7, 11.5), solid((0.92, 0.92, 0.95)))
        for k in range(10):
            sc.box((x0 + 0.1, 0.2 + k * 0.34, 11.3), (x0 + 6.9, 0.2 + k * 0.34 + 0.28, 11.38), solid((0.78, 0.8, 0.85), spec=0.5))
    sc.box((-7.8, 3.7, 11.3), (7.2, 4.1, 11.5), solid((0.95, 0.75, 0.12)))
    for x in np.arange(-7.8, 7.2, 1.4):
        sc.poly([((0.7, 0, -0.7), 0.0)], solid((0, 0, 0))) if False else None
        sc.box((x, 3.7, 11.25), (x + 0.7, 4.1, 11.3), solid((0.12, 0.12, 0.14)))
    # عربية مطافي (يمين)
    red = solid((0.82, 0.1, 0.1), spec=0.8, gloss=90, refl=0.1)
    sc.box((1.2, 0.5, 6.0), (6.2, 2.3, 9.6), red)
    sc.box((1.2, 0.5, 5.2), (6.2, 1.9, 6.0), red)
    sc.box((1.4, 1.2, 5.15), (6.0, 1.8, 5.2), solid((0.6, 0.8, 0.95), spec=0.9))
    sc.box((1.2, 2.3, 6.0), (6.2, 2.42, 9.6), solid((0.8, 0.82, 0.85), spec=0.9))
    sc.box((1.2, 1.0, 5.15), (6.2, 1.12, 9.6), solid((0.92, 0.92, 0.94)))
    sc.box((2.2, 2.42, 6.4), (5.4, 2.62, 9.2), solid((0.7, 0.72, 0.76), spec=0.8))
    sc.box((3.0, 2.62, 6.9), (4.6, 2.82, 7.3), solid((1, 0.1, 0.1), emis=1.8))
    for x in (2.0, 5.4):
        for z in (6.2, 8.8):
            sc.cylz(x, 0.5, 0.5, z - 3, z - 3, solid((0.1, 0.1, 0.12))) if False else None
            sc.cylx(0.5, z, 0.5, x - 0.2, x + 0.2, solid((0.08, 0.08, 0.1)))
            sc.cylx(0.5, z, 0.25, x - 0.22, x + 0.22, solid((0.85, 0.85, 0.9), spec=0.9))
    # خوذات ولوكرات
    for i in range(6):
        sc.box((-7.7 + i * 1.0, 0, 9.5), (-6.8 + i * 1.0, 2.6, 10.3), solid((0.35, 0.38, 0.45), spec=0.5))
        sc.sphere((-7.25 + i * 1.0, 2.9, 9.9), 0.3, solid((0.9, 0.2, 0.15), spec=0.6))
    sc.cyl(-2.2, 6.0, 0.08, 0, 4.4, solid((0.8, 0.82, 0.86), spec=0.95, gloss=90))


@sc3("bg3d_workshop")
def _(sc):
    cam(sc)
    sc.set_key((-5, 3.9, 3), power=2.2, size=1.4)
    room(sc, floor=solid((0.42, 0.43, 0.48), refl=0.12, spec=0.4), wall=solid((0.62, 0.68, 0.76)),
         back=solid((0.56, 0.62, 0.72)), ceil=solid((0.5, 0.52, 0.58)), z1=10.5, base=solid((0.3, 0.33, 0.4)))
    for x in (-4.5, 0, 4.5):
        ceiling_light(sc, x, 4.5, 2.0, 0.4)
    # لوحة العدة
    sc.box((-6.5, 1.3, 10.3), (-1.5, 3.8, 10.45), solid((0.75, 0.6, 0.4)))
    cols = [(0.85, 0.2, 0.2), (0.2, 0.5, 0.85), (0.95, 0.75, 0.15), (0.75, 0.78, 0.82), (0.2, 0.7, 0.4)]
    for i in range(10):
        c = cols[i % 5]
        x = -6.2 + i * 0.5
        sc.box((x, 2.2, 10.2), (x + 0.16, 3.6, 10.3), solid(c, spec=0.8, gloss=70))
        sc.sphere((x + 0.08, 3.65, 10.2), 0.19, solid(c, spec=0.8))
    sc.box((-6.5, 1.9, 10.1), (-1.5, 1.96, 10.4), solid((0.4, 0.28, 0.2)))
    # ترابيزة شغل
    sc.box((2.5, 0.9, 8.3), (7.0, 1.0, 9.9), solid((0.55, 0.38, 0.22), spec=0.4))
    sc.box((2.6, 0, 8.4), (3.0, 0.9, 9.8), solid((0.3, 0.33, 0.4)))
    sc.box((6.5, 0, 8.4), (6.9, 0.9, 9.8), solid((0.3, 0.33, 0.4)))
    sc.box((4.0, 1.0, 8.8), (4.9, 1.5, 9.2), solid((0.85, 0.2, 0.18), spec=0.6))
    sc.box((4.3, 1.5, 8.9), (4.6, 1.62, 9.1), solid((0.6, 0.12, 0.1)))
    # كاوتش
    for i, (x, z) in enumerate(((-6.2, 8.0), (-6.2, 8.0), (-4.8, 9.0))):
        y = 0.0 + (0.36 if i == 1 else 0)
        sc.cylx(0.4 + y, z, 0.4, x - 0.2, x + 0.2, solid((0.08, 0.08, 0.1)))
        sc.cylx(0.4 + y, z, 0.2, x - 0.22, x + 0.22, solid((0.7, 0.72, 0.78), spec=0.9))
    # عربية على ونش
    sc.box((-1.6, 0.0, 6.0), (-1.3, 1.9, 6.3), solid((0.9, 0.7, 0.1)))
    sc.box((1.3, 0.0, 6.0), (1.6, 1.9, 6.3), solid((0.9, 0.7, 0.1)))
    car3d(sc, 0, 7.4, (0.2, 0.4, 0.8), 3.6, 1.7)
    sc.cylz(-6.9, 0.5, 0.0001, 0, 0, solid((0, 0, 0))) if False else None
    sc.box((6.0, 0, 3.0), (7.4, 1.2, 4.2), solid((0.85, 0.25, 0.2), spec=0.6))
    sc.box((6.0, 1.2, 3.0), (7.4, 1.3, 4.2), solid((0.9, 0.9, 0.92)))


# ----------------------------------------------------------------- خارجي
@sc3("bg3d_street_day")
def _(sc):
    cam(sc, 44)
    outdoor(sc, (-0.5, 0.45, 0.75))
    sc.box((-80, -1, -8), (80, 0, 60), solid((0.36, 0.37, 0.42), spec=0.2))
    # رصيف
    sc.box((-80, 0, 6.5), (80, 0.25, 9), solid((0.72, 0.72, 0.74)))
    sc.box((-80, -1, -8), (80, 0.0, -6.2), solid((0.3, 0.31, 0.36)))
    for x in np.arange(-30, 30, 4.5):
        sc.box((x, 0.005, 2.2), (x + 2.2, 0.02, 2.4), solid((0.95, 0.85, 0.3)))
    city_block(sc, 9.0, seed=3)
    for x in (-11, -3.5, 5, 12):
        tree3d(sc, x, 7.6, 3.2, 1.2)
    for x in (-7, 1, 9):
        sc.cyl(x, 6.8, 0.07, 0, 3.8, solid((0.2, 0.2, 0.24)))
        sc.box((x - 0.6, 3.75, 6.7), (x + 0.1, 3.85, 6.9), solid((0.2, 0.2, 0.24)))
        sc.sphere((x - 0.5, 3.7, 6.8), 0.15, solid((1, 0.95, 0.8), emis=2))
    car3d(sc, 9.0, 4.4, (0.85, 0.15, 0.15))
    car3d(sc, -11, 4.6, (0.2, 0.45, 0.85))
    sc.fog_density = 0.004


@sc3("bg3d_street_night")
def _(sc):
    cam(sc, 44)
    sc.sky_top, sc.sky_bot = V(0.03, 0.04, 0.16), V(0.2, 0.18, 0.4)
    def fn(D, col):
        rng = np.sin(D[:, 0] * 300) * np.sin(D[:, 1] * 280 + D[:, 2] * 90)
        st = (rng > 0.985).astype(F) * np.clip(D[:, 1] * 3, 0, 1)
        sd = np.array([0.5, 0.45, 0.75], F); sd /= np.linalg.norm(sd)
        g = np.clip(np.sum(D * sd, axis=1), 0, 1)
        return col + st[:, None] * 0.9 + ((g > 0.9975) * 4.0 + (g ** 30) * 0.4)[:, None] * np.array([0.9, 0.95, 1.0], F)
    sc.sky_fn = fn
    sc.set_key((30, 40, 50), color=(0.6, 0.7, 1.0), power=0.9, size=3, samples=4)
    sc.ambient_up, sc.ambient_dn = V(0.16, 0.18, 0.4), V(0.08, 0.07, 0.12)
    sc.fog_col, sc.fog_density = (0.1, 0.1, 0.25), 0.006
    sc.box((-80, -1, -8), (80, 0, 60), solid((0.2, 0.21, 0.27), refl=0.12, spec=0.6))
    sc.box((-80, 0, 6.5), (80, 0.25, 9), solid((0.3, 0.3, 0.36)))
    for x in np.arange(-30, 30, 4.5):
        sc.box((x, 0.005, 2.2), (x + 2.2, 0.02, 2.4), solid((0.9, 0.8, 0.3)))
    city_block(sc, 9.0, seed=8, night=True)
    for x in (-9, -1.5, 6, 13):
        sc.cyl(x, 6.8, 0.07, 0, 3.8, solid((0.12, 0.12, 0.15)))
        sc.box((x - 0.7, 3.75, 6.7), (x + 0.1, 3.85, 6.9), solid((0.12, 0.12, 0.15)))
        sc.sphere((x - 0.6, 3.68, 6.8), 0.2, solid((1, 0.85, 0.5), emis=3.5))
        sc.point((x - 0.6, 3.4, 6.0), (1, 0.8, 0.45), 2.0)
    car3d(sc, 10, 4.4, (0.8, 0.7, 0.1))
    sc.bloom = 0.6
    sc.exposure = 1.1


@sc3("bg3d_pyramids")
def _(sc):
    cam(sc, 44)
    sd = sky_clouds(sc, (-0.55, 0.28, 0.8), 0.5)
    sc.sky_top, sc.sky_bot = V(0.3, 0.55, 0.92), V(1.0, 0.82, 0.62)
    sc.set_key(tuple(sd * 60), color=(1, 0.88, 0.7), power=3.2, size=3, samples=6)
    sc.ambient_up, sc.ambient_dn = V(0.6, 0.62, 0.8), V(0.45, 0.32, 0.2)
    sc.fog_col, sc.fog_density = (1.0, 0.86, 0.68), 0.005
    sand = noisy((0.88, 0.68, 0.4), (0.96, 0.78, 0.5), 1.4, spec=0.05)
    sc.box((-120, -1, -8), (120, 0, 150), sand)
    for (x, z, r, h) in ((-30, 14, 22, 2.0), (26, 16, 26, 2.4)):
        sc.sphere((x, -r + h, z), r, sand)
    stone = noisy((0.85, 0.65, 0.38), (0.78, 0.58, 0.32), 0.5, spec=0.05)
    sc.add(pyramid(9, 48, 18, 16, stone))
    sc.add(pyramid(-14, 38, 11, 10, stone))
    sc.add(pyramid(-32, 32, 6, 5.5, stone))
    for x, z, s in ((-9, 4, 1.0), (10, 6, 1.3)):
        sc.cyl(x, z, 0.16 * s, 0, 4.2 * s, solid((0.5, 0.36, 0.22)))
        for a in range(7):
            ang = a * math.pi * 2 / 7
            for k in range(3):
                sc.sphere((x + math.cos(ang) * (0.5 + k * 0.5) * s, 4.2 * s - 0.1 * k * s + 0.2, z + math.sin(ang) * (0.5 + k * 0.5) * s), 0.32 * s, solid((0.22, 0.55, 0.28)))
    sc.exposure = 1.05


# ================================================================ مشاهد إضافية
@sc3("bg3d_park")
def _(sc):
    cam(sc, 44)
    outdoor(sc, (0.5, 0.5, 0.7))
    grass(sc)
    sc.box((-1.6, 0.01, -8), (1.6, 0.03, 40), solid((0.85, 0.75, 0.55), spec=0.05))
    for (x, z, h, r) in ((-9, 6, 4.5, 1.8), (9, 8, 5, 2.0), (-14, 14, 5, 2.2), (14, 16, 4.5, 1.9), (-5, 22, 5.5, 2.4), (6, 26, 5, 2.2)):
        tree3d(sc, x, z, h, r)
    for x in (-6, 5):
        for z in (3, 11):
            bush_c = (0.18, 0.5, 0.22)
            sc.sphere((x, 0.5, z), 0.7, solid(bush_c))
            sc.sphere((x + 0.7, 0.4, z + 0.2), 0.55, solid(bush_c))
    # بنش
    wood = solid((0.55, 0.36, 0.2), spec=0.3)
    for z in (6.5,):
        sc.box((-5.0, 0.45, z), (-2.6, 0.55, z + 0.6), wood)
        sc.box((-5.0, 0.55, z + 0.5), (-2.6, 1.05, z + 0.6), wood)
        for x in (-4.8, -2.8):
            sc.box((x, 0, z + 0.05), (x + 0.08, 0.45, z + 0.5), solid((0.2, 0.2, 0.24)))
    # بحيرة
    sc.box((8, 0.01, 12), (30, 0.03, 40), solid((0.25, 0.55, 0.85), refl=0.5, spec=0.9))
    # سور + جبال بعيدة
    for (x, h, w) in ((-40, 18, 26), (-10, 24, 30), (25, 20, 28)):
        sc.add(pyramid(x, 90, w, h, solid((0.5, 0.6, 0.75))))
    sc.fog_density = 0.008


@sc3("bg3d_construction_site")
def _(sc):
    cam(sc, 44)
    outdoor(sc, (-0.4, 0.5, 0.7))
    sc.box((-80, -1, -8), (80, 0, 60), noisy((0.72, 0.58, 0.38), (0.8, 0.66, 0.44), 1.2, spec=0.05))
    conc = solid((0.72, 0.72, 0.74), spec=0.1)
    # هيكل مبنى خرسانة
    for fl in range(4):
        y = fl * 2.8
        sc.box((-5, y + 2.5, 20), (7, y + 2.8, 29), conc)
        for x in (-5, -1, 3, 6.7):
            for z in (20, 28.7):
                sc.box((x, y, z), (x + 0.3, y + 2.5, z + 0.3), conc)
    sc.box((-5, 0, 20), (7, 0.2, 29), conc)
    # كرين
    ye = solid((0.97, 0.75, 0.1), spec=0.4)
    sc.box((-10.5, 0, 24), (-9.9, 22, 24.6), ye)
    sc.box((-18, 22, 24.1), (6, 22.5, 24.5), ye)
    sc.box((-10.6, 22.5, 23.9), (-9.8, 24.5, 24.7), ye)
    sc.box((-13, 20.6, 23.8), (-10.8, 22, 24.8), solid((0.3, 0.33, 0.4)))
    sc.cyl(-2, 24.3, 0.03, 12, 22, solid((0.15, 0.15, 0.18)))
    sc.box((-2.6, 11.5, 23.8), (-1.4, 12.0, 24.8), solid((0.85, 0.15, 0.12)))
    # حاويات
    for i, (x, z, c) in enumerate(((7, 5, (0.8, 0.2, 0.15)), (7, 9, (0.2, 0.45, 0.8)), (-12, 6, (0.2, 0.6, 0.35)))):
        sc.box((x, 0, z), (x + 5, 2.6, z + 2.4), solid(c, spec=0.3))
        for k in range(1, 12):
            sc.box((x + k * 0.4, 0.1, z - 0.04), (x + k * 0.4 + 0.08, 2.5, z), solid(tuple(v * 0.8 for v in c)))
    # أقماع وحواجز
    for x in (-5, -2.5, 2.5, 5):
        sc.add(pyramid(x, 4.2, 0.35, 0.8, solid((0.98, 0.45, 0.1))))
        sc.box((x - 0.4, 0, 3.8), (x + 0.4, 0.06, 4.6), solid((0.95, 0.95, 0.95)))
    for k in range(0, 3):
        sc.box((-9 + k * 1.0, 0, 9), (-8.2 + k * 1.0, 0.5, 9.6), solid((0.97, 0.85, 0.2)))
    sc.exposure = 0.95


@sc3("bg3d_airport")
def _(sc):
    cam(sc)
    sc.set_key((-5, 3.9, 3), power=2.4, size=1.5)
    room(sc, w=9, floor=tiles((0.86, 0.87, 0.9), (0.72, 0.75, 0.82), 1.2, refl=0.14, spec=0.5), wall=solid((0.9, 0.92, 0.96)),
         back=solid((0.55, 0.78, 0.98), emis=1.5), ceil=solid((0.9, 0.92, 0.96)), z1=11.0, h=5.0)
    for x in (-6, -2, 2, 6):
        ceiling_light(sc, x, 3.5, 1.8, 0.5, h=5.0)
        ceiling_light(sc, x, 7.5, 1.8, 0.5, h=5.0)
    # الزجاج الكبير: اطار
    for x in np.arange(-9, 9.1, 3):
        sc.box((x - 0.1, 0, 10.7), (x + 0.1, 5.0, 10.95), solid((0.35, 0.4, 0.5), spec=0.5))
    sc.box((-9, 3.2, 10.7), (9, 3.35, 10.95), solid((0.35, 0.4, 0.5)))
    # طيارة برا (z=11+)
    wh = solid((0.97, 0.97, 0.99), spec=0.7)
    sc.box((-7, 0, 11.1), (9, 2.0, 12.5), solid((0.55, 0.58, 0.6)))  # أرض المطار
    sc.cylx(2.2, 16, 1.5, -6, 8, wh)
    sc.sphere((8, 2.2, 16), 1.5, wh)
    sc.sphere((-6, 2.2, 16), 1.5, wh)
    sc.box((-6.2, 2.2, 16), (-4.0, 6.0, 16.3), solid((0.2, 0.45, 0.85)))
    sc.box((-1, 1.8, 11.8), (3, 2.0, 22), wh)
    sc.cylx(2.6, 16.0, 0.12, -6, 8, solid((0.2, 0.45, 0.85)))
    for x in np.arange(-4, 7, 0.8):
        sc.sphere((x, 2.7, 14.55), 0.18, solid((0.2, 0.3, 0.45), emis=0.4))
    # كراسي صالة
    for x0 in (-7, -1.5, 4):
        for k in range(4):
            xx = x0 + k * 0.9
            sc.box((xx, 0.4, 7.0), (xx + 0.8, 0.5, 7.7), solid((0.2, 0.35, 0.7)))
            sc.box((xx, 0.5, 7.55), (xx + 0.8, 1.0, 7.7), solid((0.2, 0.35, 0.7)))
    # كاونتر
    sc.box((-8.5, 0, 4.0), (-4.5, 1.2, 5.2), solid((0.2, 0.4, 0.75), spec=0.4))
    sc.box((-8.7, 1.2, 3.8), (-4.3, 1.3, 5.4), solid((0.95, 0.95, 0.97), spec=0.8))
    monitor3d(sc, -6.5, 1.3, 4.6)
    sc.box((-9, 4.2, 10.6), (9, 4.9, 10.7), solid((0.1, 0.13, 0.2)))
    for k in range(6):
        sc.box((-8 + k * 3, 4.35, 10.55), (-6.2 + k * 3, 4.5, 10.6), solid((0.95, 0.8, 0.2), emis=1.5))


@sc3("bg3d_laboratory")
def _(sc):
    cam(sc)
    sc.set_key((5, 3.9, 3), power=2.3, size=1.4)
    room(sc, floor=tiles((0.82, 0.88, 0.9), (0.7, 0.8, 0.84), 0.9, refl=0.14, spec=0.5), wall=solid((0.88, 0.95, 0.95)),
         back=solid((0.82, 0.92, 0.94)), z1=10.5, base=solid((0.3, 0.65, 0.7)))
    for x in (-4.5, 0, 4.5):
        ceiling_light(sc, x, 3.5)
        ceiling_light(sc, x, 7.5)
    steel = solid((0.8, 0.83, 0.87), spec=0.7, gloss=60)
    # ترابيزتين معمل
    for x in (-5.0, 4.8):
        sc.box((x - 1.9, 0, 6.0), (x + 1.9, 0.95, 7.4), solid((0.25, 0.3, 0.4)))
        sc.box((x - 2.0, 0.95, 5.9), (x + 2.0, 1.05, 7.5), solid((0.1, 0.13, 0.16), spec=0.9, gloss=80))
        cols = [(0.2, 0.85, 0.5), (0.95, 0.4, 0.6), (0.35, 0.6, 1.0), (1.0, 0.8, 0.2)]
        for i in range(4):
            xx = x - 1.4 + i * 0.9
            c = cols[i]
            sc.sphere((xx, 1.35, 6.7), 0.3, solid(c, spec=0.9, gloss=90, emis=0.2))
            sc.cyl(xx, 6.7, 0.1, 1.6, 2.0, solid((0.85, 0.93, 0.97), spec=0.9))
        sc.cyl(x, 6.4, 0.18, 1.05, 1.9, solid((0.9, 0.95, 0.98), spec=0.9))
    # رف + دوارق
    sc.box((-7.5, 2.4, 10.2), (-1.5, 2.5, 10.8), steel)
    sc.box((-7.5, 3.3, 10.2), (-1.5, 3.4, 10.8), steel)
    for i in range(8):
        sc.cyl(-7.2 + i * 0.7, 10.5, 0.2, 2.5, 3.1, solid(((i * 0.37) % 1, 0.5 + (i * 0.13) % 0.4, 0.8 - (i * 0.11) % 0.4), spec=0.9, emis=0.15))
        sc.cyl(-7.2 + i * 0.7, 10.5, 0.2, 3.4, 3.9, solid((0.9, 0.6 - (i % 3) * 0.15, 0.3 + (i % 4) * 0.15), spec=0.9, emis=0.15))
    # شاشة كبيرة
    sc.box((1.0, 1.4, 10.35), (7.0, 3.9, 10.5), solid((0.1, 0.12, 0.15)))
    sc.box((1.15, 1.55, 10.3), (6.85, 3.75, 10.35), solid((0.12, 0.45, 0.4), emis=1.2))
    for i in range(10):
        sc.box((1.5 + i * 0.5, 1.8, 10.26), (1.75 + i * 0.5, 1.8 + 0.3 + (i * 7 % 5) * 0.3, 10.3), solid((0.4, 1.0, 0.7), emis=2))
    sc.box((-0.6, 0, 8.5), (0.6, 1.9, 9.4), solid((0.88, 0.9, 0.93), spec=0.5))


@sc3("bg3d_prison_cell")
def _(sc):
    cam(sc)
    sc.set_key((0, 3.8, 1), power=1.6, size=1.2)
    sc.ambient_up, sc.ambient_dn = V(0.3, 0.32, 0.4), V(0.12, 0.12, 0.15)
    brick = tiles((0.55, 0.56, 0.6), (0.5, 0.51, 0.56), 0.6, ax="xy", grout=0.05, spec=0.05)
    room(sc, floor=solid((0.32, 0.33, 0.38), refl=0.08, spec=0.3), wall=brick, back=brick, ceil=solid((0.4, 0.4, 0.45)), z1=10.0,
         base=solid((0.22, 0.22, 0.26)))
    sc.box((2.0, 2.4, 9.9), (5.0, 3.5, 10.05), solid((0.1, 0.1, 0.14)))
    sc.box((2.1, 2.5, 9.85), (4.9, 3.4, 9.9), solid((0.6, 0.78, 0.98), emis=1.8))
    for x in (2.8, 3.5, 4.2):
        sc.cyl(x, 9.8, 0.04, 2.4, 3.5, solid((0.12, 0.12, 0.15)))
    sc.point((3.5, 3.0, 8.5), (0.8, 0.9, 1.0), 1.4)
    # سرير
    sc.box((-6.5, 1.5, 7.0), (-3.5, 1.65, 9.6), solid((0.4, 0.42, 0.5)))
    sc.box((-6.5, 0.6, 7.0), (-3.5, 0.75, 9.6), solid((0.4, 0.42, 0.5)))
    sc.box((-6.4, 0.75, 7.1), (-3.6, 0.9, 9.5), solid((0.55, 0.6, 0.7)))
    sc.box((-6.4, 1.65, 7.1), (-3.6, 1.8, 9.5), solid((0.55, 0.6, 0.7)))
    for x in (-6.5, -3.6):
        for z in (7.0, 9.5):
            sc.box((x, 0, z), (x + 0.1, 2.4, z + 0.1), solid((0.35, 0.36, 0.44)))
    # القضبان (قدام الكاميرا؟ لا، في الوسط بعيد)
    for x in np.arange(-8, 8.1, 0.55):
        sc.cyl(x, 11.0 - 3.0, 0.05, 0, 4.4, solid((0.14, 0.15, 0.18), spec=0.7, gloss=60)) if False else None
    sc.exposure = 0.95


@sc3("bg3d_restaurant_kitchen")
def _(sc):
    cam(sc)
    sc.set_key((5, 3.9, 3), power=2.3, size=1.4)
    tile = tiles((0.95, 0.96, 0.97), (0.9, 0.92, 0.94), 0.5, ax="xy", grout=0.03, spec=0.5)
    room(sc, floor=tiles((0.55, 0.58, 0.64), (0.48, 0.5, 0.56), 0.8, refl=0.1, spec=0.4), wall=tile, back=tile, z1=10.5,
         base=solid((0.6, 0.62, 0.68)))
    for x in (-4.5, 0, 4.5):
        ceiling_light(sc, x, 4)
        ceiling_light(sc, x, 8)
    steel = solid((0.78, 0.8, 0.85), spec=0.8, gloss=70, refl=0.05)
    # كاونتر طويل + بوتاجاز
    sc.box((-7.5, 0, 8.8), (0.5, 1.0, 10.2), steel)
    sc.box((-7.6, 1.0, 8.7), (0.6, 1.08, 10.3), solid((0.88, 0.9, 0.93), spec=0.9, gloss=90))
    for x in (-6.2, -4.4, -2.6):
        sc.cyl(x, 9.5, 0.4, 1.08, 1.12, solid((0.1, 0.1, 0.12)))
    sc.cyl(-6.2, 9.5, 0.3, 1.12, 1.55, solid((0.75, 0.2, 0.15), spec=0.8))
    sc.cyl(-4.4, 9.5, 0.28, 1.12, 1.5, steel)
    sc.box((-4.7, 1.2, 9.1), (-4.1, 1.28, 9.2), solid((0.1, 0.1, 0.1)))
    # شفاط
    sc.box((-7.0, 3.0, 8.6), (0.0, 3.6, 10.4), steel)
    sc.box((-6.0, 3.6, 9.2), (-1.0, 4.4, 10.0), steel)
    # ترابيزة تحضير
    sc.box((2.5, 0, 6.0), (7.0, 1.0, 7.4), steel)
    sc.box((2.4, 1.0, 5.9), (7.1, 1.08, 7.5), solid((0.88, 0.9, 0.93), spec=0.9))
    sc.cyl(4.0, 6.7, 0.35, 1.08, 1.5, solid((0.7, 0.25, 0.15)))
    sc.sphere((5.4, 1.3, 6.5), 0.22, solid((0.9, 0.2, 0.15)))
    sc.sphere((5.9, 1.28, 6.8), 0.2, solid((0.95, 0.75, 0.15)))
    sc.sphere((6.3, 1.3, 6.4), 0.22, solid((0.3, 0.7, 0.25)))
    # علّاقة أدوات
    sc.cylx(3.5, 10.0, 0.04, 1.5, 7.5, steel)
    for i in range(6):
        x = 2.0 + i * 0.9
        sc.cyl(x, 10.0, 0.04, 2.7, 3.5, steel)
        sc.cyl(x, 10.0, 0.25 if i % 2 == 0 else 0.1, 2.3, 2.7, steel)
    sc.box((0.8, 0, 9.5), (2.0, 2.0, 10.3), steel)
    sc.box((0.9, 0.3, 9.45), (1.9, 1.9, 9.5), solid((0.6, 0.8, 0.9), spec=0.9))


@sc3("bg3d_pharmacy")
def _(sc):
    cam(sc)
    sc.set_key((-5, 3.9, 3), power=2.3, size=1.4)
    room(sc, floor=tiles((0.9, 0.96, 0.92), (0.8, 0.9, 0.84), 1.0, refl=0.12, spec=0.5), wall=solid((0.85, 0.96, 0.9)),
         back=solid((0.8, 0.94, 0.88)), z1=10.5, base=solid((0.3, 0.7, 0.5)))
    for x in (-4.5, 0, 4.5):
        ceiling_light(sc, x, 4)
        ceiling_light(sc, x, 8)
    cols = [(0.9, 0.3, 0.3), (0.3, 0.6, 0.95), (0.98, 0.8, 0.25), (0.35, 0.75, 0.45), (0.7, 0.45, 0.85), (0.98, 0.6, 0.25)]
    rnd = np.random.default_rng(2)
    for (x0, x1) in ((-7.6, -1.0), (1.0, 7.6)):
        sc.box((x0, 0, 10.0), (x1, 4.0, 10.5), solid((0.92, 0.94, 0.96), spec=0.4))
        for r in range(5):
            y = 0.6 + r * 0.7
            sc.box((x0, y, 9.6), (x1, y + 0.05, 10.0), solid((0.7, 0.74, 0.8)))
            x = x0 + 0.1
            while x < x1 - 0.4:
                w = float(rnd.uniform(0.25, 0.5)); h = float(rnd.uniform(0.3, 0.58))
                sc.box((x, y + 0.05, 9.7), (x + w, y + 0.05 + h, 9.95), solid(cols[int(rnd.integers(0, 6))], spec=0.4))
                x += w + 0.04
    # لافتة + صليب
    sc.box((-1.7, 4.0, 10.1), (1.7, 4.35, 10.4), solid((0.2, 0.65, 0.4), emis=0.6))
    sc.box((-0.08, 3.85, 10.05), (0.08, 4.5, 10.1), solid((1, 1, 1), emis=1.2)) if False else None
    # كاونتر
    sc.box((-4.0, 0, 5.8), (4.0, 1.15, 7.0), solid((0.25, 0.65, 0.45), spec=0.4))
    sc.box((-4.2, 1.15, 5.6), (4.2, 1.27, 7.2), solid((0.96, 0.97, 0.98), spec=0.9, gloss=80))
    monitor3d(sc, 2.0, 1.27, 6.5)
    sc.sphere((-2.0, 1.55, 6.4), 0.28, solid((0.9, 0.25, 0.25), spec=0.8))
    sc.cyl(-0.6, 6.4, 0.2, 1.27, 1.7, solid((0.95, 0.95, 0.98), spec=0.9))


@sc3("bg3d_living_room")
def _(sc):
    cam(sc)
    sc.set_key((5, 3.9, 3), power=2.4, size=1.5, color=(1, 0.93, 0.8))
    room(sc, floor=planks((0.62, 0.42, 0.26), (0.72, 0.5, 0.32), 0.28, 1.5, refl=0.08, spec=0.4), wall=solid((0.97, 0.86, 0.72)),
         back=solid((0.96, 0.84, 0.7)), ceil=solid((0.97, 0.96, 0.94)), z1=10.5, base=solid((0.97, 0.96, 0.94)))
    ceiling_light(sc, 0, 5, 1.0, 1.0, power=1.2, col=(1, 0.9, 0.7))
    window3d(sc, -4.5, -1.5, 1.4, 3.5, 10.35, glow=1.8)
    sc.box((-5.3, 0.8, 10.2), (-4.4, 3.8, 10.3), solid((0.7, 0.25, 0.25)))
    sc.box((-1.6, 0.8, 10.2), (-0.7, 3.8, 10.3), solid((0.7, 0.25, 0.25)))
    # كنبة
    sofa = solid((0.25, 0.45, 0.7), spec=0.2)
    sc.box((-1.0, 0.0, 8.2), (4.6, 0.55, 9.6), sofa)
    sc.box((-1.0, 0.55, 9.2), (4.6, 1.4, 9.6), sofa)
    sc.box((-1.2, 0.0, 8.2), (-0.8, 0.95, 9.6), sofa)
    sc.box((4.4, 0.0, 8.2), (4.8, 0.95, 9.6), sofa)
    for x, c in ((0.2, (0.9, 0.7, 0.2)), (3.3, (0.85, 0.35, 0.3))):
        sc.sphere((x, 0.9, 8.9), 0.32, solid(c))
    # تلفزيون
    sc.box((-7.5, 0, 6.5), (-5.0, 0.7, 8.8), solid((0.45, 0.3, 0.18), spec=0.4))
    sc.box((-7.3, 0.7, 7.0), (-7.1, 2.1, 8.3), solid((0.05, 0.06, 0.08)))
    sc.box((-7.28, 0.8, 7.1), (-7.25, 2.0, 8.2), solid((0.3, 0.5, 0.9), emis=1.2)) if False else None
    # سجادة + ترابيزة
    sc.box((-3.0, 0.005, 3.5), (3.5, 0.03, 7.2), solid((0.8, 0.3, 0.25)))
    sc.box((-1.2, 0.0, 5.0), (1.8, 0.45, 6.2), solid((0.55, 0.36, 0.2), spec=0.5))
    plant3d(sc, 6.8, 8.0, 1.5)
    framed(sc, 2.5, 4.5, 2.0, 3.4, 10.4, solid((0.5, 0.75, 0.95)))


@sc3("bg3d_farm")
def _(sc):
    cam(sc, 44)
    outdoor(sc, (0.5, 0.5, 0.7))
    sc.box((-120, -1, -8), (120, 0, 150), noisy((0.3, 0.62, 0.25), (0.45, 0.74, 0.3), 1.0, spec=0.05))
    # حقول
    for i, c in enumerate(((0.88, 0.7, 0.2), (0.35, 0.65, 0.2))):
        for r in range(6):
            z = 4 + r * 2.2
            sc.box((-26 + i * 28, 0.0, z), (-3 + i * 28, 0.5 + 0.2 * (r % 2), z + 1.2), solid(c) if i else noisy((0.9, 0.72, 0.22), (0.95, 0.8, 0.3), 0.3))
    # مخزن
    sc.box((-7, 0, 26), (4, 4, 36), solid((0.8, 0.15, 0.12)))
    sc.add(wedge_roof(-7.4, 4.4, 25.6, 36.4, 4.0, 6.5, solid((0.45, 0.2, 0.15))))
    sc.box((-3.5, 0, 25.9), (0.5, 3.0, 26.0), solid((0.95, 0.95, 0.95)))
    for x in (-16, 12, 20):
        tree3d(sc, x, 22, 5, 2.2)
    sc.cyl(10, 30, 2.0, 0, 9, solid((0.75, 0.78, 0.8), spec=0.4))
    sc.sphere((10, 9, 30), 2.0, solid((0.85, 0.2, 0.15)))
    sc.fog_density = 0.01

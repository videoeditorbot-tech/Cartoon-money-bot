"""مشاهد 3D (Ray Tracing) لخلفيات المهن. الكاميرا ثابتة بحيث الشخصيات (ارضها y≈800px) تقف عند z≈-1."""
import math
from rt3d import *

REG = {}


def scene3d(name):
    def deco(fn):
        REG[name] = fn
        return fn
    return deco


def cam(sc, fov=42):
    sc.cam_pos = V(0, 2.2, -6)
    sc.cam_target = V(0, 1.0, 4)
    sc.fov = fov
    sc.focus = 11.0


def room(sc, w=8.0, z1=11.0, h=4.4, floor=None, wall=None, back=None, ceil=None, z0=-8.0, base=None):
    sc.box((-w - 1, -1, z0), (w + 1, 0, z1 + 1), floor or solid((0.8, 0.8, 0.8), refl=0.12))
    sc.box((-w - 1, h, z0), (w + 1, h + 1, z1 + 1), ceil or solid((0.95, 0.95, 0.95)))
    sc.box((-w - 1, 0, z1), (w + 1, h, z1 + 1), back or wall)
    sc.box((-w - 1, 0, z0), (-w, h, z1), wall)
    sc.box((w, 0, z0), (w + 1, h, z1), wall)
    if base is not None:
        sc.box((-w, 0, z1 - 0.12), (w, 0.35, z1), base)
        sc.box((-w + 0.0, 0, z0), (-w + 0.12, 0.35, z1), base)
        sc.box((w - 0.12, 0, z0), (w, 0.35, z1), base)


def ceiling_light(sc, x, z, w=1.6, d=0.6, h=4.4, power=1.0, col=(1, 0.97, 0.88)):
    sc.box((x - w / 2, h - 0.08, z - d / 2), (x + w / 2, h, z + d / 2), solid((1, 1, 0.95), emis=2.2))
    sc.point((x, h - 0.6, z), col, 1.1 * power)


def framed(sc, x0, x1, y0, y1, z, mat, frame=None, t=0.08):
    frame = frame or solid((0.35, 0.25, 0.18))
    sc.box((x0 - t, y0 - t, z - 0.05), (x1 + t, y1 + t, z), frame)
    sc.box((x0, y0, z - 0.09), (x1, y1, z - 0.04), mat)


def window3d(sc, x0, x1, y0, y1, z, sky=(0.55, 0.78, 0.98), frame=(0.95, 0.95, 0.95), glow=1.6):
    sc.box((x0 - 0.12, y0 - 0.12, z - 0.08), (x1 + 0.12, y1 + 0.12, z + 0.02), solid(frame))
    sc.box((x0, y0, z - 0.12), (x1, y1, z - 0.06), solid(sky, emis=glow))
    xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
    sc.box((xm - 0.04, y0, z - 0.14), (xm + 0.04, y1, z - 0.1), solid(frame))
    sc.box((x0, ym - 0.04, z - 0.14), (x1, ym + 0.04, z - 0.1), solid(frame))


def desk3d(sc, x, z, w=3.0, d=1.0, h=0.95, top=None, body=None):
    top = top or solid((0.85, 0.62, 0.4), spec=0.4, gloss=60)
    body = body or solid((0.55, 0.38, 0.25))
    sc.box((x - w / 2, h - 0.08, z - d / 2), (x + w / 2, h, z + d / 2), top)
    sc.box((x - w / 2 + 0.08, 0, z - d / 2 + 0.05), (x + w / 2 - 0.08, h - 0.08, z + d / 2 - 0.05), body)


def monitor3d(sc, x, y, z, w=0.7, h=0.45, screen=(0.35, 0.7, 0.95)):
    dark = solid((0.12, 0.13, 0.16))
    sc.box((x - w / 2, y + 0.12, z), (x + w / 2, y + 0.12 + h, z + 0.05), dark)
    sc.box((x - w / 2 + 0.03, y + 0.15, z - 0.01), (x + w / 2 - 0.03, y + 0.09 + h, z), solid(screen, emis=1.4))
    sc.box((x - 0.04, y, z + 0.01), (x + 0.04, y + 0.12, z + 0.05), dark)
    sc.box((x - 0.18, y, z - 0.08), (x + 0.18, y + 0.02, z + 0.12), dark)


def flag3d(sc, x, z, cols, h=1.0, w=1.5, y=2.5):
    sc.cyl(x, z, 0.04, 0, y + h + 0.15, solid((0.8, 0.7, 0.4), spec=0.6))
    sc.sphere((x, y + h + 0.2, z), 0.08, solid((0.95, 0.8, 0.25), spec=0.8))
    b = h / len(cols)
    for i, c in enumerate(cols):
        sc.box((x, y + h - (i + 1) * b, z - 0.03), (x + w, y + h - i * b, z + 0.0), solid(c))


def chair3d(sc, x, z, col=(0.25, 0.35, 0.6), yaw=0):
    m = solid(col)
    sc.box((x - 0.28, 0.42, z - 0.28), (x + 0.28, 0.5, z + 0.28), m)
    sc.box((x - 0.28, 0.5, z + 0.22), (x + 0.28, 1.0, z + 0.3), m)
    for dx in (-0.24, 0.24):
        for dz in (-0.24, 0.24):
            sc.box((x + dx - 0.03, 0, z + dz - 0.03), (x + dx + 0.03, 0.42, z + dz + 0.03), solid((0.15, 0.15, 0.18)))


def plant3d(sc, x, z, s=1.0):
    sc.cyl(x, z, 0.3 * s, 0, 0.5 * s, solid((0.75, 0.38, 0.25)))
    for (dx, dy, dz, r) in ((0, 0.9, 0, 0.42), (-0.2, 0.7, 0.05, 0.32), (0.22, 0.75, -0.05, 0.3), (0.0, 1.2, 0.0, 0.28)):
        sc.sphere((x + dx * s, dy * s + 0.2, z + dz * s), r * s, solid((0.25, 0.62, 0.33)))


# ======================================================================
@scene3d("bg3d_police_station")
def _(sc):
    cam(sc)
    sc.set_key((-5, 3.9, 4), power=2.6, size=1.2)
    room(sc, floor=tiles((0.8, 0.82, 0.88), (0.6, 0.65, 0.76), 1.0, refl=0.14, spec=0.5),
         wall=solid((0.62, 0.74, 0.9)), back=solid((0.55, 0.68, 0.88)), ceil=solid((0.92, 0.93, 0.96)),
         base=solid((0.3, 0.4, 0.65)))
    for x in (-4.5, 0, 4.5):
        ceiling_light(sc, x, 3, 2.0, 0.7)
        ceiling_light(sc, x, 8)
    # شعار على الحيطة الخلفية
    sc.box((-1.4, 1.5, 10.78), (1.4, 4.0, 10.9), solid((0.14, 0.24, 0.5), spec=0.5))
    sc.sphere((0, 2.75, 10.7), 0.78, solid((0.97, 0.8, 0.22), spec=0.9, gloss=80))
    sc.sphere((0, 2.75, 10.5), 0.5, solid((0.14, 0.24, 0.5)))
    for a in range(5):
        ang = math.radians(90 + a * 72)
        sc.sphere((0.0 + 0.95 * math.cos(ang), 2.75 + 0.95 * math.sin(ang), 10.6), 0.17, solid((0.97, 0.8, 0.22), spec=0.9))
    flag3d(sc, -5.3, 10.2, ((0.8, 0.07, 0.15), (0.97, 0.97, 0.97), (0.08, 0.08, 0.08)))
    flag3d(sc, 4.9, 10.2, ((0.15, 0.25, 0.6), (0.97, 0.97, 0.97), (0.15, 0.25, 0.6)))
    # لوحة مطلوبين
    framed(sc, -7.4, -5.9, 1.6, 3.2, 10.85, solid((0.78, 0.58, 0.38)))
    for i, x in enumerate((-7.2, -6.7, -6.2)):
        sc.box((x, 1.9, 10.7), (x + 0.38, 2.6, 10.74), solid((0.97, 0.97, 0.94)))
        sc.sphere((x + 0.19, 2.35, 10.68), 0.1, solid((0.6, 0.6, 0.66)))
    # كاونتر استقبال
    sc.box((4.2, 0, 6.2), (7.8, 1.1, 8.0), solid((0.2, 0.32, 0.62), spec=0.4))
    sc.box((4.0, 1.1, 6.0), (8.0, 1.2, 8.2), solid((0.9, 0.9, 0.95), spec=0.8, gloss=80))
    monitor3d(sc, 5.5, 1.2, 7.0)
    sc.box((6.6, 1.2, 6.6), (7.1, 1.25, 7.3), solid((0.9, 0.3, 0.25)))
    # مكتب + كراسي
    desk3d(sc, -4.6, 7.0, 3.2, 1.3)
    monitor3d(sc, -4.6, 0.95, 7.2)
    chair3d(sc, -4.6, 5.6)
    chair3d(sc, -3.6, 8.6, (0.7, 0.3, 0.25))
    # بنش انتظار
    sc.box((-1.8, 0.45, 9.8), (1.8, 0.55, 10.7), solid((0.35, 0.3, 0.28)))
    sc.box((-1.8, 0.55, 10.5), (1.8, 1.1, 10.7), solid((0.35, 0.3, 0.28)))
    for x in (-1.6, 1.6):
        sc.box((x - 0.05, 0, 9.9), (x + 0.05, 0.45, 10.6), solid((0.2, 0.2, 0.22)))
    window3d(sc, 1.6, 3.8, 1.7, 3.5, 10.85, glow=1.4)
    plant3d(sc, -7.0, 8.5, 1.2)
    sc.exposure = 0.9

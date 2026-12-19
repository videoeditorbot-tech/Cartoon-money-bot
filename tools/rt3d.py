"""
محرك Ray Tracing صغير (numpy) لعمل خلفيات كرتون "ثلاثية الأبعاد": مجسمات، إضاءة، ظلال ناعمة،
انعكاس على الأرض، Ambient Occlusion، ضباب وعمق ميدان. مفيش أي مكتبة 3D خارجية (numpy + cv2 + Pillow).

الإحداثيات: x يمين، y فوق، z لقدّام (بعيد عن الكاميرا). الأرض y=0. الوحدة ~ متر.
"""
import math

import cv2
import numpy as np
from PIL import Image

F = np.float32


def V(*a):
    return np.array(a, dtype=F)


def hexc(h):
    h = h.lstrip("#")
    return V(*[int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)])


def srgb2lin(c):
    return np.power(np.asarray(c, dtype=F), 2.2)


# ----------------------------------------------------------------- خامات
class Mat:
    def __init__(self, color=(0.8, 0.8, 0.8), fn=None, refl=0.0, emis=0.0, spec=0.25, gloss=40.0, rough=0.0):
        self.color = srgb2lin(color)
        self.fn = fn
        self.refl, self.emis, self.spec, self.gloss = refl, emis, spec, gloss

    def albedo(self, P, N):
        if self.fn is None:
            return np.broadcast_to(self.color, (P.shape[0], 3))
        return srgb2lin(self.fn(P, N))


def solid(c, **kw):
    return Mat(color=c, **kw)


def checker(c1, c2, size=1.0, **kw):
    c1, c2 = np.asarray(c1, F), np.asarray(c2, F)

    def fn(P, N):
        k = (np.floor(P[:, 0] / size) + np.floor(P[:, 2] / size)).astype(np.int64) & 1
        return np.where(k[:, None] == 0, c1, c2)
    return Mat(fn=fn, **kw)


def planks(c1, c2, width=0.35, length=1.6, **kw):
    c1, c2 = np.asarray(c1, F), np.asarray(c2, F)

    def fn(P, N):
        row = np.floor(P[:, 2] / width)
        off = (row % 2) * length * 0.5
        col = np.floor((P[:, 0] + off) / length)
        h = (np.sin(row * 12.9898 + col * 78.233) * 43758.5453) % 1.0
        base = c1 + (c2 - c1) * h[:, None].astype(F)
        gx = np.abs(((P[:, 2] / width) % 1.0) - 0.0)
        seam = (np.minimum(gx, 1 - gx) < 0.03)[:, None]
        return np.where(seam, base * 0.7, base)
    return Mat(fn=fn, **kw)


def tiles(c1, c2, size=0.6, grout=0.03, ax="xz", **kw):
    c1, c2 = np.asarray(c1, F), np.asarray(c2, F)
    gc = (c1 + c2) * 0.5 * 0.72
    i0, i1 = {"xz": (0, 2), "xy": (0, 1), "zy": (2, 1)}[ax]

    def fn(P, N):
        u, v = P[:, i0] / size, P[:, i1] / size
        k = (np.floor(u) + np.floor(v)).astype(np.int64) & 1
        base = np.where(k[:, None] == 0, c1, c2)
        fu, fv = u % 1.0, v % 1.0
        g = ((fu < grout) | (fv < grout))[:, None]
        return np.where(g, gc, base)
    return Mat(fn=fn, **kw)


def vstripes(c1, c2, size=0.5, axis=0, **kw):
    c1, c2 = np.asarray(c1, F), np.asarray(c2, F)

    def fn(P, N):
        k = np.floor(P[:, axis] / size).astype(np.int64) & 1
        return np.where(k[:, None] == 0, c1, c2)
    return Mat(fn=fn, **kw)


def gradient_y(c_bottom, c_top, y0, y1, **kw):
    cb, ct = np.asarray(c_bottom, F), np.asarray(c_top, F)

    def fn(P, N):
        t = np.clip((P[:, 1] - y0) / (y1 - y0), 0, 1)[:, None].astype(F)
        return cb + (ct - cb) * t
    return Mat(fn=fn, **kw)


def windows(wall, glass, cell=(1.2, 1.4), frac=(0.55, 0.6), lit=0.0, lit_col=(1.0, 0.86, 0.45), seed=0, axis="z", **kw):
    """واجهة مبنى بشبابيك (على وش z أو x)."""
    wall, glass, lit_col = np.asarray(wall, F), np.asarray(glass, F), np.asarray(lit_col, F)

    def fn(P, N):
        u = P[:, 0] if axis == "z" else P[:, 2]
        cu, cv = np.floor(u / cell[0]), np.floor(P[:, 1] / cell[1])
        fu, fv = (u / cell[0]) % 1.0, (P[:, 1] / cell[1]) % 1.0
        inside = (np.abs(fu - 0.5) < frac[0] / 2) & (np.abs(fv - 0.5) < frac[1] / 2) & (P[:, 1] > 0.9)
        h = (np.sin(cu * 12.9898 + cv * 78.233 + seed) * 43758.5453) % 1.0
        on = (h < lit)[:, None]
        g = np.where(on, lit_col, glass)
        return np.where(inside[:, None], g, wall)
    return Mat(fn=fn, **kw)


# ----------------------------------------------------------------- مجسمات
class Box:
    kind = "box"

    def __init__(self, mn, mx, mat):
        self.mn, self.mx, self.mat = V(*mn), V(*mx), mat

    def sdf(self, P):
        c = (self.mn + self.mx) / 2
        h = (self.mx - self.mn) / 2
        q = np.abs(P - c) - h
        return np.linalg.norm(np.maximum(q, 0), axis=1) + np.minimum(np.max(q, axis=1), 0)


class Sphere:
    kind = "sphere"

    def __init__(self, c, r, mat):
        self.c, self.r, self.mat = V(*c), F(r), mat

    def sdf(self, P):
        return np.linalg.norm(P - self.c, axis=1) - self.r


class Cyl:
    """أسطوانة على محور y (افتراضي) أو x أو z.  c1,c2 = مركز المقطع، a0..a1 = المدى على المحور."""
    kind = "cyl"
    AX = {"y": (0, 2, 1), "x": (1, 2, 0), "z": (0, 1, 2)}   # (radial1, radial2, axial)

    def __init__(self, c1, c2, r, a0, a1, mat, axis="y"):
        self.c1, self.c2, self.r, self.a0, self.a1, self.mat, self.axis = F(c1), F(c2), F(r), F(a0), F(a1), mat, axis

    def sdf(self, P):
        i, j, k = self.AX[self.axis]
        dr = np.hypot(P[:, i] - self.c1, P[:, j] - self.c2) - self.r
        da = np.abs(P[:, k] - (self.a0 + self.a1) / 2) - (self.a1 - self.a0) / 2
        return np.hypot(np.maximum(dr, 0), np.maximum(da, 0)) + np.minimum(np.maximum(dr, da), 0)


class Poly:
    """مجسم محدّب = تقاطع نصف فراغات (n·p <= d). للأهرامات والأسقف."""
    kind = "poly"

    def __init__(self, planes, mat):
        self.planes = [(V(*n) / np.linalg.norm(n), F(d) / np.linalg.norm(n)) for n, d in planes]
        self.mat = mat

    def sdf(self, P):
        return np.max(np.stack([P @ n - d for n, d in self.planes]), axis=0)


def pyramid(cx, cz, half, h, mat, y0=0.0):
    s = math.hypot(half, h)
    planes = [((0, -1, 0), -y0)]
    for nx, nz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        n = (nx * h / s, half / s, nz * h / s)
        d = n[0] * (cx + nx * half) + n[1] * y0 + n[2] * (cz + nz * half)
        planes.append((n, d))
    return Poly(planes, mat)


def wedge_roof(x0, x1, z0, z1, y0, y1, mat):
    """سقف جملون (قمته على طول x)."""
    zm = (z0 + z1) / 2
    hz = (z1 - z0) / 2
    s = math.hypot(hz, y1 - y0)
    planes = [((0, -1, 0), -y0), ((1, 0, 0), x1), ((-1, 0, 0), -x0)]
    for sg in (1, -1):
        n = (0, hz / s, sg * (y1 - y0) / s)
        d = n[1] * y0 + n[2] * (zm + sg * hz)
        planes.append((n, d))
    return Poly(planes, mat)


# ----------------------------------------------------------------- المشهد
class Scene:
    def __init__(self):
        self.prims = []
        self.cam_pos = V(0, 1.8, -7)
        self.cam_target = V(0, 1.3, 4)
        self.fov = 42.0
        self.sky_top = V(0.35, 0.6, 0.95)
        self.sky_bot = V(0.8, 0.9, 1.0)
        self.sun_dir = None
        self.key = None            # (pos, color, size, samples)
        self.points = []           # (pos, color, power) إضاءة إضافية من غير ظل
        self.ambient_up = V(0.5, 0.55, 0.65)
        self.ambient_dn = V(0.25, 0.22, 0.2)
        self.fog_col = None
        self.fog_density = 0.0
        self.exposure = 0.88
        self.bloom = 0.25
        self.dof = 0.5
        self.focus = 9.0
        self.vignette = 0.28
        self.sat = 1.12
        self.sky_fn = None

    def add(self, p):
        self.prims.append(p)
        return p

    def box(self, mn, mx, mat):
        return self.add(Box(mn, mx, mat))

    def sphere(self, c, r, mat):
        return self.add(Sphere(c, r, mat))

    def cyl(self, cx, cz, r, y0, y1, mat):
        return self.add(Cyl(cx, cz, r, y0, y1, mat, "y"))

    def cylx(self, y, z, r, x0, x1, mat):
        return self.add(Cyl(y, z, r, x0, x1, mat, "x"))

    def cylz(self, x, y, r, z0, z1, mat):
        return self.add(Cyl(x, y, r, z0, z1, mat, "z"))

    def poly(self, planes, mat):
        return self.add(Poly(planes, mat))

    def set_key(self, pos, color=(1, 0.96, 0.88), power=2.4, size=1.5, samples=6):
        self.key = (V(*pos), srgb2lin(color) * power, size, samples)

    def point(self, pos, color=(1, 0.9, 0.7), power=1.0):
        self.points.append((V(*pos), srgb2lin(color) * power))

    # --- كاميرا
    def rays(self, W, H):
        fwd = self.cam_target - self.cam_pos
        fwd /= np.linalg.norm(fwd)
        right = np.cross(V(0, 1, 0), fwd)
        right /= np.linalg.norm(right)
        up = np.cross(fwd, right)
        th = math.tan(math.radians(self.fov) / 2)
        asp = W / H
        xs = (np.arange(W, dtype=F) + 0.5) / W * 2 - 1
        ys = 1 - (np.arange(H, dtype=F) + 0.5) / H * 2
        X, Y = np.meshgrid(xs * th * asp, ys * th)
        D = fwd[None, None, :] + X[..., None] * right + Y[..., None] * up
        D /= np.linalg.norm(D, axis=2, keepdims=True)
        return D.reshape(-1, 3).astype(F)

    def project(self, p):
        """نقطة 3D -> (x,y) بالبكسل على 1600x900 (لضبط مكان الشخصيات)."""
        fwd = self.cam_target - self.cam_pos
        fwd /= np.linalg.norm(fwd)
        right = np.cross(V(0, 1, 0), fwd)
        right /= np.linalg.norm(right)
        up = np.cross(fwd, right)
        d = V(*p) - self.cam_pos
        z = d @ fwd
        th = math.tan(math.radians(self.fov) / 2)
        x = (d @ right) / z / (th * 16 / 9)
        y = (d @ up) / z / th
        return (x + 1) / 2 * 1600, (1 - y) / 2 * 900


# ----------------------------------------------------------------- التقاطع
def _inv(d):
    s = np.where(np.abs(d) < 1e-8, 1e-8, d)
    return 1.0 / s


def intersect(prims, O, D, tmax=1e9, any_hit=False):
    """O: (3,) أو (n,3). يرجّع t, id, N (n,3)."""
    n = D.shape[0]
    Ox, Oy, Oz = (O[0], O[1], O[2]) if O.ndim == 1 else (O[:, 0], O[:, 1], O[:, 2])
    Dx, Dy, Dz = D[:, 0], D[:, 1], D[:, 2]
    t = np.full(n, tmax, F)
    pid = np.full(n, -1, np.int32)
    nx, ny, nz = np.zeros(n, F), np.zeros(n, F), np.zeros(n, F)
    ix, iy, iz = _inv(Dx), _inv(Dy), _inv(Dz)
    EPS = 1e-4
    for i, p in enumerate(prims):
        if p.kind == "box":
            t0x, t1x = (p.mn[0] - Ox) * ix, (p.mx[0] - Ox) * ix
            t0y, t1y = (p.mn[1] - Oy) * iy, (p.mx[1] - Oy) * iy
            t0z, t1z = (p.mn[2] - Oz) * iz, (p.mx[2] - Oz) * iz
            ax, bx = np.minimum(t0x, t1x), np.maximum(t0x, t1x)
            ay, by = np.minimum(t0y, t1y), np.maximum(t0y, t1y)
            az, bz = np.minimum(t0z, t1z), np.maximum(t0z, t1z)
            te = np.maximum(np.maximum(ax, ay), az)
            tx = np.minimum(np.minimum(bx, by), bz)
            hit = (tx > te) & (te > EPS) & (te < t)
            if not hit.any():
                continue
            t = np.where(hit, te, t)
            pid = np.where(hit, i, pid)
            if not any_hit:
                axm = (ax >= ay) & (ax >= az)
                aym = (~axm) & (ay >= az)
                azm = ~(axm | aym)
                nx = np.where(hit, np.where(axm, -np.sign(Dx), 0), nx)
                ny = np.where(hit, np.where(aym, -np.sign(Dy), 0), ny)
                nz = np.where(hit, np.where(azm, -np.sign(Dz), 0), nz)
        elif p.kind == "sphere":
            ocx, ocy, ocz = Ox - p.c[0], Oy - p.c[1], Oz - p.c[2]
            b = ocx * Dx + ocy * Dy + ocz * Dz
            c = ocx * ocx + ocy * ocy + ocz * ocz - p.r * p.r
            disc = b * b - c
            ok = disc > 0
            sq = np.sqrt(np.where(ok, disc, 0))
            ts = -b - sq
            hit = ok & (ts > EPS) & (ts < t)
            if not hit.any():
                continue
            t = np.where(hit, ts, t)
            pid = np.where(hit, i, pid)
            if not any_hit:
                hx, hy, hz = Ox + Dx * ts - p.c[0], Oy + Dy * ts - p.c[1], Oz + Dz * ts - p.c[2]
                nx = np.where(hit, hx / p.r, nx)
                ny = np.where(hit, hy / p.r, ny)
                nz = np.where(hit, hz / p.r, nz)
        elif p.kind == "cyl":
            comps_O, comps_D, comps_I = (Ox, Oy, Oz), (Dx, Dy, Dz), (ix, iy, iz)
            ia_, ib_, ic_ = Cyl.AX[p.axis]
            o1, o2, oa = comps_O[ia_] - p.c1, comps_O[ib_] - p.c2, comps_O[ic_]
            d1, d2, da = comps_D[ia_], comps_D[ib_], comps_D[ic_]
            ida = comps_I[ic_]
            a = d1 * d1 + d2 * d2
            b = o1 * d1 + o2 * d2
            c = o1 * o1 + o2 * o2 - p.r * p.r
            disc = b * b - a * c
            ok = (disc > 0) & (a > 1e-9)
            sq = np.sqrt(np.where(ok, disc, 0))
            iaa = 1.0 / np.where(a > 1e-9, a, 1.0)
            ts = (-b - sq) * iaa
            ya = oa + da * ts
            side = ok & (ts > EPS) & (ts < t) & (ya >= p.a0) & (ya <= p.a1)
            best_t = np.where(side, ts, t)
            n1 = np.where(side, (o1 + d1 * ts) / p.r, 0)
            n2 = np.where(side, (o2 + d2 * ts) / p.r, 0)
            na = np.zeros(n, F)
            hitany = side
            for ya0, sgn in ((p.a0, -1), (p.a1, 1)):
                tc = (ya0 - oa) * ida
                px, pz = o1 + d1 * tc, o2 + d2 * tc
                capok = (tc > EPS) & (tc < best_t) & (px * px + pz * pz <= p.r * p.r)
                best_t = np.where(capok, tc, best_t)
                n1 = np.where(capok, 0, n1)
                n2 = np.where(capok, 0, n2)
                na = np.where(capok, sgn, na)
                hitany = hitany | capok
            hit = hitany & (best_t < t)
            if not hit.any():
                continue
            t = np.where(hit, best_t, t)
            pid = np.where(hit, i, pid)
            if not any_hit:
                comp = [None, None, None]
                comp[ia_], comp[ib_], comp[ic_] = n1, n2, na
                nx, ny, nz = np.where(hit, comp[0], nx), np.where(hit, comp[1], ny), np.where(hit, comp[2], nz)
        elif p.kind == "poly":
            te = np.full(n, -1e9, F)
            tx = np.full(n, 1e9, F)
            ok = np.ones(n, bool)
            en, ey, ez = np.zeros(n, F), np.zeros(n, F), np.zeros(n, F)
            for (pn, pd) in p.planes:
                den = pn[0] * Dx + pn[1] * Dy + pn[2] * Dz
                num = pd - (pn[0] * Ox + pn[1] * Oy + pn[2] * Oz)
                dd = np.where(np.abs(den) < 1e-9, 1e-9, den)
                tt = num / dd
                enter = den < 0
                upd = enter & (tt > te)
                te = np.where(upd, tt, te)
                en, ey, ez = np.where(upd, pn[0], en), np.where(upd, pn[1], ey), np.where(upd, pn[2], ez)
                tx = np.where(~enter & (den > 1e-9), np.minimum(tx, tt), tx)
                ok &= ~((np.abs(den) < 1e-9) & (num < 0))
            hit = ok & (tx > te) & (te > EPS) & (te < t)
            if not hit.any():
                continue
            t = np.where(hit, te, t)
            pid = np.where(hit, i, pid)
            if not any_hit:
                nx, ny, nz = np.where(hit, en, nx), np.where(hit, ey, ny), np.where(hit, ez, nz)
    N = np.stack([nx, ny, nz], axis=1)
    return t, pid, N


def occluded(prims, P, L, dist):
    """True لو فيه حاجة بين P والضوء."""
    t, pid, _ = intersect(prims, P, L, tmax=1e9, any_hit=True)
    return (pid >= 0) & (t < dist)


def scene_sdf(prims, P):
    d = np.full(P.shape[0], 1e3, F)
    for p in prims:
        d = np.minimum(d, p.sdf(P))
    return d


# ----------------------------------------------------------------- التظليل
def sky_color(sc, D):
    t = np.clip(D[:, 1] * 1.4 + 0.1, 0, 1)[:, None]
    col = srgb2lin(sc.sky_bot) * (1 - t) + srgb2lin(sc.sky_top) * t
    if sc.sky_fn is not None:
        col = sc.sky_fn(D, col)
    return col.astype(F)


def shade(sc, P, N, mat_ids, mats, V_dir, depth_t, shadows=True, ao=True, rng=None):
    n = P.shape[0]
    alb = np.zeros((n, 3), F)
    emis = np.zeros(n, F)
    spec = np.zeros(n, F)
    gloss = np.zeros(n, F)
    refl = np.zeros(n, F)
    for mid in np.unique(mat_ids):
        m = mats[mid]
        sel = mat_ids == mid
        alb[sel] = m.albedo(P[sel], N[sel])
        emis[sel] = m.emis
        spec[sel] = m.spec
        gloss[sel] = m.gloss
        refl[sel] = m.refl
    # ambient (hemisphere) + AO
    up = (0.5 + 0.5 * N[:, 1])[:, None]
    amb = srgb2lin(sc.ambient_dn) * (1 - up) + srgb2lin(sc.ambient_up) * up
    if ao:
        occ = np.zeros(n, F)
        for h, w in ((0.12, 0.5), (0.4, 0.35), (1.0, 0.15)):
            d = scene_sdf(sc.prims, P + N * h)
            occ += w * np.clip((h - d) / h, 0, 1)
        aoK = np.clip(1 - occ * 1.15, 0.12, 1.0)[:, None]
    else:
        aoK = 1.0
    col = alb * amb * aoK
    # الضوء الرئيسي (ظل ناعم)
    if sc.key is not None:
        kp, kc, ksize, ks = sc.key
        acc = np.zeros(n, F)
        accs = np.zeros(n, F)
        ns = ks if shadows else 1
        rng = rng or np.random.default_rng(1)
        for s in range(ns):
            jit = (rng.random((n, 3), dtype=F) - 0.5) * 2 * ksize if shadows else 0
            Lv = kp + jit - P
            dist = np.linalg.norm(Lv, axis=1)
            L = Lv / dist[:, None]
            ndl = np.clip(np.sum(N * L, axis=1), 0, 1)
            vis = np.ones(n, F)
            if shadows:
                cand = ndl > 0
                idx = np.where(cand)[0]
                if idx.size:
                    occ_ = occluded(sc.prims, P[idx] + N[idx] * 2e-3, L[idx], dist[idx])
                    vis[idx] = np.where(occ_, 0.0, 1.0)
            acc += ndl * vis
            H = L - V_dir
            H /= np.linalg.norm(H, axis=1, keepdims=True) + 1e-6
            accs += vis * np.clip(np.sum(N * H, axis=1), 0, 1) ** gloss * (ndl > 0)
        acc /= ns
        accs /= ns
        col += alb * kc * acc[:, None] * (0.55 + 0.45 * aoK)
        col += kc * (accs * spec)[:, None] * 0.6
    # إضاءات إضافية (من غير ظل)
    for pp, pc in sc.points:
        Lv = pp - P
        dist = np.linalg.norm(Lv, axis=1)
        L = Lv / dist[:, None]
        ndl = np.clip(np.sum(N * L, axis=1), 0, 1)
        att = 1.0 / (1.0 + 0.08 * dist * dist)
        col += alb * pc * (ndl * att)[:, None] * aoK
    col += alb * emis[:, None] * 1.0
    # ضباب
    if sc.fog_col is not None and sc.fog_density > 0:
        f = 1 - np.exp(-depth_t * sc.fog_density)
        col = col * (1 - f[:, None]) + srgb2lin(sc.fog_col) * f[:, None]
    return col, refl


def trace_pixels(sc, O, D, mats, depth=1, shadows=True, rng=None):
    t, pid, N = intersect(sc.prims, O, D)
    n = D.shape[0]
    out = sky_color(sc, D)
    hit = pid >= 0
    zbuf = np.where(hit, t, 1e3).astype(F)
    if not hit.any():
        return out, zbuf
    idx = np.where(hit)[0]
    Oh = O if O.ndim == 1 else O[idx]
    P = (Oh + D[idx] * t[idx, None]).astype(F)
    Nn = N[idx]
    mat_ids = np.array([mats.index(sc.prims[k].mat) for k in range(len(sc.prims))])[pid[idx]]
    col, refl = shade(sc, P, Nn, mat_ids, mats, D[idx], t[idx], shadows=shadows and depth == 1, ao=(depth == 1), rng=rng)
    if depth > 0 and (refl > 0).any():
        ri = np.where(refl > 0)[0]
        Dr = D[idx][ri]
        Nr = Nn[ri]
        R = Dr - 2 * np.sum(Dr * Nr, axis=1, keepdims=True) * Nr
        rc, _ = trace_pixels(sc, P[ri] + Nr * 2e-3, R.astype(F), mats, depth=0, shadows=False, rng=rng)
        fres = (refl[ri] * 0.55 + (1 - refl[ri]) * (1 - np.clip(-np.sum(Dr * Nr, axis=1), 0, 1)) ** 5 * 0.25)[:, None]
        col[ri] = col[ri] * (1 - fres) + rc * fres
    out[idx] = col
    return out, zbuf


def render(sc, out_path=None, ss=1.5, W=1600, H=900, chunk_rows=120, seed=1, quiet=True):
    rw, rh = int(W * ss), int(H * ss)
    D = sc.rays(rw, rh)
    mats = []
    for p in sc.prims:
        if p.mat not in mats:
            mats.append(p.mat)
    img = np.zeros((rh * rw, 3), F)
    zb = np.zeros(rh * rw, F)
    rng = np.random.default_rng(seed)
    step = chunk_rows * rw
    for s in range(0, rh * rw, step):
        c, z = trace_pixels(sc, sc.cam_pos, D[s:s + step], mats, rng=rng)
        img[s:s + step] = c
        zb[s:s + step] = z
    img = img.reshape(rh, rw, 3)
    zb = zb.reshape(rh, rw)
    return post(sc, img, zb, W, H, out_path)


def post(sc, img, zb, W, H, out_path=None):
    img = img * sc.exposure
    # bloom على الأماكن الساطعة
    if sc.bloom > 0:
        br = np.clip(img - 1.0, 0, None)
        bl = cv2.GaussianBlur(br, (0, 0), sigmaX=img.shape[1] / 90)
        bl2 = cv2.GaussianBlur(br, (0, 0), sigmaX=img.shape[1] / 35)
        img = img + (bl * 0.8 + bl2 * 0.6) * sc.bloom
    # تونمابينج ناعم
    img = img / (1 + img * 0.18)
    img = np.clip(img, 0, None)
    img = 1 - np.exp(-img * 1.35)
    img = np.power(np.clip(img, 0, 1), 1 / 2.2)
    # عمق الميدان: غباش خفيف للبعيد
    if sc.dof > 0:
        zn = np.clip((zb - sc.focus) / (sc.focus * 1.4), 0, 1)
        zn = cv2.GaussianBlur(zn, (0, 0), 6)[..., None].astype(F)
        bl = cv2.GaussianBlur(img, (0, 0), sigmaX=img.shape[1] / 220)
        img = img * (1 - zn * sc.dof) + bl * zn * sc.dof
    # تشبّع + فينييت
    g = img.mean(axis=2, keepdims=True)
    img = np.clip(g + (img - g) * sc.sat, 0, 1)
    h, w = img.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(F)
    r = np.sqrt(((xx / w - 0.5) * 1.1) ** 2 + ((yy / h - 0.5) * 1.3) ** 2)
    img = img * (1 - sc.vignette * np.clip(r - 0.35, 0, 1) ** 1.6 * 2.2)[..., None]
    img = np.clip((img - 0.5) * 1.07 + 0.5, 0, 1)
    out = (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)
    out = cv2.bilateralFilter(out, 7, 16, 5)
    im = Image.fromarray(out).resize((W, H), Image.Resampling.LANCZOS)
    if out_path:
        im.save(out_path, "PNG", optimize=True)
    return im

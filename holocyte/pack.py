"""Offline packing into a capsule cell (Milestone 4, CPU version; standard library only).

Order: nucleoid DNA (confined worm-like chain) -> membrane proteins and lipoproteins on the
surface -> attachment-organelle proteins at the +X tip -> ribosomes -> cytoplasmic proteins,
largest first. Collision uses one effective sphere per molecule (volume-equivalent radius from
its shape's radius of gyration), held in a uniform spatial hash. Slow is fine; output is the
renderer-independent instance list.
"""
from __future__ import annotations

import math
import random
from collections import defaultdict
from itertools import product

Vec = tuple[float, float, float]


# ---------------------------------------------------------------- quaternions
def quat_random(rnd: random.Random) -> tuple[float, float, float, float]:
    u1, u2, u3 = rnd.random(), rnd.random(), rnd.random()
    a, b = math.sqrt(1 - u1), math.sqrt(u1)
    return (a * math.sin(2 * math.pi * u2), a * math.cos(2 * math.pi * u2),
            b * math.sin(2 * math.pi * u3), b * math.cos(2 * math.pi * u3))


def quat_mul(q, r):
    x1, y1, z1, w1 = q
    x2, y2, z2, w2 = r
    return (w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2)


def quat_z_to(n: Vec) -> tuple:
    """Rotation taking +Z onto unit vector n."""
    x, y, z = n
    if z < -0.999999:
        return (1.0, 0.0, 0.0, 0.0)
    w = 1.0 + z
    q = (-y, x, 0.0, w)
    l = math.sqrt(sum(c * c for c in q))
    return tuple(c / l for c in q)


def quat_about_z(a: float):
    return (0.0, 0.0, math.sin(a / 2), math.cos(a / 2))


def quat_rotate(q, v: Vec) -> Vec:
    x, y, z, w = q
    vx, vy, vz = v
    tx = 2 * (y * vz - z * vy); ty = 2 * (z * vx - x * vz); tz = 2 * (x * vy - y * vx)
    return (vx + w * tx + y * tz - z * ty, vy + w * ty + z * tx - x * tz, vz + w * tz + x * ty - y * tx)


# ---------------------------------------------------------------- capsule geometry
class Capsule:
    """Cylinder of length L along X, hemispherical caps of radius R; centered at origin."""

    def __init__(self, R: float, L: float):
        self.R, self.L = R, L
        self.h = L / 2

    def sdf(self, p: Vec) -> float:
        """Signed distance to the surface (negative inside)."""
        x = max(-self.h, min(self.h, p[0]))
        return math.sqrt((p[0] - x) ** 2 + p[1] ** 2 + p[2] ** 2) - self.R

    def axis_point(self, p: Vec) -> Vec:
        return (max(-self.h, min(self.h, p[0])), 0.0, 0.0)

    def normal(self, p: Vec) -> Vec:
        a = self.axis_point(p)
        d = (p[0] - a[0], p[1] - a[1], p[2] - a[2])
        l = math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2) or 1.0
        return (d[0] / l, d[1] / l, d[2] / l)

    def area(self) -> float:
        return 2 * math.pi * self.R * self.L + 4 * math.pi * self.R ** 2

    def random_surface(self, rnd: random.Random, x_min: float | None = None) -> tuple[Vec, Vec]:
        """Area-uniform point on the surface (optionally with x >= x_min) and its normal."""
        R, h = self.R, self.h
        side = 2 * math.pi * R * self.L
        while True:
            if rnd.random() * self.area() < side:
                x = rnd.uniform(-h, h)
                t = rnd.uniform(0, 2 * math.pi)
                n = (0.0, math.cos(t), math.sin(t))
                p = (x, R * n[1], R * n[2])
            else:
                v = _rand_unit(rnd)
                p = (v[0] * R + (h if v[0] >= 0 else -h), v[1] * R, v[2] * R)
                n = v
            if x_min is None or p[0] >= x_min:
                return p, n

    def random_inside(self, rnd: random.Random, margin: float) -> Vec:
        R, h = self.R, self.h
        while True:
            p = (rnd.uniform(-h - R, h + R), rnd.uniform(-R, R), rnd.uniform(-R, R))
            if self.sdf(p) <= -margin:
                return p


def _rand_unit(rnd) -> Vec:
    while True:
        v = (rnd.gauss(0, 1), rnd.gauss(0, 1), rnd.gauss(0, 1))
        l = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
        if l > 1e-6:
            return (v[0] / l, v[1] / l, v[2] / l)


# ---------------------------------------------------------------- spatial hash
class Grid:
    def __init__(self, cell: float):
        self.c = cell
        self.cells: dict[tuple, list] = defaultdict(list)

    def _k(self, p):
        c = self.c
        return (int(math.floor(p[0] / c)), int(math.floor(p[1] / c)), int(math.floor(p[2] / c)))

    def add(self, p: Vec, r: float):
        self.cells[self._k(p)].append((p[0], p[1], p[2], r))

    def add_periodic(self, p, r, side):
        """Insert the sphere and all face, edge and corner images within contact range."""
        pad = r + self.max_r
        images = [[x, x+side] if x < pad else [x, x-side] if x > side-pad else [x]
                  for x in p]
        for center in product(*images):
            self.add(center, r)

    def free(self, p: Vec, r: float, slack: float = 0.0) -> bool:
        """True if a sphere at p with radius r overlaps nothing (allowing `slack` nm)."""
        kx, ky, kz = self._k(p)
        reach = int(math.ceil((r + self.max_r) / self.c))
        px, py, pz = p
        cells = self.cells
        for i in range(kx - reach, kx + reach + 1):
            for j in range(ky - reach, ky + reach + 1):
                for k in range(kz - reach, kz + reach + 1):
                    lst = cells.get((i, j, k))
                    if not lst:
                        continue
                    for (x, y, z, rr) in lst:
                        d = r + rr - slack
                        dx = px - x
                        if dx > d or -dx > d:
                            continue
                        dy = py - y; dz = pz - z
                        if dx * dx + dy * dy + dz * dz < d * d:
                            return False
        return True

    max_r = 8.0


# ---------------------------------------------------------------- DNA
def pack_dna(cap: Capsule, n_seg: int, seg_len: float, rnd: random.Random, grid: Grid,
             margin: float = 25.0, persistence: float = 50.0, log=print, blocked=None) -> list[tuple]:
    """Confined, self-avoiding-ish worm-like chain. Returns [(pos, quat)] per segment with the
    segment's local +Z along the chain tangent and its center at pos."""
    out = []
    # Several chains (replication forks and loops look the same at this scale); restart when stuck.
    p = cap.random_inside(rnd, margin * 2)
    t = _rand_unit(rnd)
    sigma = math.sqrt(2 * seg_len / persistence)  # angular step for the persistence length
    stuck = 0
    r_col = 2.2
    while len(out) < n_seg:
        ok = False
        for attempt in range(30):
            jitter = sigma * (1 + attempt * 0.15)
            nt = (t[0] + rnd.gauss(0, jitter), t[1] + rnd.gauss(0, jitter), t[2] + rnd.gauss(0, jitter))
            l = math.sqrt(sum(c * c for c in nt))
            nt = (nt[0] / l, nt[1] / l, nt[2] / l)
            q = (p[0] + nt[0] * seg_len, p[1] + nt[1] * seg_len, p[2] + nt[2] * seg_len)
            mid = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2, (p[2] + q[2]) / 2)
            if cap.sdf(q) > -margin:
                # steer away from the membrane
                n = cap.normal(q)
                t = (nt[0] - 1.2 * n[0], nt[1] - 1.2 * n[1], nt[2] - 1.2 * n[2])
                l = math.sqrt(sum(c * c for c in t)) or 1
                t = (t[0] / l, t[1] / l, t[2] / l)
                continue
            if not grid.free(q, r_col) or not grid.free(mid, r_col) or (blocked and blocked(q, r_col, "nucleoid")):
                continue
            ok = True
            break
        if not ok:
            stuck += 1
            p = cap.random_inside(rnd, margin * 2)
            t = _rand_unit(rnd)
            continue
        out.append((mid, quat_z_to(nt)))
        grid.add(mid, r_col)
        grid.add(q, r_col)
        p, t = q, nt
        if len(out) % 5000 == 0:
            log(f"  DNA {len(out)}/{n_seg} segments (restarts {stuck})")
    return out


# ---------------------------------------------------------------- main packing
def pack(types: list[dict], cell: dict, seed: int = 1, dna_segments: int = 0,
         dna_seg_len: float = 10.2, dna_type: int | None = None, log=print, envelope=None, skeleton=None) -> tuple[list[tuple], dict]:
    """types: [{"id", "compartment", "copies", "r_eff", "radius", "frame"}].

    Returns (instances [(x, y, z, qx, qy, qz, qw, type_id)], stats).
    """
    outside = envelope.compartments if envelope else ()     # packed by the envelope, not here
    types, every = [t for t in types if t["compartment"] not in outside], types
    rnd = random.Random(seed)
    cap = Capsule(cell["radius"], cell["length"])
    thick = cell["membrane_thickness"]
    grid = Grid(cell=8.0)
    grid.max_r = max([t["r_eff"] for t in types] + [3.0])
    inst: list[tuple] = []
    stats = defaultdict(lambda: [0, 0])  # compartment -> [placed, requested]

    # membrane "wall": collision spheres just outside the inner leaflet stop cytoplasmic
    # molecules from poking through. Handled by sdf tests instead (cheaper).

    laid = skeleton.pack(types, inst, grid, rnd, stats) if skeleton else {}

    if dna_segments and dna_type is not None:
        log(f"Packing DNA: {dna_segments} segments")
        for pos, q in pack_dna(cap, dna_segments, dna_seg_len, rnd, grid, log=log, blocked=skeleton.blocked if skeleton else None):
            inst.append((*pos, *q, dna_type))
        stats["nucleoid DNA"] = [sum(i[7] == dna_type for i in inst), dna_segments]

    def expand(ts):
        lst = []
        for t in ts:
            c = t["copies"]
            n = int(c) + (1 if rnd.random() < c - int(c) else 0)
            lst += [t] * max(0, n - laid.get(t["id"], 0))
        return lst

    mid_r = cap.R - thick / 2  # bilayer midplane
    tip_x = cap.h + cap.R * 0.35  # attachment organelle region (+X cap)

    # --- membrane-bound, largest first
    surf = [t for t in types if t["compartment"] in
            ("membrane", "attachment_organelle_membrane", "lipoprotein", "surface")]
    surf.sort(key=lambda t: -t["r_eff"])
    todo = expand(surf)
    log(f"Packing membrane and surface: {len(todo)} molecules")
    for t in todo:
        comp = t["compartment"]
        stats[comp][1] += 1
        for attempt in range(60):
            x_min = tip_x if comp == "attachment_organelle_membrane" else None
            p, n = cap.random_surface(rnd, x_min)
            if comp == "lipoprotein" or comp == "surface":
                base = cap.R + 0.2
            elif t["frame"] == "membrane":
                base = mid_r
            else:
                base = mid_r  # unoriented membrane protein: center in the bilayer
            a = cap.axis_point(p)
            origin = (a[0] + n[0] * base, a[1] + n[1] * base, a[2] + n[2] * base)
            q = quat_mul(quat_z_to(n), quat_about_z(rnd.uniform(0, 2 * math.pi)))
            # collision sphere at the shape's centroid (frames keep the centroid offset)
            c = quat_rotate(q, t["centroid"])
            cp = (origin[0] + c[0], origin[1] + c[1], origin[2] + c[2])
            if grid.free(cp, t["r_eff"], slack=0.5):
                grid.add(cp, t["r_eff"])
                inst.append((*origin, *q, t["id"]))
                stats[comp][0] += 1
                break

    # --- peripheral membrane proteins under the inner leaflet; then cytosol
    inner = cap.R - thick
    vol = [t for t in types if t["compartment"] not in
           ("membrane", "attachment_organelle_membrane", "lipoprotein", "surface")]
    vol.sort(key=lambda t: -t["r_eff"])
    todo = expand(vol)
    log(f"Packing cytoplasm: {len(todo)} molecules")
    dna_pts = [i for i in inst if dna_type is not None and i[7] == dna_type]
    for k, t in enumerate(todo):
        comp = t["compartment"]
        stats[comp][1] += 1
        r = t["r_eff"]
        for attempt in range(80):
            if comp == "membrane_peripheral":
                p, n = cap.random_surface(rnd)
                a = cap.axis_point(p)
                d = inner - r - 0.3
                pos = (a[0] + n[0] * d, a[1] + n[1] * d, a[2] + n[2] * d)
            elif comp == "attachment_organelle":
                while True:
                    pos = cap.random_inside(rnd, r + 1.0)
                    if pos[0] > cap.h - cap.R * 0.1:
                        break
            elif comp == "nucleoid" and dna_pts and attempt < 40:
                d = dna_pts[rnd.randrange(len(dna_pts))]
                v = _rand_unit(rnd)
                g = r + 2.5
                pos = (d[0] + v[0] * g, d[1] + v[1] * g, d[2] + v[2] * g)
                if cap.sdf(pos) > -(thick + r):
                    continue
            else:
                pos = cap.random_inside(rnd, thick + r + 0.3)
                if skeleton and t["kind"] == "complex" and skeleton.blocked(pos, r, "ribosome"):
                    continue
            if grid.free(pos, r, slack=0.6 if attempt > 40 else 0.3):
                grid.add(pos, r)
                q = quat_random(rnd)
                # instance origin = shape frame origin; shapes are centroid-centered here
                inst.append((*pos, *q, t["id"]))
                stats[comp][0] += 1
                break
        if (k + 1) % 20000 == 0:
            log(f"  {k + 1}/{len(todo)}")
    if envelope:
        envelope.pack(every, inst, grid, rnd, stats)
    inst.sort(key=lambda i: i[7])
    return inst, {k: {"placed": v[0], "requested": v[1]} for k, v in stats.items()}

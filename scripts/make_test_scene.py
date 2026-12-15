#!/usr/bin/env python3
"""Write a synthetic Holocyte scene (docs/SCENE_FORMAT.md, version 1) for viewer testing.

Stdlib only. Produces viewer/scene/{scene.json, shapes.bin, instances.bin}:
a capsule cell (radius 150 nm, cylinder length 300 nm, axis +X) with ~300 types and
~60k instances: crowded cytoplasm, oriented membrane proteins and lipoproteins,
ribosome-like complexes with RNA spheres (flag 3), a DNA segment type (kind "dna")
laid out as random-walk chains in a central nucleoid.

Usage: python3 scripts/make_test_scene.py [--out viewer/scene] [--seed 7] [--instances 75000]
"""
import argparse
import array
import json
import math
import os
import random

CELL_R = 150.0
CELL_L = 300.0
MEM_T = 4.0
MID_R = CELL_R - MEM_T / 2  # bilayer midplane radius

CATEGORIES = ["metabolism", "translation", "transport", "DNA/RNA processing",
              "chaperone/protease", "cell division", "unknown function"]


# ---------------------------------------------------------------- small vector helpers
def norm(v):
    l = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]) or 1.0
    return (v[0] / l, v[1] / l, v[2] / l)


def qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def q_axis_angle(axis, ang):
    s = math.sin(ang / 2)
    return (axis[0] * s, axis[1] * s, axis[2] * s, math.cos(ang / 2))


def q_from_to(u, v):
    """Quaternion rotating unit vector u onto unit vector v."""
    d = u[0] * v[0] + u[1] * v[1] + u[2] * v[2]
    if d < -0.999999:
        ax = norm((0.0, -u[2], u[1]) if abs(u[0]) < 0.9 else (-u[2], 0.0, u[0]))
        return q_axis_angle(ax, math.pi)
    c = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    q = (c[0], c[1], c[2], 1.0 + d)
    l = math.sqrt(sum(x * x for x in q))
    return tuple(x / l for x in q)


def q_random(rng):
    u1, u2, u3 = rng.random(), rng.random(), rng.random()
    a, b = math.sqrt(1 - u1), math.sqrt(u1)
    return (a * math.sin(2 * math.pi * u2), a * math.cos(2 * math.pi * u2),
            b * math.sin(2 * math.pi * u3), b * math.cos(2 * math.pi * u3))


def q_rotate(q, v):
    x, y, z, w = q
    tx = 2 * (y * v[2] - z * v[1])
    ty = 2 * (z * v[0] - x * v[2])
    tz = 2 * (x * v[1] - y * v[0])
    return (v[0] + w * tx + (y * tz - z * ty),
            v[1] + w * ty + (z * tx - x * tz),
            v[2] + w * tz + (x * ty - y * tx))


# ---------------------------------------------------------------- capsule geometry
def inside_capsule(p, margin):
    """True if point p is at least `margin` inside the cell's inner membrane surface."""
    x = max(abs(p[0]) - CELL_L / 2, 0.0)
    return x * x + p[1] * p[1] + p[2] * p[2] < (CELL_R - MEM_T - margin) ** 2


def random_in_capsule(rng, margin):
    lim = CELL_L / 2 + CELL_R
    while True:
        p = (rng.uniform(-lim, lim), rng.uniform(-CELL_R, CELL_R), rng.uniform(-CELL_R, CELL_R))
        if inside_capsule(p, margin):
            return p


def random_on_capsule(rng, radius):
    """Uniform point on the capsule surface of given radius; returns (point, outward normal)."""
    cyl = 2 * math.pi * radius * CELL_L
    cap = 4 * math.pi * radius * radius
    if rng.random() < cyl / (cyl + cap):
        x = rng.uniform(-CELL_L / 2, CELL_L / 2)
        t = rng.uniform(0, 2 * math.pi)
        n = (0.0, math.cos(t), math.sin(t))
        return (x, radius * n[1], radius * n[2]), n
    z = rng.uniform(-1, 1)
    t = rng.uniform(0, 2 * math.pi)
    s = math.sqrt(1 - z * z)
    n = (z, s * math.cos(t), s * math.sin(t))
    cx = CELL_L / 2 if n[0] >= 0 else -CELL_L / 2
    return (cx + radius * n[0], radius * n[1], radius * n[2]), n


# ---------------------------------------------------------------- shape builders
def blob(rng, R, n, zrange=None, aspect=None):
    """n spheres filling an ellipsoid-ish volume of rough radius R. Returns [x,y,z,r,flag]."""
    a = aspect or (rng.uniform(0.75, 1.3), rng.uniform(0.75, 1.3), rng.uniform(0.7, 1.4))
    r0 = R * 1.25 * n ** (-1 / 3)
    out = []
    for _ in range(n):
        while True:
            p = [rng.uniform(-1, 1) for _ in range(3)]
            if sum(x * x for x in p) <= 1:
                break
        r = r0 * rng.uniform(0.8, 1.2)
        out.append([p[0] * (R - r) * a[0], p[1] * (R - r) * a[1], p[2] * (R - r) * a[2], r, 0.0])
    if zrange:
        z0, z1 = zrange
        zs = [s[2] for s in out]
        lo, hi = min(zs), max(zs)
        for s in out:
            s[2] = z0 + (s[2] - lo) / ((hi - lo) or 1) * (z1 - z0)
    return out


def recenter(spheres, keep_z=False):
    n = len(spheres)
    c = [sum(s[i] for s in spheres) / n for i in range(3)]
    if keep_z:
        c[2] = 0.0
    for s in spheres:
        for i in range(3):
            s[i] -= c[i]
    return spheres


def bound_radius(spheres):
    return max(math.sqrt(s[0] ** 2 + s[1] ** 2 + s[2] ** 2) + s[3] for s in spheres)


def add_tail(rng, spheres, k):
    """Disordered tail of k flag-1 spheres trailing off the surface."""
    s = max(spheres, key=lambda s: s[0] ** 2 + s[1] ** 2 + s[2] ** 2)
    d = norm((s[0], s[1], s[2]))
    p = list(s[:3])
    for _ in range(k):
        d = norm((d[0] + rng.uniform(-0.6, 0.6), d[1] + rng.uniform(-0.6, 0.6), d[2] + rng.uniform(-0.6, 0.6)))
        p = [p[i] + d[i] * 1.6 for i in range(3)]
        spheres.append([p[0], p[1], p[2], 1.1, 1.0])


def protein_shape(rng, R):
    n = max(8, min(48, int(8 + (R - 2) * 7 + rng.randint(-3, 3))))
    sp = blob(rng, R, n)
    if rng.random() < 0.15:
        add_tail(rng, sp, rng.randint(3, 6))
    return recenter(sp)


def membrane_shape(rng, R):
    """Local +Z = outward normal, z = 0 bilayer midplane."""
    rtm = rng.uniform(1.8, 3.5)
    sp = blob(rng, rtm, rng.randint(6, 14), zrange=(-2.2, 2.2), aspect=(1, 1, 1))
    if rng.random() < 0.7:  # extracellular domain
        ext = blob(rng, R * 0.8, rng.randint(6, 16))
        for s in ext:
            s[2] += 2.5 + R * 0.8
        sp += ext
    if rng.random() < 0.5:  # cytoplasmic domain
        cyt = blob(rng, R * 0.6, rng.randint(4, 12))
        for s in cyt:
            s[2] -= 2.5 + R * 0.6
        sp += cyt
    if rng.random() < 0.2:
        for k in range(rng.randint(1, 3)):  # glycan-ish shells on top
            t = rng.choice(sp)
            sp.append([t[0] + rng.uniform(-1, 1), t[1] + rng.uniform(-1, 1), t[2] + 2.0, 1.6, 2.0])
    sp = sp[:48]
    c = [sum(s[i] for s in sp) / len(sp) for i in range(2)]
    for s in sp:
        s[0] -= c[0]
        s[1] -= c[1]
    return sp


def lipoprotein_shape(rng, R):
    sp = [[0.0, 0.0, 1.4, 0.7, 0.0]]  # lipid anchor in the outer leaflet
    dom = blob(rng, R, max(8, min(40, int(8 + R * 5))))
    for s in dom:
        s[2] += 2.4 + R
    sp += dom
    c = [sum(s[i] for s in dom) / len(dom) for i in range(2)]
    for s in sp:
        s[0] -= c[0]
        s[1] -= c[1]
    return sp[:48]


def ribosome_shape(rng):
    sp = []
    big = blob(rng, 10.5, 28, aspect=(1.1, 1.0, 0.95))
    small = blob(rng, 8.0, 20, aspect=(1.2, 0.8, 1.0))
    for s in small:
        s[1] += 10.5
    for s in big + small:
        d = math.sqrt(s[0] ** 2 + (s[1] - (10.5 if s in small else 0)) ** 2 + s[2] ** 2)
        s[4] = 3.0 if d < 6.5 or rng.random() < 0.45 else 0.0
    sp = big + small
    return recenter(sp)


def dna_shape():
    return [[-1.7, 0.0, 0.0, 1.05, 4.0], [0.0, 0.0, 0.0, 1.05, 4.0], [1.7, 0.0, 0.0, 1.05, 4.0]]


# ---------------------------------------------------------------- spatial hash for packing
class Grid:
    def __init__(self, cell):
        self.cell = cell
        self.d = {}

    def key(self, p):
        c = self.cell
        return (int(math.floor(p[0] / c)), int(math.floor(p[1] / c)), int(math.floor(p[2] / c)))

    def free(self, p, r):
        kx, ky, kz = self.key(p)
        span = 1 + int(r // self.cell)
        for i in range(kx - span, kx + span + 1):
            for j in range(ky - span, ky + span + 1):
                for k in range(kz - span, kz + span + 1):
                    for q in self.d.get((i, j, k), ()):
                        dx, dy, dz = p[0] - q[0], p[1] - q[1], p[2] - q[2]
                        rr = r + q[3]
                        if dx * dx + dy * dy + dz * dz < rr * rr:
                            return False
        return True

    def add(self, p, r):
        self.d.setdefault(self.key(p), []).append((p[0], p[1], p[2], r))


def color_for(rng, kind, comp):
    import colorsys
    if kind == "dna":
        return [0.95, 0.78, 0.38]
    if kind == "complex":
        return [0.62, 0.55, 0.85]
    if comp == "membrane":
        h, s, v = rng.uniform(0.22, 0.42), rng.uniform(0.35, 0.6), rng.uniform(0.6, 0.85)
    elif comp == "surface":
        h, s, v = rng.uniform(0.42, 0.52), rng.uniform(0.35, 0.55), rng.uniform(0.6, 0.85)
    else:
        h, s, v = rng.choice([rng.uniform(0.55, 0.72), rng.uniform(0.95, 1.0), rng.uniform(0.0, 0.1),
                              rng.uniform(0.75, 0.85)]), rng.uniform(0.3, 0.6), rng.uniform(0.6, 0.9)
    return [round(c, 3) for c in colorsys.hsv_to_rgb(h % 1.0, s, v)]


def main():
    ap = argparse.ArgumentParser()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--out", default=os.path.join(root, "viewer", "scene"))
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--instances", type=int, default=75000,
                    help="requested copies; about 80%% get placed (default gives ~60k)")
    ap.add_argument("--types", type=int, default=300)
    args = ap.parse_args()
    rng = random.Random(args.seed)

    # ---- type table
    types = []
    shapes = []

    def add_type(name, gene, kind, comp, spheres, copies):
        tid = len(types)
        R = bound_radius(spheres)
        conf = 1.0 if rng.random() < 0.3 else round(rng.uniform(0.45, 0.97), 3)
        acc = "Q%d%s%d" % (rng.randint(0, 9), "".join(rng.choice("ABCDEFGHJKLMNPQRSTVWXYZ") for _ in range(3)),
                           rng.randint(10, 99))
        src = ("PDB", "%d%s" % (rng.randint(1, 9), "".join(rng.choice("ABCDEFGHJKLMNPQRSTVWXYZ0123456789")
                                                          for _ in range(3)))) if conf == 1.0 else \
            ("AlphaFold DB", "AF-%s-F1" % acc)
        t = {"id": tid, "name": name, "gene": gene, "uniprot": acc, "kind": kind, "compartment": comp,
             "color": color_for(rng, kind, comp), "radius": round(R, 3), "sphere_offset": len(shapes),
             "sphere_count": len(spheres), "copies": copies, "confidence": conf,
             "category": rng.choice(CATEGORIES) if kind != "dna" else "DNA/RNA processing",
             "structure": {"source": src[0], "id": src[1], "version": "v4" if src[0] != "PDB" else ""},
             "provenance": {"copies": "synthetic test scene (log-normal)", "localization": "synthetic"}}
        types.append(t)
        shapes.extend(spheres)
        return t

    n_inst = args.instances
    dna_copies = int(n_inst * 0.12)
    add_type("Chromosome segment (10 bp)", "chr", "dna", "nucleoid", dna_shape(), dna_copies)
    add_type("70S ribosome", "rpl/rps", "complex", "cytoplasm", ribosome_shape(rng), int(n_inst * 0.025))
    add_type("RNA polymerase holoenzyme", "rpoABC", "complex", "nucleoid",
             recenter(blob(rng, 8.0, 40)), int(n_inst * 0.004))
    n_rest = args.types - len(types)
    remaining = n_inst - sum(t["copies"] for t in types)
    weights = [math.exp(rng.gauss(0, 1.3)) for _ in range(n_rest)]
    wsum = sum(weights)
    for i in range(n_rest):
        copies = max(4, int(remaining * weights[i] / wsum))
        roll = rng.random()
        if roll < 0.14:
            R = rng.uniform(2.5, 5.5)
            add_type("Membrane protein %03d" % i, "mp%03d" % i, "membrane_protein", "membrane",
                     membrane_shape(rng, R), max(4, copies // 3))
        elif roll < 0.2:
            R = rng.uniform(2.5, 4.5)
            add_type("Lipoprotein %03d" % i, "lp%03d" % i, "lipoprotein", "surface",
                     lipoprotein_shape(rng, R), max(4, copies // 3))
        else:
            R = min(7.5, max(2.0, rng.lognormvariate(1.25, 0.3)))
            add_type("Cytoplasmic protein %03d" % i, "cp%03d" % i, "protein", "cytoplasm",
                     protein_shape(rng, R), copies)

    # ---- placement
    inst = []  # (type, x, y, z, qx, qy, qz, qw)
    grid = Grid(6.0)

    # DNA: confined random-walk chains in the nucleoid
    dna = types[0]
    per_chain = 800
    left = dna["copies"]
    while left > 0:
        n = min(per_chain, left)
        p = list(random_in_capsule(rng, 60))
        d = norm((rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 1)))
        for _ in range(n):
            for _try in range(20):
                nd = norm((d[0] + rng.gauss(0, 0.35), d[1] + rng.gauss(0, 0.35), d[2] + rng.gauss(0, 0.35)))
                q = (p[0] + nd[0] * 3.4, p[1] + nd[1] * 3.4, p[2] + nd[2] * 3.4)
                x = max(abs(q[0]) - CELL_L / 2 * 0.7, 0.0)
                if x * x + q[1] ** 2 + q[2] ** 2 < (CELL_R * 0.6) ** 2:
                    break
                nd = norm((-q[0] * 0.01 + nd[0] * 0.2, -q[1] * 0.01 + nd[1] * 0.2, -q[2] * 0.01 + nd[2] * 0.2))
                q = (p[0] + nd[0] * 3.4, p[1] + nd[1] * 3.4, p[2] + nd[2] * 3.4)
            mid = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2, (p[2] + q[2]) / 2)
            qr = qmul(q_from_to((1.0, 0.0, 0.0), nd), q_axis_angle((1.0, 0.0, 0.0), rng.uniform(0, 6.283)))
            inst.append((0,) + mid + qr)
            grid.add(mid, 1.6)
            p, d = list(q), nd
        left -= n

    # membrane and surface proteins
    order = sorted(types[1:], key=lambda t: -t["radius"])
    for t in order:
        if t["compartment"] not in ("membrane", "surface"):
            continue
        sp = shapes[t["sphere_offset"]:t["sphere_offset"] + t["sphere_count"]]
        foot = max(math.hypot(s[0], s[1]) + s[3] for s in sp) * 0.8
        placed = 0
        for _ in range(t["copies"] * 30):
            if placed >= t["copies"]:
                break
            p, n = random_on_capsule(rng, MID_R)
            if not grid.free(p, foot):
                continue
            q = qmul(q_from_to((0.0, 0.0, 1.0), n), q_axis_angle((0.0, 0.0, 1.0), rng.uniform(0, 6.283)))
            inst.append((t["id"],) + p + q)
            grid.add(p, foot)
            placed += 1
        t["copies"] = placed

    # cytoplasm: biggest first, rejection sampling with shrunken radii (crowded)
    for t in order:
        if t["compartment"] in ("membrane", "surface"):
            continue
        sp = shapes[t["sphere_offset"]:t["sphere_offset"] + t["sphere_count"]]
        reff = min(t["radius"], (sum(s[3] ** 3 for s in sp)) ** (1 / 3)) * 0.85
        placed = 0
        tries = 0
        while placed < t["copies"] and tries < t["copies"] * 40:
            tries += 1
            if t["compartment"] == "nucleoid":
                p = random_in_capsule(rng, 50)
            else:
                p = random_in_capsule(rng, reff + 1)
            if not grid.free(p, reff):
                continue
            inst.append((t["id"],) + p + q_random(rng))
            grid.add(p, reff)
            placed += 1
        t["copies"] = placed

    inst.sort(key=lambda r: r[0])
    os.makedirs(args.out, exist_ok=True)
    sh = array.array("f")
    for s in shapes:
        sh.extend(s)
    ib = array.array("f")
    for r in inst:
        ib.extend((r[1], r[2], r[3], r[4], r[5], r[6], r[7], float(r[0])))
    if os.sys.byteorder != "little":
        sh.byteswap()
        ib.byteswap()
    with open(os.path.join(args.out, "shapes.bin"), "wb") as f:
        sh.tofile(f)
    with open(os.path.join(args.out, "instances.bin"), "wb") as f:
        ib.tofile(f)
    scene = {
        "format": "holocyte-scene", "version": 1,
        "organism": {"name": "Synthetic test cell", "taxid": 0},
        "units": "nm",
        "cell": {"shape": "capsule", "radius": CELL_R, "length": CELL_L, "membrane_thickness": MEM_T,
                 "axis": [1, 0, 0]},
        "bounds": [[-CELL_L / 2 - CELL_R - 10, -CELL_R - 10, -CELL_R - 10],
                   [CELL_L / 2 + CELL_R + 10, CELL_R + 10, CELL_R + 10]],
        "files": {"shapes": "shapes.bin", "instances": "instances.bin"},
        "counts": {"types": len(types), "instances": len(inst), "shape_spheres": len(shapes)},
        "types": types,
    }
    with open(os.path.join(args.out, "scene.json"), "w") as f:
        json.dump(scene, f, indent=1)
    spheres_total = sum(types[r[0]]["sphere_count"] for r in inst)
    print("wrote %s: %d types, %d instances, %d shape spheres, %d expanded spheres"
          % (args.out, len(types), len(inst), len(shapes), spheres_total))


if __name__ == "__main__":
    main()

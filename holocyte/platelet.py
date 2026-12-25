"""Organelle layout for a resting platelet, drawn to published whole-cell statistics.

Counts, sizes and volume shares are the means over 30 resting human platelets imaged whole by serial
block-face SEM (Pokrovskaya et al. 2020, doi 10.1002/rth2.12260). The microtubule coil's mean diameter is
from isolated human platelet cytoskeletons (2.87 +- 0.18 um). Every position is drawn: no single platelet
was segmented here. All coordinates are nm from the cell's center, viewer frame (y is the thin axis).
"""
from __future__ import annotations

import math

import numpy as np

UM3 = 1e9
# Share of a dense granule's volume its core takes up, and how far off center it sits as a share of the
# radius. Steps through the spread of 25 whole granules in hand-labeled scans of human platelets (Guay et
# al. 2021, doi 10.1038/s41598-021-81590-0; scripts/measure_platelet_em.py).
CORES = [(.28, .10), (.16, .22), (.41, .08), (.22, .13), (.08, .34), (.14, .17)]


def layout(c: dict, center, box) -> dict:
    """c: config [context]. box: the molecular region (viewer frame), kept clear."""
    rng = np.random.default_rng(c.get("layout_seed", 5))
    R = np.array(c["cell_radii"], float)
    lo, hi = np.array(box[0]) - center, np.array(box[1]) - center
    spheres = np.zeros((0, 4))          # everything placed, as spheres

    def inside(p, r, gap):
        return ((p / (R - r - gap)) ** 2).sum() < 1

    def clear(p, r, gap):
        if np.linalg.norm(np.maximum(np.maximum(lo - p, p - hi), 0)) < r + gap:
            return False
        return not len(spheres) or bool((np.linalg.norm(spheres[:, :3] - p, axis=1) > spheres[:, 3] + r + gap).all())

    def add(points, r):
        nonlocal spheres
        spheres = np.vstack([spheres, np.column_stack([points, np.broadcast_to(r, len(points))])])

    def spot(r):
        while True:
            u = rng.uniform(-1, 1, 3)
            if u @ u < 1:
                return u * (R - r - 50)

    # Tubules that leave the region are straight. Keep their path clear.
    reach = c.get("er_extend", 700.0)
    for e in c["_region_er"]:
        t = np.arange(-reach, reach + 1, 30.0)[:, None]
        add(np.array(e["center"]) - center + t * np.array(e["axis"]), e["radius"])

    # One microtubule wound around the rim, just under the membrane.
    turns, inset = c.get("coil_turns", 9), c.get("coil_inset", 130.0)
    a = np.linspace(0, 2 * math.pi * turns, 160 * turns + 1)
    pitch = 27.0
    y = (a / (2 * math.pi) - turns / 2) * pitch
    k = np.sqrt(1 - (y / R[1]) ** 2)
    coil = np.column_stack([(R[0] * k - inset) * np.cos(a), y, (R[2] * k - inset) * np.sin(a)])
    add(coil[::3], 14.0)

    # Mitochondria are few and small: 1.9 percent of the volume shared by about 11.
    cell = 4 / 3 * math.pi * np.prod(R)
    n_mito = c.get("mitochondria", 11)
    r = c.get("mitochondrion_radius", 112.0)
    each = c.get("mitochondria_share", .019) * cell / n_mito
    straight = max(0.0, (each - 4 / 3 * math.pi * r ** 3) / (math.pi * r * r))
    mito = []
    while len(mito) < n_mito - 1:       # the region holds one
        p, d = spot(r), rng.normal(size=3) * [1, .35, 1]
        d /= np.linalg.norm(d)
        s = straight * rng.uniform(.75, 1.25)
        pts = p + np.linspace(-s / 2, s / 2, 5)[:, None] * d
        if all(inside(q, r, 55) and clear(q, r, 50) for q in pts):
            add(pts, r)
            mito.append({"p": p.round(1).tolist(), "d": d.round(4).tolist(), "L": round(s + 2 * r), "r": r})

    # Alpha granules sit in groups: about 70 percent lie within 35 nm of another.
    gran = []
    n_alpha, share = c.get("granules", 50), c.get("granules_share", .083)
    mean = (share * cell / n_alpha * 3 / 4 / math.pi) ** (1 / 3)
    radii = np.clip(rng.normal(mean, mean * .09, n_alpha), mean * .75, mean * 1.25)
    radii *= (share * cell / (4 / 3 * math.pi * (radii ** 3).sum())) ** (1 / 3)
    for r in sorted(radii, reverse=True):
        for t in range(20000):
            if gran and t < 6000 and rng.random() < .55:
                g = gran[rng.integers(len(gran))]
                u = rng.normal(size=3)
                p = np.array(g["p"]) + u / np.linalg.norm(u) * (g["r"] + r + rng.uniform(14, 34))
            else:
                p = spot(r)
            if inside(p, r, 50) and clear(p, r, 13):
                add(p[None], r)
                gran.append({"p": p.round(1).tolist(), "r": round(float(r), 1)})
                break
        else:
            raise RuntimeError("alpha granules do not fit")
    P = np.array([g["p"] for g in gran])
    rr = np.array([g["r"] for g in gran])
    D = np.linalg.norm(P[:, None] - P[None], axis=2) - rr[:, None] - rr
    np.fill_diagonal(D, 1e9)
    near = float((D.min(1) < 35).mean())

    dense = []
    r = (c.get("dense_volume_um3", .009) * UM3 * 3 / 4 / math.pi) ** (1 / 3)
    while len(dense) < c.get("dense_granules", 6):
        p = spot(r)
        if inside(p, r, 60) and clear(p, r, 40):
            add(p[None], r)
            u = rng.normal(size=3)
            fill, off = CORES[len(dense) % len(CORES)]
            dense.append({"p": p.round(1).tolist(), "r": round(r, 1), "fill": fill,
                          "core": (u / np.linalg.norm(u) * off * r).round(1).tolist()})

    # Canals: a branching network of channels. In section they are about a third as wide as an alpha granule,
    # with a wide spread (scripts/measure_platelet_em.py), which is 75 to 125 nm for the middle half at this
    # cell's granule size. Half of the volume opens on the surface. Some branches rejoin a neighbor.
    canals, volume, target = [], [0.0, 0.0], c.get("canals_share", .113) * cell
    knots = {True: [], False: []}       # (canal, index) of places a branch may leave from or join
    bend = c.get("canal_bend", .40)     # largest turn in radians per step, so a channel never folds on itself
    step_nm = 42.0

    def unit(v):
        return v / np.linalg.norm(v)

    def free(p, r, gap, near=None):
        """clear(), but ignoring what lies around the place a branch springs from."""
        if np.linalg.norm(np.maximum(np.maximum(lo - p, p - hi), 0)) < r + gap:
            return False
        d = np.linalg.norm(spheres[:, :3] - p, axis=1) - spheres[:, 3] - r - gap
        if near is not None:
            d = d[np.linalg.norm(spheres[:, :3] - near[0], axis=1) > near[1]]
        return bool((d > 0).all())

    def at(knot):
        k = canals[knot[0]]["path"]
        return np.array(k[knot[1]][:3]), k[knot[1]][3], unit(np.array(k[knot[1] + 1][:3]) - k[knot[1] - 1][:3])

    for t in range(12000):
        if sum(volume) > target:
            break
        opened = volume[0] <= volume[1]
        w, flat = float(np.clip(64 * math.exp(rng.normal() * .27), 34, 105)), rng.uniform(.06, .20)   # mean radius, and how oval the channel is
        root = None
        branch = bool(knots[opened]) and rng.random() < .75
        if branch:
            p, r0, along = at(knots[opened][rng.integers(len(knots[opened]))])
            d = rng.normal(size=3)
            d = unit(unit(d - (d @ along) * along) + along * rng.uniform(-.5, .5))
            neck = min(w, r0 * .85)      # a branch leaves through a neck narrower than its parent
            path, wide, root = [p], [neck], (p, r0 + w + 75)
        elif opened:
            u = unit(rng.normal(size=3))
            p = u / np.sqrt(((u / R) ** 2).sum())
            d = -unit(p / R ** 2)
            if np.linalg.norm(np.maximum(np.maximum(lo - p, p - hi), 0)) < 260:
                continue
            path, wide = [p - d * step_nm, p], [27.0, 27.0]
        else:
            p, d = spot(w), unit(rng.normal(size=3) * [1, .5, 1])
            path, wide = [p], [w * .8]
            if not (inside(p, w, 45) and free(p, w, 22)):
                continue
        wave = rng.uniform(0, 6.28, 2)
        for step in range(int(rng.integers(12, 60))):
            for _ in range(30):
                q = unit(d + rng.normal(size=3) * [.30, .24, .30])
                if math.acos(min(1.0, float(q @ d))) > min(bend, step_nm / (1.5 * w)) or (step < 2 and q @ d < .97):
                    continue
                nxt = path[-1] + q * step_nm
                r = w * (1 + .15 * math.sin(step * .55 + wave[0]) + .08 * math.sin(step * 1.27 + wave[1]))
                if branch or opened:
                    r = wide[0] + (r - wide[0]) * min(1, step / 4)
                R1 = r * (1 + flat)
                ok = inside(nxt, R1, 40) if branch or not opened or step > 2 else True
                if ok and free(nxt, R1, 20, root if step < 5 else None) and \
                        (len(path) < 7 or np.linalg.norm(np.array(path[:-5]) - nxt, axis=1).min() > 2 * R1 + 25):
                    break
            else:
                break
            path.append(nxt)
            wide.append(r)
            d = q
        if len(path) < 8:
            continue
        # Rejoin the network where another channel of the same kind runs close ahead.
        for knot in knots[opened]:
            p, r0, _ = at(knot)
            v, D = p - path[-1], np.linalg.norm(p - path[-1])
            if not 70 < D < 210 or (v / D) @ d < .82 or (branch and np.linalg.norm(p - path[0]) < 300):
                continue
            n = max(2, round(D / step_nm))
            mid = [path[-1] + v * k / n for k in range(1, n)]
            if all(free(q, w, 15, (p, r0 + w + 60)) for q in mid):
                path += [*mid, p]
                wide += [min(wide[-1], r0 * .9)] * (n - 1) + [min(wide[-1], r0 * .85)]
                break
        path, wide = np.array(path), np.array(wide)
        L = np.linalg.norm(np.diff(path, axis=0), axis=1)
        area = math.pi * ((wide[1:] + wide[:-1]) / 2) ** 2 * (1 + flat ** 2 / 2)
        volume[0 if opened else 1] += float((area * L).sum())
        add(path, wide * (1 + flat))
        knots[opened] += [(len(canals), k) for k in range(4 if branch or not opened else 7, len(path) - 4, 2)]
        canals.append({"open": opened, "mouth": bool(opened and not branch), "flat": round(float(flat), 3),
                       "path": np.column_stack([path, wide]).round(1).tolist()})

    # Dense tubular system: what is left of the ER, thin tubules threading the free space.
    dts = []
    for _ in range(4000):
        if len(dts) >= c.get("dense_tubules", 70):
            break
        p, d = spot(24), rng.normal(size=3)
        d /= np.linalg.norm(d)
        for _ in range(int(rng.integers(2, 6))):
            d = d + rng.normal(size=3) * .5
            d /= np.linalg.norm(d)
            L = rng.uniform(140, 300)
            pts = p + np.linspace(0, L, 9)[:, None] * d
            if not all(inside(q, 24, 40) and clear(q, 24, 12) for q in pts[1:]):
                break
            dts.append({"p": (p + d * L / 2).round(1).tolist(), "d": d.round(4).tolist(), "L": round(L + 24), "r": 24.0})
            p = pts[-1]
    got = {"cell_um3": round(float(cell) / UM3, 2), "alpha_granules": len(gran), "alpha_share": round(float(4 / 3 * math.pi * (rr ** 3).sum() / cell), 4),
           "alpha_near_35nm": round(near, 2), "alpha_mean_radius_nm": round(float(rr.mean()), 1), "dense_granules": len(dense),
           "mitochondria": len(mito) + 1, "canal_share": round(float(sum(volume) / cell), 4), "canal_open_share": round(volume[0] / max(1, sum(volume)), 2),
           "canal_mouths": sum(k["mouth"] for k in canals), "canal_length_um": round(float(sum(
               np.linalg.norm(np.diff(np.array(k["path"])[:, :3], axis=0), axis=1).sum() for k in canals)) / 1000, 1),
           "coil_mean_diameter_um": round(float(2 * np.hypot(coil[:, 0], coil[:, 2]).mean() / 1000), 2)}
    return {"mitochondria": mito, "granules": gran, "dense": dense, "canals": canals, "tubules": dts,
            "coil": coil[::2].round(1).tolist(), "drawn": got}

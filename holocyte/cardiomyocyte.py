"""Rows of myofibrils, mitochondria and sarcoplasmic reticulum for a heart muscle cell.

The volume shares follow biopsies of human hearts (docs/CARDIOMYOCYTE_PLAN.md). Which row goes where is
drawn: no single heart cell was segmented here. Everything runs along the cell, so the layout is one cross-section plus
the stretches of it that the nucleus and the cell's ends leave free.

Coordinates are nm in the viewer frame (x along the cell, y up), absolute, not from the cell's center.
"""
from __future__ import annotations

import math

import numpy as np

ANGLES = 72
GRID = 20.0            # nm, resolution of the cross-section
SKIN = 100.0           # least distance between a row and the cell membrane
GAP = 12.0             # half the space left between two rows, where reticulum runs
CLEAR = 30.0           # least distance between a T-tubule and a mitochondrion


def curve(path, step=60.0):
    """Points along the smooth line the viewer draws through a T-tubule's stations (tubeField in viewer.js)."""
    q = np.asarray(path, float)
    q = np.vstack([2 * q[0] - q[1], q, 2 * q[-1] - q[-2]])
    out = []
    for j in range(1, len(q) - 2):
        a, b, c, d = q[j - 1:j + 3]
        u = np.linspace(0, 1, max(2, int(np.linalg.norm(c - b) / step) + 1))[:, None][(j > 1):]
        out.append(.5 * (2 * b + (c - a) * u + (2 * a - 5 * b + 4 * c - d) * u ** 2 + (3 * b - a - 3 * c + d) * u ** 3))
    return np.vstack(out)


def tubules(rng, nodes, links, center, R, scale, planes, radius, area_share, keep_out, first):
    """T-tubules in the seams between myofibrils, one net per Z-disk.

    They grow the way the measured spacing asks for: always toward the place that is farthest from any
    tubule or the surface, until the net holds its measured share. nodes: corners where three myofibrils
    meet (y, z). links: which corners face each other across a seam. planes: x of every Z-disk.
    """
    out = []
    sheet = np.array([p for p in links if len(p)], int)
    for x in planes:
        s = scale(x)
        rho = np.linalg.norm((nodes - center[1:]) / R[1:], axis=1)
        depth = (s - rho) * R[1:].mean()
        spot = np.column_stack([np.full(len(nodes), x) + rng.normal(0, 28, len(nodes)), nodes])
        ok = (depth > 420) & ~keep_out(spot)
        goal = area_share * math.pi * R[1] * R[2] * s * s * planes.step / (math.pi * radius ** 2)
        e = sheet[ok[sheet].all(1)]
        if not len(e) or ok.sum() < 4:
            continue
        mid = (spot[e[:, 0]] + spot[e[:, 1]]) / 2
        e = e[~keep_out(mid)]
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import dijkstra
        n = len(nodes)
        w = np.linalg.norm(spot[e[:, 0]] - spot[e[:, 1]], axis=1)
        W = coo_matrix((np.r_[w, w], (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), shape=(n, n)).tocsr()
        exits = np.flatnonzero(ok & (depth < 1150))
        used, length, made, seen = np.zeros(n, bool), 0.0, [], np.zeros((0, 2))
        if first and x == planes.first:
            made.append(first)
            c = curve(first["path"])
            length += np.linalg.norm(np.diff(c, axis=0), axis=1).sum()
            seen = np.vstack([seen, c[:, 1:]])
        while length < goal:
            far = np.minimum(depth, 4000.0)
            if len(seen):
                far = np.minimum(far, np.linalg.norm(nodes[:, None] - seen[None], axis=2).min(1))
            far = np.where(ok & ~used, far * rng.uniform(.75, 1.25, n), -1)
            k = int(far.argmax())
            if far[k] < 300:
                break
            d, prev = dijkstra(W, indices=k, return_predecessors=True)
            d[exits] += depth[exits]
            d[~used & ~np.isin(np.arange(n), exits)] = np.inf
            j = int(d.argmin())
            if not np.isfinite(d[j]):
                ok[k] = False
                continue
            chain, i = [j], j
            while i != k:
                i = int(prev[i])
                chain.append(i)
            mouth = not used[j]
            # Corners of a honeycomb zigzag. A real tubule runs straighter (tortuosity 1.04).
            p = spot[chain].copy()
            for _ in range(1):
                p[1:-1] = p[1:-1] * .4 + (p[:-2] + p[2:]) * .3
            if mouth:
                u = (p[0, 1:] - center[1:]) / R[1:] ** 2
                u = u / np.linalg.norm(u)
                rest = depth[j]
                p = np.vstack([p[0] + [0, *(u * max(0.0, rest - 300))], p]) if rest > 620 else p
            if len(p) < 2:
                used[k] = True
                if not mouth:
                    continue
                q = p[0] - [0, *(u * 450)]
                p = np.vstack([p[0], q])
            c = curve(p)
            if keep_out(c).any():
                ok[k] = False
                continue
            for a, b in zip(chain, p[-len(chain):]):
                spot[a] = b
            used[chain] = True
            seen = np.vstack([seen, c[:, 1:]])
            length += np.linalg.norm(np.diff(c, axis=0), axis=1).sum() + (300 if mouth else 0)
            made.append({"mouth": mouth, "path": np.round(p).astype(int).tolist()})
        out += made
    return out


class Planes(list):
    """x of every Z-disk, with the distance between them and the one that crosses the molecular region."""
    step = first = 0.0


def layout(c: dict, cfg: dict, center, box, nucleus) -> dict:
    """c: [context]. box: the molecular region, viewer frame. nucleus: {"center", "radii"}."""
    rng = np.random.default_rng(c.get("layout_seed", 5))
    R = np.array(c["cell_radii"], float)
    lo, hi = np.array(box[0], float), np.array(box[1], float)
    f = cfg["region"]["myofibril"]
    own = np.array([f["center"][2], -f["center"][1]], float)       # the region's myofibril: y, z here
    r_own = float(f["radius"])
    sarcomere = float(cfg["templates"]["sarcomere"].get("length_nm", 1800.0))
    x_z = float(f["z_disk_x"])
    d, rm = c.get("myofibril_width", 1400.0), c.get("mitochondrion_radius", 290.0)
    ry, rz = R[1] - SKIN, R[2] - SKIN

    # Myofibril rows: a loosened hexagonal grid over the cross-section, around the region's own myofibril.
    pts = []
    n = int(2.4 * R[2] / d) + 3
    for j in range(-n, n + 1):
        for i in range(-n, n + 1):
            p = own + [j * d * .866, (i + .5 * (j % 2)) * d]
            if i or j:
                p = p + rng.normal(0, d * .10, 2)
            q = (p - center[1:]) / [ry - d * .22, rz - d * .22]
            if q @ q < 1:
                pts.append(p)
    fib_rows = np.array(pts)

    # Mitochondrion rows fill the corners where three myofibrils meet, sized to the measured share.
    from scipy.spatial import Delaunay
    rim = np.column_stack([np.cos(np.linspace(0, 6.28, 48, False)) * (ry + d * .42),
                           np.sin(np.linspace(0, 6.28, 48, False)) * (rz + d * .42)]) + center[1:]
    every = np.vstack([fib_rows, rim])
    mesh = Delaunay(every)
    corners = every[mesh.simplices].mean(1)
    area = math.pi * R[1] * R[2]
    fill = 1760.0 / sarcomere                   # length of a mitochondrion over its sarcomere
    q = (corners - center[1:]) / [ry - rm, rz - rm]
    clear = np.linalg.norm(np.maximum(np.maximum([lo[1], lo[2]] - corners, corners - [hi[1], hi[2]]), 0), axis=1) > rm + 40
    is_row = ((q ** 2).sum(1) < 1) & clear & (np.linalg.norm(corners - own, axis=1) > r_own + rm + 2 * GAP)
    mito_rows = corners[is_row]
    rad = rm * rng.uniform(.80, 1.16, len(mito_rows))
    for _ in range(80):                         # circles that would touch are pushed apart
        v = mito_rows[:, None] - mito_rows[None]
        l = np.linalg.norm(v, axis=2) + np.eye(len(mito_rows)) * 1e9
        least = rad[:, None] + rad[None] + 64
        push = np.where(l < least, (least - l) / 2, 0)[..., None] * v / l[..., None]
        mito_rows = mito_rows + push.sum(1) * .5

    # The rest of the cross-section goes to the nearest myofibril.
    gy = np.arange(center[1] - R[1], center[1] + R[1] + GRID, GRID)
    gz = np.arange(center[2] - R[2], center[2] + R[2] + GRID, GRID)
    Y, Z = np.meshgrid(gy, gz, indexing="ij")
    G = np.column_stack([Y.ravel(), Z.ravel()])
    from scipy.spatial import cKDTree
    inside = ((G - center[1:]) ** 2 / np.array([ry, rz]) ** 2).sum(1) < 1
    dq, iq = cKDTree(mito_rows).query(G, k=4)
    dm = (dq - rad[iq]).min(1)
    dist, who = cKDTree(fib_rows).query(G, k=2)
    k0 = int(np.linalg.norm(fib_rows - own, axis=1).argmin())
    d_own = np.linalg.norm(G - own, axis=1)
    near_box = np.linalg.norm(np.maximum(np.maximum([lo[1], lo[2]] - G, G - [hi[1], hi[2]]), 0), axis=1) < 30
    owner = who[:, 0].copy()
    seam = (dist[:, 1] ** 2 - dist[:, 0] ** 2) / (2 * np.linalg.norm(fib_rows[who[:, 0]] - fib_rows[who[:, 1]], axis=1))
    free = inside & (dm > GAP + 14) & (seam > GAP) & ~near_box & (d_own > r_own + 2 * GAP)
    owner[~free | (owner == k0)] = -1
    # What each myofibril can see of its own ground, all the way round.
    outlines, rows = [], []
    a = np.arange(ANGLES) / ANGLES * 2 * math.pi
    ray = np.column_stack([np.cos(a), np.sin(a)])
    own_img = owner.reshape(Y.shape)
    for k, p in enumerate(fib_rows):
        if k == k0:
            outlines.append(np.full(ANGLES, r_own))
            rows.append(p)
            continue
        r = np.zeros(ANGLES)
        go = np.ones(ANGLES, bool)
        for step in np.arange(GRID, d * 1.6, GRID / 2):
            q = p + ray * step
            i = np.round((q - [gy[0], gz[0]]) / GRID).astype(int)
            ok = (i >= 0).all(1) & (i < own_img.shape).all(1)
            hit = np.zeros(ANGLES, bool)
            hit[ok] = own_img[i[ok, 0], i[ok, 1]] == k
            go &= hit
            if not go.any():
                break
            r[go] = step
        r = (np.roll(r, 1) + 2 * r + np.roll(r, -1)) / 4 * .995          # round the corners a little
        if (r ** 2).mean() * math.pi > 90000:                            # slivers are left as open space
            rows.append(p)
            outlines.append(r)
    share_f = sum((r ** 2).mean() * math.pi for r in outlines) / area

    # Around the nucleus the rows part. Its poles hold the Golgi apparatus and loose mitochondria.
    nc, nr = np.array(nucleus["center"], float), np.array(nucleus["radii"], float)
    zone = nr + [2600.0, 260.0, 260.0]

    def blocked(p, pad):
        q = (np.asarray(p) - nc) / (zone + pad)
        return (q ** 2).sum(-1) < 1

    def end(y, z, r):
        """How far from the middle a row at (y, z) can reach before the cell's end closes in."""
        rho = math.hypot((y - center[1]) / R[1], (z - center[2]) / R[2]) + (r + 60) / R[1:].min()
        return R[0] * max(0.0, 1 - min(rho, 1.0) ** 8) ** (1 / 8) - 250

    # T-tubules enter at the Z-disks and run in the seams. The first one opens beside the molecular region.
    rt = c.get("t_tubule_diameter", 317.0) / 2
    nodes = corners.copy()
    nodes[is_row] = mito_rows
    links = [(i, int(j)) for i, nb in enumerate(mesh.neighbors) for j in nb if j > i]
    planes = Planes(x_z + i * sarcomere for i in range(int(-R[0] / sarcomere) - 1, int(R[0] / sarcomere) + 2)
                    if abs(x_z + i * sarcomere - center[0]) < R[0] - 900)
    planes.step, planes.first = sarcomere, x_z
    side = np.sign(own[1] - (lo[2] + hi[2]) / 2) or 1.0
    beside = (lo[2] if side > 0 else hi[2]) - side * (rt + c.get("t_tubule_offset", 185.0))
    top = center[1] + R[1]

    def keep_out(p):
        p = np.atleast_2d(p)
        near = np.linalg.norm(np.maximum(np.maximum(lo - p, p - hi), 0), axis=1) < rt + 150
        return near | (np.linalg.norm(p[:, 1:] - own, axis=1) < r_own + rt + 20) & (p[:, 0] > lo[0] - 900) & (p[:, 0] < hi[0] + 900) | blocked(p, rt)

    first = {"mouth": True, "path": [[round(x_z), round(top - 300), round(beside)], [round(x_z) - 14, round(top - 900), round(beside - side * 30)],
                                     [round(x_z) + 10, round(top - 1500), round(beside - side * 130)], [round(x_z), round(top - 2150), round(beside - side * 60)]]}
    tt = tubules(rng, nodes, links, center, R, lambda x: max(0.0, 1 - min(abs(x - center[0]) / R[0], 1.0) ** 8) ** (1 / 8),
                 planes, rt, c.get("t_tubule_share", 0.0), keep_out, first) if c.get("t_tubule_share") else []
    lines = [curve(t["path"]) for t in tt]
    lips = []                                   # the last stretch, from the first point of a path out to its opening
    for q, t in zip(lines, tt):
        if t["mouth"]:
            u = (q[0, 1:] - center[1:]) / R[1:] ** 2
            lips.append(q[0] + np.arange(0, 451, 30)[:, None] * np.array([0, *(u / np.linalg.norm(u))]))
    T = np.vstack(lines + lips) if lines else np.zeros((0, 3))
    plane_of = np.round((T[:, 0] - x_z) / sarcomere).astype(int)
    by_plane = {i: T[plane_of == i] for i in np.unique(plane_of)}

    def reach_x(y, z, r, i, pad=CLEAR):
        """How far the center of a round body of radius r at (y, z) must stay before and after Z-disk i for the
        tubules there. (0, 0) if none is in reach."""
        q = by_plane.get(i)
        if q is None:
            return 0.0, 0.0
        s2 = (r + rt + pad) ** 2 - (q[:, 1] - y) ** 2 - (q[:, 2] - z) ** 2
        near = s2 > 0
        if not near.any():
            return 0.0, 0.0
        s, off = np.sqrt(s2[near]), q[near, 0] - (x_z + i * sarcomere)
        return float(max(0.0, (s - off).max())), float(max(0.0, (s + off).max()))

    mito = []
    half = sarcomere * fill / 2
    for (y, z), rm_ in zip(mito_rows, rad):
        e = end(y, z, rm_)
        shift = rng.normal(0, 12)
        for i in range(int(-R[0] / sarcomere) - 1, int(R[0] / sarcomere) + 2):
            L = 2 * half * rng.uniform(.96, 1.0)
            x = x_z + (i + .5) * sarcomere + shift + rng.normal(0, 6)
            if abs(x - center[0]) + half > e:
                continue
            t = np.column_stack([x + np.linspace(-half, half, 9), np.full(9, y), np.full(9, z)])
            if blocked(t, rm_).any():
                continue
            r = rm_ * rng.uniform(.93, 1.0)
            a, b = x - L / 2, x + L / 2         # shorter where a T-tubule crosses its row
            g0, g1 = reach_x(y, z, r, i)[1], reach_x(y, z, r, i + 1)[0]
            a = max(a, x_z + i * sarcomere + g0 - r) if g0 else a
            b = min(b, x_z + (i + 1) * sarcomere - g1 + r) if g1 else b
            mito.append([round((a + b) / 2), round(y), round(z), round(b - a), round(r)])
    # Lipid droplets take part of a mitochondrion's place, most of them beside a T-tubule.
    drops, goal, got = [], c.get("lipid_droplet_share", 0.0) * area * 2 * R[0] * .985, 0.0
    M = np.array(mito, float).reshape(-1, 5)
    skin_d = (1 - np.hypot((M[:, 1] - center[1]) / R[1], (M[:, 2] - center[2]) / R[2])) * R[1:].mean()
    outer = skin_d < 1300
    tree = cKDTree(T) if len(T) else None
    want, close = c.get("lipid_droplets_near_surface", .29), c.get("lipid_droplets_near_t_tubule", .59)
    pools = {"edge": [], "near": [], "far": []}
    for k in rng.permutation(len(M)) if goal else []:
        x, y, z, L, r = M[k]
        rd = min(r * rng.uniform(.88, 1.0), (L - CLEAR - 480) / 2)
        if rd < 300 or (abs(x) < 1400 and np.hypot(y - own[0], z - own[1]) < 1500):
            continue
        ends = [tree.query([x + q * (L / 2 - rd), y, z])[0] - rt for q in (-1, 1)] if tree is not None else [1e9, 1e9]
        lone = max(ends) >= 500                 # nm from its center, as the scan counted: one end of this place lies away from every tubule
        s_ = -1 if (ends[0] < ends[1]) != lone else 1
        pools["edge" if outer[k] else "far" if lone else "near"].append((k, rd, s_))
    n = {"edge": 0, "near": 0, "far": 0}
    while got < goal:
        inner = n["near"] + n["far"]
        kind = "edge" if n["edge"] < want * (len(drops) + 1) else "near" if n["near"] < close * (inner + 1) else "far"
        if not pools[kind]:
            break
        k, rd, s_ = pools[kind].pop()
        x, y, z, L, r = M[k]
        left = L - 2 * rd - CLEAR
        n[kind] += 1
        drops.append([round(x + s_ * (L / 2 - rd)), round(y), round(z), round(rd)])
        mito[k] = [round(x - s_ * (L - left) / 2), round(y), round(z), round(left), round(min(r, left / 2))]
        got += 4 / 3 * math.pi * rd ** 3
    n_rows = len(mito)
    for _ in range(4000):                       # loose ones at the poles
        s = rng.choice([-1, 1])
        p = nc + [s * (nr[0] + rng.uniform(300, 2300)), *rng.uniform(-1, 1, 2) * 1500]
        r, L = 230.0, rng.uniform(600, 1000)
        t = p + np.linspace(-L / 2, L / 2, 5)[:, None] * [1, 0, 0]
        if not blocked(t, -r - 60).all() or (((t - nc) / (nr + r + 90)) ** 2).sum(1).min() < 1:
            continue
        if s == math.copysign(1, center[0] - nc[0]) and np.hypot(p[1] - nc[1], p[2] - nc[2]) < 1000:
            continue                            # the Golgi stack sits here
        M = np.array(mito[n_rows:]) if len(mito) > n_rows else None
        if M is not None and (np.linalg.norm((M[:, :3] - p) / [2.0, 1, 1], axis=1) < 2 * r + 80).any():
            continue
        mito.append([round(p[0]), round(p[1]), round(p[2]), round(L), r])

    # Reticulum runs along the seams between rows, as far apart as its measured closeness is unknown.
    P = np.array(rows)
    O = np.array(outlines)

    def room(q):
        v = q - P
        l = np.linalg.norm(v, axis=1)
        j = np.round(np.arctan2(v[:, 1], v[:, 0]) / (2 * math.pi) * ANGLES).astype(int) % ANGLES
        return min((l - O[np.arange(len(P)), j]).min(), (np.linalg.norm(mito_rows - q, axis=1) - rad).min())
    sr: list = []
    for i in rng.permutation(np.flatnonzero(inside & ~near_box)):
        q = G[i]
        if room(q) < 27 or any(math.hypot(q[0] - s[0], q[1] - s[1]) < 420 for s in sr):
            continue
        e = end(*q, 25)
        for side in (-1, 1):
            # Stop at the nucleus zone, if this line meets it.
            h = ((q - nc[1:]) / (zone[1:] + 40)) ** 2
            if h.sum() < 1:
                w = zone[0] * math.sqrt(1 - h.sum()) + 60
                a0, a1 = (center[0] - e, nc[0] - w) if side < 0 else (nc[0] + w, center[0] + e)
            elif side < 0:
                a0, a1 = center[0] - e, center[0] + e
            else:
                continue
            if a1 - a0 > 800:
                sr.append([round(float(q[0])), round(float(q[1])), round(a0), round(a1)])
        if len(sr) > 700:
            break
    lines_sr = len(sr)
    cut = []                                    # a line of reticulum stops at every T-tubule it meets
    for y, z, a, b in sr:
        for i in range(math.floor((a - x_z) / sarcomere), math.ceil((b - x_z) / sarcomere) + 1):
            before, after = reach_x(y, z, 25, i, 14)
            x = x_z + i * sarcomere
            if before + after and a < x + after and b > x - before:
                if x - before - a > 300:
                    cut.append([y, z, a, round(x - before)])
                a = round(x + after)
        if b - a > 300:
            cut.append([y, z, a, b])
    sr = cut
    vol = area * 2 * R[0] * .985
    share_m = sum(math.pi * r * r * (L - 2 * r) + 4 / 3 * math.pi * r ** 3 for *_, L, r in mito) / vol
    # T-tubules bite into the myofibrils beside them. Take that part off.
    tv = sum(np.linalg.norm(np.diff(q, axis=0), axis=1).sum() + 300 * t["mouth"] for q, t in zip(lines, tt)) * math.pi * rt ** 2
    if len(T):
        q = np.vstack(lines)
        q = q[rng.integers(0, len(q), 20000)]
        a_ = rng.uniform(0, 2 * math.pi, len(q))
        w = rt * np.sqrt(rng.uniform(0, 1, len(q))) * np.cos(a_)      # sideways, about half of it off the plane
        q = q[:, 1:] + np.column_stack([w * np.cos(3 * a_), w * np.sin(3 * a_)])
        v = q[:, None] - P[None]
        j = np.round(np.arctan2(v[..., 1], v[..., 0]) / (2 * math.pi) * ANGLES).astype(int) % ANGLES
        bite = (np.linalg.norm(v, axis=2) < O[np.arange(len(P))[None], j]).any(1).mean()
        share_f -= bite * tv / vol
    apart = []
    for i, q in by_plane.items():               # from the points farthest from any tubule to the nearest one
        if abs(x_z + i * sarcomere - nc[0]) > zone[0] and abs(x_z + i * sarcomere - center[0]) < R[0] * .8:
            H = G[inside][::23]
            d_ = cKDTree(q[:, 1:]).query(H)[0]
            apart.append(d_[[d_[i_] == d_[nb].max() for i_, nb in enumerate(cKDTree(H).query_ball_point(H, 700))]])
    turn = [np.linalg.norm(np.diff(q, axis=0), axis=1).sum() / np.linalg.norm(q[-1] - q[0]) for q in lines if np.linalg.norm(q[-1] - q[0]) > 2000]
    drawn = {"myofibrils": len(rows), "mitochondria": len(mito), "reticulum_tubules": lines_sr,
             "t_tubule_share": round(float(tv / vol), 4), "t_tubule_mouths": sum(t["mouth"] for t in tt), "t_tubule_length_um": round(tv / (math.pi * rt ** 2) / 1000),
             "t_tubule_midpoint_um": round(float(np.concatenate(apart).mean()) / 1000, 2) if apart else 0,
             "t_tubule_tortuosity": round(float(np.median(turn)), 3) if turn else 0,
             "lipid_droplets": len(drops), "lipid_droplet_share": round(float(got / vol), 4),
             "lipid_droplets_near_surface": round(n["edge"] / max(1, len(drops)), 2),
             "lipid_droplets_near_t_tubule": round(n["near"] / max(1, n["near"] + n["far"]), 2),
             "myofibril_share": round(float(share_f), 3), "mitochondria_share": round(float(share_m), 3),
             "sarcomeres_long": int(2 * R[0] / sarcomere)}
    return {"sarcomere": sarcomere, "z_disk_x": x_z, "angles": ANGLES,
            "fibrils": [[round(float(p[0])), round(float(p[1])), *np.round(r).astype(int).tolist()] for p, r in zip(rows, outlines)],
            "zone": {"center": nc.tolist(), "radii": zone.tolist()}, "mitochondria": mito, "sr": sr,
            "tubules": {"radius": rt, "items": tt}, "droplets": drops, "drawn": drawn}

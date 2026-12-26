"""The flagellum of E. coli: motor, hook and filament from measured structures, split by what turns and what stands still.

Motor frame: +z points out of the cell along the motor's axis, z=0 is the middle of the outer membrane. Units are nm.

Sources
  8WO5  whole motor with rod and hook, in the state that drives swimming. Salmonella (Tan 2024, 10.1038/s41422-024-01017-z)
  8UCS  drive unit, five MotA around two MotB, holding on to FliG. Clostridium sporogenes (Johnson 2024, 10.1038/s41564-024-01630-z)
  8CXM  filament core of E. coli K-12 in the corkscrew it swims with (Kreutzberger 2022, 10.1016/j.cell.2022.08.009)
  AF-P04949  the same flagellin, for the outer part that 8CXM does not resolve
  Turning rates and the size of the corkscrew: Darnton 2007, 10.1128/JB.01501-06
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from holocyte.strands import _fit, _trace, move

CACHE = Path(__file__).resolve().parents[1] / "data/cache/flagellum"
# Axis of the rings in 8WO5, and the middle of the outer membrane. The two membranes of the motor lie about 28 nm apart, those of
# our cell 30 nm, so the motor sits 2 nm deeper than its L ring alone would put it and each membrane is off by about 1 to 2 nm.
CENTER = np.array([44.0, 44.0, 67.5])
TEETH = 34                                # FliG in one ring of 8WO5
DRIVES = 11                               # drive units around one motor (Leake 2006, 10.1038/nature05135)
PITCH, RADIUS, LENGTH = 2220.0, 195.0, 7100.0      # filament while it turns (Darnton 2007, Table 3)
HOOK = 55.0                               # length of the hook in Salmonella (Kinoshita 2020, 10.1038/s41598-020-57782-5)
RATE = 163.0                              # turns of the motor per second in a swimming cell (Darnton 2007, Table 1)

GROUPS = {   # 8WO5 entity -> part. Everything that turns together is one part
    "ring": ("FliG", "FliM", "FliN"), "base": ("FliF", "FliP", "FliQ", "FliR"),
    "rod": ("FliE", "FlgB", "FlgC", "FlgF", "FlgG"), "bearing": ("FlgH", "FlgI"), "hook": ("FlgE",)}
ENTITY = {"1": "FlgG", "2": "FlgH", "3": "FlgB", "4": "FliE", "5": "FlgF", "6": "FliF", "7": "FliQ", "8": "FliR", "9": "FliP",
          "10": "FlgC", "11": "FlgE", "12": "FlgI", "13": "FliN", "14": "FliG", "15": "FliM"}


def motor():
    """{part: rows of x, y, z, radius, shade} and the C-alpha trace of every FliG and FlgE chain."""
    rows, last = {}, None
    head = []
    for ln in (CACHE / "8wo5.cif").open():
        if ln.startswith("_atom_site."):
            head.append(ln.strip()[11:])
        elif ln.startswith("ATOM"):
            t = ln.split()
            if last is None:
                last = {k: head.index(k) for k in ("label_atom_id", "label_entity_id", "auth_asym_id", "Cartn_x", "Cartn_y", "Cartn_z", "auth_seq_id")}
            if t[last["label_atom_id"]] != "CA":
                continue
            rows.setdefault((ENTITY[t[last["label_entity_id"]]], t[last["auth_asym_id"]]), []).append(
                [float(t[last[k]]) / 10 for k in ("Cartn_x", "Cartn_y", "Cartn_z")])
    chains = {k: np.array(v) - CENTER for k, v in rows.items()}
    parts = {}
    for part, genes in GROUPS.items():
        out = []
        for i, g in enumerate(genes):
            for k, (c, p) in enumerate(sorted((c, p) for (gene, c), p in chains.items() if gene == g)):
                out.append(np.column_stack([p, np.full(len(p), .34), np.full(len(p), 8 * ((2 * i + k % 2) % 5))]))
        parts[part] = np.concatenate(out)
    counts = {g: sum(1 for (gene, _) in chains if gene == g) for g in ENTITY.values()}
    return parts, chains, counts


FAR = {"hook": [[-1.1, 8.4], [1.1, 8.4]], "filament": [[-2.7, 10.6], [2.7, 10.6]]}   # beads that stand for one piece from afar: height, radius


def hook_ring(chains):
    """Eleven FlgE, one turn of the hook, centered on its axis. Returns rows, rise and turn from ring to ring, height in the motor."""
    e = sorted((p for (g, _), p in chains.items() if g == "FlgE"), key=lambda p: p[:, 2].mean())
    # neighbors along the 1-start helix; eleven of them bring the next ring
    r, t = [], []
    for i in range(len(e) - 11):
        d = Rotation.from_matrix(move(e[i], e[i + 11])[0]).as_rotvec()[2]
        r.append(d)
        t.append(e[i + 11][:, 2].mean() - e[i][:, 2].mean())
    ring = e[:11]
    z = np.mean([p[:, 2].mean() for p in ring])
    rows = np.concatenate([np.column_stack([p - [0, 0, z], np.full(len(p), .34), np.full(len(p), 8 * (k % 3))]) for k, p in enumerate(ring)])
    return rows, float(np.mean(t)), float(np.mean(r)), float(z)


def flagellin():
    """One whole flagellin: measured core, and the outer part of the AlphaFold model fitted on it. Rows and fit error."""
    core = _trace(CACHE / "8cxm.cif")
    seq, xyz, num = _trace(CACHE / "AF-P04949.cif")["A"]
    chains = list(core.values())
    s0, x0, n0 = max(chains, key=lambda v: len(v[0]))
    # D1 carries the outer part, so fit on what lies beside it rather than on the long ends
    gap = int(np.argmax(np.diff(n0)))
    left, right = n0[gap], n0[gap + 1]
    shift = 0 if s0[:20] in seq[n0[0] - 1:n0[0] + 25] else 1        # numbering with or without the first residue
    near = [i for i, n in enumerate(n0) if left - 45 <= n <= left or right <= n <= right + 45]
    idx = [n0[i] - 1 + shift for i in near]
    r, t = move(xyz[idx], x0[near])
    rms = float(np.sqrt((((xyz[idx] @ r.T + t) - x0[near])**2).sum(1).mean()))
    outer = xyz[left + shift:right - 1 + shift] @ r.T + t
    return core, outer, rms, (len(s0), len(outer))


def filament_piece(n=22):
    """n flagellins, about 10 nm of filament, axis along +z. The curve comes from how the pieces are laid."""
    core, outer, rms, sizes = flagellin()
    chains = [v for v in core.values()]
    # Axis from eleven neighbors at a time, one full turn. Rise and turn are averages over the whole model: in a filament
    # that is curved the single steps differ from side to side.
    mid = np.array(sorted((v[1].mean(0) for v in chains), key=lambda p: p[2]))
    line = np.array([mid[i:i + 11].mean(0) for i in range(len(mid) - 10)])
    rise = float(np.linalg.norm(line[-1] - line[0]) / (len(line) - 1))
    a = np.unwrap(np.arctan2(*(mid - line.mean(0))[:, [1, 0]].T))
    ang = float(np.mean(np.diff(a) % (2 * np.pi)))
    c, ax = line.mean(0) * [1, 1, 0], (line[-1] - line[0]) / np.linalg.norm(line[-1] - line[0])
    first = max(core, key=lambda k: len(core[k][0]))
    one = np.concatenate([core[first][1], outer])
    # turn the axis exactly onto z before repeating
    one = Rotation.align_vectors([[0, 0, 1]], [ax])[0].apply(one - [c[0], c[1], one[:, 2].mean()])
    out = []
    for k in range(n):
        p = Rotation.from_rotvec([0, 0, ang * k]).apply(one) + [0, 0, rise * (k - (n - 1) / 2)]
        out.append(np.column_stack([p, np.full(len(p), .34), np.full(len(p), 8 * (k % 3))]))
    rows = np.concatenate(out)
    rows[:, 2] -= rows[:, 2].mean()
    return rows, dict(step=float(rise * n), turn=float(ang * n), twist=float(np.degrees(ang)), rise=float(rise), rms=rms, sizes=sizes,
                      subunits=n)


def drive_unit():
    """MotA ring and MotB pair with their own axis on +z, and where that axis stands beside the C ring."""
    u = _trace(CACHE / "8ucs.cif")
    w = {k: v for k, v in _trace(CACHE / "8wo5.cif").items()}
    _, chains, _ = motor()
    g = sorted(c for (gene, c) in chains if gene == "FliG")[0]
    s, x, num = w[g]
    k = num >= 180
    ref = ("".join(np.array(list(s))[k]), x[k] - CENTER)
    a = [c for c, v in u.items() if len(v[0]) > 200]
    b = [c for c, v in u.items() if len(v[0]) < 60]
    fits = []
    for c in (c for c in u if c not in a and c not in b):
        r, t, rms, n = _fit((u[c][0], u[c][1]), ref)
        fits.append((rms, n, r, t))
    rms, n, r, t = min(fits, key=lambda f: f[0])
    A = [u[c][1] @ r.T + t for c in a]
    B = [u[c][1] @ r.T + t for c in b]
    mid = np.concatenate(A).mean(0)
    # axis of the pentamer: the normal of the plane through its five chain centers
    ax = np.linalg.svd(np.array([p.mean(0) for p in A]) - mid)[2][2]
    ax = ax if ax[2] > 0 else -ax
    tilt = float(np.degrees(np.arccos(ax[2])))
    # Stand it upright in the membrane, turning about its foot so that it keeps its hold on the ring
    allp = np.concatenate(A)
    foot = mid + ax * ((allp - mid) @ ax).min()
    up = Rotation.align_vectors([[0, 0, 1]], [ax])[0]
    A = [up.apply(p - foot) + foot for p in A]
    B = [up.apply(p - foot) + foot for p in B]
    mid = np.concatenate(A).mean(0)
    shade = lambda ps, n: np.concatenate([np.column_stack([p - [mid[0], mid[1], 0], np.full(len(p), .34), np.full(len(p), 8 * (i % n))]) for i, p in enumerate(ps)])
    return shade(A, 5), shade(B, 2), dict(at=[float(mid[0]), float(mid[1])], rms=rms, pairs=n, tilt=tilt)


def frames(normal):
    """Rotation that takes the motor frame to one with +z along normal."""
    n = np.asarray(normal, float) / np.linalg.norm(normal)
    x = np.cross(n, [0, 0, 1.0])
    x /= np.linalg.norm(x)
    return Rotation.from_matrix(np.stack([x, np.cross(n, x), n], axis=1))


def turned(n, e, f):
    """Direction a share f of the way from n to e."""
    w = np.arccos(np.clip(n @ e, -1, 1))
    return n if w < 1e-6 else (np.sin((1 - f) * w) * n + np.sin(f * w) * e) / np.sin(w)


def centerline(start, normal, z0, lane, reach=2600.0):
    """The line the hook and filament turn about: out along the motor, round the bend of the hook, then back along the cell
    and in to its lane (y, z) of the bundle. Points every nm of length, with their directions."""
    n, e = np.asarray(normal, float), np.array([-1.0, 0, 0])
    p, pts = np.asarray(start, float) + n * z0, []
    ease = lambda x: x * x * (3 - 2 * x)
    straight = 8.0
    for u in np.arange(0, HOOK):
        pts.append(p.copy())
        p = p + turned(n, e, ease(np.clip((u - straight) / (HOOK - straight), 0, 1)))
    base = p.copy()
    for u in np.arange(0, LENGTH):
        w = np.clip(u / reach, 0, 1)
        w = w**3 * (w * (6 * w - 15) + 10)
        pts.append(np.array([base[0] - u, *(base[1:] + w * (np.asarray(lane) - base[1:]))]))
    c = np.array(pts)
    d = np.gradient(c, axis=0)
    return c, d / np.linalg.norm(d, axis=1)[:, None]


def lanes(starts, radius=45.0):
    """One lane of the bundle for each filament, side by side in the order they stand around the cell. The spacing is drawn."""
    order = np.argsort([np.arctan2(p[2], p[1]) for p in starts])
    out = np.zeros((len(starts), 2))
    for k, i in enumerate(order):
        a = np.arctan2(starts[order[0]][2], starts[order[0]][1]) + 2 * np.pi * k / len(starts)
        out[i] = radius * np.cos(a), radius * np.sin(a)
    return out


def filament_path(start, normal, z0, lane):
    """Center line and the corkscrew around it at rest. The corkscrew is left-handed and in step between filaments, as in a
    bundle, so that they never cross. It opens over the first micrometer, which is drawn."""
    c, d = centerline(start, normal, z0, lane)
    h = int(HOOK)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(c, axis=0), axis=1))]
    u = np.clip(s - h, 0, None)
    amp = RADIUS * (1 - np.exp(-(u / 520)**1.6))
    phi = 2 * np.pi * c[:, 0] / PITCH        # falls as the filament runs back along -x: left-handed about its own direction
    e1 = np.array([0, 1.0, 0]) - d * d[:, 1:2]
    e1 /= np.linalg.norm(e1, axis=1)[:, None]
    e2 = np.cross(d, e1)
    return c, d, c + amp[:, None] * (np.cos(phi)[:, None] * e1 + np.sin(phi)[:, None] * e2)


def lay(path, first, step, turn, stop, quats=True):
    """Poses every `step` nm along a path given every nm or so: index into the path, position, quaternion."""
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
    at = np.arange(first, min(stop, s[-1]), step)
    pos = np.stack([np.interp(at, s, path[:, k]) for k in range(3)], 1)
    t = np.stack([np.interp(at, s, np.gradient(path[:, k], s)) for k in range(3)], 1)
    t /= np.linalg.norm(t, axis=1)[:, None]
    u = np.cross(t[0], [0, 0, 1.0])
    q = []
    for k, d in enumerate(t):
        u = u - d * (u @ d)
        u /= np.linalg.norm(u)
        x = Rotation.from_rotvec(d * turn * k).apply(u)
        q.append(Rotation.from_matrix(np.stack([x, np.cross(d, x), d], axis=1)).as_quat())
    return np.interp(at, s, np.arange(len(path))), pos, np.array(q)

"""Filaments of the hand-authored scenes: microtubules and neurofilaments of a neuron, the bacterial skeleton.

Each filament is a path of points. Far away the scene shows it as a row of beads. Close up the viewer lays the
repeating piece made here along the same path (strandDetail in viewer/viewer.js), so both scales show one object.
Pieces have the filament axis along +z and are centered on it.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

ROOT = Path(__file__).resolve().parents[1]
DIMER = 8.1      # nm along one protofilament


def smooth(points, step):
    """Points every `step` nm along a path given as an array of points."""
    p = np.asarray(points, float)
    d = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    s = np.arange(0, d[-1], step)
    return np.stack([np.interp(s, d, p[:, k]) for k in range(p.shape[1])], 1)


def frames(path):
    """Tangent and two side directions at each point, carried along so that nothing twists by itself."""
    t = np.gradient(path[:, :3], axis=0)
    t /= np.linalg.norm(t, axis=1)[:, None]
    u = np.cross(t[0], [0, 0, 1.0])
    u /= np.linalg.norm(u)
    out = []
    for k in t:
        u = u - k * (u @ k)
        u /= np.linalg.norm(u)
        out.append((k, u, np.cross(k, u)))
    return out


def microtubule_ring():
    """One 8.1 nm turn of a microtubule: 13 alpha/beta tubulin dimers, read off the microtubule packed in the
    T cell scene (holocyte/region.py, 13 protofilaments, B lattice). Rows of x, y, z, radius, shade."""
    ref = ROOT / "data/build/human_tcell/scene"
    d = json.loads((ref / "scene.json").read_text())
    inst = np.fromfile(ref / "instances.bin", "<f4").reshape(-1, 8)
    res = np.fromfile(ref / "shapes_residue.bin", "<f4").reshape(-1, 5)
    y0, z0 = d["context"]["macro"]["region_mt"]
    out = []
    wall = {t["wall"]: t for t in d["types"] if t.get("wall")}
    rows = inst[np.isin(inst[:, 7], [t["id"] for t in wall.values()])]
    x0 = rows[:, 0].min() + 20
    pf = np.round(np.arctan2(rows[:, 2] - z0, rows[:, 1] - y0) / (2 * np.pi) * 13).astype(int) % 13
    for k in range(13):
        for part, t in wall.items():
            mine = rows[(pf == k) & (rows[:, 7] == t["id"]) & (rows[:, 0] >= x0)]
            r = mine[mine[:, 0].argmin()]
            a, n = t["lod"]["residue"]
            p = Rotation.from_quat(r[3:7]).apply(res[a:a + n, :3]) + r[:3] - [x0 + DIMER / 2, y0, z0]
            # filament axis x becomes z
            out.append(np.column_stack([p[:, 1], p[:, 2], p[:, 0], res[a:a + n, 3], np.full(n, 8 * (0 if part == "alpha" else 2))]))
    return np.concatenate(out), {k: t["gene"] for k, t in wall.items()}


def neurofilament(L=20.0, seed=5):
    """20 nm of a neurofilament: the 10 nm core of every intermediate filament, with the long side arms that
    give these filaments their brush. How each arm bends is drawn."""
    from holocyte.scene_region import intermediate_filament_segment
    core = intermediate_filament_segment(L)
    rng = np.random.default_rng(seed)
    out = [core]
    for i in range(5):
        a, z = i * 2.4, -L / 2 + (i + .5) * L / 5
        p, d = np.array([4.6 * np.cos(a), 4.6 * np.sin(a), z]), np.array([np.cos(a), np.sin(a), 0.])
        for _ in range(26):
            d = d + rng.normal(0, .45, 3) + .12 * np.array([np.cos(a), np.sin(a), 0])
            d /= np.linalg.norm(d)
            p = p + d * .62
            out.append(np.array([[*p, .42, 8]]))
    return np.concatenate(out)


def move(a, b):
    """Rotation and shift that lay points a on points b."""
    ca, cb = a.mean(0), b.mean(0)
    u, _, vt = np.linalg.svd((a - ca).T @ (b - cb))
    r = (u @ np.diag([1, 1, np.sign(np.linalg.det(u @ vt))]) @ vt).T
    return r, cb - r @ ca


def _fit(a, b, cut=.3, rounds=12):
    """Fit two C-alpha traces of related proteins. Pairs come from the sequences. Returns rotation, shift, rms, pairs used."""
    from holocyte.toga import align
    (sa, xa), (sb, xb) = a, b
    pairs = np.array(align(sa, sb))
    i, j = pairs.T
    keep = np.arange(len(pairs))
    for _ in range(rounds):
        r, t = move(xa[i[keep]], xb[j[keep]])
        miss = np.linalg.norm(xa[i] @ r.T + t - xb[j], axis=1)
        new = np.where(miss < max(cut, 1.5 * np.sqrt((miss[keep]**2).mean())))[0]
        if len(new) == len(keep) and (new == keep).all():
            break
        keep = new
    return r, t, float(np.sqrt((miss[keep]**2).mean())), len(keep)


def _trace(path):
    """{chain: (sequence, xyz in nm, residue numbers)} of a coordinate file."""
    from holocyte.structure import parse_mmcif_atoms
    from holocyte.toga import THREE
    out = {}
    for a in parse_mmcif_atoms(Path(path).read_text()):
        if a["atom"] == "CA" and not a["het"]:
            out.setdefault(a["chain"], []).append(a)
    return {c: ("".join(THREE.get(a["resn"], "X") for a in v), np.array([[a["x"], a["y"], a["z"]] for a in v]) / 10,
                np.array([int(a["resi"]) for a in v])) for c, v in out.items()}


def _stand(points, axis, face):
    """Turn points so the filament axis is +z and `face` (what touches the membrane) points along +x."""
    z = np.asarray(axis, float) / np.linalg.norm(axis)
    x = face - z * (face @ z)
    x /= np.linalg.norm(x)
    return points @ np.stack([x, np.cross(z, x), z], 1)


def mreb_chains(folder):
    """The same double filament as two lists of (sequence, C-alpha positions), to lay other MreB proteins onto."""
    beads, step, info = mreb_pair(folder)
    tm, = _trace(Path(folder) / "1JCG.cif").values()
    n = len(tm[0])
    return [(tm[0], beads[k * n:(k + 1) * n, :3]) for k in range(2)], step, dict(loop=info["loop"][0])


def mreb_pair(folder):
    """5.1 nm of an MreB double filament: two chains side by side, pointing opposite ways, as in the crystals of the
    Caulobacter protein (4CZJ). Each chain here is the Thermotoga one (1JCG) laid onto it. The loop that dips into the
    membrane (Leu93, Phe94; Salje 2011) points along +x on both. Returns rows of x, y, z, radius, shade, the step and a report."""
    pair, (tm, ) = _trace(Path(folder) / "4CZJ.cif"), _trace(Path(folder) / "1JCG.cif").values()
    parts, loops, rms = [], [], []
    for c in "AB":
        r, t, e, n = _fit(tm[:2], pair[c][:2])
        p = tm[1] @ r.T + t
        parts.append(p)
        loops.append(p[np.isin(tm[2], (93, 94))].mean(0))
        rms.append((round(e, 3), n))
    both = np.concatenate(parts)
    # the filament runs along the shortest cell edge, 5.15 nm
    out = _stand(both - both.mean(0), [1., 0, 0], np.mean(loops, 0) - both.mean(0))
    beads = np.column_stack([out, np.full(len(out), .34), np.repeat([0, 8], [len(p) for p in parts])])
    return beads, 5.1497, dict(rms=rms, loop=[round(float(v), 2) for v in _stand(np.array(loops) - both.mean(0), [1., 0, 0], np.mean(loops, 0) - both.mean(0))[:, 0]],
                               size=np.ptp(out, 0).round(1).tolist())


def ftsz_piece(folder):
    """One step of an FtsZ filament (Klebsiella pneumoniae, 8IBN, cryo-EM). The end of the chain, which ties it to the
    membrane through a flexible linker, points along +x."""
    ch = _trace(Path(folder) / "8IBN.cif")
    names = sorted(ch)
    cen = np.array([ch[c][1].mean(0) for c in names])
    order = np.argsort((cen - cen.mean(0)) @ np.linalg.svd(cen - cen.mean(0))[2][0])
    cen = cen[order]
    names = [names[i] for i in order]
    axis = cen[-1] - cen[0]
    step = np.linalg.norm(axis) / (len(cen) - 1)
    mid = names[len(names) // 2]
    p = ch[mid][1]
    out = _stand(p - p.mean(0), axis, p[-1] - p.mean(0))
    r, _ = move(ch[names[1]][1], ch[names[2]][1])
    turn = np.degrees(np.arccos(np.clip((np.trace(r) - 1) / 2, -1, 1)))
    return np.column_stack([out, np.full(len(out), .34), np.zeros(len(out))]), float(step), dict(turn=round(float(turn), 1), end=ch[mid][2][-1].item(), size=np.ptp(out, 0).round(1).tolist())

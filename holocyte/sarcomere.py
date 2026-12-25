"""The sarcomere of a heart muscle cell, built as one repeating tile.

A myofibril is close to a crystal: the same sarcomere, end to end, with its filaments on a lattice. So
one sarcomere is built here, periodic in all three directions, and both the molecular region and every
other myofibril in the cell are filled from it.

Spacings come from cryo-electron tomography of sarcomeres inside intact cardiomyocytes (Burbaum et al.
2021, Nat Commun 12:4086, doi 10.1038/s41467-021-24049-0). Those cells are neonatal rat, and the scene
says so; the authors note agreement with X-ray diffraction of adult mammalian heart.

    thick filaments   hexagonal lattice, 45.1 +/- 3.8 nm apart
    thin filaments    at the trigonal positions, 26.0 +/- 2.4 nm from a thick filament
                      (45.1 / sqrt(3) = 26.0, so this restates the spacing and does not test it)
    sarcomere         1.8 +/- 0.2 um long, Z-disk 100 to 140 nm wide, I-band 240 to 300 nm
    bare zone         about 140 nm at the M-line, where the thick filaments carry no heads

The filaments themselves are structures, cut to one repeat so that copies placed end to end continue:

    8G4L  human cardiac thick filament, 43 nm: 18 myosin heavy chains, titin and MyBP-C
    6KN7  human cardiac thin filament, 38 nm: 14 actins, tropomyosin and troponin without calcium
    4D1E  human alpha-actinin-2 dimer, which links thin filaments in the Z-disk
    3B43  six Ig domains of titin's I-band spring (rabbit; the human one is not solved at this length)

Drawn, not measured: how filaments weave inside the Z-disk (here they end at its middle and alpha-actinin
crosses it), where each Z-disk and M-band protein sits, and the protein between the filaments. Thin
filaments are cut at the M-line; in life they pass it in a sarcomere this short.

Tile frame: x along the filaments with a Z-disk at x = 0 and the M-line at half the length, y and z across.
"""
from __future__ import annotations

import math

import numpy as np

from . import region as RG
from . import shapes as SH
from . import structure as S

THICK_SPACING = 45.1
Z_DISK = 120.0
I_BAND = 270.0
BARE_ZONE = 140.0
THICK_REPEAT = 43.0
THICK_AXIS = (43.49, 43.49)       # nm, the threefold axis of 8G4L, which runs along z
THICK_MID = 38.0                  # nm, middle of the stretch of 8G4L that holds every chain
MYBPC_REPEATS = range(2, 11)      # nine stripes of MyBP-C in each half of the A-band
HEAVY_PER_REPEAT = 18             # heavy chains in 43 nm: three crowns of three two-chain molecules
SCHEMATIC = "ordered lattice (holocyte/sarcomere.py)"

URL = "https://files.rcsb.org/download/{}.cif.gz"


# ---------------------------------------------------------------- filament segments
def _xyz(atoms):
    return np.array([[a["x"], a["y"], a["z"]] for a in atoms], float) / 10.0


def _slab(atoms, along, half):
    """Whole residues whose center lies within half of the middle, so copies laid end to end neither
    repeat nor miss one."""
    keys = [(a["chain"], a["resi"]) for a in atoms]
    ids = {k: i for i, k in enumerate(dict.fromkeys(keys))}
    idx = np.array([ids[k] for k in keys])
    mid = np.bincount(idx, along) / np.bincount(idx)
    return [a for a, i in zip(atoms, idx) if -half <= mid[i] < half]


def _levels(atoms, frame, cfg, cap):
    lv = SH.build_levels(atoms, "pdb", cfg, cap, frame)
    SH.shade_chains(lv)
    return lv


def segments(client, cfg) -> dict:
    """{name: (levels, info)}. Every segment's local z points at the M-line."""
    out = {}
    K = [a for a in S.parse_mmcif_atoms(client.get_text(URL.format("8G4L"))) if not a["het"]]
    origin = np.array([*THICK_AXIS, THICK_MID])
    along = _xyz(K)[:, 2] - THICK_MID
    chains = {a["chain"]: None for a in K}
    size = {c: len({a["resi"] for a in K if a["chain"] == c}) for c in chains}
    mybpc = {c for c in chains if c in ("bo", "ao", "o")}
    assert len(mybpc) == 3 and all(550 < size[c] < 650 for c in mybpc), "8G4L chain names changed"
    titin = {c for c in chains if size[c] == 1084}
    light = {c for c in chains if size[c] in (161, 153, 166)}
    frame = lambda p: p - origin  # noqa: E731
    full = _slab(K, along, THICK_REPEAT / 2)
    out["thick_c"] = _levels(full, frame, cfg, 160)
    out["thick"] = _levels([a for a in full if a["chain"] not in mybpc], frame, cfg, 160)
    # Bare zone: tails and titin only. Myosin's rod starts near residue 840.
    rod = [a for a in K if a["chain"] in titin or (a["chain"] not in mybpc | light and int(a["resi"]) > 960)]
    out["thick_bare"] = _levels(_slab(rod, _xyz(rod)[:, 2] - THICK_MID, BARE_ZONE / 8), frame, cfg, 90)

    T = [a for a in S.parse_mmcif_atoms(client.get_text(URL.format("6KN7"))) if not a["het"]]
    R, t = RG.helix_from_chains(T, "A", "O")       # 14 subunits on: one troponin repeat
    v = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]])
    ax = v / np.linalg.norm(v)
    rise = float(t @ ax)
    # The helix axis from neighboring subunits, which pins its place better than a half turn does.
    r1, t1 = RG.helix_from_chains(T, "A", "B")
    w = np.array([r1[2, 1] - r1[1, 2], r1[0, 2] - r1[2, 0], r1[1, 0] - r1[0, 1]])
    ax = w / np.linalg.norm(w)
    foot = np.linalg.lstsq(np.eye(3) - r1, t1 - (t1 @ ax) * ax, rcond=None)[0]
    turn = math.atan2(v @ ax / 2, (np.trace(R) - 1) / 2)
    # Point the axis at actin's pointed end: from subdomains 1 and 3 toward 2 and 4.
    A = [a for a in T if a["chain"] == "A" and a["atom"] == "CA"]
    tip = np.array([33 <= int(a["resi"]) <= 69 or 181 <= int(a["resi"]) <= 269 for a in A])
    P = _xyz(A)
    if (P[tip].mean(0) - P[~tip].mean(0)) @ ax < 0:
        ax, turn, rise = -ax, -turn, -rise
    per = turn * math.copysign(1, rise)            # turn for each repeat toward the pointed end
    Q = _xyz(T)
    mid = foot + ax * ((Q @ ax).min() + (Q @ ax).max() - 2 * foot @ ax) / 2
    Rz = RG.rot_z_to(ax).T
    out["thin"] = _levels(_slab(T, (Q - mid) @ ax, abs(rise) / 2), lambda p: (p - mid) @ Rz.T, cfg, 110)

    for name, url, cap in (("actinin", SH.assemblies.URL.format("4D1E"), 40), ("titin_i", URL.format("3B43"), 24)):
        M = [a for a in S.parse_mmcif_atoms(client.get_text(url)) if not a["het"]]
        X = _xyz([a for a in M if a["atom"] == "CA"])
        c = X.mean(0)
        u = np.linalg.svd(X - c, full_matrices=False)[2][0]
        Rm = RG.rot_z_to(u).T
        out[name] = _levels(M, lambda p, c=c, Rm=Rm: (p - c) @ Rm.T, cfg, cap)
        out[name]["span"] = float(np.ptp((X - c) @ u))
    out["_thin_rise"], out["_thin_turn"] = abs(rise), per
    return out


# ---------------------------------------------------------------- lattice
def unit(cells):
    """Thick and thin filament positions across the tile, and the tile's size, for cells unit cells of
    two thick filaments each."""
    a, h = THICK_SPACING, THICK_SPACING * math.sqrt(3) / 2
    ny, nz = cells
    size = np.array([ny * a, 2 * nz * h])
    thick = np.array([[(i + .5 * (j % 2)) * a, j * h] for j in range(2 * nz) for i in range(ny)])
    thin = np.concatenate([thick + [a / 2, a / (2 * math.sqrt(3))], thick + [0, a / math.sqrt(3)]])
    return (thick + [a / 4, h / 4]) % size, (thin + [a / 4, h / 4]) % size, size


# Local z along +x or -x, always toward the M-line of that half.
FACING = {1: np.array([[0, 0, 1.0], [1, 0, 0], [0, 1, 0]]), -1: np.array([[0, 0, -1.0], [1, 0, 0], [0, -1, 0]])}


def build_tile(scfg: dict, seg: dict, type_of: dict, solubles: list, extras: dict, rng, log=print) -> dict:
    """Every molecule of one sarcomere: rows of x, y, z, qx, qy, qz, qw, type.

    solubles: (type id, radius, centroid, copies share, mass in Da) of protein between the filaments.
    extras: {"z_disk": [(type id, radius, centroid, copies per heavy chain)], "m_band": [...]}.
    """
    L = float(scfg.get("length_nm", 1800.0))
    thick, thin, (Ly, Lz) = unit(scfg.get("cells", [3, 2]))
    box = np.array([L, Ly, Lz])
    inst, obstacles = [], []

    def put(name, pos, R):
        lv = seg[name]
        inst.append([*pos, *RG.quat_from_matrix(R), type_of[name]])
        obstacles.append(np.column_stack([lv["coarse"][:, :3] @ R.T + pos, lv["coarse"][:, 3] * .85]))

    heavy = 0
    m, half = L / 2, L / 2 - I_BAND / 2 - BARE_ZONE / 2
    n_seg = int(half // THICK_REPEAT)
    for y, z in thick:
        for k in range(4):
            side = -1 if k < 2 else 1              # which half of the bare zone; tails point both ways
            put("thick_bare", [m + BARE_ZONE * ((k + .5) / 4 - .5), y, z], FACING[-side])
        for s in (1, -1):                          # s = 1: the half between Z at 0 and the M-line
            for k in range(n_seg):
                x = BARE_ZONE / 2 + (k + .5) * THICK_REPEAT
                put("thick_c" if k in MYBPC_REPEATS else "thick", [m - s * x, y, z], FACING[s])
                heavy += HEAVY_PER_REPEAT
    rise, turn = seg["_thin_rise"], seg["_thin_turn"]
    n_thin = int((m - 6) // rise)
    for y, z in thin:
        spin = rng.integers(6) * math.pi / 3
        for s in (1, -1):
            for k in range(n_thin):
                x = 6 + (k + .5) * rise
                put("thin", [x if s > 0 else L - x, y, z], FACING[s] @ RG.rot_about(np.array([0, 0, 1.0]), spin + k * turn))

    def nearest(d):
        return d - np.array([Ly, Lz]) * np.round(d / np.array([Ly, Lz]))

    # Titin's spring: six strands from the end of each thick filament to the Z-disk.
    span = seg["titin_i"]["span"]
    edge = m - BARE_ZONE / 2 - n_seg * THICK_REPEAT
    for y, z in thick:
        for q in thin:
            d = nearest(q - [y, z])
            r = np.linalg.norm(d)
            if r > THICK_SPACING * .7:
                continue
            for s in (1, -1):
                a = np.array([edge, y + d[0] / r * 7.5, z + d[1] / r * 7.5])
                b = np.array([Z_DISK / 4, y + d[0] / r * (r - 7), z + d[1] / r * (r - 7)])
                if s < 0:
                    a[0], b[0] = L - a[0], L - b[0]
                u = b - a
                n = max(1, round(np.linalg.norm(u) / (span + .4)))
                R = RG.rot_z_to(u)
                for k in range(n):
                    put("titin_i", a + u * (k + .5) / n, R @ RG.rot_about(np.array([0, 0, 1.0]), 2.1 * k))
    # Alpha-actinin joins each thin filament to its neighbors of the opposite sarcomere.
    links = 0
    reach = seg["actinin"]["span"]
    for i in range(len(thin)):
        for j in range(len(thin)):
            d = nearest(thin[j] - thin[i])
            r = np.linalg.norm(d)
            if i == j or r > THICK_SPACING * .7:
                continue
            side = r - 7.0                         # from the face of one filament to the face of the other
            dx = math.sqrt(max(0.0, reach ** 2 - side ** 2))
            for layer in scfg.get("actinin_layers", [-19.0, 0.0, 19.0]):
                a = np.array([layer - dx / 2, *(thin[i] + d / r * 3.5)])
                b = np.array([layer + dx / 2, *(thin[i] + d / r * (r - 3.5))])
                put("actinin", (a + b) / 2, RG.rot_z_to(b - a) @ RG.rot_about(np.array([0, 0, 1.0]), rng.uniform(0, 6.28)))
                links += 1
    ordered = len(inst)

    # Everything else goes in the space that is left, largest first.
    want = []
    for part, lo, hi in (("z_disk", -Z_DISK / 2, Z_DISK / 2), ("m_band", m - 40, m + 40)):
        for t, r, c, per in extras.get(part, []):
            want += [(r, t, c, lo, hi)] * int(rng.poisson(per * heavy))
    O = np.concatenate(obstacles)
    probe = rng.uniform(0, 1, (40000, 3)) * box
    free = float((_gap(probe, O, box) > 0).mean())
    tot = sum(s for *_, s, _ in solubles)
    mbar = sum(s / tot * w for *_, s, w in solubles)
    per_nm3 = scfg.get("soluble_g_per_l", 120.0) * .602214 / mbar        # g/L is .6022 Da in a cubic nanometer
    n_sol = per_nm3 * free * box.prod()
    for t, r, c, s, _ in solubles:
        want += [(r, t, c, 0.0, L)] * int(rng.poisson(n_sol * s / tot))
    got, missed = _fill(want, O, box, rng)
    inst += got
    A = np.array(inst, float)
    A[:, :3] %= box
    log(f"  sarcomere tile {L:.0f} x {Ly:.0f} x {Lz:.0f} nm: {len(thick)} thick and {len(thin)} thin filaments, "
        f"{ordered} ordered pieces, {len(got)} proteins between them ({missed} did not fit)")
    log(f"  {heavy} myosin heavy chains; {links} alpha-actinin dimers; filaments leave {free:.0%} of the space free")
    return {"instances": A, "size": box, "heavy": heavy, "actinin": links, "free": free,
            "thick": len(thick), "thin": len(thin)}


def _gap(P, O, box):
    """Distance from points to the nearest sphere surface, in a periodic box."""
    from scipy.spatial import cKDTree
    d, i = cKDTree(O[:, :3] % box, boxsize=box).query(P % box, k=8)
    return (d - O[i, 3]).min(1)


def _fill(want, O, box, rng, tries=40, chunk=1500):
    """Random insertion against the filaments and each other, a chunk at a time."""
    from scipy.spatial import cKDTree
    want.sort(key=lambda w: -w[0])
    fixed = cKDTree(O[:, :3] % box, boxsize=box)
    P, R = np.zeros((0, 3)), np.zeros(0)
    rows, missed = [], 0
    for s in range(0, len(want), chunk):
        todo = want[s:s + chunk]
        placed = cKDTree(P, boxsize=box) if len(P) else None
        for _ in range(tries):
            if not todo:
                break
            r = np.array([w[0] for w in todo])
            p = rng.uniform(0, 1, (len(todo), 3)) * box
            p[:, 0] = rng.uniform([w[3] for w in todo], [w[4] for w in todo]) % box[0]
            d, i = fixed.query(p, k=6)
            ok = ((d - O[i, 3]) > r[:, None]).all(1)
            if placed is not None:
                d, i = placed.query(p, k=min(6, len(P)))
                d, i = d.reshape(len(p), -1), i.reshape(len(p), -1)
                ok &= ((d - R[i]) > r[:, None]).all(1)
            idx = np.flatnonzero(ok)
            t = cKDTree(p[idx], boxsize=box) if len(idx) else None
            drop = set()
            for a, b in (sorted(t.query_pairs(2 * r[idx].max())) if t else ()):
                v = p[idx[a]] - p[idx[b]]
                v -= box * np.round(v / box)
                if a not in drop and b not in drop and v @ v < (r[idx[a]] + r[idx[b]]) ** 2:
                    drop.add(b)
            take = [k for n, k in enumerate(idx) if n not in drop]
            for k in take:
                q = rng.normal(size=4)
                q /= np.linalg.norm(q)
                Rm = np.array(RG.quat_to_matrix(q))
                rows.append([*(p[k] - Rm @ np.array(todo[k][2])), *q, todo[k][1]])
            if take:
                P, R = np.vstack([P, p[take]]), np.concatenate([R, r[take]])
                placed = cKDTree(P, boxsize=box)
            gone = set(take)
            todo = [w for k, w in enumerate(todo) if k not in gone]
        missed += len(todo)
    return rows, missed


def place(tile: dict, cfg: dict, reg: RG.Region, rim: float = 10.0) -> np.ndarray:
    """The part of the repeated tile inside the region's myofibril. The viewer takes over rim nm inside
    the box, so nothing is placed there twice."""
    A, box = tile["instances"], tile["size"]
    f = cfg["region"]["myofibril"]
    c, rad = np.array(f["center"], float), float(f["radius"])
    o = np.array([float(f["z_disk_x"]), c[1], c[2]])
    lo, hi = reg.lo + rim, reg.hi - rim
    n0, n1 = np.floor((lo - o) / box).astype(int), np.floor((hi - o) / box).astype(int)
    out = []
    for i in range(n0[0], n1[0] + 1):
        for j in range(n0[1], n1[1] + 1):
            for k in range(n0[2], n1[2] + 1):
                B = A.copy()
                B[:, :3] += o + box * [i, j, k]
                p = B[:, :3]
                out.append(B[((p > lo) & (p < hi)).all(1) & (np.hypot(p[:, 1] - c[1], p[:, 2] - c[2]) < rad - 8)])
    return np.vstack(out)


# ---------------------------------------------------------------- scene types
PARTS = {
    "thick_c": ("Thick filament with MyBP-C (43 nm)", "MYH7", "P12883", "8G4L", [.80, .30, .34],
                "One 43 nm repeat from the middle of each half: 18 myosin heavy chains with their light chains, "
                "titin and myosin-binding protein C, in the resting, folded-back state."),
    "thick": ("Thick filament (43 nm)", "MYH7", "P12883", "8G4L", [.82, .36, .36],
              "The same repeat without myosin-binding protein C, which sits only in the middle third of each half."),
    "thick_bare": ("Thick filament, bare zone (35 nm)", "MYH7", "P12883", "8G4L", [.70, .30, .40],
                   "At the center the filament carries no heads. Drawn from the tails of the same structure. "
                   "How tails from both halves meet here is not modeled."),
    "thin": ("Thin filament, relaxed (38 nm)", "ACTC1", "P68032", "6KN7", [.93, .72, .38],
             "Fourteen actins with tropomyosin lying over the myosin sites and two troponins, with no calcium bound."),
    "actinin": ("Alpha-actinin-2 crosslink", "ACTN2", "P35609", "4D1E", [.42, .66, .70],
                "Ties thin filaments of neighboring sarcomeres together in the Z-disk. Its exact weave is drawn."),
    "titin_i": ("Titin spring (six Ig domains)", "TTN", "Q8WZ42", "3B43", [.58, .78, .55],
                "Titin runs from the Z-disk to the end of the thick filament and pulls the sarcomere back after a stretch. "
                "Drawn straight, from a rabbit fragment."),
}


def add_types(seg, complexes, types, shapes, LOD) -> dict:
    """Append one scene type for each segment. Returns {segment name: type id}."""
    parts = {c["id"]: c for c in complexes}
    ids = {}
    for name, (title, gene, acc, pdb, color, note) in PARTS.items():
        lv = seg[name]
        co = np.asarray(lv["coarse"], np.float32)
        t = {"id": len(types), "name": title, "gene": gene, "uniprot": acc, "kind": "complex", "compartment": "myofibril",
             "membrane": None, "category": "muscle filament", "color": color,
             "radius": float(np.max(np.linalg.norm(co[:, :3], axis=1) + co[:, 3])),
             "sphere_offset": int(sum(len(x) for x in shapes)), "sphere_count": int(len(co)),
             "lod": {k: [int(sum(len(x) for x in LOD[k])), int(len(lv[k]))] for k in ("residue", "atom")},
             "copies": 0, "placed": 0, "confidence": .85, "frame": "centroid", "orientation": None,
             "structure": {"source": "PDB", "id": pdb, "chain": "listed subunits only", "oligomer": int(lv.get("chain_count") or 1)},
             "note": note, "localization_method": SCHEMATIC,
             "provenance": {"copies": "lattice spacing and repeat (Burbaum et al. 2021)", "localization": "sarcomere lattice",
                            "structure": f"PDB {pdb}, one repeat"},
             "centroid": [0, 0, 0], "r_eff": 8.0}
        genes = {"thick_c": ("thick_filament", None), "thick": ("thick_filament", {"MYBPC3"}),
                 "thick_bare": ("thick_filament", {"MYBPC3", "MYL2", "MYL3"}), "thin": ("thin_filament", None),
                 "actinin": ("alpha_actinin", None)}.get(name)
        if genes and genes[0] in parts:
            t["components"] = [p for p in parts[genes[0]]["components"] if p.get("gene") not in (genes[1] or ())]
        elif name == "titin_i":
            t["components"] = [{"accession": acc, "gene": gene, "n": 1}]
        types.append(t)
        shapes.append(co)
        LOD["residue"].append(np.asarray(lv["residue"], np.float32))
        LOD["atom"].append(np.asarray(lv["atom"], np.float32))
        ids[name] = t["id"]
    return ids

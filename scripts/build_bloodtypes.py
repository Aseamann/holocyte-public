"""Blood types on the red cell: the sugar chain of band 3, and the last sugars that make it O, A, B or AB.

    .venv/bin/python scripts/build_bloodtypes.py       after build_scene, on viewer/scene_rbc. Safe to run again.

Every band 3 in the packed membrane gets its chain at the residue that carries it, asparagine 642. The first two sugars
are where PDB 7TY4 shows them. The rest is put together from sugars seen in crystals: the branched core (4BYH), the
repeats (2ZHN), the fork (6IAL) and the ends of type O (8D0W), A (3WG3) and B (2YGM). Each piece is laid over the sugar
it shares with the one before. How the chain bends between sugars is modeled: the angles start at the crystal values and
move until nothing touches. Four such chains are used in turn, each turned about its root to keep clear of its neighbors.
Real chains vary in length and in how often they fork, and this one is a short example. Other proteins and lipids that
carry the same ends are left as they were.

The cell holds the ends for every type at once. The viewer shows the ones that belong to the type that is chosen.
"""
import json
import os
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np  # noqa: E402
from scipy.spatial import cKDTree
from scipy.spatial.distance import cdist

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data/cache/bloodtypes"
SCENE = ROOT / "viewer/scene_rbc"
SHAPES = ROOT / "data/build/human_rbc/shapes"
RCSB = "https://files.rcsb.org/download/"
RING = ("C1", "C2", "C3", "C4", "C5", "O5")
RADIUS = dict(C=.17, N=.155, O=.152, S=.18)
STRIP = 12.                                   # nm, width of each blood type when all four are shown


def get(url):
    f = CACHE / url.rsplit("/", 1)[1]
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=60) as r:
            f.write_bytes(r.read())
    return f.read_text()


def residues(entry):
    """{(chain, number): (name, {atom: nm})} for the first model, first of any alternate places."""
    cols, out = [], {}
    for line in get(f"{RCSB}{entry}.cif").splitlines():
        if line.startswith("_atom_site."):
            cols.append(line.split(".")[1].strip())
        elif cols and line.startswith(("ATOM", "HETATM")):
            a = dict(zip(cols, line.split()))
            if a["type_symbol"] == "H" or a["pdbx_PDB_model_num"] != "1":
                continue
            r = out.setdefault((a["auth_asym_id"], int(a["auth_seq_id"]), a["label_comp_id"]), {})
            r.setdefault(a["label_atom_id"].strip('"'), np.array([float(a["Cartn_" + k]) for k in "xyz"]) / 10)
    return {(c, n): (name, atoms) for (c, n, name), atoms in out.items() if name != "HOH"}


def fit(fixed, moving):
    """The turn and shift that lay one set of points over another."""
    f, m = np.asarray(fixed), np.asarray(moving)
    u, _, v = np.linalg.svd((m - m.mean(0)).T @ (f - f.mean(0)))
    r = u @ np.diag([1, 1, np.linalg.det(u @ v)]) @ v
    return (lambda p: (np.asarray(p) - m.mean(0)) @ r + f.mean(0)), float(np.sqrt((((m - m.mean(0)) @ r + f.mean(0) - f) ** 2).sum(1).mean()))


def turn(points, a, b, angle):
    k = (b - a) / np.linalg.norm(b - a)
    p = points - a
    return a + p * np.cos(angle) + np.cross(k, p) * np.sin(angle) + np.outer(p @ k, k) * (1 - np.cos(angle))


class Chain:
    def __init__(self):
        self.res = []                         # name, atom names, coordinates, parent, (oxygen, carbon) of the parent

    def add(self, name, atoms, parent=None):
        link = None
        if parent is not None:
            p = self.res[parent]
            d = {n: np.linalg.norm(x - atoms["C1"]) for n, x in zip(p["names"], p["xyz"]) if n[0] == "O"}
            o = min(d, key=d.get)
            assert d[o] < .165, (name, o, d[o])
            link = (o, "C" + o[1:])
        self.res.append(dict(name=name, names=list(atoms), xyz=np.array(list(atoms.values())), parent=parent, link=link))
        return len(self.res) - 1

    def atom(self, i, name):
        r = self.res[i]
        return r["xyz"][r["names"].index(name)]

    def graft(self, onto, source, shared, *new):
        """Lay `shared` of a crystal over sugar `onto` and keep the sugars after it. new: numbers, each on the one before
        unless given as (number, index of its parent in this chain)."""
        name, ref = source[shared]
        move, rms = fit([self.atom(onto, k) for k in RING], [ref[k] for k in RING])
        assert rms < .02, (shared, rms)
        ids, last = [], onto
        for k in new:
            n, atoms = source[(shared[0], k)]
            atoms = {a: move(x) for a, x in atoms.items() if a != "O1"}
            last = self.add(n, atoms, last)
            ids.append(last)
        return ids

    def below(self, i):
        out = [i]
        for j in range(i + 1, len(self.res)):
            if self.res[j]["parent"] in out:
                out.append(j)
        return out


def bend(chain, angles):
    """The chain with each link turned by (phi, psi, omega) from where the crystals have it."""
    xyz = [r["xyz"].copy() for r in chain.res]
    for i, r in enumerate(chain.res):
        if r["parent"] is None or i not in angles:
            continue
        p, (o, c) = r["parent"], r["link"]
        pn = chain.res[p]["names"]
        O, C = xyz[p][pn.index(o)], xyz[p][pn.index(c)]
        phi, psi, omega = angles[i]
        below = chain.below(i)
        for j in below:
            xyz[j] = turn(xyz[j], O, C, psi)
        c1 = xyz[i][r["names"].index("C1")]
        for j in below:
            xyz[j] = turn(xyz[j], O, c1, phi)
        if o == "O6":
            c5 = xyz[p][pn.index("C5")]
            for j in below:
                xyz[j] = turn(xyz[j], C, c5, omega)
    return xyz


def settle(chain, ends, protein, floor, seed=3, steps=7000):
    """Move the links a little until no two sugars touch, the ends stand up and apart."""
    rng = np.random.default_rng(seed)
    links = [i for i, r in enumerate(chain.res) if r["parent"] is not None and i > 1]
    parent = [r["parent"] for r in chain.res]
    tree = cKDTree(protein)
    limit = np.radians(32)
    whose = np.concatenate([[i] * len(r["xyz"]) for i, r in enumerate(chain.res)])
    joined = np.eye(len(parent), dtype=bool)
    for i, p in enumerate(parent):
        if p is not None:
            joined[i, p] = joined[p, i] = True
    apart = ~joined[whose[:, None], whose[None]]
    free = whose > 1

    def cost(angles):
        xyz = bend(chain, angles)
        mids = np.array([x.mean(0) for x in xyz])
        every = np.concatenate(xyz)
        d, _ = tree.query(every[free], distance_upper_bound=.36)
        c = 20 * np.maximum(0, .36 - d[np.isfinite(d)]).sum()
        c += 10 * np.maximum(0, floor + .3 - every[free][:, 1]).sum()
        c += 10 * (np.maximum(0, .34 - cdist(every, every)) * apart).sum()
        tips = np.array([mids[e] for e in ends])
        c -= .5 * tips[:, 1].mean() + 1.6 * tips[:, 1].min()
        gaps = [np.linalg.norm(tips[a] - tips[b]) for a in range(len(ends)) for b in range(a)]
        c += 6 * sum(max(0, 2.1 - g) for g in gaps)
        c += 2 * np.maximum(0, np.linalg.norm((tips - mids[0])[:, [0, 2]], axis=1) - 2.4).sum()     # and close to the root
        c += .15 * sum(a[0] ** 2 + a[1] ** 2 + .4 * (1 - np.cos(3 * a[2])) for a in angles.values())   # the third angle has three rests
        return c

    now = {i: np.zeros(3) for i in links}
    best = cost(now)
    keep, kept = now, best
    for k in range(steps):
        t = .5 * (1 - k / steps) ** 2 + 1e-3
        i = links[rng.integers(len(links))]
        a = now[i] + rng.normal(0, .16, 3)
        if chain.res[i]["link"][0] == "O6" and rng.random() < .3:
            a[2] += rng.choice([-1, 1]) * 2 * np.pi / 3
        new = {**now, i: np.array([*np.clip(a[:2], -limit, limit), a[2]])}
        c = cost(new)
        if c < best or rng.random() < np.exp((best - c) / t):
            now, best = new, c
            if c < kept:
                keep, kept = new, c
    xyz = bend(chain, keep)
    return kept, xyz, max(np.degrees(np.abs(a[:2])).max() for a in keep.values())


def quaternion(r):
    """x, y, z, w of a rotation given for column vectors."""
    k = np.array([[r[0, 0] - r[1, 1] - r[2, 2], 0, 0, 0],
                  [r[0, 1] + r[1, 0], r[1, 1] - r[0, 0] - r[2, 2], 0, 0],
                  [r[0, 2] + r[2, 0], r[1, 2] + r[2, 1], r[2, 2] - r[0, 0] - r[1, 1], 0],
                  [r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1], r.trace()]]) / 3
    w, v = np.linalg.eigh(k + np.tril(k, -1).T)
    return v[:, -1]


def place(names, xyz, res):
    """Shapes at the three levels: one ball for each sugar, one for each few atoms, and the atoms."""
    coarse = [(*xyz[res == i].mean(0), .40, 0) for i in np.unique(res)]
    fine = []
    for i in np.unique(res):
        p = xyz[res == i]
        near = np.argmin(np.linalg.norm(p[:, None] - p[[0, len(p) // 2, -1]][None], axis=2), axis=1)
        fine += [(*p[near == k].mean(0), .27, 0) for k in range(3) if (near == k).any()]
    return coarse, fine, [(*p, RADIUS[n[0]], 0) for n, p in zip(names, xyz)]


def grow(stub, protein):
    c = Chain()
    a = c.add(*stub[0])
    b = c.add(*stub[1], a)
    core, fork, repeat = residues("4BYH"), residues("6IAL"), residues("2ZHN")
    man, = c.graft(b, core, ("D", 2), 3)
    ends = []
    for first in (4, 7):                      # the two arms of the core
        arm = c.graft(man, core, ("D", 3), first, first + 1, first + 2)
        arm = c.graft(arm[-1], repeat, ("B", 2), 3, 4)
        if first == 4:
            for n in (3, 5):                  # one arm forks, the other carries on
                ends.append(c.graft(arm[-1], fork, ("K", 2), n, n + 1)[-1])
        else:
            ends.append(c.graft(arm[-1], repeat, ("B", 2), 3, 4)[-1])
    # Settle it with the largest end in place, so the same chain fits every type
    full = Chain()
    full.res = [dict(r) for r in c.res]
    caps = [full.graft(e, residues("3WG3"), ("C", 2), 4)[0] for e in ends]
    for e in ends:
        full.graft(e, residues("3WG3"), ("C", 2), 3)
    with ProcessPoolExecutor() as pool:       # many starts, and the best four are kept
        jobs = [pool.submit(settle, full, caps, protein, 2.0, seed) for seed in range(20)]
        found = sorted((j.result() for j in jobs), key=lambda x: x[0])[:4]
    out = []
    for score, xyz, most in found:
        gap = min(np.linalg.norm(a[:, None] - b[None], axis=2).min() for i, a in enumerate(xyz) for j, b in enumerate(xyz[:i])
                  if full.res[i]["parent"] != j)
        print(f"chain of {len(c.res)} sugars and {len(ends)} ends: cost {score:.1f}, largest bend {most:.0f} degrees, "
              f"nearest unjoined sugars {gap:.2f} nm, nearest protein {cKDTree(protein).query(np.concatenate(xyz[2:]))[0].min():.2f} nm")
        one = Chain()
        one.res = [{**r, "xyz": x} for r, x in zip(c.res, xyz)]
        out.append(one)
    return out, ends


def centers(res, chain):
    return {n: np.mean(list(at.values()), 0) for (c, n), (name, at) in res.items() if c == chain and "CA" in at}


def rotation(q):
    x, y, z, w = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def main():
    j = json.loads((SCENE / "scene.json").read_text())
    files = dict(coarse=SCENE / "shapes.bin", residue=SCENE / "shapes_residue.bin", atom=SCENE / "shapes_atom.bin")
    data = {k: np.fromfile(f, "<f4").reshape(-1, 5) for k, f in files.items()}
    inst = np.fromfile(SCENE / "instances.bin", "<f4").reshape(-1, 8)
    span = lambda t, k: (t["sphere_offset"], t["sphere_count"]) if k == "coarse" else t["lod"][k]  # noqa: E731

    # Take an earlier run back out
    old = [t for t in j["types"] if t.get("bloodtype")]
    if old:
        first = old[0]["id"]
        for k in data:
            data[k] = data[k][:span(old[0], k)[0]]
        inst, j["types"] = inst[inst[:, 7] < first], j["types"][:first]
    band = next(t for t in j["types"] if t.get("gene") == "SLC4A1")
    ankyrin = next(t for t in j["types"] if t["structure"].get("id") == "8CTE")
    for k in data:                            # the generic sugar stub makes way for the real chain
        o, n = span(band, k)
        stub = data[k][o:o + n, 4] == 2
        keep = n - int(stub.sum())
        assert not stub[:keep].any()
        if k == "coarse":
            band["sphere_count"] = keep
        else:
            band["lod"][k][1] = keep
    band["glycans"] = dict(sites=1, source="Asn642, its chain is drawn as an object of its own")

    # Where the chain starts in the packed shapes, whose membrane lies flat with +z outside
    cryo = residues("7TY4")
    sites = []
    for t, name in ((band, "P02730"), (ankyrin, "ankyrin_complex")):
        z = np.load(SHAPES / f"{name}.npz")
        for c in np.unique(z["chains"]):
            mine = z["chains"] == c
            at = dict(zip(z["resi"][mine].tolist(), z["residue"][mine, :3]))
            ref = centers(cryo, "A")
            both = [n for n in ref if n in at and 380 < n < 880]
            if 642 not in at or len(both) < 350:
                continue
            move, rms = fit([at[n] for n in both], [ref[n] for n in both])
            if rms < .5:                      # another chain of that length would not fit
                sites.append((t, move))
                print(f"{t['name']}, chain {c}: 7TY4 fits to {rms:.2f} nm over {len(both)} residues")
    # Grow the chain on the free protein, y up
    flip = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]])     # z up to y up, for points as rows: p @ flip.T
    up = lambda p: p @ flip.T  # noqa: E731
    move = sites[0][1]
    o, n = span(band, "atom")
    protein = up(data["atom"][o:o + n, :3].astype(float))
    stub = [(cryo[("C", k)][0], {a: up(move(x)) for a, x in cryo[("C", k)][1].items()}) for k in (1, 2)]
    chains, ends = grow(stub, protein)
    root = up(move(cryo[("A", 642)][1]["ND2"]))
    caps = {}
    for v, c in enumerate(chains):
        for kind, entry in (("O", "8D0W"), ("A", "3WG3"), ("B", "2YGM")):
            for e in ends:
                full = Chain()
                full.res = list(c.res)
                new = full.graft(e, residues(entry), ("C", 2), *((3,) if kind == "O" else (3, 4)[1:]))
                caps[v, kind, e] = full.res[new[-1]]

    # Everything already standing on the outside, to keep clear of
    level = j["membranes"][0]["center"][1]
    about = []
    for t in j["types"]:
        if t["compartment"] not in ("plasma_membrane", "extracellular"):
            continue
        o, n = span(t, "residue")
        shape = data["residue"][o:o + n, :3]
        for row in inst[inst[:, 7] == t["id"]]:
            p = shape @ rotation(row[3:7]).T + row[:3]
            about.append(p[p[:, 1] > level + 2.6])
    tree = cKDTree(np.concatenate(about))
    taken = {}                                # sugars placed so far, by 2 nm cube
    cube = lambda p: tuple((p // 2).astype(int))  # noqa: E731
    turns = np.arange(0, 2 * np.pi, np.pi / 8)
    rows, touching = {}, 0

    roots = []
    for t, move in sites:
        local = move(cryo[("A", 642)][1]["ND2"])
        side = local - move(cryo[("A", 642)][1]["CA"])       # which way the residue points sets the first turn
        for row in inst[inst[:, 7] == t["id"]]:
            m = rotation(row[3:7])
            d = m @ side
            roots.append((local @ m.T + row[:3], np.arctan2(-d[2], d[0])))
    print(len(roots), "chains to place")
    stubdir = up(sites[0][1](cryo[("A", 642)][1]["ND2"])) - up(sites[0][1](cryo[("A", 642)][1]["CA"]))
    zero = np.arctan2(-stubdir[2], stubdir[0])
    order = np.argsort([abs(p[0]) + abs(p[2]) for p, _ in roots])          # the middle of the patch first
    middle = [np.array([r["xyz"].mean(0) for r in c.res] + [caps[v, k, e]["xyz"].mean(0) for k in "OA" for e in ends]) - root for v, c in enumerate(chains)]
    placed = []
    for i in order:
        at, angle = roots[i]
        best = None
        for v in np.roll(range(len(chains)), i):
            for turn_by in np.roll(turns, i * 5):
                a = angle - zero + turn_by
                c, s = np.cos(a), np.sin(a)
                m = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
                p = middle[v] @ m.T + at
                d = tree.query(p[2:])[0]
                others = [q for x in p for k in np.ndindex(3, 3, 3) for q in taken.get(tuple(np.array(cube(x)) + k - 1), ())]
                bad = (d < .62).sum() + (0 if not others else (cdist(p[2:], np.array(others)) < .62).any(1).sum())
                lean = min(abs(turn_by), 2 * np.pi - abs(turn_by))
                split = ((p[-2 * len(ends):, 2] > 0) != (at[2] > 0)).sum()   # ends across the usual cut from their chain would float
                score = 3 * bad + split + .02 * lean
                if best is None or score < best[0]:
                    best = (score, bad, v, m, p)
                if not bad and not split:
                    break
            if best[0] < 1:
                break
        _, bad, v, m, p = best
        touching += bad > 0
        for x in p:
            taken.setdefault(cube(x), []).append(x)
        placed.append((i, v, m, at))
    print(f"{touching} of {len(placed)} chains still touch a neighbor")

    types = j["types"]

    def add(name, color, points, source, how, part, **show):
        t = dict(id=len(types), name=name, kind="glycan", compartment="extracellular", membrane=None, category="glycan", color=color, bloodtype=dict(part=part, **show),
                 placed=0, confidence=.8, structure=dict(source="PDB", id=source), provenance=dict(copies="one chain on every band 3, three ends on each chain", structure=how),
                 radius=float(max(np.linalg.norm(p[:3]) + p[3] for p in points[0])), sphere_offset=len(data["coarse"]), sphere_count=len(points[0]), lod={})
        data["coarse"] = np.concatenate([data["coarse"], np.array(points[0], "f4")])
        for k, p in zip(("residue", "atom"), points[1:]):
            t["lod"][k] = [len(data[k]), len(p)]
            data[k] = np.concatenate([data[k], np.array(p, "f4")])
        types.append(t)
        rows[t["id"]] = []
        return t

    def shape(parts, mid):
        names = [n for r in parts for n in r["names"] if n != "O1"]
        xyz = np.concatenate([r["xyz"][[n != "O1" for n in r["names"]]] for r in parts]) - mid
        res = np.concatenate([[i] * sum(n != "O1" for n in r["names"]) for i, r in enumerate(parts)])
        return place(names, xyz, res)

    bends = "How the chain bends between sugars is modeled."
    tree_types = [add("Band 3 sugar chain", [.78, .84, .92], shape(c.res, root), "2ZHN",
                      "Sugars from PDB 7TY4, 4BYH, 2ZHN and 6IAL laid end to end. Its length, its fork and its bends are modeled.", "chain") for c in chains]
    mids = {k: r["xyz"].mean(0) for k, r in caps.items()}
    spec = dict(O=("Fucose (H sugar)", [.95, .22, .32], "8D0W"), A=("GalNAc (A sugar)", [1., .74, .08], "3WG3"), B=("Galactose (B sugar)", [.16, .60, 1.], "2YGM"))
    cap_types = {}
    base = {k: caps[0, k, ends[0]] for k in spec}
    for k, (name, color, source) in spec.items():
        ring = np.array([base[k]["xyz"][base[k]["names"].index(a)] for a in RING])
        # The A and B ends are sorted by the strip they fall in and by which of the two they get on an AB cell
        for strip, half in [(None, None)] if k == "O" else [(s, h) for s in range(4) for h in (0, 1)]:
            show = {} if k == "O" else dict(strip=strip, half=half)
            coarse, _, atoms = shape([base[k]], base[k]["xyz"].mean(0))
            # The browser has no closer level than "residue", and these few atoms are the point of the view
            t = add(name, color, (coarse, atoms, atoms), source, f"The sugar is from PDB {source}. {bends}", dict(O="H").get(k, k), **show)
            cap_types[k, strip, half] = t
        spec[k] = ring - ring.mean(0), base[k]["xyz"].mean(0) - ring.mean(0)
    for i, v, m, at in placed:
        q = quaternion(m)
        rows[tree_types[v]["id"]].append((*at, *q))
        strip = int(np.clip(at[0] // STRIP + 2, 0, 3))
        for e_i, e in enumerate(ends):
            for k in "OAB":
                r = caps[v, k, e]
                ring = np.array([r["xyz"][r["names"].index(a)] for a in RING])
                ref, off = spec[k]
                u, _, w = np.linalg.svd(ref.T @ (ring - ring.mean(0)))
                turned = (u @ np.diag([1, 1, np.linalg.det(u @ w)]) @ w).T
                where = m @ (turned @ off + ring.mean(0) - root) + at
                t = cap_types[(k, None, None) if k == "O" else (k, strip, (i + e_i) % 2)]
                rows[t["id"]].append((*where, *quaternion(m @ turned)))
    for t in types:
        if t["id"] in rows:
            t["placed"] = len(rows[t["id"]])
            t["copies"] = sum(len(rows[x["id"]]) for x in types if x["id"] in rows and x["name"] == t["name"])   # all of that sugar, not this sorted share
            inst = np.concatenate([inst, np.array([(*r, t["id"]) for r in rows[t["id"]]], "f4").reshape(-1, 8)])
    sugars = sum(map(len, rows.values()))
    top = max(r[1] for x in rows.values() for r in x)
    a = base["A"]                             # where the group sits that only the A sugar has
    acetyl = np.mean([x - a["xyz"].mean(0) for n, x in zip(a["names"], a["xyz"]) if n in ("N2", "C7", "C8", "O7")], axis=0)
    j["bloodtypes"] = dict(acetyl=[round(float(x), 3) for x in acetyl], strip=STRIP, names=["O", "A", "B", "AB"], top=round(float(top), 1), chains=len(placed), touching=int(touching), objects=sugars, kinds=len(rows))
    j["counts"].update(types=len(types), instances=len(inst), shape_spheres=len(data["coarse"]))
    for l in j["lods"]:
        l["spheres"] = len(data[l["name"]])
    for k, f in files.items():
        data[k].astype("<f4").tofile(f)
    inst.astype("<f4").tofile(SCENE / "instances.bin")
    (SCENE / "scene.json").write_text(json.dumps(j, separators=(",", ":")))
    print(j["bloodtypes"], [(t["name"], t["placed"]) for t in types if t.get("bloodtype")])


if __name__ == "__main__":
    main()

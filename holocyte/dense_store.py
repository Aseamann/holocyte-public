"""What a platelet dense granule stores: nucleotides, calcium, serotonin and polyphosphate.

The molecules are far too many to list one by one (a granule holds millions), so each instance is a 4.6 nm
clump of real molecules: ideal coordinates from the PDB's chemical dictionary, packed at random without
overlap, with the calcium that goes with them. Which clump goes where is drawn. How much of each there is
follows measured amounts (config [templates.dense]).
"""
from __future__ import annotations

import math

import numpy as np

from .shapes import VDW_NM

LIGAND_URL = "https://files.rcsb.org/ligands/download/{}_ideal.sdf"
CALCIUM = 4         # bead flag the viewer tints gold


def ligand(client, code: str) -> tuple[np.ndarray, list[str]]:
    """Heavy-atom coordinates (nm, centered) and elements of a PDB chemical component."""
    lines = client.get_text(LIGAND_URL.format(code)).splitlines()
    n = int(lines[3][:3])
    rows = [ln.split() for ln in lines[4:4 + n]]
    keep = [r for r in rows if r[3] != "H"]
    X = np.array([[float(v) for v in r[:3]] for r in keep]) / 10
    return X - X.mean(0), [r[3] for r in keep]


def rotation(rng) -> np.ndarray:
    q = rng.normal(size=4)
    w, x, y, z = q / np.linalg.norm(q)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def ball(rng, r):
    u = rng.normal(size=3)
    return u / np.linalg.norm(u) * r * rng.random() ** (1 / 3)


def ions(rng, near: np.ndarray, atoms: np.ndarray, n: int) -> np.ndarray:
    """Calcium set about 0.24 nm from an oxygen of the phosphates, clear of everything else."""
    out = []
    for _ in range(n * 60):
        if len(out) >= n:
            break
        u = rng.normal(size=3)
        p = near[rng.integers(len(near))] + u / np.linalg.norm(u) * .24
        if np.linalg.norm(atoms - p, axis=1).min() > .21 and (not out or np.linalg.norm(np.array(out) - p, axis=1).min() > .34):
            out.append(p)
    return np.array(out).reshape(-1, 3)


def levels(groups: list[np.ndarray], atoms: np.ndarray, elements: list[str], ca: np.ndarray, coarse_r: float) -> dict:
    """atom: every heavy atom. residue: about three beads per molecule. coarse: one bead per molecule."""
    def beads(P, r, flag=0):
        P = np.asarray(P, float).reshape(-1, 3)
        return np.column_stack([P, np.broadcast_to(r, len(P)), np.full(len(P), flag)])
    rad = np.array([VDW_NM.get(e, .17) for e in elements])
    fine, coarse = [], []
    for g in groups:
        k = max(1, round(len(g) / 8))
        ax = np.linalg.svd(g - g.mean(0))[2][0]
        for part in np.array_split(g[np.argsort(g @ ax)], k):
            fine.append(part.mean(0))
        coarse.append(g.mean(0))
    lump = ca[:: max(1, len(ca) // 16)] if len(ca) else ca
    return {"atom": np.vstack([beads(atoms, rad), beads(ca, .19, CALCIUM)]).astype(np.float32),
            "residue": np.vstack([beads(fine, .33), beads(ca, .20, CALCIUM)]).astype(np.float32),
            "coarse": np.vstack([beads(coarse, coarse_r), beads(lump, .36, CALCIUM)]).astype(np.float32)}


def clump(client, rng, code: str, R: float, want: int, calcium: float, coarse_r: float) -> tuple[dict, int, int]:
    """Up to `want` copies of a ligand inside radius R, no two atoms closer than 0.29 nm."""
    X, el = ligand(client, code)
    placed, all_atoms = [], np.zeros((0, 3))
    for _ in range(want * 500):
        if len(placed) >= want:
            break
        P = X @ rotation(rng).T + ball(rng, R)
        if np.linalg.norm(P, axis=1).max() > R + .1:
            continue
        if len(all_atoms) and (np.linalg.norm(all_atoms[:, None] - P[None], axis=2).min() < .29):
            continue
        placed.append(P)
        all_atoms = np.vstack([all_atoms, P])
    elements = el * len(placed)
    charged = all_atoms[[i for i, e in enumerate(elements) if e == "O"]]
    ca = ions(rng, charged, all_atoms, round(calcium * len(placed))) if calcium else np.zeros((0, 3))
    return levels(placed, all_atoms, elements, ca, coarse_r), len(placed), len(ca)


def polyphosphate(rng, R: float, units: int, chains: int, calcium: float) -> tuple[dict, int, int]:
    """Coiled chains of phosphates, 0.29 nm from one phosphorus to the next."""
    P, groups = np.zeros((0, 3)), []
    while len(groups) < chains:
        for _ in range(400):
            path = [ball(rng, R * .8)]
            d = rng.normal(size=3)
            d /= np.linalg.norm(d)
            stuck = False
            while len(path) < units and not stuck:
                for _ in range(60):
                    q = d + rng.normal(size=3) * .55
                    q /= np.linalg.norm(q)
                    p = path[-1] + q * .29
                    near = np.array(path[:-2]) if len(path) > 2 else np.zeros((0, 3))
                    if np.linalg.norm(p) < R - .15 and (not len(near) or np.linalg.norm(near - p, axis=1).min() > .42) and \
                            (not len(P) or np.linalg.norm(P - p, axis=1).min() > .42):
                        break
                else:
                    stuck = True
                    break
                path.append(p)
                d = q
            if not stuck:
                break
        else:
            break
        groups.append(np.array(path))
        P = np.vstack([P, path])
    atoms, el = [], []
    for g in groups:
        for i, p in enumerate(g):
            atoms.append(p); el.append("P")
            t = g[min(i + 1, len(g) - 1)] - g[max(i - 1, 0)]
            t /= np.linalg.norm(t)
            a = np.cross(t, [0, 0, 1] if abs(t[2]) < .9 else [1, 0, 0])
            a /= np.linalg.norm(a)
            b = np.cross(t, a)
            w = rng.uniform(0, 6.28)
            for s in (0, 2.1):           # two free oxygens per phosphate, one bridging
                atoms.append(p + .15 * (math.cos(w + s) * a + math.sin(w + s) * b)); el.append("O")
            if i + 1 < len(g):
                atoms.append((p + g[i + 1]) / 2 + .06 * a); el.append("O")
    atoms = np.array(atoms)
    ca = ions(rng, atoms[[i for i, e in enumerate(el) if e == "O"]], atoms, round(calcium * len(P)))
    lv = levels([g[i:i + 3] for g in groups for i in range(0, len(g), 3)], atoms, el, ca, .32)
    return lv, len(P), len(ca)


# name, ligand, color, molecules wanted, calcium per molecule, volume per molecule (nm3)
STORES = {
    "ADP": ("ADP with calcium", "ADP", [0.97, 0.67, 0.30], 44, 2.0, .45),
    "ATP": ("ATP with calcium", "ATP", [0.93, 0.43, 0.37], 38, 2.0, .53),
    "serotonin": ("Serotonin", "SRO", [0.36, 0.86, 0.80], 80, 0.0, .22),
    "polyphosphate": ("Polyphosphate", None, [0.74, 0.90, 0.36], 3, 0.5, .07),
}


def types(client, mM: dict, seed: int = 21) -> list[dict]:
    """One type per stored substance, with its share of the clumps by the volume it takes up."""
    rng = np.random.default_rng(seed)
    volume = {k: mM[k] * STORES[k][5] for k in STORES}
    total = sum(volume.values())
    out = []
    for key, (name, code, color, want, calcium, _) in STORES.items():
        if code:
            lv, n, ca = clump(client, rng, code, 2.3, want, calcium, .30 if key == "serotonin" else .46)
            made = f"{n} molecules"
            source = f"PDB chemical component {code}, ideal coordinates"
        else:
            lv, n, ca = polyphosphate(rng, 2.3, 70, want, calcium)
            made = f"{want} chains of 70 phosphates"
            source = "drawn chain, 0.29 nm per phosphate"
        out.append({"key": key, "name": f"{name} (4.6 nm clump)", "color": color, "share": round(volume[key] / total, 4), "levels": lv,
                    "made": made + (f" and {ca} calcium ions" if ca else ""), "source": source, "mM": mM[key]})
    return out

"""Pack triolein, the most common kind of fat molecule, as the liquid that fills a lipid droplet.

    .venv/bin/python scripts/build_triglyceride.py        writes viewer/triolein.json

A box that repeats in every direction holds MOLS molecules at the measured density of liquid triolein:
0.9078 g/mL at 25 C and 885.432 g/mol (https://en.wikipedia.org/wiki/Triolein), so 1.62 nm3 each. Every
molecule has its 63 heavy atoms (C57H104O6 without the hydrogens): glycerol, three ester groups and three
18-carbon tails with one bent (cis) double bond halfway. Bond lengths and angles are the usual ones.
What is modeled: how each tail bends and where each molecule lies. The tails start as random coils and are
pushed apart until no two atoms overlap much. This is a packing, not a simulation of how the fat moves.
"""
import base64
import json
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

OUT = Path(__file__).resolve().parents[1] / "viewer" / "triolein.json"
MOLS, DENSITY, MASS, AVOGADRO = 343, 0.9078, 885.432, 602.214
VOLUME = MASS / (DENSITY * AVOGADRO)          # nm3 per molecule
BOX = (MOLS * VOLUME) ** (1 / 3)
CONTACT = .37                                 # nm, as close as two atoms of different groups should come

def topology():
    """Atoms (0 carbon, 1 oxygen), bonds and the distances that keep angles and the cis bend."""
    kind, bond, near = [0, 0, 0], [(0, 1, .153), (1, 2, .153)], [(0, 2, .252)]
    for g in range(3):
        o = len(kind); kind += [1, 0, 1]                                  # ester O, C1, carbonyl O
        bond += [(g, o, .143), (o, o + 1, .134), (o + 1, o + 2, .121)]
        near += [(g, o + 1, .240), (o, o + 2, .224), (g, o + 2, .266)]    # the ester group is flat
        near += [(n, o, .242) for n in ((1,) if g != 1 else (0, 2))]
        c = [o + 1]
        for k in range(2, 19):
            c.append(len(kind)); kind.append(0)
            bond.append((c[-2], c[-1], .134 if k == 10 else .153))
            if k > 2: near.append((c[-3], c[-1], .250 if k in (10, 11) else .254))
        near += [(o, c[1], .238), (o + 2, c[1], .240), (c[7], c[10], .309)]   # C8 to C11 across the double bond
    return np.array(kind), np.array(bond), np.array(near)

def main():
    rng = np.random.default_rng(7)
    kind, bond, near = topology()
    n = len(kind); assert n == 63 and (kind == 1).sum() == 6
    parent = {b: a for a, b, _ in bond}
    X = np.zeros((MOLS, n, 3))
    side = round(MOLS ** (1 / 3))
    X[:, 0] = (np.stack(np.meshgrid(*[np.arange(side)] * 3, indexing="ij"), -1).reshape(-1, 3) + .5) * BOX / side
    heading = rng.normal(size=(MOLS, n, 3)); heading /= np.linalg.norm(heading, axis=2, keepdims=True)
    for i in range(1, n):
        p = int(parent[i])
        d = heading[:, i] + 1.1 * (heading[:, p] if i > 3 else 0); d /= np.linalg.norm(d, axis=1, keepdims=True)
        heading[:, i] = d; X[:, i] = X[:, p] + .15 * d
    X = X.reshape(-1, 3); base = np.arange(MOLS)[:, None] * n
    links = [(np.concatenate(base + t[:, 0].astype(int)), np.concatenate(base + t[:, 1].astype(int)), np.tile(t[:, 2], MOLS)) for t in (bond, near)]
    # atoms up to three bonds apart are held by the lists above, so they do not push each other
    hop = np.full((n, n), 9); np.fill_diagonal(hop, 0)
    for a, b, _ in bond: hop[int(a), int(b)] = hop[int(b), int(a)] = 1
    for k in range(n): hop = np.minimum(hop, hop[:, k:k + 1] + hop[k:k + 1])
    steps = 2600
    for step in range(steps):
        heat = max(0, 1 - step / (steps * .6)); reach = .30 + (CONTACT - .30) * min(1, step / (steps * .4))
        P = cKDTree(X % BOX, boxsize=BOX * (1 + 1e-12)).query_pairs(reach, output_type="ndarray")
        a, b = P[:, 0], P[:, 1]
        keep = (a // n != b // n) | (hop[a % n, b % n] > 3); a, b = a[keep], b[keep]
        d = X[a] - X[b]; d -= BOX * np.round(d / BOX); r = np.maximum(np.linalg.norm(d, axis=1), 1e-3)
        push = np.zeros_like(X); f = (.22 * (reach - r) / r)[:, None] * d
        np.add.at(push, a, f); np.add.at(push, b, -f)
        X += np.clip(push, -.05, .05) + rng.normal(size=X.shape) * .012 * heat
        for _ in range(4):
            for a, b, want in links:
                d = X[a] - X[b]; r = np.maximum(np.linalg.norm(d, axis=1), 1e-3)
                f = (.5 * (want - r) / r)[:, None] * d
                fix, hits = np.zeros_like(X), np.zeros(len(X))
                np.add.at(fix, a, f); np.add.at(fix, b, -f); np.add.at(hits, a, 1); np.add.at(hits, b, 1)
                X += fix / np.maximum(hits, 1)[:, None] * 1.5
        if step % 400 == 0 or step == steps - 1: print(step, "pairs closer than reach", len(P), "worst push", round(float(np.abs(push).max()), 3))
    a, b, want = links[0]; off = np.abs(np.linalg.norm(X[a] - X[b], axis=1) - want)
    P = cKDTree(X % BOX, boxsize=BOX * (1 + 1e-12)).query_pairs(.36, output_type="ndarray"); P = P[(P[:, 0] // n) != (P[:, 1] // n)]
    d = X[P[:, 0]] - X[P[:, 1]]; d -= BOX * np.round(d / BOX); r = np.linalg.norm(d, axis=1)
    M = X.reshape(MOLS, n, 3); c = M.mean(1); wide = np.linalg.norm(M - c[:, None], axis=2).max(1)
    print(f"box {BOX:.3f} nm, bonds off by {off.mean() * 1000:.1f} pm on average and {off.max() * 1000:.0f} at most, "
          f"closest atoms of two molecules {r.min():.3f} nm, {(r < .3).sum()} pairs under 0.30, molecule radius {wide.mean():.2f} ({wide.max():.2f} most)")
    M = M - c[:, None]; c %= BOX
    unit = max(np.abs(M).max(), BOX) / 32000
    pack = lambda v: base64.b64encode(np.round(v / unit).astype("<i2").tobytes()).decode()
    OUT.write_text(json.dumps(dict(name="Triolein", formula="C57H104O6", density_g_ml=DENSITY, molar_mass=MASS, source="https://en.wikipedia.org/wiki/Triolein",
        molecules=MOLS, atoms=n, box_nm=round(BOX, 5), volume_nm3=round(VOLUME, 4), unit=unit, oxygen=np.flatnonzero(kind == 1).tolist(), centers=pack(c), offsets=pack(M))) + "\n")
    print(OUT, OUT.stat().st_size // 1024, "kB")

if __name__ == "__main__":
    main()

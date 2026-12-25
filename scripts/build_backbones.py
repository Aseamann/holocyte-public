"""Backbone traces for the ribbon, tube and surface styles in the viewer.

A scene stores one bead per residue, which is enough for a filled model but not for a ribbon. This
script goes back to the coordinate file each model came from (already in data/cache), finds the
residues behind the beads, and writes the C-alpha positions, the direction of each carbonyl and the
secondary structure, all in the frame of the scene.

The residues are found by geometry. The distances from a bead to the next six are the same in the
file and in the scene, however the model was trimmed, turned or assembled from chains. Every
matched stretch is then placed by a rigid fit and rejected if it misses by more than 0.02 nm.

Writes viewer/<scene>/backbone.bin and backbone.json. Run after build_scene.py:

    .venv/bin/python scripts/build_backbones.py                 every scene in viewer/scenes.json
    .venv/bin/python scripts/build_backbones.py scene_platelet  one folder
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from holocyte import structure as S  # noqa: E402
from holocyte.http import CachedClient, HttpError  # noqa: E402

CACHE = ROOT / "data" / "cache"
HOSTS = ("files.rcsb.org", "alphafold.ebi.ac.uk", "models.rcsb.org", "opm-assets.storage.googleapis.com")
REACH = 6            # beads compared ahead of each bead
STRIDE = 10          # 3 x int16 position, 3 x int8 direction, 1 byte of flags
COIL, HELIX, STRAND, NUCLEIC = 0, 1, 2, 3
LOW, START = 4, 8    # low confidence; first residue after a chain break. Bits 4-6 hold the chain tone.


def cached_files() -> dict[str, list[Path]]:
    """Structure id (upper case) to every cached coordinate file that holds it."""
    out: dict[str, list[Path]] = {}
    for host in CACHE.iterdir():
        if host.name not in HOSTS and "opm" not in host.name:
            continue
        for meta in host.rglob("*.meta.json"):
            try:
                url = json.loads(meta.read_text()).get("url", "")
            except ValueError:
                continue
            name = url.rsplit("/", 1)[-1].split("?")[0]
            m = re.match(r"(AF-[A-Z0-9]+(?:-F\d+)?)", name) or re.match(r"([0-9][A-Za-z0-9]{3})\b", name)
            if m and re.search(r"\.(cif|pdb)(\d|\.gz)?", name):
                out.setdefault(m[1].upper(), []).append(meta.with_name(meta.name[: -len(".meta.json")]))
    return out


def read_text(p: Path) -> str:
    import gzip
    b = p.read_bytes()
    while b[:2] == b"\x1f\x8b":
        b = gzip.decompress(b)
    return b.decode("utf-8", "replace")


CLIENT = CachedClient(CACHE)


def download(pdb: str) -> list[Path]:
    """Entry and first assembly from RCSB, for models whose file was cached under another name."""
    got = []
    for name in (f"{pdb.upper()}.cif", f"{pdb.upper()}-assembly1.cif"):
        url = f"https://files.rcsb.org/download/{name}"
        try:
            CLIENT.get_text(url)
            got.append(CLIENT._key("GET", url, None))
        except HttpError:
            pass
    return got


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def assign(ca, n, c, o, brk) -> np.ndarray:
    """Helices and strands from backbone hydrogen bonds (the Kabsch and Sander energy). Arrays in
    nm, one row per residue; brk marks the first residue of each unbroken stretch."""
    m = len(ca)
    ss = np.zeros(m, np.uint8)
    if m < 6:
        return ss
    good = np.isfinite(n).all(1) & np.isfinite(c).all(1) & np.isfinite(o).all(1)
    h = np.full_like(n, np.nan)
    h[1:] = n[1:] + 0.101 * unit(c[:-1] - o[:-1])
    h[brk] = np.nan
    donor = np.where(good & np.isfinite(h).all(1))[0]
    accept = np.where(good)[0]
    if not len(donor) or not len(accept):
        return ss
    pairs = cKDTree(n[donor]).query_ball_tree(cKDTree(o[accept]), 0.52)
    d = np.repeat(donor, [len(p) for p in pairs])
    a = accept[np.fromiter((x for p in pairs for x in p), int, count=len(d))]
    keep = (np.abs(d - a) > 1)
    d, a = d[keep], a[keep]
    dist = lambda x, y: np.maximum(np.linalg.norm(x - y, axis=1), 0.05)  # noqa: E731
    e = 2.79 * (1 / dist(o[a], n[d]) + 1 / dist(c[a], h[d]) - 1 / dist(o[a], h[d]) - 1 / dist(c[a], n[d]))
    keep = e < -0.5
    bonds = set(zip(a[keep].tolist(), d[keep].tolist()))  # (C=O of, N-H of)
    stretch = np.cumsum(brk)
    turn = np.zeros(m + 6, bool)
    for i, j in bonds:
        if j - i == 4 and stretch[i] == stretch[j]:
            turn[i] = True
    for i in range(1, m - 4):
        if turn[i] and turn[i - 1]:
            ss[i:i + 4] = HELIX
    bridge = np.zeros(m, bool)
    for i, j in bonds:
        # antiparallel: i<->j both ways, or (i-1 -> j+1) and (j-1 -> i+1); parallel: the two
        # bonds from one residue to the neighbors of the other
        if abs(i - j) > 2 and (j, i) in bonds:
            bridge[[i, j]] = True
        a1, b1 = i + 1, j - 1          # O(i) - N(j), O(b1-1) - N(a1+1)
        if abs(a1 - b1) > 2 and (b1 - 1, a1 + 1) in bonds and 0 <= b1 and a1 < m:
            bridge[[a1, b1]] = True
        if abs(i + 1 - j) > 2 and (j, i + 2) in bonds and i + 1 < m:
            bridge[[i + 1, j]] = True
    strand = bridge & (ss == COIL)
    # close one-residue gaps, then drop bridges that stand alone
    gap = np.zeros(m, bool)
    gap[1:-1] = strand[:-2] & strand[2:] & (ss[1:-1] == COIL)
    strand |= gap
    run = 0
    for i in range(m + 1):
        if i < m and strand[i] and not (brk[i] and run):
            run += 1
            continue
        if run >= 3:
            ss[i - run:i] = STRAND
        run = 1 if i < m and strand[i] else 0
    return ss


SOURCE: dict[Path, dict | None] = {}


def source(p: Path) -> dict | None:
    """One coordinate file as residues: centroid, C-alpha, direction, secondary structure."""
    if p in SOURCE:
        return SOURCE[p]
    text = read_text(p)
    atoms = S.parse_mmcif_atoms(text) if "_atom_site." in text else S.parse_pdb_atoms(text)
    rid: dict = {}
    idx = np.array([rid.setdefault((a["chain"], a["resi"]), len(rid)) for a in atoms], int)
    m = len(rid)
    if m < REACH + 2:
        SOURCE[p] = None
        return None
    xyz = np.array([[a["x"], a["y"], a["z"]] for a in atoms], float) / 10
    cnt = np.bincount(idx, minlength=m)
    mid = np.stack([np.bincount(idx, xyz[:, k], m) for k in range(3)], 1) / cnt[:, None]
    nuc = np.bincount(idx, [a["kind"] == "nuc" for a in atoms], m) / cnt > .5
    part = {k: np.full((m, 3), np.nan) for k in ("CA", "N", "C", "O", "P", "C4'")}
    base = np.zeros((m, 4))
    for i, a, x in zip(idx, atoms, xyz):
        k = a["atom"]
        if k in part and np.isnan(part[k][i, 0]):
            part[k][i] = x
        if nuc[i] and "'" not in k and k not in ("P", "OP1", "OP2", "OP3", "O1P", "O2P", "O3P"):
            base[i, :3] += x
            base[i, 3] += 1
    ca = np.where(nuc[:, None], np.where(np.isfinite(part["C4'"]), part["C4'"], part["P"]), part["CA"])
    lost = ~np.isfinite(ca).all(1)
    ca[lost] = mid[lost]
    chain = np.array([k[0] for k in rid])
    brk = np.ones(m, bool)
    brk[1:] = (chain[1:] != chain[:-1]) | (nuc[1:] != nuc[:-1]) | \
        (np.linalg.norm(ca[1:] - ca[:-1], axis=1) > np.where(nuc[1:], .95, .47))
    ss = assign(ca, part["N"], part["C"], part["O"], brk)
    ss[nuc] = NUCLEIC
    direction = part["O"] - part["C"]
    seen = base[:, 3] > 0
    direction[nuc] = 0
    direction[nuc & seen] = base[nuc & seen, :3] / base[nuc & seen, 3:] - ca[nuc & seen]
    direction[~np.isfinite(direction).all(1)] = 0
    direction[~nuc] = unit(direction[~nuc])
    # Most scenes center a bead on its residue. The older illustrations center it on CA or P.
    p1 = np.where(nuc[:, None], part["P"], part["CA"])
    p1 = np.where(np.isfinite(p1), p1, mid)
    out = {"refs": [(x, cKDTree(signature(x))) for x in (mid, p1)],
           "ca": ca, "dir": direction, "ss": ss, "brk": brk, "n": m}
    SOURCE[p] = out
    return out


def signature(p: np.ndarray) -> np.ndarray:
    m = len(p)
    out = np.full((max(0, m - REACH), REACH), 0.)
    for k in range(1, REACH + 1):
        out[:, k - 1] = np.linalg.norm(p[k:k + len(out)] - p[:len(out)], axis=1)
    return out


def fit(a: np.ndarray, b: np.ndarray):
    """Rotation and translation taking a onto b, and the largest miss."""
    ca, cb = a.mean(0), b.mean(0)
    u, _, vt = np.linalg.svd((a - ca).T @ (b - cb))
    d = np.sign(np.linalg.det(vt.T @ u.T))
    r = vt.T @ np.diag([1, 1, d]) @ u.T
    return r, cb - r @ ca, float(np.sqrt((((a - ca) @ r.T - (b - cb)) ** 2).sum(1)).max())


def trace(beads: np.ndarray, files: list[Path]) -> tuple[np.ndarray, float] | None:
    """The backbone behind one model's beads, best over the cached files that could hold it."""
    p, n = beads[:, :3].astype(float), len(beads)
    if n < REACH + 2:
        return None
    sig = signature(p)
    best, share = None, 0.
    for src, (ref, tree) in ((s, r) for s in map(source, files) if s for r in s["refs"]):
        dist, near = tree.query(sig, distance_upper_bound=.012)
        hit = np.full(n, -1)
        i = 0
        ca, direction = p.copy(), np.zeros((n, 3))
        ss, brk = np.zeros(n, np.uint8), np.zeros(n, bool)
        while i < len(sig):
            if not np.isfinite(dist[i]):
                i += 1
                continue
            j = near[i]
            k = 1
            while i + k < len(sig) and j + k < tree.n and \
                    np.abs(sig[i + k] - tree.data[j + k]).max() < .012:
                k += 1
            # the last matched signature vouches for the beads it looked ahead to
            size = min(k + REACH, n - i, src["n"] - j)
            r, t, miss = fit(ref[j:j + size], p[i:i + size])
            if miss > .02:                         # shorten to one window rather than guess
                size = REACH + 1
                r, t, miss = fit(ref[j:j + size], p[i:i + size])
            if miss <= .02:
                new = np.arange(size)[hit[i:i + size] < 0]
                at = i + new
                hit[at] = j + new
                ca[at] = src["ca"][j + new] @ r.T + t
                direction[at] = src["dir"][j + new] @ r.T
                ss[at] = src["ss"][j + new]
                brk[at] = src["brk"][j + new]
            i += max(1, size - REACH) if miss <= .02 else 1
        # Two matches side by side are joined when their ends could be bonded.
        step = np.linalg.norm(ca[1:] - ca[:-1], axis=1)
        joined = (hit[1:] == hit[:-1] + 1) & (hit[1:] > 0)
        nuc = ss == NUCLEIC
        brk[1:] |= ~joined & (step > np.where(nuc[1:], .95, .47))
        brk[0] = True
        got = float((hit >= 0).mean())
        if got > share:
            best, share = (ca, direction, ss, brk, hit >= 0), got
        if share > .985:
            break
    if best is None or share < .5:
        return None
    ca, direction, ss, brk, seen = best
    flag = beads[:, 4].astype(int)
    keep = (flag % 8) != 2                                  # glycan beads have no backbone
    low = (flag % 8) == 1
    bits = ss | (LOW * low).astype(np.uint8) | (START * brk).astype(np.uint8) | ((flag // 8 % 8) << 4).astype(np.uint8)
    # A glycan bead between two residues must not hide a break.
    carry = False
    for i in range(len(bits)):
        if not keep[i]:
            carry |= bool(brk[i])
        elif carry:
            bits[i] |= START
            carry = False
    return np.column_stack([ca, direction, bits])[keep], float(seen[keep].mean())


def pack(rows: np.ndarray) -> tuple[float, bytes]:
    scale = max(1e-6, float(np.abs(rows[:, :3]).max()) / 32767)
    out = np.zeros(len(rows), np.dtype([("p", "<i2", 3), ("d", "i1", 3), ("f", "u1")]))
    out["p"] = np.round(rows[:, :3] / scale)
    out["d"] = np.clip(np.round(rows[:, 3:6] * 127), -127, 127)
    out["f"] = rows[:, 6].astype(np.uint8)
    assert out.itemsize == STRIDE
    return scale, out.tobytes()


def build(folder: Path, files: dict) -> None:
    scene = json.loads((folder / "scene.json").read_text())
    lods = {x["name"]: x for x in scene.get("lods") or []}
    if "residue" not in lods:
        print(f"{folder.name}: no residue detail")
        return
    beads = np.fromfile(folder / lods["residue"]["file"], np.float32).reshape(-1, 5)
    done: dict = {}
    index, blob, wanted, missed = {}, bytearray(), 0, []
    for i, t in enumerate(scene["types"]):
        at = (t.get("lod") or {}).get("residue")
        sid = str((t.get("structure") or {}).get("id") or "")
        if not at or t.get("kind") in ("illustration", "polymer", "glycolipid", "dna") or not sid:
            continue
        wanted += 1
        m = re.match(r"(AF-[A-Z0-9]+(?:-F\d+)?)", sid) or re.match(r"([0-9][A-Za-z0-9]{3})", sid)
        paths = files.get(m[1].upper(), []) if m else []
        mine = beads[at[0]:at[0] + at[1]]
        key = (sid, mine.tobytes())
        if key not in done:
            found = trace(mine, paths) if paths else None
            if (not found or found[1] < .8) and m and not m[1].startswith("AF-"):
                more = [p for p in download(m[1]) if p not in paths]
                files[m[1].upper()] = paths = [*paths, *more]
                found = (trace(mine, more) if more else None) or found
            if found:
                scale, raw = pack(found[0])
                done[key] = [len(blob), len(raw) // STRIDE, round(scale, 9), round(found[1], 3)]
                blob += raw
            else:
                done[key] = None
        if done[key]:
            index[t.get("id", i)] = done[key]
        else:
            missed.append(f"{t['name']} ({sid}, {len(paths)} files)")
    (folder / "backbone.bin").write_bytes(blob)
    (folder / "backbone.json").write_text(json.dumps(
        {"version": 1, "stride": STRIDE, "bytes": len(blob), "types": index}, separators=(",", ":")) + "\n")
    print(f"{folder.name}: {len(index)}/{wanted} models, {len(blob) / 1e6:.1f} MB", flush=True)
    for x in missed[:12]:
        print("   no backbone:", x)


def main():
    files = cached_files()
    print(len(files), "structures in the cache", flush=True)
    names = sys.argv[1:] or [s["path"].strip("/") for s in json.loads((ROOT / "viewer/scenes.json").read_text())["scenes"]]
    for n in names:
        folder = ROOT / "viewer" / n
        if (folder / "scene.json").exists():
            SOURCE.clear()
            build(folder, files)


if __name__ == "__main__":
    main()

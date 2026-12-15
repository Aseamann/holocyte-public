"""Sequence-based localization clues, used when databases are silent.

Transparent rules, not a trained model, so every call can say why it was made:
- Sec signal peptide (type I): positive n-region, hydrophobic h-region, small residues at -3/-1
  before an AxA-like cleavage site (von Heijne rules).
- Lipoprotein signal peptide (type II): signal peptide ending in a lipobox [LVI][ASTVI][GAS]C.
- Transmembrane helices: Kyte-Doolittle hydropathy, 19-residue window, mean > 1.6.
- Mitochondrial presequence: N-terminal 25 residues rich in R/K, hydroxylated and hydrophobic
  residues, almost no D/E (MitoFates-style heuristics).
- ER retention: C-terminal KDEL/HDEL; peroxisome: C-terminal SKL (PTS1); nuclear localization:
  classic K/R clusters (pat4 / bipartite).
Each call returns {"label", "confidence", "evidence"}. Confidences are deliberately modest.
"""
from __future__ import annotations

import re

KD = {"A": 1.8, "R": -4.5, "N": -3.5, "D": -3.5, "C": 2.5, "Q": -3.5, "E": -3.5, "G": -0.4,
      "H": -3.2, "I": 4.5, "L": 3.8, "K": -3.9, "M": 1.9, "F": 2.8, "P": -1.6, "S": -0.8,
      "T": -0.7, "W": -0.9, "Y": -1.3, "V": 4.2}
LIPOBOX = re.compile(r"[LVIAG][ASTVIG][GAS]C")
SMALL = set("AGSCTV")


def hydropathy(seq: str, w: int) -> list[float]:
    v = [KD.get(a, 0.0) for a in seq]
    if len(v) < w:
        return []
    s = sum(v[:w])
    out = [s / w]
    for i in range(w, len(v)):
        s += v[i] - v[i - w]
        out.append(s / w)
    return out


def tm_segments(seq: str, w: int = 19, cut: float = 1.6, skip_to: int = 0) -> list[tuple[int, int]]:
    """Predicted TM helices as 1-based (start, end), non-overlapping."""
    h = hydropathy(seq, w)
    segs, i = [], 0
    while i < len(h):
        if h[i] > cut and i >= skip_to:
            j = i
            while j + 1 < len(h) and h[j + 1] > cut:
                j += 1
            k = max(range(i, j + 1), key=lambda x: h[x])  # center on the peak window
            segs.append((k + 1, k + w))
            i = k + w
        else:
            i += 1
    return segs


def signal_peptide(seq: str) -> dict | None:
    """Detect an N-terminal Sec signal peptide. Returns {"cleave", "type", "score"} or None."""
    n = seq[:45]
    if len(n) < 20 or not n.startswith("M"):
        return None
    best = None
    for hs in range(2, 14):            # h-region start
        for hl in range(7, 16):        # h-region length
            he = hs + hl
            if he + 3 > len(n):
                break
            hreg = n[hs:he]
            hyd = sum(KD.get(a, 0) for a in hreg) / hl
            if hyd < 1.9 or sum(a in "DEKR" for a in hreg) > 1:
                continue
            nreg = n[:hs]
            pos = sum(a in "KR" for a in nreg) - sum(a in "DE" for a in nreg)
            # lipobox right after the h-region: type II (lipoprotein)
            m = LIPOBOX.search(n, he - 3, min(len(n), he + 8))
            if m:
                score = hyd / 3 + 0.3 * (pos > 0) + 0.6
                cand = {"cleave": m.end() - 1, "type": "II (lipoprotein)", "score": round(score, 2),
                        "h_region": [hs + 1, he], "lipobox": m.group()}
            else:
                # cleavage 3-8 residues after the h-region with small residues at -3 and -1
                for c in range(he + 3, min(len(n), he + 9)):
                    if n[c - 1] in SMALL and n[c - 3] in SMALL and n[c - 2] not in "P" and n[c] != "P":
                        score = hyd / 3 + 0.3 * (pos > 0) + 0.2 * (n[c - 1] == "A") + 0.1 * (n[c - 3] == "A")
                        cand = {"cleave": c, "type": "I (Sec)", "score": round(score, 2),
                                "h_region": [hs + 1, he]}
                        break
                else:
                    continue
            if best is None or cand["score"] > best["score"]:
                best = cand
    if best and best["score"] >= 1.0:
        return best
    return None


def mito_presequence(seq: str) -> float:
    """0..1 score for an N-terminal mitochondrial targeting sequence."""
    s = seq[1:26]
    if len(s) < 20:
        return 0.0
    pos = sum(a in "RK" for a in s)
    acid = sum(a in "DE" for a in s)
    hydro = sum(a in "LAIVFMW" for a in s)
    hydrox = sum(a in "ST" for a in s)
    sc = 0.0
    if acid <= 1:
        sc += 0.35
    sc += min(pos, 6) * 0.07 + min(hydro, 10) * 0.02 + min(hydrox, 6) * 0.02
    if "R" in s[:12]:
        sc += 0.05
    return round(min(sc, 1.0), 2) if acid <= 2 else 0.0


def nls(seq: str) -> bool:
    return bool(re.search(r"[KR]{4}|P[KR]{3}|[KR]{2}.{10,12}[KR]{3}", seq))


def predict(seq: str, organism: str = "bacterium") -> dict:
    """Best-guess localization label for an unannotated protein."""
    ev = []
    sp = signal_peptide(seq)
    skip = sp["cleave"] if sp else 0
    tms = tm_segments(seq, skip_to=skip)
    if sp:
        ev.append(f"signal peptide type {sp['type']} (h-region {sp['h_region']}, cleave after {sp['cleave']}"
                  + (f", lipobox {sp['lipobox']})" if "lipobox" in sp else ")"))
    if tms:
        ev.append(f"{len(tms)} hydrophobic TM segment(s) (KD window 19 > 1.6)")
    tail = seq[-4:]
    if organism == "bacterium":
        if sp and "lipobox" in sp:
            return {"label": "lipoprotein", "confidence": 0.6, "evidence": ev, "tm": tms, "sp": sp}
        if tms:
            return {"label": "membrane", "confidence": 0.55 + 0.05 * min(len(tms), 4), "evidence": ev, "tm": tms, "sp": sp}
        if sp:
            return {"label": "surface", "confidence": 0.5, "evidence": ev, "tm": tms, "sp": sp}
        return {"label": "cytoplasm", "confidence": 0.5, "evidence": ev + ["no targeting signal found"],
                "tm": tms, "sp": sp}
    # eukaryote (human)
    if sp:
        if tail[-4:] in ("KDEL", "HDEL"):
            return {"label": "er_lumen", "confidence": 0.75, "evidence": ev + [f"C-terminal {tail}"], "tm": tms, "sp": sp}
        if tms:
            return {"label": "plasma_membrane", "confidence": 0.45, "evidence": ev + ["secretory pathway membrane protein; plasma membrane assumed"], "tm": tms, "sp": sp}
        return {"label": "extracellular", "confidence": 0.5, "evidence": ev + ["secreted (no TM after signal peptide)"], "tm": tms, "sp": sp}
    m = mito_presequence(seq)
    if m >= 0.6:
        ev.append(f"mitochondrial presequence score {m}")
        return {"label": "mito_inner_membrane" if tms else "mito_matrix", "confidence": round(0.3 + 0.4 * m, 2),
                "evidence": ev, "tm": tms, "sp": sp}
    if tms:
        return {"label": "er_membrane", "confidence": 0.4, "evidence": ev + ["TM without signal peptide; ER membrane assumed (tail-anchored or multi-pass)"], "tm": tms, "sp": sp}
    if seq.endswith("SKL"):
        return {"label": "peroxisome", "confidence": 0.6, "evidence": ev + ["C-terminal SKL (PTS1)"], "tm": tms, "sp": sp}
    if nls(seq):
        return {"label": "nucleus", "confidence": 0.4, "evidence": ev + ["K/R-rich nuclear localization motif"], "tm": tms, "sp": sp}
    return {"label": "cytosol", "confidence": 0.45, "evidence": ev + ["no targeting signal found"], "tm": tms, "sp": sp}

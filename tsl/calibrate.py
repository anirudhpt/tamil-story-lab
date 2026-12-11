"""Does the rubric separate a channel's high performers from its low performers?

Input: data/scores/*.csv with columns id, group (high|low), outlier, and one column per
rubric criterion (blank = not scored), plus any extra 0/1 features (e.g. series).
Output: printed table + reports/calibration_<file>.md

Metrics
- AUC: chance a random high video out-scores a random low one (0.5 = coin flip).
- Spearman rho between the rubric share and the outlier score.
- Per-criterion mean difference (high - low) and its own AUC, which is what drives reweighting.
"""
import csv
import os
import sys

from . import rubric

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def auc(high, low):
    if not high or not low:
        return None
    wins = sum((h > l) + 0.5 * (h == l) for h in high for l in low)
    return wins / (len(high) * len(low))


def ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(a, b):
    ra, rb = ranks(a), ranks(b)
    n = len(a)
    ma, mb = sum(ra) / n, sum(rb) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va = sum((x - ma) ** 2 for x in ra) ** 0.5
    vb = sum((y - mb) ** 2 for y in rb) ** 0.5
    return cov / (va * vb) if va and vb else None


def run(path):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    for r in rows:
        got, possible = rubric.total({k: float(r[k]) for k in rubric.V1 if r.get(k)})
        r["_share"] = got / possible
        r["_gates"] = rubric.gates({k: float(r[k]) for k in rubric.V1 if r.get(k)})
    hi = [r for r in rows if r["group"] == "high"]
    lo = [r for r in rows if r["group"] == "low"]
    out = []
    out.append("# Calibration: %s\n" % os.path.basename(path))
    out.append("n = %d (%d high, %d low)\n" % (len(rows), len(hi), len(lo)))
    a = auc([r["_share"] for r in hi], [r["_share"] for r in lo])
    rho = spearman([r["_share"] for r in rows], [float(r["outlier"]) for r in rows])
    out.append("| Measure | Value |\n|---|---|")
    out.append("| Rubric total, mean share of points (high) | %.0f%% |" % (100 * sum(r["_share"] for r in hi) / len(hi)))
    out.append("| Rubric total, mean share of points (low) | %.0f%% |" % (100 * sum(r["_share"] for r in lo) / len(lo)))
    out.append("| AUC, rubric total (0.5 = coin flip) | %.2f |" % a)
    out.append("| Spearman rho, rubric vs outlier score | %.2f |" % rho)
    out.append("| Videos failing a hard gate (high / low) | %d / %d |\n" % (
        sum(bool(r["_gates"]) for r in hi), sum(bool(r["_gates"]) for r in lo)))
    feats = [k for k in rubric.V1 if any(r.get(k) for r in rows)]
    feats += [k for k in rows[0] if k not in rubric.V1 and k not in (
        "id", "group", "outlier", "first_line_gist", "scorer_note", "channel", "format", "batch", "title")
        and not k.startswith("_")]
    out.append("| Criterion | Weight v1 | Mean high | Mean low | AUC |\n|---|---|---|---|---|")
    for k in feats:
        h = [float(r[k]) for r in hi if r.get(k) not in (None, "")]
        l = [float(r[k]) for r in lo if r.get(k) not in (None, "")]
        if not h or not l:
            continue
        out.append("| %s | %s | %.2f | %.2f | %.2f |" % (
            k, rubric.V1.get(k, "not in rubric"), sum(h) / len(h), sum(l) / len(l), auc(h, l)))
    text = "\n".join(out) + "\n"
    rep = os.path.join(ROOT, "reports", "calibration_" + os.path.basename(path).replace(".csv", ".md"))
    open(rep, "w", encoding="utf-8").write(text)
    print(text)
    return a, rho


if __name__ == "__main__":
    for p in sys.argv[1:]:
        run(p)

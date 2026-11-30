"""Agreement between annotators of the human-review sheet, and with the answer key.

    python -m relmap.review_agreement NAME=sheet.csv NAME=sheet.xlsx ... [--key data/review/review_key.csv]

Each sheet is a filled copy of data/review/review_sheet.csv (.csv or .xlsx; extra title rows are
skipped). Reports, for the answer column: accuracy against the key, pairwise agreement and Cohen's
kappa, and Fleiss' kappa over all annotators. For naturalness (1-5): mean, exact and within-one
agreement, quadratic-weighted kappa and Krippendorff's alpha (interval). Also lists every item
where an annotator disagrees with the key or flags more than one fitting candidate.
"""
import argparse
import csv
import re
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from itertools import combinations
from statistics import mean

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def xlsx_rows(path):
    z = zipfile.ZipFile(path)
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(NS + "si"):
            shared.append("".join(t.text or "" for t in si.iter(NS + "t")))
    sheet = sorted(n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))[0]
    for row in ET.fromstring(z.read(sheet)).iter(NS + "row"):
        cells = {}
        for c in row.iter(NS + "c"):
            col = re.match(r"[A-Z]+", c.get("r")).group()
            idx = 0
            for ch in col:
                idx = idx * 26 + ord(ch) - 64
            v = c.find(NS + "v")
            if c.get("t") == "s":
                cells[idx - 1] = shared[int(v.text)]
            elif c.get("t") == "inlineStr":
                cells[idx - 1] = "".join(t.text or "" for t in c.iter(NS + "t"))
            else:
                cells[idx - 1] = v.text if v is not None else ""
        if cells:
            yield [cells.get(i, "") for i in range(max(cells) + 1)]


def load_sheet(path):
    """{question id: {"answer", "natural", "multi", "notes"}} from a filled review sheet."""
    if path.lower().endswith(".xlsx"):
        rows = list(xlsx_rows(path))
    else:
        rows = list(csv.reader(open(path, encoding="utf-8-sig")))
    start = next(i for i, r in enumerate(rows) if len(r) > 1 and r[0].strip() == "item" and r[1].strip() == "id")
    head = [h.strip().lower() for h in rows[start]]
    col = lambda prefix: next(i for i, h in enumerate(head) if h.startswith(prefix))
    a, n, m, notes = col("your_answer"), col("natural"), col("more_than_one"), col("notes")
    out = {}
    for r in rows[start + 1:]:
        if len(r) <= a or not r[1].strip():
            continue
        get = lambda i: r[i].strip() if i < len(r) else ""
        nat = get(n)
        out[get(1)] = {"answer": get(a).upper()[:1] or None,
                       "natural": float(nat) if re.fullmatch(r"\d+(\.\d+)?", nat) else None,
                       "multi": get(m).lower().startswith("y"),
                       "notes": get(notes)}
    return out


def cohen(x, y, cats):
    n = len(x)
    po = sum(a == b for a, b in zip(x, y)) / n
    px, py = Counter(x), Counter(y)
    pe = sum(px[c] * py[c] for c in cats) / n ** 2
    return po, (po - pe) / (1 - pe) if pe < 1 else float("nan")


def fleiss(table, cats):
    """table: list of per-item lists of labels (same number of raters per item)."""
    k = len(table[0])
    P = [(sum(c * c for c in Counter(r).values()) - k) / (k * (k - 1)) for r in table]
    p = Counter(l for r in table for l in r)
    total = len(table) * k
    pe = sum((p[c] / total) ** 2 for c in cats)
    return (mean(P) - pe) / (1 - pe) if pe < 1 else float("nan")


def weighted_kappa(x, y, cats):
    """Quadratic-weighted Cohen's kappa for ordinal ratings."""
    idx = {c: i for i, c in enumerate(cats)}
    k, n = len(cats), len(x)
    w = lambda i, j: ((i - j) / (k - 1)) ** 2
    obs = sum(w(idx[a], idx[b]) for a, b in zip(x, y)) / n
    px, py = Counter(x), Counter(y)
    exp = sum(px[a] * py[b] * w(idx[a], idx[b]) for a in cats for b in cats) / n ** 2
    return 1 - obs / exp if exp else float("nan")


def kripp_interval(table):
    """Krippendorff's alpha, interval metric, for items rated by every annotator."""
    vals = [v for r in table for v in r]
    m = len(table[0])
    do = sum((a - b) ** 2 for r in table for a, b in combinations(r, 2)) * 2 / (len(table) * m * (m - 1))
    de = sum((a - b) ** 2 for a, b in combinations(vals, 2)) * 2 / (len(vals) * (len(vals) - 1))
    return 1 - do / de if de else float("nan")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("sheets", nargs="+", help="NAME=path to a filled review sheet (.csv or .xlsx)")
    p.add_argument("--key", default="data/review/review_key.csv")
    args = p.parse_args()

    key = {r["id"]: r for r in csv.DictReader(open(args.key, encoding="utf-8-sig"))}
    sheets = {}
    for s in args.sheets:
        name, path = s.split("=", 1)
        sheets[name] = load_sheet(path)
    names = list(sheets)
    ids = [i for i in key if all(i in sheets[n] for n in names)]
    print(f"{len(ids)} items rated by all {len(names)} annotators ({', '.join(names)})\n")

    print("Answers")
    for n in names:
        right = sum(sheets[n][i]["answer"] == key[i]["answer"] for i in ids)
        print(f"  {n:<10} agrees with the key on {right}/{len(ids)} ({right / len(ids):.1%})")
    letters = list("ABCD")
    for a, b in combinations(names, 2):
        po, k = cohen([sheets[a][i]["answer"] for i in ids], [sheets[b][i]["answer"] for i in ids], letters)
        print(f"  {a} vs {b}: agreement {po:.1%}, Cohen's kappa {k:.3f}")
    if len(names) > 2:
        f = fleiss([[sheets[n][i]["answer"] for n in names] for i in ids], letters)
        allsame = sum(len({sheets[n][i]['answer'] for n in names}) == 1 for i in ids)
        print(f"  all {len(names)} agree on {allsame}/{len(ids)} items; Fleiss' kappa {f:.3f}")

    print("\nNaturalness (1 = unnatural, 5 = natural)")
    nat_ids = [i for i in ids if all(sheets[n][i]["natural"] is not None for n in names)]
    for n in names:
        v = [sheets[n][i]["natural"] for i in nat_ids]
        dist = Counter(int(x) for x in v)
        print(f"  {n:<10} mean {mean(v):.2f}   " + "  ".join(f"{s}:{dist[s]}" for s in range(1, 6)))
    for a, b in combinations(names, 2):
        x = [int(sheets[a][i]["natural"]) for i in nat_ids]
        y = [int(sheets[b][i]["natural"]) for i in nat_ids]
        exact = sum(u == v for u, v in zip(x, y)) / len(x)
        near = sum(abs(u - v) <= 1 for u, v in zip(x, y)) / len(x)
        print(f"  {a} vs {b}: exact {exact:.1%}, within one point {near:.1%}, "
              f"weighted kappa {weighted_kappa(x, y, [1, 2, 3, 4, 5]):.3f}")
    alpha = kripp_interval([[sheets[n][i]["natural"] for n in names] for i in nat_ids])
    print(f"  Krippendorff's alpha (interval), all annotators: {alpha:.3f}")
    by_size = defaultdict(list)
    for i in nat_ids:
        by_size[key[i]["n_relationships"]].append(mean(sheets[n][i]["natural"] for n in names))
    print("  mean naturalness by relationships per story: "
          + ", ".join(f"{k}: {mean(v):.2f} (n={len(v)})" for k, v in sorted(by_size.items())))

    print("\nMore than one candidate fits")
    for n in names:
        flagged = [i for i in ids if sheets[n][i]["multi"]]
        print(f"  {n:<10} flagged {len(flagged)}: {', '.join(flagged) or 'none'}")

    print("\nItems where any annotator differs from the key")
    for i in ids:
        picks = {n: sheets[n][i]["answer"] for n in names}
        if any(v != key[i]["answer"] for v in picks.values()):
            types = {L: key[i][f"{L}_type"] for L in letters}
            desc = ", ".join(f"{n} {v} ({types.get(v, '?')})" for n, v in picks.items())
            print(f"  {i} ({key[i]['split']}, {key[i]['n_relationships']} rel.): key {key[i]['answer']}; {desc}")


if __name__ == "__main__":
    main()

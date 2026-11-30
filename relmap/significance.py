"""Paired significance tests between conditions, per split.

    python -m relmap.significance results/gemma-4-E4B-q4.jsonl
    python -m relmap.significance results/<name>.jsonl --pairs hybrid:cot,hybrid_reread:hybrid

For each split (and all test splits together) and each pair A:B, on the questions both have:
  McNemar      exact two-sided binomial test on the questions only one of them got right
  permutation  sign-flip of each paraphrase group's summed difference (twins stay together),
               20000 draws, seed 0
  CI           95% cluster bootstrap of the accuracy difference, as in relmap.evaluate
"""
import argparse
import random
from collections import defaultdict
from math import comb

from .evaluate import by_condition, load

SPLITS = ["dev", "test_familiar", "test_heldout_shape", "test_heldout_domain"]
DEFAULT_PAIRS = "hybrid:cot,hybrid_reread:cot,hybrid_reread:hybrid"


def mcnemar(b, c):
    """Exact two-sided McNemar p-value from the two discordant counts."""
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(comb(n, k) for k in range(min(b, c) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def permutation(diffs_by_group, draws=20000, seed=0):
    """Two-sided sign-flip test on per-group summed differences."""
    rng = random.Random(seed)
    sums = [sum(d) for d in diffs_by_group.values()]
    obs = abs(sum(sums))
    hits = sum(abs(sum(s if rng.random() < 0.5 else -s for s in sums)) >= obs - 1e-12 for _ in range(draws))
    return (hits + 1) / (draws + 1)


def boot_ci(diffs_by_group, n=2000, seed=0):
    rng = random.Random(seed)
    groups = list(diffs_by_group.values())
    means = []
    for _ in range(n):
        vals = [v for g in rng.choices(groups, k=len(groups)) for v in g]
        means.append(sum(vals) / len(vals))
    means.sort()
    return means[int(0.025 * n)], means[int(0.975 * n)]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("results")
    p.add_argument("--pairs", default=DEFAULT_PAIRS, help="comma-separated A:B condition pairs")
    args = p.parse_args()
    by = by_condition(load(args.results))
    pairs = [tuple(x.split(":")) for x in args.pairs.split(",")]
    scopes = [(s, {s}) for s in SPLITS] + [("test (all)", set(SPLITS[1:]))]

    print(f"{'split':<20} {'comparison':<26} {'acc A':>6} {'acc B':>6} {'diff':>7} {'95% CI':>18} "
          f"{'A only':>6} {'B only':>6} {'McNemar p':>10} {'perm p':>8}")
    for name, splits in scopes:
        printed = False
        for a, b in pairs:
            if a not in by or b not in by:
                continue
            ids = sorted(i for i in set(by[a]) & set(by[b]) if by[a][i]["split"] in splits)
            if not ids:
                continue
            groups = defaultdict(list)
            only_a = only_b = 0
            for i in ids:
                ra, rb = by[a][i]["correct"], by[b][i]["correct"]
                only_a += ra and not rb
                only_b += rb and not ra
                groups[by[a][i]["group"]].append(int(ra) - int(rb))
            acc_a = sum(by[a][i]["correct"] for i in ids) / len(ids)
            acc_b = sum(by[b][i]["correct"] for i in ids) / len(ids)
            lo, hi = boot_ci(groups)
            print(f"{name:<20} {a + ' vs ' + b:<26} {acc_a:>6.1%} {acc_b:>6.1%} {acc_a - acc_b:>+7.1%} "
                  f"[{lo:+.1%}, {hi:+.1%}]".rjust(0) + f" {only_a:>6} {only_b:>6} "
                  f"{mcnemar(only_a, only_b):>10.2g} {permutation(groups):>8.2g}")
            printed = True
        if printed:
            print()


if __name__ == "__main__":
    main()

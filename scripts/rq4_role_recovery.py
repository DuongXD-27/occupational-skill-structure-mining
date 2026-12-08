"""Can unsupervised clustering recover each role?

    python scripts/rq4_role_recovery.py

K-Means (cosine, same _fit as src/analysis/rq4.py) on the analysis set for k = 3, 4, 5; for
each role, F1 against its best-matching cluster. Only human-labelled postings are compared:
model labels were learned from the same skills and would inflate the match. F1 >= 0.5 means
the role shows up as structure in the data.

Writes reports/analysis/rq2_rq4_data_ai/rq4_role_recovery.csv and rq4_role_crosstab_k<k>.csv.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.analysis import config, rq4

ROLES = ["DA", "DE", "DS", "MLE", "AIE"]


def best_match_f1(roles: pd.Series, clusters, role: str) -> float:
    best = 0.0
    for c in sorted(set(clusters)):
        tp = int(((roles == role) & (clusters == c)).sum())
        if tp:
            p = tp / int((clusters == c).sum())
            r = tp / int((roles == role).sum())
            best = max(best, 2 * p * r / (p + r))
    return best


def run(matrix: Path, analysis_set: Path, out: Path, ks=(3, 4, 5), min_jobs_per_skill: int = 3,
        seed: int = config.RANDOM_SEED) -> pd.DataFrame:
    M = pd.read_parquet(matrix).set_index("job_id")
    A = pd.read_csv(analysis_set).set_index("job_id")
    M = M.loc[M.index.intersection(A.index)]
    M = M.loc[:, M.sum() >= min_jobs_per_skill]
    M = M[M.sum(axis=1) > 0]
    roles = A.loc[M.index, "role"]
    human = (A.loc[M.index, "role_source"] == "human").to_numpy()
    rh = roles[human]
    rows = []
    out.mkdir(parents=True, exist_ok=True)
    for k in ks:
        c = rq4._fit(M.to_numpy(), k, seed)
        ch = c[human]
        pd.crosstab(pd.Series(ch, name="cluster"), rh.rename("role").reset_index(drop=True)).to_csv(
            out / f"rq4_role_crosstab_k{k}.csv")
        for r in ROLES:
            f1 = best_match_f1(rh.reset_index(drop=True), ch, r)
            rows.append({"k": k, "role": r, "n_human": int((rh == r).sum()), "best_match_f1": round(f1, 4),
                         "recovered": f1 >= 0.5})
    res = pd.DataFrame(rows)
    res.to_csv(out / "rq4_role_recovery.csv", index=False)
    return res


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--matrix", default="data/features/job_skill_matrix.parquet")
    ap.add_argument("--analysis-set", default="reports/tasks/analysis_set.csv")
    ap.add_argument("--out", default="reports/analysis/rq2_rq4_data_ai")
    a = ap.parse_args()
    res = run(Path(a.matrix), Path(a.analysis_set), Path(a.out))
    print(res.pivot(index="role", columns="k", values="best_match_f1").round(2).to_string())


if __name__ == "__main__":
    main()

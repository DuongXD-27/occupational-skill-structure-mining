"""Task 2B: core, nice-to-have and distinctive skills of each role.

Thresholds fixed before looking at results:
  core          required in >= 50% of the role's postings;
  nice-to-have  present in >= 20% and more often "preferred" than "required";
  distinctive   lift of the required rate vs the other Data/AI roles >= 2
                (and at least MIN_DISTINCTIVE_JOBS postings, so lift is not from 1-2 postings).
Stability: 1,000 bootstrap resamples of the role's postings; a label is kept only if it holds
in >= 90% of them. Roles with < 15 postings get no conclusion; OTHER is not profiled.
"""
from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

from .common import DATA_ROLES, SEED

CORE_MIN_REQUIRED = 0.50
NICE_MIN_PRESENT = 0.20
DISTINCTIVE_MIN_LIFT = 2.0
MIN_DISTINCTIVE_JOBS = 3
MIN_ROLE_JOBS = 15
STABILITY_ITERATIONS = 1000
STABILITY_MIN = 0.90
CATEGORIES = ("core", "nice_to_have", "distinctive")


class LevelMatrix:
    """Three binary posting x skill matrices: required, preferred, present."""

    def __init__(self, levels: pd.DataFrame, job_ids):
        self.job_ids = list(job_ids)
        self.skills = sorted(levels["skill"].unique())
        row = {j: i for i, j in enumerate(self.job_ids)}
        col = {s: i for i, s in enumerate(self.skills)}
        shape = (len(self.job_ids), len(self.skills))
        self.R = np.zeros(shape)
        self.P = np.zeros(shape)
        self.A = np.zeros(shape)
        for j, s, lv in levels[["job_id", "skill", "level"]].itertuples(index=False):
            if j not in row:
                continue
            i, k = row[j], col[s]
            self.A[i, k] = 1
            if lv == "required":
                self.R[i, k] = 1
            elif lv == "preferred":
                self.P[i, k] = 1
        self.row = row

    def rows(self, ids) -> np.ndarray:
        return np.array([self.row[j] for j in ids], dtype=int)

    def rates(self, rows: np.ndarray, w: Optional[np.ndarray] = None) -> dict:
        w = np.ones(len(rows)) if w is None else w
        n = w.sum()
        req = w @ self.R[rows]
        pref = w @ self.P[rows]
        pres = w @ self.A[rows]
        return {"required_rate": req / n, "preferred_rate": pref / n, "present_rate": pres / n,
                "required_jobs": req, "preferred_jobs": pref}


def _categorize(r: dict, other_req: np.ndarray) -> dict:
    with np.errstate(divide="ignore", invalid="ignore"):
        lift = np.where(other_req > 0, r["required_rate"] / other_req,
                        np.where(r["required_rate"] > 0, np.inf, np.nan))
    return {
        "lift": lift,
        "core": r["required_rate"] >= CORE_MIN_REQUIRED,
        "nice_to_have": (r["present_rate"] >= NICE_MIN_PRESENT) & (r["preferred_jobs"] > r["required_jobs"]),
        "distinctive": (np.nan_to_num(lift, nan=0.0) >= DISTINCTIVE_MIN_LIFT) & (r["required_jobs"] >= MIN_DISTINCTIVE_JOBS),
    }


def role_skill_table(
    levels: pd.DataFrame,
    roles: pd.DataFrame,
    iterations: int = STABILITY_ITERATIONS,
    seed: int = SEED,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """levels: job_id, skill, level (one row per posting-skill). roles: job_id, role (valid only).

    Returns (role x skill table, role sizes).
    """
    roles = roles[roles["role"].isin(DATA_ROLES)]
    sizes = roles["role"].value_counts().reindex(DATA_ROLES, fill_value=0)
    size_df = pd.DataFrame({"role": sizes.index, "n_jobs": sizes.values, "analysed": sizes.values >= MIN_ROLE_JOBS})
    if levels.empty or roles.empty:
        return pd.DataFrame(), size_df
    LM = LevelMatrix(levels, roles["job_id"])
    by_role = {r: LM.rows(roles.loc[roles["role"] == r, "job_id"]) for r in DATA_ROLES}

    rng = np.random.default_rng(seed)
    tables = []
    for r in DATA_ROLES:
        rows = by_role[r]
        if len(rows) < MIN_ROLE_JOBS:
            continue
        others = np.concatenate([by_role[o] for o in DATA_ROLES if o != r])
        other_req = LM.rates(others)["required_rate"] if len(others) else np.zeros(len(LM.skills))
        base = LM.rates(rows)
        cat = _categorize(base, other_req)
        hits = {c: np.zeros(len(LM.skills)) for c in CATEGORIES}
        for _ in range(iterations):
            w = np.bincount(rng.integers(0, len(rows), len(rows)), minlength=len(rows)).astype(float)
            bc = _categorize(LM.rates(rows, w), other_req)
            for c in CATEGORIES:
                hits[c] += bc[c] == cat[c]
        t = pd.DataFrame({"role": r, "n_role_jobs": len(rows), "skill": LM.skills, **base, "lift": cat["lift"]})
        for c in CATEGORIES:
            t[c] = cat[c]
            t[f"{c}_stability"] = hits[c] / iterations
            t[f"{c}_stable"] = cat[c] & (t[f"{c}_stability"].values >= STABILITY_MIN)
        tables.append(t[t["present_rate"] > 0])
    out = pd.concat(tables, ignore_index=True) if tables else pd.DataFrame()
    if len(out):
        out = out.sort_values(["role", "required_rate", "present_rate"], ascending=[True, False, False]).reset_index(drop=True)
        for c in ("required_rate", "preferred_rate", "present_rate", "lift") + tuple(f"{c}_stability" for c in CATEGORIES):
            out[c] = out[c].astype(float).round(4)
    return out, size_df


def summary(table: pd.DataFrame, top: int = 15) -> dict:
    """Short per-role lists with stable skills only."""
    res = {}
    if table.empty:
        return res
    for r, g in table.groupby("role"):
        res[r] = {
            "n_jobs": int(g["n_role_jobs"].iloc[0]),
            "core": g[g["core_stable"]].sort_values("required_rate", ascending=False)["skill"].head(top).tolist(),
            "nice_to_have": g[g["nice_to_have_stable"]].sort_values("present_rate", ascending=False)["skill"].head(top).tolist(),
            "distinctive": g[g["distinctive_stable"]].sort_values("lift", ascending=False)["skill"].head(top).tolist(),
            "core_unstable": g[g["core"] & ~g["core_stable"]]["skill"].head(top).tolist(),
        }
    return res

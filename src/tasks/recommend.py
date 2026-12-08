"""Task 3: match a person's skills to roles and suggest what to learn next.

- Role profile: weight = required rate + 0.5 * preferred rate.
- Fit: cosine between the user's skills and the profile, plus core skills covered/missing.
- Next-skill methods: popularity (baseline), cooccurrence (mean P(skill | owned skill)),
  role_aware (half co-occurrence, half role profiles weighted by predicted role), and an
  optional public list per role.
- Scoring without users: hide 2 required skills of each test posting (chosen by hash), give
  the rest as the user's skills, measure Recall@5. Statistics are learned on train postings only.
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from .common import DATA_ROLES, ROOT, SEED, bootstrap_ci, stable_hash

K = 5
N_MASK = 2
MIN_SKILLS_FOR_EVAL = 4
MIN_CONDITION_COUNT = 3
PUBLIC_LIST_PATH = ROOT / "config/public_role_skills.csv"


# ---------------------------------------------------------------- role profiles

@dataclass
class RoleProfiles:
    weights: pd.DataFrame                 # role x skill
    core: dict = field(default_factory=dict)   # role -> [stable core skills]

    @classmethod
    def from_levels(cls, levels: pd.DataFrame, roles: pd.DataFrame, core: Optional[dict] = None) -> "RoleProfiles":
        df = levels.merge(roles[["job_id", "role"]], on="job_id")
        df = df[df["role"].isin(DATA_ROLES)]
        n = roles[roles["role"].isin(DATA_ROLES)].groupby("role")["job_id"].nunique()
        val = df["level"].map({"required": 1.0, "preferred": 0.5, "mentioned": 0.0})
        W = df.assign(v=val).pivot_table(index="role", columns="skill", values="v", aggfunc="sum", fill_value=0.0)
        W = W.div(n.reindex(W.index), axis=0)
        return cls(W, core or {})

    def match(self, skills: list[str]) -> pd.DataFrame:
        u = pd.Series(0.0, index=self.weights.columns)
        known = [s for s in skills if s in u.index]
        u[known] = 1.0
        W = self.weights
        num = W.values @ u.values
        den = np.linalg.norm(W.values, axis=1) * (np.linalg.norm(u.values) or 1.0)
        cos = np.divide(num, den, out=np.zeros_like(num), where=den > 0)
        rows = []
        for i, r in enumerate(W.index):
            core = self.core.get(r, [])
            have = [s for s in core if s in skills]
            missing_core = [s for s in core if s not in skills]
            top = W.loc[r].sort_values(ascending=False)
            missing_top = [s for s in top.index if s not in skills and top[s] > 0][:10]
            rows.append({"role": r, "score": float(cos[i]),
                         "core_coverage": (len(have) / len(core)) if core else None,
                         "core_have": have, "core_missing": missing_core, "important_missing": missing_top})
        return pd.DataFrame(rows).sort_values("score", ascending=False).reset_index(drop=True)


# ---------------------------------------------------------------- recommender

class Recommender:
    """Learned from the skill lists of postings (all levels)."""

    def __init__(self, skill_sets: list[list[str]], roles: Optional[list[str]] = None,
                 profiles: Optional[RoleProfiles] = None, public_list: Optional[dict] = None):
        vocab = sorted({s for ss in skill_sets for s in ss})
        self.vocab = vocab
        self.col = {s: i for i, s in enumerate(vocab)}
        X = np.zeros((len(skill_sets), len(vocab)))
        for r, ss in enumerate(skill_sets):
            for s in ss:
                X[r, self.col[s]] = 1
        self.X = X
        self.freq = X.sum(axis=0)
        self.C = X.T @ X                                 # co-occurrence
        self.profiles = profiles
        self.public_list = public_list or {}
        self.role_clf = None
        if roles is not None and profiles is not None:
            y = np.asarray(roles, dtype=object)
            keep = np.isin(y, list(profiles.weights.index))
            if keep.sum() and len(set(y[keep])) >= 2:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    self.role_clf = LogisticRegression(class_weight="balanced", max_iter=3000).fit(X[keep], y[keep])

    def _vec(self, skills):
        v = np.zeros(len(self.vocab))
        for s in skills:
            if s in self.col:
                v[self.col[s]] = 1
        return v

    def role_proba(self, skills) -> pd.Series:
        if self.role_clf is None:
            return pd.Series(dtype=float)
        p = self.role_clf.predict_proba(self._vec(skills)[None, :])[0]
        return pd.Series(p, index=self.role_clf.classes_)

    def scores(self, skills: list[str], method: str) -> pd.Series:
        have = [self.col[s] for s in skills if s in self.col]
        if method == "popularity":
            sc = self.freq.astype(float).copy()
        elif method in ("cooccurrence", "role_aware"):
            cond = [i for i in have if self.freq[i] >= MIN_CONDITION_COUNT]
            if cond:
                sc = (self.C[cond] / self.freq[cond][:, None]).mean(axis=0)
            else:
                sc = self.freq / max(self.freq.max(), 1)
            if method == "role_aware" and self.profiles is not None and self.role_clf is not None:
                rp = self.role_proba(skills)
                W = self.profiles.weights.reindex(columns=self.vocab, fill_value=0.0)
                prof = (W.loc[rp.index].values * rp.values[:, None]).sum(axis=0)
                sc = 0.5 * sc + 0.5 * prof
        elif method == "public_list":
            sc = self.freq / (10 * max(self.freq.max(), 1))           # tie-break by popularity
            rp = self.role_proba(skills)
            role = rp.idxmax() if len(rp) else None
            for rank, s in enumerate(self.public_list.get(role, [])):
                if s in self.col:
                    sc[self.col[s]] = 10.0 - rank * 1e-3
        else:
            raise ValueError(method)
        sc = pd.Series(np.asarray(sc, dtype=float), index=self.vocab)
        return sc.drop([s for s in skills if s in sc.index])

    def recommend(self, skills: list[str], method: str = "role_aware", k: int = K) -> list[str]:
        sc = self.scores(skills, method)
        return sc.sort_values(ascending=False, kind="stable").head(k).index.tolist()


def load_public_list(path: Path = PUBLIC_LIST_PATH) -> dict:
    """Optional role,rank,skill,source list chosen before seeing results (e.g. from ESCO)."""
    if not Path(path).exists():
        return {}
    df = pd.read_csv(path, dtype=str).dropna(subset=["role", "skill"])
    if df.empty:
        return {}
    df["rank"] = pd.to_numeric(df.get("rank"), errors="coerce").fillna(999)
    return {r: g.sort_values("rank")["skill"].tolist() for r, g in df.groupby("role")}


# ---------------------------------------------------------------- evaluation

def masked_cases(levels: pd.DataFrame, job_ids: list[str], n_mask: int = N_MASK,
                 min_skills: int = MIN_SKILLS_FOR_EVAL) -> list[tuple[str, list[str], list[str]]]:
    """(job_id, given skills, hidden skills). Hides required skills first, chosen by hash."""
    by_job = {j: g for j, g in levels[levels["job_id"].isin(set(job_ids))].groupby("job_id")}
    out = []
    for j in job_ids:
        g = by_job.get(j)
        if g is None or len(g) < min_skills:
            continue
        req = sorted(g.loc[g["level"] == "required", "skill"])
        pool = req if len(req) >= n_mask else sorted(g["skill"])
        masked = sorted(pool, key=lambda s: stable_hash(j + "|" + s, "mask-v1:"))[:n_mask]
        given = sorted(set(g["skill"]) - set(masked))
        out.append((j, given, masked))
    return out


def evaluate(levels: pd.DataFrame, roles: pd.DataFrame, split: pd.Series, core: Optional[dict] = None,
             public_list: Optional[dict] = None, iterations: int = 5000, seed: int = SEED) -> dict:
    """levels: job_id, skill, level (valid postings). roles: job_id, role. split: job_id -> train|test."""
    train_ids = [j for j in roles["job_id"] if split.get(j) == "train"]
    test_ids = [j for j in roles["job_id"] if split.get(j) == "test"]
    tr_levels = levels[levels["job_id"].isin(train_ids)]
    tr_roles = roles[roles["job_id"].isin(train_ids)]
    profiles = RoleProfiles.from_levels(tr_levels, tr_roles, core)
    sets = tr_levels.groupby("job_id")["skill"].apply(list)
    ids = [j for j in train_ids if j in sets.index]
    role_of = dict(zip(roles["job_id"], roles["role"]))
    rec = Recommender([sets[j] for j in ids], [role_of[j] for j in ids], profiles, public_list)
    cases = masked_cases(levels, test_ids)
    methods = ["popularity", "cooccurrence", "role_aware"] + (["public_list"] if public_list else [])
    hits = {m: np.array([len(set(rec.recommend(g, m)) & set(msk)) / len(msk) for _, g, msk in cases]) for m in methods}
    out = {"n_cases": len(cases), "k": K, "n_mask": N_MASK, "methods": {}}
    for m, h in hits.items():
        lo, hi = bootstrap_ci(len(h), lambda i, h=h: float(h[i].mean()), iterations, seed)
        d = h - hits["popularity"]
        dlo, dhi = bootstrap_ci(len(h), lambda i, d=d: float(d[i].mean()), iterations, seed)
        out["methods"][m] = {"recall_at_k": float(h.mean()) if len(h) else float("nan"), "ci": [lo, hi],
                             "diff_vs_popularity": float(d.mean()) if len(d) else float("nan"),
                             "diff_ci": [dlo, dhi], "better_than_popularity": bool(dlo > 0) if m != "popularity" else None}
    if not public_list:
        out["note"] = "No config/public_role_skills.csv: public_list baseline skipped."
    return out

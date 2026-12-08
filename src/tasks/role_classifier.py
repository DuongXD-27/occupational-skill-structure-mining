"""Task 1: identify the role of a posting (DA, DE, DS, MLE, AIE or OTHER).

Methods compared on the same human-labelled test split (hash of job_id):
- baselines: title keyword rule, majority class;
- supervised on skills (logistic regression, random forest) and on text (TF-IDF), each trained
  on human labels and on weak title-derived labels;
- unsupervised: K-Means on normalised skill vectors, hierarchical (Jaccard), NMF; clusters are
  mapped to the majority train role and scored like a classifier, plus ARI.
Scores: macro-F1, per-class F1, 95% bootstrap CI and the paired difference to the title rule.
Titles are not an input of the skill/text models: the question is whether the content alone
identifies the role. Without human labels everything runs on weak labels (pipeline check only).
"""
from __future__ import annotations

import pickle
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import pandas as pd
from sklearn.cluster import AgglomerativeClustering, KMeans
from sklearn.decomposition import NMF
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import adjusted_rand_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import FunctionTransformer, normalize

from src.data_ai_terms import fold

from .common import (
    BOOTSTRAP_ITERATIONS,
    ROLES,
    SEED,
    TaskData,
    confusion,
    paired_difference_ci,
    score_predictions,
    title_rule_role,
)

MIN_TRAIN_PER_CLASS = 2


# ---------------------------------------------------------------- features

def fold_texts(texts):
    return [fold(t) for t in texts]


def make_text_model(C: float = 4.0) -> object:
    """TF-IDF 1-2 grams on accent-stripped text, class-weighted logistic regression."""
    return make_pipeline(
        FunctionTransformer(fold_texts),
        TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_df=0.9, sublinear_tf=True, max_features=50_000),
        LogisticRegression(C=C, class_weight="balanced", max_iter=3000),
    )


def make_skill_logreg(C: float = 1.0) -> object:
    return LogisticRegression(C=C, class_weight="balanced", max_iter=3000)


def make_skill_rf(seed: int = SEED) -> object:
    return RandomForestClassifier(n_estimators=400, class_weight="balanced_subsample", min_samples_leaf=1,
                                  random_state=seed, n_jobs=-1)


@dataclass
class Method:
    name: str
    family: str            # baseline | supervised | unsupervised
    features: str          # title | skills | text | none
    make: Optional[Callable[[], object]] = None


SUPERVISED = [
    Method("skills_logreg", "supervised", "skills", make_skill_logreg),
    Method("skills_rf", "supervised", "skills", make_skill_rf),
    Method("text_tfidf_logreg", "supervised", "text", make_text_model),
]


def _X(data: TaskData, idx: np.ndarray, features: str):
    if features == "skills":
        return data.M.values[idx].astype(float)
    if features == "text":
        return data.jobs["text"].values[idx].tolist()
    raise ValueError(features)


def _fit_predict(method: Method, data: TaskData, train_idx, y_train, test_idx) -> tuple[np.ndarray, object]:
    model = method.make()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.fit(_X(data, train_idx, method.features), y_train)
    return model.predict(_X(data, test_idx, method.features)), model


# ---------------------------------------------------------------- unsupervised

def _map_clusters(clusters_train: np.ndarray, y_train: np.ndarray, default: str) -> dict:
    """Map each cluster to the majority role of its labelled train postings (else default)."""
    out = {}
    for c in np.unique(clusters_train):
        ys = y_train[clusters_train == c]
        out[c] = pd.Series(ys).mode().iloc[0] if len(ys) else default
    return out


def unsupervised_assignments(data: TaskData, k: int, seed: int = SEED) -> dict[str, np.ndarray]:
    """Cluster labels for all postings (no labels used); postings without skills get -1."""
    X = data.M.values.astype(float)
    has = X.sum(axis=1) > 0
    out = {}
    Xn = normalize(X[has])
    km = KMeans(n_clusters=k, n_init=20, random_state=seed).fit_predict(Xn)
    hc = AgglomerativeClustering(n_clusters=k, metric="jaccard", linkage="average").fit_predict(X[has].astype(bool))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        W = NMF(n_components=k, init="nndsvda", random_state=seed, max_iter=1000).fit_transform(X[has])
    nmf = W.argmax(axis=1)
    for name, lab in (("kmeans_cosine", km), ("hierarchical_jaccard", hc), ("nmf_topics", nmf)):
        full = np.full(len(X), -1)
        full[has] = lab
        out[name] = full
    return out


def nmf_topics(data: TaskData, k: int, top: int = 10, seed: int = SEED) -> pd.DataFrame:
    """Top skills of each NMF topic (a posting is a mix of topics)."""
    X = data.M.values.astype(float)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = NMF(n_components=k, init="nndsvda", random_state=seed, max_iter=1000).fit(X)
    rows = []
    for t, comp in enumerate(model.components_):
        order = np.argsort(comp)[::-1][:top]
        rows.append({"topic": t, "top_skills": "; ".join(data.M.columns[order])})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- evaluation

@dataclass
class Task1Result:
    basis: str                              # human | weak
    scores: pd.DataFrame                    # one row per (method, training labels)
    per_class: pd.DataFrame
    predictions: pd.DataFrame               # job_id, true, <method>...
    confusions: dict = field(default_factory=dict)
    ari: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)


def evaluate(
    data: TaskData,
    human: Optional[pd.DataFrame] = None,
    iterations: int = BOOTSTRAP_ITERATIONS,
    seed: int = SEED,
    methods: list[Method] = SUPERVISED,
) -> Task1Result:
    jobs = data.jobs
    notes = []
    if human is not None and len(human):
        lab = jobs[["job_id"]].merge(human[["job_id", "role"]], on="job_id", how="left")["role"]
        basis = "human"
        missing = set(human["job_id"]) - set(jobs["job_id"])
        if missing:
            notes.append(f"{len(missing)} labelled postings are not in the data (duplicates or dropped); ignored.")
    else:
        lab = jobs["weak_role"].where(jobs["valid"] | (jobs["weak_role"] != "OTHER"), "OTHER")
        basis = "weak"
        notes.append("No human labels: scored on weak title labels, pipeline check only.")
    y = lab.values.astype(object)
    has_label = pd.notna(lab).values
    is_test = (jobs["split"] == "test").values
    test_idx = np.where(has_label & is_test)[0]
    train_idx = np.where(has_label & ~is_test)[0]
    weak_train_idx = np.where(~(has_label & is_test))[0]   # weak labels: every posting except the test set
    y_test = y[test_idx]

    preds = {"title_rule": jobs["weak_role"].values[test_idx]}
    info = {"title_rule": ("baseline", "title", "none")}
    majority = pd.Series(y[train_idx]).mode().iloc[0] if len(train_idx) else "OTHER"
    preds["majority"] = np.array([majority] * len(test_idx), dtype=object)
    info["majority"] = ("baseline", "none", basis)

    counts = pd.Series(y[train_idx]).value_counts()
    enough = len(counts) >= 2 and counts.min() >= MIN_TRAIN_PER_CLASS
    for m in methods:
        if basis == "human":
            if enough:
                p, _ = _fit_predict(m, data, train_idx, y[train_idx], test_idx)
                preds[f"{m.name}@human"] = p
                info[f"{m.name}@human"] = (m.family, m.features, "human")
            else:
                notes.append(f"Skipped {m.name}@human: too few human train labels ({counts.to_dict()}).")
        if basis == "weak":
            # weak train and test: only measures how well the model relearns the title rule
            p, _ = _fit_predict(m, data, train_idx, y[train_idx], test_idx)
        else:
            p, _ = _fit_predict(m, data, weak_train_idx, jobs["weak_role"].values[weak_train_idx], test_idx)
        preds[f"{m.name}@weak"] = p
        info[f"{m.name}@weak"] = (m.family, m.features, "weak")

    k = max(2, len(set(y[has_label])))
    clusters = unsupervised_assignments(data, k, seed)
    ari = {}
    for name, cl in clusters.items():
        mapping = _map_clusters(cl[train_idx], y[train_idx], majority)
        preds[name] = np.array([mapping.get(c, majority) for c in cl[test_idx]], dtype=object)
        info[name] = ("unsupervised", "skills", "train labels map clusters")
        ari[name] = float(adjusted_rand_score(y_test, cl[test_idx])) if len(test_idx) else float("nan")

    rows, per_class, conf = [], [], {}
    for name, p in preds.items():
        s = score_predictions(y_test, p, ROLES, iterations, seed)
        d = paired_difference_ci(y_test, p, preds["title_rule"], ROLES, iterations, seed) if name != "title_rule" else None
        fam, feat, trained_on = info[name]
        rows.append({
            "method": name, "family": fam, "features": feat, "trained_on": trained_on,
            "n_test": s["n"], "macro_f1": s["macro_f1"], "ci_low": s["macro_f1_ci"][0], "ci_high": s["macro_f1_ci"][1],
            "accuracy": s["accuracy"],
            "diff_vs_title": None if d is None else d["diff"],
            "diff_ci_low": None if d is None else d["ci"][0],
            "diff_ci_high": None if d is None else d["ci"][1],
            "better_than_title": None if d is None else d["better"],
        })
        for c, v in s["per_class"].items():
            per_class.append({"method": name, "role": c, **v})
        conf[name] = confusion(y_test, p, ROLES)

    pred_df = pd.DataFrame({"job_id": jobs["job_id"].values[test_idx], "true": y_test, **preds})
    scores = pd.DataFrame(rows).sort_values("macro_f1", ascending=False).reset_index(drop=True)
    return Task1Result(basis, scores, pd.DataFrame(per_class), pred_df, conf, ari, notes)


# ---------------------------------------------------------------- final model, stage-2 filter, cross-validation

METHODS_BY_NAME = {m.name: m for m in SUPERVISED}


@dataclass
class RoleModel:
    """Role model used after scoring: stage-2 filter, roles for tasks 2-3 and the app.

    The best supervised method, trained on all human labels (weak labels if there are none).
    """
    method: str
    features: str                  # skills | text
    model: object
    skill_columns: list
    trained_on: str
    roles: list

    def predict_proba(self, texts: list[str], skill_lists: list[list[str]]) -> pd.DataFrame:
        if self.features == "text":
            P = self.model.predict_proba(list(texts))
        else:
            col = {s: i for i, s in enumerate(self.skill_columns)}
            X = np.zeros((len(skill_lists), len(self.skill_columns)))
            for r, lst in enumerate(skill_lists):
                for s in lst:
                    if s in col:
                        X[r, col[s]] = 1
            P = self.model.predict_proba(X)
        return pd.DataFrame(P, columns=self.model.classes_)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as f:
            pickle.dump(self, f)

    @staticmethod
    def load(path: Path) -> "RoleModel":
        with Path(path).open("rb") as f:
            return pickle.load(f)


def best_supervised(scores: pd.DataFrame, default: str = "skills_logreg") -> str:
    """Supervised human-label method with the best test macro-F1 (name without @human)."""
    s = scores[(scores["family"] == "supervised") & (scores["trained_on"] == "human")]
    if s.empty:
        return default
    return s.sort_values("macro_f1", ascending=False)["method"].iloc[0].split("@")[0]


def fit_final_model(data: TaskData, human: Optional[pd.DataFrame] = None, method: str = "skills_logreg") -> RoleModel:
    """Train `method` on all human labels (train and test: this model is used, not scored).

    Weak labels are not mixed in: they come from titles, the very error stage 2 has to fix.
    """
    m = METHODS_BY_NAME[method]
    jobs = data.jobs
    if human is not None and len(human):
        hm = dict(zip(human["job_id"], human["role"]))
        idx = np.array([i for i, j in enumerate(jobs["job_id"]) if j in hm])
        y = np.array([hm[j] for j in jobs["job_id"].values[idx]], dtype=object)
        trained_on = "human"
    else:
        idx = np.arange(len(jobs))
        y = jobs["weak_role"].values
        trained_on = "weak"
    model = m.make()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.fit(_X(data, idx, m.features), y)
    return RoleModel(method, m.features, model, list(data.M.columns), trained_on, sorted(set(y)))


def assign_roles(data: TaskData, model: RoleModel, human: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    """Role for every posting: the human label if any, else the model (with probability)."""
    jobs = data.jobs
    P = model.predict_proba(jobs["text"].tolist(), jobs["skills"].tolist())
    pred = P.idxmax(axis=1).values
    conf = P.max(axis=1).values
    out = pd.DataFrame({"job_id": jobs["job_id"], "source": jobs["source"], "valid": jobs["valid"],
                        "title": jobs["title"].str.strip(), "weak_role": jobs["weak_role"],
                        "model_role": pred, "model_confidence": conf.round(4)})
    hm = {} if human is None else dict(zip(human["job_id"], human["role"]))
    out["human_role"] = out["job_id"].map(hm)
    out["role"] = out["human_role"].fillna(out["model_role"])
    out["role_source"] = np.where(out["human_role"].notna(), "human", "model")
    # stage 2: passed the keyword rule and has a Data/AI role
    out["analysis_set"] = out["valid"] & (out["role"] != "OTHER")
    return out


def cross_validate(data: TaskData, human: pd.DataFrame, methods: list[Method] = SUPERVISED, folds: int = 5,
                   iterations: int = BOOTSTRAP_ITERATIONS, seed: int = SEED) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Stratified CV over all human-labelled postings (complements the fixed split).

    Each posting is predicted once by a model that did not see it; scores, bootstrap CIs and
    the paired difference to the title rule use the pooled predictions.
    Returns (scores, out-of-fold predictions).
    """
    from sklearn.model_selection import StratifiedKFold
    jobs = data.jobs
    hm = dict(zip(human["job_id"], human["role"]))
    idx = np.array([i for i, j in enumerate(jobs["job_id"]) if j in hm])
    y = np.array([hm[j] for j in jobs["job_id"].values[idx]], dtype=object)
    n_splits = int(min(folds, pd.Series(y).value_counts().min()))
    preds = {"title_rule": jobs["weak_role"].values[idx]}
    if n_splits >= 2:
        skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=seed)
        for m in methods:
            p = np.empty(len(idx), dtype=object)
            for tr, te in skf.split(idx, y):
                p[te], _ = _fit_predict(m, data, idx[tr], y[tr], idx[te])
            preds[m.name] = p
    rows = []
    for name, p in preds.items():
        s = score_predictions(y, p, ROLES, iterations, seed)
        d = paired_difference_ci(y, p, preds["title_rule"], ROLES, iterations, seed) if name != "title_rule" else None
        rows.append({"method": name, "n": s["n"], "folds": n_splits, "macro_f1": s["macro_f1"],
                     "ci_low": s["macro_f1_ci"][0], "ci_high": s["macro_f1_ci"][1], "accuracy": s["accuracy"],
                     "diff_vs_title": None if d is None else d["diff"],
                     "diff_ci_low": None if d is None else d["ci"][0], "diff_ci_high": None if d is None else d["ci"][1],
                     "better_than_title": None if d is None else d["better"],
                     **{f"f1_{c}": v["f1"] for c, v in s["per_class"].items()}})
    oof = pd.DataFrame({"job_id": jobs["job_id"].values[idx], "true": y, **preds})
    return pd.DataFrame(rows).sort_values("macro_f1", ascending=False).reset_index(drop=True), oof


def filter_evaluation(sample: pd.DataFrame, human: pd.DataFrame, oof: Optional[pd.DataFrame] = None,
                      method: Optional[str] = None) -> dict:
    """Error of both filter stages on the labelling sample (job_id, stratum, source, weight).

    Stage 1 (keyword rule): precision among kept postings, Data/AI share among excluded ones;
    overall rates use strata weights. Stage 2 (model, out-of-fold predictions): precision of the
    analysis set and the share of true Data/AI postings it drops.
    """
    d = sample.merge(human[["job_id", "role"]], on="job_id")
    d["is_data"] = d["role"] != "OTHER"
    out = {"by_source": [], "n_labeled": int(len(d))}
    for (st, src), g in d.groupby(["stratum", "source"]):
        out["by_source"].append({"stratum": st, "source": src, "n": int(len(g)), "data_ai": int(g["is_data"].sum()),
                                 "rate": float(g["is_data"].mean())})
    k, e = d[d["stratum"] == "kept"], d[d["stratum"] == "excluded"]

    def wmean(g, col):
        return float((g[col] * g["weight"]).sum() / g["weight"].sum()) if len(g) else float("nan")
    out["stage1"] = {"kept_n": int(len(k)), "kept_precision": float(k["is_data"].mean()) if len(k) else None,
                     "kept_precision_weighted": wmean(k, "is_data"),
                     "excluded_n": int(len(e)), "excluded_data_rate": float(e["is_data"].mean()) if len(e) else None,
                     "excluded_data_rate_weighted": wmean(e, "is_data"),
                     "excluded_data_estimated_count": float((e["is_data"] * e["weight"]).sum())}
    if oof is not None and method in oof:
        kk = k.merge(oof[["job_id", method]], on="job_id")
        keep2 = kk[method] != "OTHER"
        tp = int((keep2 & kk["is_data"]).sum())
        out["stage2"] = {"method": method, "kept_n": int(len(kk)),
                         "passed_n": int(keep2.sum()),
                         "precision_after": tp / int(keep2.sum()) if keep2.sum() else None,
                         "precision_after_weighted": wmean(kk[keep2], "is_data") if keep2.sum() else None,
                         "data_ai_retained": tp / int(kk["is_data"].sum()) if kk["is_data"].sum() else None,
                         "other_removed": int((~keep2 & ~kk["is_data"]).sum()) / int((~kk["is_data"]).sum())
                         if (~kk["is_data"]).sum() else None}
    return out

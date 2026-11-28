"""Nhiệm vụ 1 — nhận diện vai trò của một tin (DA, DE, DS, MLE, AIE hoặc OTHER).

So các phương pháp trong Bảng "Các phương pháp nhận diện nhóm việc" (report/main.tex):

- mốc: đoán từ chức danh (luật từ khoá), đoán lớp đông nhất;
- có giám sát trên kỹ năng (hồi quy logistic, rừng ngẫu nhiên) và trên văn bản (TF-IDF);
  mỗi mô hình huấn luyện hai cách: trên nhãn người (phần train) và trên nhãn yếu từ chức danh;
- không giám sát: K-Means trên vector kỹ năng chuẩn hoá (tương đương cosine), phân cụm phân cấp
  (Jaccard), NMF trên "túi kỹ năng"; cụm được gán vai trò theo đa số nhãn train rồi chấm như
  một bộ phân loại, kèm ARI;
- LLM đọc hướng dẫn (src/tasks/llm_baseline.py) nếu đã có tệp dự đoán.

Mọi phương pháp chấm trên cùng tập test nhãn người (chia bằng hàm băm, common.split_of): macro-F1,
F1 từng lớp, khoảng tin cậy bootstrap 95% và hiệu so với mốc chức danh trên cùng các lần bốc.
Chức danh không phải đầu vào của các mô hình kỹ năng và văn bản: câu hỏi là nội dung tin có đủ để
nhận ra vai trò không, và chức danh đánh lừa đến đâu.

Khi chưa có nhãn người, hàm vẫn chạy và chấm trên nhãn yếu (``evaluation_basis = "weak"``):
đó chỉ là số tạm để kiểm tra đường ống, không đưa vào báo cáo.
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


# ---------------------------------------------------------------- đặc trưng

def fold_texts(texts):
    return [fold(t) for t in texts]


def make_text_model(C: float = 4.0) -> object:
    """TF-IDF từ 1–2 gram trên văn bản đã bỏ dấu, rồi hồi quy logistic có trọng số lớp."""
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
    family: str            # baseline | supervised | unsupervised | llm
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


# ---------------------------------------------------------------- không giám sát

def _map_clusters(clusters_train: np.ndarray, y_train: np.ndarray, default: str) -> dict:
    """Gán mỗi cụm vai trò đa số của các tin train có nhãn trong cụm (cụm không có tin nhãn → default)."""
    out = {}
    for c in np.unique(clusters_train):
        ys = y_train[clusters_train == c]
        out[c] = pd.Series(ys).mode().iloc[0] if len(ys) else default
    return out


def unsupervised_assignments(data: TaskData, k: int, seed: int = SEED) -> dict[str, np.ndarray]:
    """Nhãn cụm cho mọi tin (không dùng nhãn nào). Tin không có kỹ năng nào xếp vào cụm -1."""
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
    """Kỹ năng nặng nhất của từng chủ đề NMF: một tin là hỗn hợp các chủ đề (việc lai)."""
    X = data.M.values.astype(float)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = NMF(n_components=k, init="nndsvda", random_state=seed, max_iter=1000).fit(X)
    rows = []
    for t, comp in enumerate(model.components_):
        order = np.argsort(comp)[::-1][:top]
        rows.append({"topic": t, "top_skills": "; ".join(data.M.columns[order])})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- đánh giá

@dataclass
class Task1Result:
    basis: str                              # human | weak
    scores: pd.DataFrame                    # một dòng mỗi (phương pháp, nhãn huấn luyện)
    per_class: pd.DataFrame
    predictions: pd.DataFrame               # job_id, true, <phương pháp>...
    confusions: dict = field(default_factory=dict)
    ari: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)


def evaluate(
    data: TaskData,
    human: Optional[pd.DataFrame] = None,
    llm_predictions: Optional[pd.DataFrame] = None,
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
            notes.append(f"{len(missing)} tin có nhãn người không có trong dữ liệu (trùng hoặc đã bị bỏ); không dùng.")
    else:
        lab = jobs["weak_role"].where(jobs["valid"] | (jobs["weak_role"] != "OTHER"), "OTHER")
        basis = "weak"
        notes.append("Chưa có nhãn người: số liệu chấm trên nhãn yếu từ chức danh, chỉ để kiểm tra đường ống.")
    y = lab.values.astype(object)
    has_label = pd.notna(lab).values
    is_test = (jobs["split"] == "test").values
    test_idx = np.where(has_label & is_test)[0]
    train_idx = np.where(has_label & ~is_test)[0]
    weak_train_idx = np.where(~(has_label & is_test))[0]   # nhãn yếu: mọi tin trừ tập test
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
                notes.append(f"Bỏ {m.name}@human: phần train nhãn người quá ít ({counts.to_dict()}).")
        if basis == "weak":
            # trên nhãn yếu, train và test cùng là nhãn yếu: chỉ đo mô hình học lại được luật chức danh đến đâu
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

    if llm_predictions is not None and len(llm_predictions):
        m = dict(zip(llm_predictions["job_id"], llm_predictions["role"]))
        ids = jobs["job_id"].values[test_idx]
        if all(j in m for j in ids):
            preds["llm_zero_shot"] = np.array([m[j] for j in ids], dtype=object)
            info["llm_zero_shot"] = ("llm", "text", "none")
        else:
            notes.append(f"Bỏ LLM: thiếu dự đoán cho {sum(j not in m for j in ids)} tin test.")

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


# ---------------------------------------------------------------- mô hình cuối cho Nhiệm vụ 2–3 và ứng dụng

@dataclass
class RoleModel:
    """Mô hình văn bản và kỹ năng huấn luyện trên mọi nhãn có được; dùng cho ứng dụng."""
    text_model: object
    skill_model: object
    skill_columns: list
    trained_on: str
    roles: list

    def predict_proba_text(self, texts: list[str]) -> pd.DataFrame:
        P = self.text_model.predict_proba(texts)
        return pd.DataFrame(P, columns=self.text_model.classes_)

    def predict_proba_skills(self, skill_lists: list[list[str]]) -> pd.DataFrame:
        col = {s: i for i, s in enumerate(self.skill_columns)}
        X = np.zeros((len(skill_lists), len(self.skill_columns)))
        for r, lst in enumerate(skill_lists):
            for s in lst:
                if s in col:
                    X[r, col[s]] = 1
        P = self.skill_model.predict_proba(X)
        return pd.DataFrame(P, columns=self.skill_model.classes_)

    def predict_proba(self, texts: list[str], skill_lists: list[list[str]]) -> pd.DataFrame:
        """Trung bình xác suất của hai mô hình (cùng tập lớp)."""
        a = self.predict_proba_text(texts)
        b = self.predict_proba_skills(skill_lists).reindex(columns=a.columns, fill_value=0.0)
        return (a + b) / 2

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as f:
            pickle.dump(self, f)

    @staticmethod
    def load(path: Path) -> "RoleModel":
        with Path(path).open("rb") as f:
            return pickle.load(f)


def fit_final_model(data: TaskData, human: Optional[pd.DataFrame] = None) -> RoleModel:
    """Huấn luyện trên nhãn người nếu có (cả train lẫn test: đây là mô hình dùng, không phải để chấm),
    thêm nhãn yếu cho các tin chưa có nhãn người."""
    jobs = data.jobs
    y = jobs["weak_role"].copy()
    trained_on = "weak"
    if human is not None and len(human):
        hm = dict(zip(human["job_id"], human["role"]))
        y = pd.Series([hm.get(j, w) for j, w in zip(jobs["job_id"], jobs["weak_role"])])
        trained_on = "human+weak"
    idx = np.arange(len(jobs))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tm = make_text_model().fit(jobs["text"].tolist(), y.values)
        sm = make_skill_logreg().fit(data.M.values.astype(float), y.values)
    return RoleModel(tm, sm, list(data.M.columns), trained_on, sorted(set(y)))


def assign_roles(data: TaskData, model: RoleModel, human: Optional[pd.DataFrame] = None) -> pd.DataFrame:
    """Vai trò cho mọi tin: nhãn người nếu có, nếu không thì mô hình (kèm xác suất)."""
    jobs = data.jobs
    P = model.predict_proba(jobs["text"].tolist(), jobs["skills"].tolist())
    pred = P.idxmax(axis=1).values
    conf = P.max(axis=1).values
    out = pd.DataFrame({"job_id": jobs["job_id"], "valid": jobs["valid"], "title": jobs["title"].str.strip(),
                        "weak_role": jobs["weak_role"], "model_role": pred, "model_confidence": conf.round(4)})
    hm = {} if human is None else dict(zip(human["job_id"], human["role"]))
    out["human_role"] = out["job_id"].map(hm)
    out["role"] = out["human_role"].fillna(out["model_role"])
    out["role_source"] = np.where(out["human_role"].notna(), "human", "model")
    return out

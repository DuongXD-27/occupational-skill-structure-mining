"""Phần dùng chung cho Nhiệm vụ 1–3 (report/main.tex, mục nhận diện nhóm việc và giao thức đánh giá).

- Danh mục vai trò trong phạm vi Data/AI: DA, DE, DS, MLE, AIE và OTHER (không phải việc Data/AI).
- Chia train/test cố định bằng hàm băm của job_id: không ai chọn tay tin nào vào tập test.
- Khoảng tin cậy bootstrap 95% bốc lại theo *tin*.
- Đọc bảng sạch, kỹ năng, nhãn người; tính kỹ năng cho cả tin bị bộ lọc loại (mẫu gán nhãn có các tin này).
- Nhãn yếu suy từ chức danh: mốc "chỉ đọc chức danh" của Nhiệm vụ 1 và nhãn huấn luyện khi chưa có nhãn người.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

import numpy as np
import pandas as pd

from src.data_ai_terms import fold

ROOT = Path(__file__).resolve().parents[2]

ROLES = ["DA", "DE", "DS", "MLE", "AIE", "OTHER"]
DATA_ROLES = ["DA", "DE", "DS", "MLE", "AIE"]
ROLE_NAMES = {
    "DA": "Phân tích dữ liệu & BI",
    "DE": "Kỹ nghệ dữ liệu",
    "DS": "Khoa học dữ liệu",
    "MLE": "Kỹ sư học máy (gồm MLOps)",
    "AIE": "Kỹ sư ứng dụng AI (LLM)",
    "OTHER": "Không phải việc Data/AI",
}
# Nhãn của hướng dẫn v1 (07/11) không còn dùng. BA nghiệp vụ là OTHER; BA làm SQL/dashboard
# đã được hướng dẫn gán DA ngay từ v1, nên đổi BA -> OTHER không làm mất tin DA nào.
LEGACY_ROLE_MAP = {"BA": "OTHER"}

SPLIT_SALT = "role-split-v1:"
TEST_SHARE = 0.3
SEED = 42
BOOTSTRAP_ITERATIONS = 5000


# ---------------------------------------------------------------- chia tập, khoảng tin cậy

def stable_hash(text: str, salt: str = "") -> int:
    return int(hashlib.sha256((salt + text).encode("utf-8")).hexdigest()[:12], 16)


def split_of(job_id: str, salt: str = SPLIT_SALT, test_share: float = TEST_SHARE) -> str:
    """'test' hoặc 'train', chỉ phụ thuộc job_id."""
    return "test" if (stable_hash(job_id, salt) % 10_000) < test_share * 10_000 else "train"


def per_class_f1(y_true: Sequence[str], y_pred: Sequence[str], labels: Sequence[str]) -> dict:
    t = np.asarray(y_true, dtype=object)
    p = np.asarray(y_pred, dtype=object)
    out = {}
    for c in labels:
        tp = int(np.sum((t == c) & (p == c)))
        fp = int(np.sum((t != c) & (p == c)))
        fn = int(np.sum((t == c) & (p != c)))
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        out[c] = {"precision": prec, "recall": rec, "f1": f1, "support": tp + fn}
    return out


def macro_f1(y_true: Sequence[str], y_pred: Sequence[str], labels: Optional[Sequence[str]] = None) -> float:
    """Macro-F1 trên các lớp có mặt trong đáp án (lớp không có tin nào không kéo điểm về 0)."""
    t = list(y_true)
    labels = [c for c in (labels or ROLES) if c in set(t)]
    if not labels:
        return float("nan")
    return float(np.mean([v["f1"] for v in per_class_f1(t, y_pred, labels).values()]))


def bootstrap_ci(
    n: int,
    stat: Callable[[np.ndarray], float],
    iterations: int = BOOTSTRAP_ITERATIONS,
    seed: int = SEED,
    alpha: float = 0.05,
) -> tuple[float, float]:
    """Khoảng tin cậy phân vị cho stat(chỉ số các tin được bốc). Bốc lại theo tin, có hoàn lại."""
    if n == 0:
        return (float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(iterations):
        idx = rng.integers(0, n, size=n)
        v = stat(idx)
        if v == v:  # bỏ NaN
            vals.append(v)
    if not vals:
        return (float("nan"), float("nan"))
    lo, hi = np.percentile(vals, [100 * alpha / 2, 100 * (1 - alpha / 2)])
    return (float(lo), float(hi))


def score_predictions(
    y_true: Sequence[str],
    y_pred: Sequence[str],
    labels: Sequence[str] = ROLES,
    iterations: int = BOOTSTRAP_ITERATIONS,
    seed: int = SEED,
) -> dict:
    """Macro-F1 kèm khoảng tin cậy, F1 từng lớp và độ chính xác."""
    t = np.asarray(list(y_true), dtype=object)
    p = np.asarray(list(y_pred), dtype=object)
    labels = [c for c in labels if c in set(t)]
    lo, hi = bootstrap_ci(len(t), lambda i: macro_f1(t[i], p[i], labels), iterations, seed)
    return {
        "n": int(len(t)),
        "macro_f1": macro_f1(t, p, labels),
        "macro_f1_ci": [lo, hi],
        "accuracy": float(np.mean(t == p)) if len(t) else float("nan"),
        "per_class": per_class_f1(t, p, labels),
    }


def paired_difference_ci(
    y_true: Sequence[str],
    pred_a: Sequence[str],
    pred_b: Sequence[str],
    labels: Sequence[str] = ROLES,
    iterations: int = BOOTSTRAP_ITERATIONS,
    seed: int = SEED,
) -> dict:
    """Hiệu macro-F1 (a - b) trên cùng các lần bốc; a 'tốt hơn' b khi cả khoảng nằm trên 0."""
    t = np.asarray(list(y_true), dtype=object)
    a = np.asarray(list(pred_a), dtype=object)
    b = np.asarray(list(pred_b), dtype=object)
    labels = [c for c in labels if c in set(t)]
    diff = macro_f1(t, a, labels) - macro_f1(t, b, labels)
    lo, hi = bootstrap_ci(len(t), lambda i: macro_f1(t[i], a[i], labels) - macro_f1(t[i], b[i], labels),
                          iterations, seed)
    return {"diff": diff, "ci": [lo, hi], "better": bool(lo > 0)}


def confusion(y_true: Sequence[str], y_pred: Sequence[str], labels: Sequence[str] = ROLES) -> pd.DataFrame:
    m = pd.crosstab(pd.Series(list(y_true), name="true"), pd.Series(list(y_pred), name="pred"))
    return m.reindex(index=list(labels), columns=list(labels), fill_value=0)


# ---------------------------------------------------------------- nhãn yếu từ chức danh

# Thứ tự là luật: vế nào khớp trước thì thắng. Chức danh "Data Scientist (Machine Learning)" là DS;
# "AI Engineer (LLM)" là AIE; "AI/ML Engineer" là MLE vì có ML; chữ "AI" trơn đứng cuối và là AIE
# (khảo sát 12/11: khoảng 26/30 tin "AI Engineer" của ITviec làm ứng dụng LLM).
_TITLE_RULES: list[tuple[str, str]] = [
    ("AIE", r"\b(llms?|genai|gen\s*ai|generative|rag|ai\s+agents?|agentic|prompt|chatbot|conversational\s+ai)\b"),
    ("DS", r"\b(data\s+scien\w*|khoa\s+hoc\s+du\s+lieu|quant\w*|dinh\s+luong|statistic\w*|thong\s+ke|"
           r"risk\s+model\w*|credit\s+model\w*|mo\s+hinh\s+(rui\s+ro|tin\s+dung|du\s+bao)|model\s+validation|"
           r"kiem\s+dinh\s+mo\s+hinh|phan\s+tich\s+mo\s+hinh|rui\s+ro\s+mo\s+hinh|actuar\w*)\b"),
    ("MLE", r"\b(machine\s+learning|ml|mlops|hoc\s+may|deep\s+learning|computer\s+vision|thi\s+giac\s+may|"
            r"nlp|ai\s*/\s*ml|ml\s*/\s*ai|ai\s+research\w*|research\s+scientist|speech|ocr)\b"),
    ("DE", r"\b(data\s+engineer\w*|ky\s+su\s+du\s+lieu|etl|elt|big\s+data|data\s+architect\w*|data\s+platform|"
           r"data\s+warehouse|dataops|data\s+governance|quan\s+tri\s+du\s+lieu|data\s+quality|data\s+model\w*|"
           r"data\s+pipeline|data\s+integration|tich\s+hop\s+du\s+lieu|kien\s+truc\s+du\s+lieu)\b"),
    ("DA", r"\b(data\s+analy\w*|analytics?|analyst\s+.*data|bi|power\s*bi|business\s+intelligence|"
           r"phan\s+tich\s+du\s+lieu|bao\s+cao\s+quan\s+tri|reporting|insights?|tableau|data\s+visuali\w*|"
           r"phan\s+tich\s+(kinh\s+doanh|van\s+hanh|tai\s+chinh)|du\s+lieu)\b"),
    ("AIE", r"\b(ai|a\.i|tri\s+tue\s+nhan\s+tao)\b"),
    ("DA", r"\bdata\b"),
]
_TITLE_RULES_RE = [(role, re.compile(rx)) for role, rx in _TITLE_RULES]


def title_rule_role(title: Optional[str]) -> str:
    """Mốc 'chỉ đọc chức danh': vai trò đoán từ chức danh, OTHER nếu không có thuật ngữ nào."""
    t = fold(title)
    for role, rx in _TITLE_RULES_RE:
        if rx.search(t):
            return role
    return "OTHER"


# ---------------------------------------------------------------- dữ liệu

@dataclass
class TaskData:
    """Mọi tin không trùng (kể cả tin bị bộ lọc loại) cùng kỹ năng của chúng.

    jobs: một dòng mỗi tin, cột job_id, source, title, text, valid (qua bộ lọc), weak_role, split.
    M: ma trận nhị phân job × skill (canonical_name), cùng thứ tự với jobs.
    """
    jobs: pd.DataFrame
    M: pd.DataFrame

    @property
    def valid(self) -> pd.DataFrame:
        return self.jobs[self.jobs["valid"]]


def _text(row) -> str:
    return "\n".join(str(row.get(f) or "") for f in ("job_description", "job_requirements")).strip()


def load_task_data(
    clean_path: str | Path = ROOT / "data/processed/jobs_clean.parquet",
    skills_path: str | Path = ROOT / "data/features/job_skills.parquet",
    taxonomy_path: Optional[str | Path] = None,
    include_excluded: bool = True,
    cache_path: Optional[str | Path] = None,
) -> TaskData:
    """Đọc bảng sạch; kỹ năng của tin hợp lệ lấy từ job_skills, tin bị loại thì trích lại tại chỗ."""
    clean = pd.read_parquet(clean_path)
    clean = clean[~clean["duplicate_flag"].astype(bool)].copy()
    clean["valid"] = clean["relevance_flag"].astype(bool)
    if not include_excluded:
        clean = clean[clean["valid"]]
    clean = clean[clean.apply(lambda r: bool(_text(r)), axis=1)]

    skills: dict[str, list[str]] = {}
    if skills_path and Path(skills_path).exists():
        js = pd.read_parquet(skills_path)
        skills = {j: list(s) for j, s in zip(js["job_id"], js["extracted_skills"])}
    missing = [j for j in clean["job_id"] if j not in skills]
    if missing:
        skills.update(_extract_missing(clean.set_index("job_id").loc[missing], taxonomy_path, cache_path))

    jobs = pd.DataFrame({
        "job_id": clean["job_id"].astype(str).values,
        "source": clean["source"].astype(str).values,
        "title": clean["raw_job_title"].fillna("").astype(str).values,
        "normalized_title": clean["normalized_job_title"].fillna("").astype(str).values,
        "description": clean["job_description"].fillna("").astype(str).values,
        "requirements": clean["job_requirements"].fillna("").astype(str).values,
        "valid": clean["valid"].values,
    })
    jobs["text"] = (jobs["description"] + "\n" + jobs["requirements"]).str.strip()
    jobs["weak_role"] = jobs["title"].map(title_rule_role)
    jobs["split"] = jobs["job_id"].map(split_of)
    jobs = jobs.reset_index(drop=True)
    jobs["skills"] = jobs["job_id"].map(lambda j: sorted(set(skills.get(j, []))))
    M = skill_matrix(jobs["job_id"], jobs["skills"])
    return TaskData(jobs=jobs, M=M)


def _extract_missing(rows: pd.DataFrame, taxonomy_path, cache_path) -> dict[str, list[str]]:
    """Trích kỹ năng cho tin không có trong job_skills (tin bị bộ lọc loại).

    Kết quả được nhớ theo (sha256 văn bản, sha256 taxonomy) trong cache_path nếu có, vì trích
    khoảng 1.600 tin mất cỡ nửa phút.
    """
    from src.parser.skill_extractor import DEFAULT_TAXONOMY, SkillExtractor, document_text
    tax = Path(taxonomy_path or DEFAULT_TAXONOMY)
    tax_sha = hashlib.sha256(tax.read_bytes()).hexdigest()
    texts = {j: document_text(r.to_dict()) for j, r in rows.iterrows()}
    keys = {j: hashlib.sha256(t.encode("utf-8")).hexdigest() for j, t in texts.items()}
    cache: dict[str, list[str]] = {}
    if cache_path and Path(cache_path).exists():
        c = pd.read_parquet(cache_path)
        c = c[c["taxonomy_sha256"] == tax_sha]
        cache = {k: list(s) for k, s in zip(c["text_sha256"], c["skills"])}
    ex = None
    out = {}
    for j, t in texts.items():
        k = keys[j]
        if k not in cache:
            ex = ex or SkillExtractor(tax)
            cache[k] = ex.extract(t)
        out[j] = cache[k]
    if cache_path and ex is not None:
        Path(cache_path).parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame({"text_sha256": list(cache), "taxonomy_sha256": tax_sha,
                      "skills": [cache[k] for k in cache]}).to_parquet(cache_path, index=False)
    return out


def skill_matrix(job_ids: Iterable[str], skill_lists: Iterable[Sequence[str]]) -> pd.DataFrame:
    job_ids = list(job_ids)
    skill_lists = [list(s) for s in skill_lists]
    vocab = sorted({s for lst in skill_lists for s in lst})
    col = {s: i for i, s in enumerate(vocab)}
    X = np.zeros((len(job_ids), len(vocab)), dtype=np.uint8)
    for r, lst in enumerate(skill_lists):
        for s in lst:
            X[r, col[s]] = 1
    return pd.DataFrame(X, index=pd.Index(job_ids, name="job_id"), columns=vocab)


def load_human_labels(path: str | Path = ROOT / "data/labels/role_labels.csv") -> pd.DataFrame:
    """Nhãn cuối từ scripts/merge_role_labels.py: job_id, role. Bỏ tin còn bất đồng."""
    path = Path(path)
    if not path.exists():
        return pd.DataFrame(columns=["job_id", "role", "unsure"])
    df = pd.read_csv(path, dtype=str).fillna("")
    df = df[(df["primary"] != "") & (df.get("status", "") != "conflict")]
    role = df["primary"].map(lambda r: LEGACY_ROLE_MAP.get(r, r))
    bad = sorted(set(role) - set(ROLES))
    if bad:
        raise ValueError(f"{path}: vai trò không hợp lệ {bad}")
    unsure = df["unsure"].astype(str).str.lower().isin(["true", "1"]) if "unsure" in df else False
    return pd.DataFrame({"job_id": df["job_id"].values, "role": role.values, "unsure": np.asarray(unsure)})


def write_json(obj, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    def default(o):
        if isinstance(o, (np.integer,)):
            return int(o)
        if isinstance(o, (np.floating,)):
            return None if np.isnan(o) else float(o)
        if isinstance(o, np.ndarray):
            return o.tolist()
        if isinstance(o, (set, frozenset)):
            return sorted(o)
        raise TypeError(type(o))

    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=default), encoding="utf-8")

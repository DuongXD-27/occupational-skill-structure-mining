"""Nhiệm vụ 2, bước A — mỗi lần một kỹ năng được nhắc là bắt buộc, ưu tiên hay chỉ nhắc.

Ba mức (report/main.tex, mục Bộ đáp án kỹ năng, "Mức yêu cầu của từng nhãn"):
  required   nằm ở mục yêu cầu, hoặc câu có "must", "required", "strong experience in", "thành thạo";
  preferred  mục "nice to have", "preferred", "is a plus", "ưu tiên", "là lợi thế";
  mentioned  chỉ ở phần trách nhiệm hay giới thiệu công nghệ, không đặt thành yêu cầu.
Cách diễn đạt rõ ràng trong câu thắng tiêu đề mục.

Ba phương pháp được so:
  section          chỉ dựa vào trường (mô tả/yêu cầu) và tiêu đề mục gần nhất phía trước;
  section_keyword  như trên, rồi từ khoá trong câu ghi đè;
  sentence_clf     hồi quy logistic trên câu chứa kỹ năng (TF-IDF) cộng trường và tiêu đề mục,
                   học trên phần ``tune`` của gold, chấm trên ``holdout``.

Văn bản một tin được coi là ``title + "\\n" + mô tả + "\\n" + yêu cầu`` sau chuẩn hoá NFKC, đúng như
trường ``text`` của gold, nên vị trí trong gold dùng thẳng được.
"""
from __future__ import annotations

import re
import unicodedata
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

import numpy as np
import pandas as pd

from src.data_ai_terms import fold
from src.parser.skill_extractor import DEFAULT_TAXONOMY, load_taxonomy, skill_match_candidates

LEVELS = ["required", "preferred", "mentioned"]
LEVEL_RANK = {"required": 0, "preferred": 1, "mentioned": 2}

# Tiêu đề mục. So trên chữ đã bỏ dấu, viết thường. Một tiêu đề phải đứng đầu dòng/gạch đầu dòng
# hoặc kết thúc bằng dấu ":" để không bắt nhầm "ưu tiên" ở giữa câu (việc đó là của từ khoá).
_HEADERS = {
    "preferred": r"(nice[\s-]+to[\s-]+have|good[\s-]+to[\s-]+have|preferred(\s+(qualifications?|skills?|experience))?|"
                 r"bonus(\s+points?)?|plus(\s+points?)?|it'?s\s+a\s+plus|would\s+be\s+a\s+plus|"
                 r"uu\s+tien|diem\s+cong|loi\s+the|co\s+loi\s+the)",
    "required": r"(requirements?|required(\s+(qualifications?|skills?))?|must[\s-]+have|qualifications?|"
                r"minimum\s+qualifications?|basic\s+qualifications?|what\s+you\s+(need|bring|will\s+need)|"
                r"who\s+you\s+are|your\s+(skills|profile|qualifications?|experience)|skills?\s*(&|and)\s*experience|"
                r"technical\s+skills?|yeu\s+cau(\s+cong\s+viec|\s+ung\s+vien|\s+chuyen\s+mon|\s+ky\s+thuat)?|"
                r"bat\s+buoc|ky\s+nang\s+(can\s+co|yeu\s+cau|chuyen\s+mon)|trinh\s+do|kinh\s+nghiem)",
    "mentioned": r"(responsibilities|key\s+responsibilities|what\s+you('|\s+wi)ll\s+do|job\s+description|"
                 r"the\s+role|your\s+role|about\s+(the\s+)?(role|job|team|us|company)|tech(nology)?\s+stack|"
                 r"we\s+offer|benefits?|why\s+join|mo\s+ta\s+cong\s+viec|nhiem\s+vu|trach\s+nhiem|"
                 r"cong\s+viec\s+(chinh|cu\s+the)|quyen\s+loi|phuc\s+loi|gioi\s+thieu)",
}
_HEADER_RE = re.compile(
    r"(?:^|[\n•●▪◦\-\*✓✔➢►]\s*|\d+[.)]\s*)(?P<h>"
    + "|".join(f"(?P<{k}>{v})" for k, v in _HEADERS.items())
    + r")\s*(?:[:：]|\n|$)",
    re.IGNORECASE | re.MULTILINE,
)
# Ở bản văn bản bị dồn một dòng (ITviec v0.2) tiêu đề đứng giữa câu, nhưng hầu như luôn có dấu ":".
_INLINE_HEADER_RE = re.compile(
    r"(?P<h>" + "|".join(f"(?P<{k}>{v})" for k, v in _HEADERS.items()) + r")\s*[:：]",
    re.IGNORECASE,
)

_PREFERRED_CUES = re.compile(
    r"\b(nice[\s-]+to[\s-]+have|good[\s-]+to[\s-]+have|is\s+a\s+(big\s+|strong\s+)?plus|are\s+a\s+plus|a\s+plus|"
    r"plus\s+points?|bonus|preferred|preferably|advantage|advantageous|desirable|ideally|"
    r"would\s+be\s+(nice|great|good)|familiarity|uu\s+tien|loi\s+the|diem\s+cong|la\s+mot\s+diem\s+cong)\b",
    re.IGNORECASE,
)
_REQUIRED_CUES = re.compile(
    r"\b(must|required|requirement|mandatory|essential|strong\s+(experience|knowledge|proficiency|skills?)|"
    r"proficien\w*|solid\s+(experience|knowledge|understanding)|expert(ise)?\s+in|hands[\s-]+on|"
    r"at\s+least\s+\d|\d+\+?\s*years?|minimum|thanh\s+thao|bat\s+buoc|can\s+co|yeu\s+cau|nam\s+vung|"
    r"toi\s+thieu|it\s+nhat|su\s+dung\s+tot|kinh\s+nghiem\s+\d)\b",
    re.IGNORECASE,
)
_SEGMENT_SPLIT = re.compile(r"(?:\n+|(?<=[.;!?])\s+(?=[A-ZÀ-Ỹ0-9•●▪◦\-\*])|\s[•●▪◦✓✔➢►]\s*|\s-\s(?=[A-ZÀ-Ỹ]))")


@dataclass
class Document:
    job_id: str
    text: str
    field_spans: dict          # field -> (start, end)

    def field_of(self, pos: int) -> str:
        for f, (a, b) in self.field_spans.items():
            if a <= pos < b:
                return f
        return "title"


def make_document(job_id: str, title: str, description: str, requirements: str) -> Document:
    parts = [unicodedata.normalize("NFKC", p or "") for p in (title, description, requirements)]
    text = "\n".join(parts)
    a = len(parts[0]) + 1
    b = a + len(parts[1]) + 1
    return Document(job_id, text, {"title": (0, a - 1), "description": (a, b - 1), "requirements": (b, len(text))})


def segment_bounds(text: str, pos: int, lo: int, hi: int) -> tuple[int, int]:
    """Câu/gạch đầu dòng chứa vị trí pos, trong khoảng [lo, hi) của trường."""
    start, end = lo, hi
    for m in _SEGMENT_SPLIT.finditer(text, lo, hi):
        if m.end() <= pos:
            start = m.end()
        elif m.start() > pos:
            end = m.start()
            break
    return start, end


def section_before(doc: Document, pos: int) -> Optional[str]:
    """Loại của tiêu đề mục gần nhất phía trước pos trong cùng trường (None nếu không có)."""
    f = doc.field_of(pos)
    lo, _ = doc.field_spans.get(f, (0, len(doc.text)))
    chunk = fold_keep_len(doc.text[lo:pos])
    best = None
    for rx in (_HEADER_RE, _INLINE_HEADER_RE):
        for m in rx.finditer(chunk):
            if best is None or m.start("h") > best[0]:
                kind = next(k for k in _HEADERS if m.group(k))
                best = (m.start("h"), kind)
    return None if best is None else best[1]


def fold_keep_len(text: str) -> str:
    """Bỏ dấu, viết thường nhưng giữ nguyên độ dài để vị trí còn khớp."""
    out = []
    for ch in text:
        c = ch.lower()
        if c == "đ":
            c = "d"
        d = unicodedata.normalize("NFD", c)
        base = "".join(x for x in d if unicodedata.category(x) != "Mn")
        out.append(base[:1] if len(base) >= 1 else c)
    return "".join(out)


# ---------------------------------------------------------------- tìm mọi lần nhắc

class MentionFinder:
    def __init__(self, taxonomy_path: str | Path = DEFAULT_TAXONOMY):
        self.rows = load_taxonomy(Path(taxonomy_path))

    def find(self, doc: Document, fields: Iterable[str] = ("description", "requirements")) -> list[dict]:
        """Mọi lần nhắc kỹ năng (không gộp theo kỹ năng như bộ trích xuất), bỏ chồng lấn: cụm dài thắng."""
        cands = [c for row in self.rows for c in skill_match_candidates(row, doc.text)]
        prio = {"canonical_name": 0, "alias": 1, "abbreviation": 2}
        cands.sort(key=lambda c: (-(c["end"] - c["start"]), prio[c["match_type"]], c["start"]))
        taken: list[tuple[int, int]] = []
        out = []
        for c in cands:
            s, e = int(c["start"]), int(c["end"])
            if any(s < b and a < e for a, b in taken):
                continue
            f = doc.field_of(s)
            if f not in fields:
                continue
            taken.append((s, e))
            out.append({"job_id": doc.job_id, "skill": c["canonical_name"], "start": s, "end": e,
                        "evidence": doc.text[s:e], "field": f})
        return sorted(out, key=lambda m: m["start"])


def add_context(doc: Document, mentions: list[dict]) -> list[dict]:
    for m in mentions:
        lo, hi = doc.field_spans[m["field"]]
        a, b = segment_bounds(doc.text, m["start"], lo, hi)
        m["segment"] = doc.text[a:b].strip()
        m["section"] = section_before(doc, m["start"]) or ""
    return mentions


# ---------------------------------------------------------------- hai luật

def level_section(m: dict) -> str:
    sec = m.get("section") or ""
    if sec == "preferred":
        return "preferred"
    if sec == "required":
        return "required"
    if sec == "mentioned":
        return "mentioned"
    return "required" if m["field"] == "requirements" else "mentioned"


def level_section_keyword(m: dict) -> str:
    seg = fold_keep_len(m.get("segment", ""))
    if _PREFERRED_CUES.search(seg):
        return "preferred"
    if _REQUIRED_CUES.search(seg):
        return "required"
    return level_section(m)


RULES = {"section": level_section, "section_keyword": level_section_keyword}


# ---------------------------------------------------------------- bộ phân loại câu

def _clf_text(m: dict) -> str:
    return f"__field_{m['field']} __sec_{m.get('section') or 'none'} " + fold(m.get("segment", ""))


def make_sentence_classifier():
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    return make_pipeline(
        TfidfVectorizer(ngram_range=(1, 2), min_df=1, sublinear_tf=True, token_pattern=r"[\w+#.]+"),
        LogisticRegression(C=4.0, class_weight="balanced", max_iter=3000),
    )


# ---------------------------------------------------------------- áp cho cả tập tin

def job_mentions(jobs: pd.DataFrame, finder: Optional[MentionFinder] = None) -> pd.DataFrame:
    """jobs có cột job_id, title, description, requirements. Trả một dòng mỗi lần nhắc."""
    finder = finder or MentionFinder()
    rows = []
    for r in jobs.itertuples(index=False):
        doc = make_document(r.job_id, r.title, r.description, r.requirements)
        rows.extend(add_context(doc, finder.find(doc)))
    df = pd.DataFrame(rows, columns=["job_id", "skill", "start", "end", "evidence", "field", "segment", "section"])
    return df


def apply_levels(mentions: pd.DataFrame, method: str = "section_keyword", model=None) -> pd.Series:
    recs = mentions.to_dict("records")
    if method in RULES:
        return pd.Series([RULES[method](m) for m in recs], index=mentions.index)
    if method == "sentence_clf":
        if model is None:
            raise ValueError("sentence_clf cần mô hình đã huấn luyện")
        return pd.Series(model.predict([_clf_text(m) for m in recs]), index=mentions.index)
    raise ValueError(method)


def job_skill_levels(mentions: pd.DataFrame, levels: pd.Series) -> pd.DataFrame:
    """Một dòng mỗi (tin, kỹ năng): mức mạnh nhất qua các lần nhắc (required > preferred > mentioned)."""
    df = mentions.assign(level=levels.values)
    df["rank"] = df["level"].map(LEVEL_RANK)
    out = df.sort_values("rank").groupby(["job_id", "skill"], as_index=False).first()
    return out[["job_id", "skill", "level"]]


# ---------------------------------------------------------------- gold

GOLD_LEVEL_COLUMNS = ["job_id", "split", "skill", "start", "end", "evidence", "field", "section", "segment",
                      "draft_level", "level", "note"]


def gold_mentions(gold_path: str | Path) -> pd.DataFrame:
    """Các nhãn kỹ năng trong gold, kèm trường, tiêu đề mục và câu chứa nó."""
    import json
    from src.parser.evaluation import gold_split
    rows = []
    for line in Path(gold_path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        g = json.loads(line)
        doc = make_document(g["job_id"], g.get("raw_job_title"), g.get("job_description"), g.get("job_requirements"))
        if doc.text != g.get("text", doc.text):
            raise ValueError(f"{g['job_id']}: văn bản gold không khớp title+mô tả+yêu cầu")
        for a in g.get("annotations", []):
            m = {"job_id": g["job_id"], "skill": a["canonical_name"], "start": a["start"], "end": a["end"],
                 "evidence": a.get("evidence", doc.text[a["start"]:a["end"]]), "field": doc.field_of(a["start"])}
            add_context(doc, [m])
            m["split"] = gold_split(g["job_id"])
            m["level"] = a.get("requirement_level", "")
            rows.append(m)
    return pd.DataFrame(rows)


def draft_gold_levels(gold_path: str | Path, out_csv: str | Path) -> pd.DataFrame:
    """Bảng để người duyệt điền cột ``level`` (gợi ý sẵn ``draft_level`` từ luật section_keyword).

    Tệp đã có thì giữ nguyên mức người duyệt đã điền, chỉ thêm dòng mới.
    """
    gm = gold_mentions(gold_path)
    gm["draft_level"] = apply_levels(gm, "section_keyword")
    gm["note"] = ""
    gm["level"] = gm["level"].fillna("")
    out_csv = Path(out_csv)
    if out_csv.exists():
        old = pd.read_csv(out_csv, dtype=str).fillna("")
        keep = {(r.job_id, r.skill, str(r.start)): (r.level, r.note) for r in old.itertuples()}
        gm["level"] = [keep.get((j, s, str(st)), (l, ""))[0] or l
                       for j, s, st, l in zip(gm["job_id"], gm["skill"], gm["start"], gm["level"])]
        gm["note"] = [keep.get((j, s, str(st)), ("", ""))[1] for j, s, st in zip(gm["job_id"], gm["skill"], gm["start"])]
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    gm[GOLD_LEVEL_COLUMNS].to_csv(out_csv, index=False, encoding="utf-8-sig")
    return gm[GOLD_LEVEL_COLUMNS]


def load_gold_levels(path: str | Path) -> pd.DataFrame:
    """Các dòng đã có ``level`` hợp lệ do người điền."""
    path = Path(path)
    if not path.exists():
        return pd.DataFrame(columns=GOLD_LEVEL_COLUMNS)
    df = pd.read_csv(path, dtype=str).fillna("")
    df = df[df["level"].isin(LEVELS)].copy()
    df["start"] = df["start"].astype(int)
    df["end"] = df["end"].astype(int)
    return df


def evaluate(gold_levels: pd.DataFrame, iterations: int = 2000, seed: int = 42) -> dict:
    """F1 từng mức của ba phương pháp trên phần holdout của gold; khoảng tin cậy bốc lại theo tin."""
    from .common import bootstrap_ci, per_class_f1
    if gold_levels.empty:
        return {"status": "no_gold_levels",
                "message": "Chưa có mức yêu cầu do người điền trong gold (cột level). Chạy draft_gold_levels rồi duyệt."}
    tune = gold_levels[gold_levels["split"] == "tune"]
    hold = gold_levels[gold_levels["split"] == "holdout"]
    preds = {name: apply_levels(hold, name).values for name in RULES}
    if tune["level"].nunique() >= 2:
        clf = make_sentence_classifier()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            clf.fit([_clf_text(m) for m in tune.to_dict("records")], tune["level"].values)
        preds["sentence_clf"] = clf.predict([_clf_text(m) for m in hold.to_dict("records")])
    y = hold["level"].values
    jobs = hold["job_id"].values
    uj = np.unique(jobs)
    by_job = {j: np.where(jobs == j)[0] for j in uj}
    out = {"status": "ok", "n_mentions_holdout": int(len(hold)), "n_jobs_holdout": int(len(uj)),
           "n_mentions_tune": int(len(tune)), "methods": {}}
    for name, p in preds.items():
        labels = [l for l in LEVELS if l in set(y)]

        def mf1(job_idx, p=p, labels=labels):
            idx = np.concatenate([by_job[uj[k]] for k in job_idx]) if len(job_idx) else np.array([], int)
            if not len(idx):
                return float("nan")
            return float(np.mean([v["f1"] for v in per_class_f1(y[idx], p[idx], labels).values()]))
        pc = per_class_f1(y, p, labels)
        lo, hi = bootstrap_ci(len(uj), mf1, iterations, seed)
        out["methods"][name] = {"macro_f1": float(np.mean([v["f1"] for v in pc.values()])), "macro_f1_ci": [lo, hi],
                                "accuracy": float(np.mean(y == p)), "per_level": pc}
    best = max(out["methods"], key=lambda k: out["methods"][k]["macro_f1"])
    out["best_method"] = best
    return out


def fit_sentence_classifier(gold_levels: pd.DataFrame):
    """Mô hình câu học trên toàn bộ gold có mức (dùng khi đây là phương pháp tốt nhất)."""
    clf = make_sentence_classifier()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        clf.fit([_clf_text(m) for m in gold_levels.to_dict("records")], gold_levels["level"].values)
    return clf

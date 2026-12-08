"""Data/AI vocabulary shared by the crawlers (search-card filter) and the relevance rule.

General job boards return many unrelated postings for Data/AI queries, so a posting needs
either a Data/AI title or several named Data/AI skills in its text. Matching runs on
lower-cased text with Vietnamese accents stripped.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Optional


def fold(text: Optional[str]) -> str:
    """Lower-case, strip Vietnamese accents (đ -> d), collapse whitespace."""
    if not isinstance(text, str) or not text:
        return ""
    t = unicodedata.normalize("NFD", text.lower().replace("đ", "d").replace("Đ", "d"))
    t = "".join(ch for ch in t if unicodedata.category(ch) != "Mn")
    return " ".join(t.split())


# Phrases containing "data" that are not data jobs ("data khách hàng", "data entry").
_DATA_FALSE_FRIENDS = r"(?:co\s+san|san\s+co|san\b|khach(?:\s+hang)?|entry|input|nhap)"

_TITLE_TERMS = [
    rf"\bdata\b(?!\s+{_DATA_FALSE_FRIENDS})(?!\s*\d)",
    r"\bdu\s+lieu\b",
    r"\bbig\s+data\b",
    r"\bbi\b",
    r"\bpower\s*bi\b",
    r"\bbusiness\s+intelligence\b",
    r"\banalytics?\b",
    r"\bai\b",
    r"\ba\.i\.?(?=\s|$|[^a-z])",
    r"\btri\s+tue\s+nhan\s+tao\b",
    r"\bmachine\s+learning\b",
    r"\bhoc\s+may\b",
    r"\bml\b",
    r"\bmlops\b",
    r"\bllm(?:ops|s)?\b",
    r"\bnlp\b",
    r"\bcomputer\s+vision\b",
    r"\bthi\s+giac\s+may(?:\s+tinh)?\b",
    r"\bdeep\s+learning\b",
    r"\bgen\s*ai\b",
    r"\bgenerative\b",
    r"\bprompt\s+engineer",
    r"\betl\b",
    r"\bdata\s*scien",
    r"\bquant(?:itative)?\b",
    r"\bdinh\s+luong\b",
    r"\b(?:risk|credit)\s+model",
    r"\bmo\s+hinh\s+(?:rui\s+ro|tin\s+dung|du\s+bao|hoc\s+may)\b",
    r"\b(?:kiem\s+dinh\s+mo\s+hinh|model\s+validation|rui\s+ro\s+mo\s+hinh|phan\s+tich\s+mo\s+hinh)\b",
]
_TITLE_RE = re.compile("|".join(_TITLE_TERMS))


def is_data_ai_title(title: Optional[str]) -> bool:
    """True if the title has a Data/AI term (English or Vietnamese, with or without accents)."""
    return bool(_TITLE_RE.search(fold(title)))


# Named Data/AI skills specific enough to count as evidence when the title has none.
# Plain Excel, "báo cáo", "thống kê" are left out: accounting and logistics postings use them too.
SKILL_TERMS = {
    "sql": r"\b(?:sql|mysql|postgres(?:ql)?|t-sql|pl/sql)\b",
    "python": r"\bpython\b",
    "r": r"\br\s+(?:programming|language)|\bngon\s+ngu\s+r\b|\b(?:python|sql)\s*(?:,|/|va|and|or|hoac)\s*r\b",
    "spark": r"\b(?:py)?spark\b",
    "hadoop": r"\bhadoop\b",
    "kafka": r"\bkafka\b",
    "airflow": r"\bairflow\b",
    "dbt": r"\bdbt\b",
    "pandas": r"\bpandas\b",
    "numpy": r"\bnumpy\b",
    "scikit-learn": r"\b(?:scikit-learn|sklearn)\b",
    "tensorflow": r"\btensorflow\b",
    "pytorch": r"\bpytorch\b",
    "power bi": r"\bpower\s*bi\b",
    "tableau": r"\btableau\b",
    "looker": r"\blooker\b",
    "superset": r"\bsuperset\b",
    "metabase": r"\bmetabase\b",
    "qlik": r"\bqlik",
    "bigquery": r"\bbigquery\b",
    "snowflake": r"\bsnowflake\b",
    "databricks": r"\bdatabricks\b",
    "redshift": r"\bredshift\b",
    "machine learning": r"\b(?:machine\s+learning|hoc\s+may)\b",
    "deep learning": r"\b(?:deep\s+learning|hoc\s+sau)\b",
    "nlp": r"\b(?:nlp|xu\s+ly\s+ngon\s+ngu\s+tu\s+nhien)\b",
    "llm": r"\b(?:llms?|large\s+language\s+model)\b",
    "rag": r"\brag\b",
    "langchain": r"\blangchain\b",
    "computer vision": r"\b(?:computer\s+vision|thi\s+giac\s+may)\b",
    "etl": r"\b(?:etl|elt)\b",
    "data warehouse": r"\b(?:data\s+warehouse|kho\s+du\s+lieu|dwh)\b",
    "data lake": r"\b(?:data\s+lake(?:house)?|lakehouse)\b",
    "data pipeline": r"\bdata\s+pipelines?\b",
    "statistical modeling": r"\b(?:regression|hoi\s+quy|statistical\s+model|mo\s+hinh\s+thong\s+ke)\b",
    "mlops": r"\bmlops\b",
    "vector database": r"\bvector\s+(?:database|db|store)\b",
}
_SKILL_RES = {name: re.compile(p) for name, p in SKILL_TERMS.items()}
# Generic analysis tools; they only count together with another skill.
_WEAK_SKILLS = {"sql", "power bi", "statistical modeling"}


def body_skill_evidence(*texts: Optional[str]) -> list[str]:
    """Distinct named Data/AI skills found in the given text fields."""
    folded = " ".join(fold(t) for t in texts if t)
    return sorted(name for name, rx in _SKILL_RES.items() if rx.search(folded))


def has_body_evidence(*texts: Optional[str], min_skills: int = 3, min_specific: int = 2) -> bool:
    """At least ``min_skills`` distinct Data/AI skills, ``min_specific`` of them not generic tools.

    3/2 was chosen on CareerViet/JobsGO/TopCV data: with 2/1 most extra postings were
    accounting, finance or developers that only mention Python and SQL."""
    found = body_skill_evidence(*texts)
    specific = [s for s in found if s not in _WEAK_SKILLS]
    return len(found) >= min_skills and len(specific) >= min_specific

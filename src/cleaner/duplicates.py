"""Duplicate detection (rule QR-05). Duplicates are flagged, never deleted.

- Exact: same source_url; the later crawl is flagged.
- Near (all must hold): same company, title token Jaccard >= 0.60, same normalized
  location, description TF-IDF cosine >= 0.80. SENIORITY_VARIANT when only the level differs.
- Cross-source: the same posting on another site. Company names differ between sites
  ("MB Bank" vs "NGÂN HÀNG TMCP QUÂN ĐỘI"), so match on text instead: cosine >= 0.85 on
  description + requirements, both >= 200 chars, compatible locations. Earliest crawl wins.
- JD-only matching (cosine >= 0.95, same company) exists but is off by default.

Near duplicates run after title/location normalization so they never see null fields.
"""

from __future__ import annotations

import re
from typing import Optional
import math
from collections import Counter

import pandas as pd


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower())) if text else set()


def _jaccard(a: Optional[str], b: Optional[str]) -> float:
    ta, tb = _tokenize(a or ""), _tokenize(b or "")
    if not ta and not tb:
        return 1.0
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _tf(tokens: list[str]) -> dict[str, float]:
    total = len(tokens) or 1
    c = Counter(tokens)
    return {t: cnt / total for t, cnt in c.items()}


def _build_tfidf_vectors(texts: list[str]) -> list[dict[str, float]]:
    """Compute TF-IDF vectors for a corpus of texts."""
    tokenized = [re.findall(r"[a-z0-9]+", (t or "").lower()) for t in texts]
    n = len(texts)
    df: Counter = Counter()
    for toks in tokenized:
        for tok in set(toks):
            df[tok] += 1

    def idf(tok: str) -> float:
        return math.log((n + 1) / (df[tok] + 1)) + 1

    vectors = []
    for toks in tokenized:
        tf_map = _tf(toks)
        vectors.append({tok: tf_map[tok] * idf(tok) for tok in tf_map})
    return vectors


def _cosine(v1: dict[str, float], v2: dict[str, float]) -> float:
    common = set(v1) & set(v2)
    dot = sum(v1[t] * v2[t] for t in common)
    mag1 = math.sqrt(sum(x * x for x in v1.values()))
    mag2 = math.sqrt(sum(x * x for x in v2.values()))
    if mag1 == 0 or mag2 == 0:
        return 0.0
    return dot / (mag1 * mag2)


_SENIORITY_TOKENS = {"senior", "sr", "lead", "principal", "junior", "jr", "mid", "staff"}


def _has_seniority_diff(title_a: Optional[str], title_b: Optional[str]) -> bool:
    """True if one title has a seniority token that the other does not."""
    ta = _tokenize(title_a or "")
    tb = _tokenize(title_b or "")
    return bool((ta & _SENIORITY_TOKENS) ^ (tb & _SENIORITY_TOKENS))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

NEAR_DUP_TITLE_JACCARD = 0.60
NEAR_DUP_JD_COSINE = 0.80
HIGH_CONF_JD_COSINE = 0.95  # JD-only path, off by default


def _ensure_columns(df: pd.DataFrame) -> None:
    if "duplicate_flag" not in df.columns:
        df["duplicate_flag"] = False
    df["duplicate_flag"] = df["duplicate_flag"].map(lambda v: bool(v) if v is not None and v == v else False)
    if "duplicate_group_id" not in df.columns:
        df["duplicate_group_id"] = None
    if "quality_flags" not in df.columns:
        df["quality_flags"] = [[] for _ in range(len(df))]


def _add_flag(df: pd.DataFrame, i, flag: str) -> None:
    flags = list(df.at[i, "quality_flags"] or [])
    if flag not in flags:
        flags.append(flag)
    df.at[i, "quality_flags"] = flags


def detect_exact_duplicates(df: pd.DataFrame) -> pd.DataFrame:
    """QR-05a: same source_url → flag every record after the first one.

    The record kept as canonical is the earliest by crawl_timestamp (ties: input order).
    """
    _ensure_columns(df)
    has_ts = "crawl_timestamp" in df.columns
    # Stable sort: missing timestamps go last, ties keep input order.
    order = sorted(df.index, key=lambda i: str(df.at[i, "crawl_timestamp"] or "\uffff") if has_ts else "")
    url_seen: dict[str, str] = {}
    for i in order:
        url = (df.at[i, "source_url"] or "").strip()
        if not url:
            continue
        if url in url_seen:
            df.at[i, "duplicate_flag"] = True
            df.at[i, "duplicate_group_id"] = url_seen[url]
            _add_flag(df, i, "DUPLICATE_EXACT")
        else:
            url_seen[url] = df.at[i, "job_id"]
    return df


def detect_near_duplicates(df: pd.DataFrame, *, allow_jd_only: bool = False) -> pd.DataFrame:
    """QR-05b: all four conditions must hold for a near duplicate:

    same company, normalized_job_title Jaccard ≥ 0.60, same normalized_location,
    job_description TF-IDF cosine ≥ 0.80.

    Requires normalized_job_title / normalized_location to be filled already.
    ``allow_jd_only=True`` additionally enables the proposed JD-only path
    (JD cosine >= 0.95 + same company); off by default.
    """
    _ensure_columns(df)
    for col in ("normalized_job_title", "normalized_location"):
        if col not in df.columns:
            raise ValueError(f"detect_near_duplicates needs column {col}; run QR-02/QR-04 first")

    jd_texts = list(df["job_description"].fillna(""))
    tfidf_vecs = _build_tfidf_vectors(jd_texts)

    n = len(df)
    indices = df.index.tolist()

    for a_pos in range(n):
        i = indices[a_pos]
        if df.at[i, "duplicate_flag"]:
            continue

        comp_a = (df.at[i, "company"] or "").strip().lower()
        loc_a = df.at[i, "normalized_location"]
        title_a = df.at[i, "normalized_job_title"]

        for b_pos in range(a_pos + 1, n):
            j = indices[b_pos]
            if df.at[j, "duplicate_flag"]:
                continue

            comp_b = (df.at[j, "company"] or "").strip().lower()
            if comp_a != comp_b or not comp_a:
                continue

            title_b = df.at[j, "normalized_job_title"]
            loc_b = df.at[j, "normalized_location"]
            jd_cos = _cosine(tfidf_vecs[a_pos], tfidf_vecs[b_pos])

            standard = (
                bool(title_a) and bool(title_b)
                and _jaccard(title_a, title_b) >= NEAR_DUP_TITLE_JACCARD
                and loc_a == loc_b
                and jd_cos >= NEAR_DUP_JD_COSINE
            )
            jd_only = allow_jd_only and not standard and jd_cos >= HIGH_CONF_JD_COSINE
            if not (standard or jd_only):
                continue

            df.at[j, "duplicate_flag"] = True
            df.at[j, "duplicate_group_id"] = df.at[i, "job_id"]
            _add_flag(df, j, "DUPLICATE_NEAR")
            if jd_only:
                _add_flag(df, j, "HIGH_CONF_JD_ONLY")
            if _has_seniority_diff(title_a, title_b):
                _add_flag(df, j, "SENIORITY_VARIANT")

    return df


def detect_duplicates(df: pd.DataFrame, *, allow_jd_only: bool = False) -> pd.DataFrame:
    """Run QR-05a then QR-05b. Normalized title/location must already be present."""
    detect_exact_duplicates(df)
    return detect_near_duplicates(df, allow_jd_only=allow_jd_only)


CROSS_SOURCE_COSINE = 0.85
CROSS_SOURCE_MIN_TEXT = 200
_MULTI_LOCATION = "Nhiều địa điểm"


def _locations_compatible(a, b) -> bool:
    if not a or not b or a != a or b != b:  # missing (None/NaN)
        return True
    return a == b or _MULTI_LOCATION in (a, b)


def detect_cross_source_duplicates(df: pd.DataFrame, threshold: float = CROSS_SOURCE_COSINE) -> pd.DataFrame:
    """QR-05c: flag a posting re-published on another source (see module docstring).

    Only rows not already flagged are compared. Within each group of matching rows the
    earliest crawl_timestamp (ties: input order) stays canonical.
    """
    _ensure_columns(df)
    if "source" not in df.columns or df["source"].nunique(dropna=True) < 2:
        return df
    from sklearn.feature_extraction.text import TfidfVectorizer

    text = (df["job_description"].fillna("") + "\n" + df["job_requirements"].fillna("")).str.strip()
    cand = [i for i in df.index if not df.at[i, "duplicate_flag"] and len(text[i]) >= CROSS_SOURCE_MIN_TEXT]
    if len(cand) < 2:
        return df
    vec = TfidfVectorizer(sublinear_tf=True, ngram_range=(1, 2), min_df=1)
    X = vec.fit_transform(text[cand].tolist())
    sim = (X @ X.T).tocoo()
    ts = {i: str(df.at[i, "crawl_timestamp"] or "\uffff") if "crawl_timestamp" in df.columns else "" for i in cand}
    order = {i: k for k, i in enumerate(cand)}
    pairs = []
    for a, b, v in zip(sim.row, sim.col, sim.data):
        if a >= b or v < threshold:
            continue
        i, j = cand[a], cand[b]
        if df.at[i, "source"] == df.at[j, "source"]:
            continue
        if not _locations_compatible(df.at[i, "normalized_location"] if "normalized_location" in df.columns else None,
                                     df.at[j, "normalized_location"] if "normalized_location" in df.columns else None):
            continue
        pairs.append((i, j))
    # Union-find so a posting on three sites forms one group with one canonical record.
    parent = {i: i for i in cand}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, j in pairs:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri
    groups: dict = {}
    for i in cand:
        groups.setdefault(find(i), []).append(i)
    for members in groups.values():
        if len(members) < 2:
            continue
        members.sort(key=lambda i: (ts[i], order[i]))
        canon = members[0]
        for j in members[1:]:
            df.at[j, "duplicate_flag"] = True
            df.at[j, "duplicate_group_id"] = df.at[canon, "job_id"]
            _add_flag(df, j, "DUPLICATE_CROSS_SOURCE")
    return df

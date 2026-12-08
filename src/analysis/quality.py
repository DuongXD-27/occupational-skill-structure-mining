"""Eight data-quality checks run before any analysis (thresholds in config.py).

They catch technical problems that would bias the results: weak extraction makes skill
lists short, short lists make postings look different and weaken every association.
Structural problems are already stopped by the pipeline contracts. Any failed check
skips the analysis steps.
"""
import hashlib

import pandas as pd

from . import config


def valid_records(clean):
    return clean[(clean["relevance_flag"] == True) & (clean["duplicate_flag"] == False)]  # noqa: E712


def _skill_list(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    return list(v)


def _text(row):
    return " ".join(str(row.get(c) or "") for c in ("job_description", "job_requirements")).strip()


def run_checks(clean, skills):
    """clean: 22-field clean table; skills: (job_id, extracted_skills, skill_count).
    Returns one row per check."""
    ok = valid_records(clean)
    n = len(ok)
    sk = skills.set_index("job_id")
    rows = []

    def add(code, name, value, threshold, passed, detail=""):
        rows.append({"check": code, "name": name, "value": value, "threshold": threshold,
                     "passed": bool(passed), "detail": detail})

    # QC1: every valid posting has exactly one skill row
    ids_ok, ids_skill = set(ok["job_id"]), set(sk.index)
    missing, extra = ids_ok - ids_skill, ids_skill - ids_ok
    add("QC1", "job_id matches between clean and skill tables", len(missing) + len(extra), "0 mismatches",
        not missing and not extra and sk.index.is_unique,
        f"missing {len(missing)}, extra {len(extra)}, duplicated {int(sk.index.duplicated().sum())}")

    lists = sk.reindex(sorted(ids_ok & ids_skill))["extracted_skills"].map(_skill_list)

    # QC2: null means the extractor did not run ([] just means a poor posting)
    n_null = int(lists.isna().sum())
    add("QC2", "extracted_skills not null", n_null, "0", n_null == 0)

    lens = lists.dropna().map(len)
    # QC3: extraction too weak
    mean = round(float(lens.mean()), 2) if len(lens) else 0.0
    add("QC3", "mean skills per posting", mean, f">= {config.QC_MIN_MEAN_SKILLS}",
        mean >= config.QC_MIN_MEAN_SKILLS, f"median {lens.median() if len(lens) else 0}")

    # QC4: too many postings without any skill
    zero_share = round(float((lens == 0).mean()), 4) if len(lens) else 1.0
    add("QC4", "share of postings with no skill", zero_share, f"<= {config.QC_MAX_ZERO_SKILL_SHARE}",
        zero_share <= config.QC_MAX_ZERO_SKILL_SHARE)

    # QC5: a skill in almost every posting means an alias is too broad
    counts = pd.Series([s for l in lists.dropna() for s in set(l)]).value_counts()
    top_share = round(float(counts.iloc[0] / len(lens)), 4) if len(counts) and len(lens) else 0.0
    add("QC5", "share of postings with the most common skill", top_share, f"<= {config.QC_MAX_SKILL_SHARE}",
        top_share <= config.QC_MAX_SKILL_SHARE, str(counts.index[0]) if len(counts) else "")

    # QC6: duplicates left after dedup (same company + title + text)
    if n:
        key = ok.apply(lambda r: (str(r.get("company") or "").strip().lower(),
                                  str(r.get("normalized_job_title") or "").strip().lower(),
                                  hashlib.sha1(" ".join(_text(r).lower().split()).encode()).hexdigest()),
                       axis=1)
        n_dup = int(key.duplicated().sum())
    else:
        n_dup = 0
    dup_share = round(n_dup / n, 4) if n else 0.0
    add("QC6", "residual duplicate share among valid postings", dup_share,
        f"<= {config.QC_MAX_RESIDUAL_DUP_SHARE}", dup_share <= config.QC_MAX_RESIDUAL_DUP_SHARE,
        f"{n_dup} postings")

    # QC7: very short text means the crawler missed content
    length = ok.apply(lambda r: len(_text(r)), axis=1) if n else pd.Series(dtype=int)
    median_len = int(length.median()) if n else 0
    add("QC7", "median description + requirements length (chars)", median_len,
        f">= {config.QC_MIN_MEDIAN_TEXT_CHARS}", median_len >= config.QC_MIN_MEDIAN_TEXT_CHARS)

    # QC8: postings without a normalized title silently drop out of title comparisons
    no_title = int(ok["normalized_job_title"].map(lambda t: not str(t or "").strip()).sum()) if n else 0
    add("QC8", "valid postings without normalized_job_title", no_title, "0", no_title == 0)

    return pd.DataFrame(rows)


def failed(checks):
    bad = checks[~checks["passed"]]
    return [f"{r.check} {r.name} = {r.value} (needs {r.threshold})" for r in bad.itertuples()]

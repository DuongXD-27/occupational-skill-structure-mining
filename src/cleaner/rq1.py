"""Job title statistics on valid postings (relevance true, not duplicate).

Distinct raw vs normalized titles, compression ratio, top-1/5/10 share, HHI, Shannon
entropy (raw and normalized), rare titles (<= 2 postings) and the companies behind them.
Writes 3 tables and 2 charts.

    python -m src.cleaner.rq1 --clean data/processed/jobs_clean.parquet --out reports/analysis/rq1
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Optional

import pandas as pd

RARE_MAX_POSTINGS = 2
TOP_N = 20
RESEARCH_MIN_POSTINGS = 1000  # below this the run is labelled a pipeline test

ARTIFACTS = (
    "rq1_summary.csv",
    "rq1_top20_titles.csv",
    "rq1_rare_titles.csv",
    "rq1_top20_titles.png",
    "rq1_rank_frequency.png",
)


def raw_title_key(title: Optional[str]) -> Optional[str]:
    """Raw title key: trimmed, lower-case, whitespace collapsed."""
    if title is None:
        return None
    key = " ".join(str(title).split()).lower()
    return key or None


def read_clean(path: str | Path) -> pd.DataFrame:
    path = Path(path)
    if path.suffix.lower() == ".jsonl":
        rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
        return pd.DataFrame(rows, dtype=object)
    return pd.read_parquet(path)


def eligible(df: pd.DataFrame) -> pd.DataFrame:
    mask = (df["relevance_flag"] == True) & (df["duplicate_flag"] == False)  # noqa: E712
    return df.loc[mask].copy()


def _entropy(counts: pd.Series) -> float:
    total = counts.sum()
    return float(-sum((c / total) * math.log2(c / total) for c in counts if c > 0))


def compute_rq1(clean: pd.DataFrame) -> dict:
    """Title tables from the clean 22-field table."""
    df = eligible(clean)
    n = len(df)
    if n == 0:
        raise ValueError("RQ1: no valid postings (relevance=true, duplicate=false)")
    if df["normalized_job_title"].isna().any():
        raise ValueError("RQ1: valid postings without normalized_job_title")

    raw_keys = df["raw_job_title"].map(raw_title_key)
    # Stable order (count desc, then name) so the top 20 is the same on every pandas version.
    norm_counts = (df["normalized_job_title"].value_counts().sort_index(kind="stable")
                   .sort_values(ascending=False, kind="stable"))
    raw_counts = raw_keys.value_counts()

    n_raw, n_norm = int(raw_counts.size), int(norm_counts.size)
    shares = norm_counts / n
    rare = norm_counts[norm_counts <= RARE_MAX_POSTINGS]
    rare_jobs = df[df["normalized_job_title"].isin(rare.index)]
    rare_companies = rare_jobs["company"].fillna("(unknown)").map(lambda c: " ".join(str(c).split()))

    summary = [
        ("n_postings", n, "Valid postings (relevance=true, duplicate=false)"),
        ("n_raw_titles", n_raw, "Distinct raw titles (trim + lowercase)"),
        ("n_normalized_titles", n_norm, "Distinct normalized titles"),
        ("compression_ratio", round(n_norm / n_raw, 4), "Normalized titles / raw titles"),
        ("top1_share", round(float(shares.iloc[:1].sum()), 4), "Share of postings with the most common title"),
        ("top5_share", round(float(shares.iloc[:5].sum()), 4), "Share of postings with the top 5 titles"),
        ("top10_share", round(float(shares.iloc[:10].sum()), 4), "Share of postings with the top 10 titles"),
        ("hhi", round(float((shares ** 2).sum()), 4), "Herfindahl-Hirschman index of normalized title shares"),
        ("entropy_raw_bits", round(_entropy(raw_counts), 4), "Shannon entropy of raw titles"),
        ("entropy_normalized_bits", round(_entropy(norm_counts), 4), "Shannon entropy of normalized titles"),
        ("entropy_normalized_ratio",
         round(_entropy(norm_counts) / math.log2(n_norm), 4) if n_norm > 1 else 0.0,
         "Entropy / log2(number of titles); 1 = uniform"),
        ("n_rare_titles", int(rare.size), f"Normalized titles with <= {RARE_MAX_POSTINGS} postings"),
        ("rare_title_share", round(rare.size / n_norm, 4), "Rare titles / normalized titles"),
        ("rare_posting_share", round(len(rare_jobs) / n, 4), "Share of postings with a rare title"),
        ("n_companies_behind_rare", int(rare_companies.nunique()), "Companies posting rare titles"),
        ("top3_company_share_of_rare",
         round(float(rare_companies.value_counts().iloc[:3].sum() / len(rare_jobs)), 4) if len(rare_jobs) else 0.0,
         "Share of rare-title postings from the top 3 companies"),
        ("sample_note",
         "pipeline_test" if n < RESEARCH_MIN_POSTINGS else "research",
         f"Under {RESEARCH_MIN_POSTINGS} postings this is a pipeline test, not a finding"),
    ]
    summary_df = pd.DataFrame(summary, columns=["metric", "value", "description"])

    top = norm_counts.head(TOP_N).rename_axis("normalized_job_title").reset_index(name="n_postings")
    top.insert(0, "rank", range(1, len(top) + 1))
    top["share"] = (top["n_postings"] / n).round(4)

    rare_rows = []
    for title, group in rare_jobs.groupby("normalized_job_title", sort=True):
        companies = sorted({" ".join(str(c).split()) for c in group["company"].dropna()})
        rare_rows.append({
            "normalized_job_title": title,
            "n_postings": len(group),
            "companies": "; ".join(companies),
            "source_urls": "; ".join(group["source_url"].astype(str)),
        })
    rare_df = pd.DataFrame(rare_rows, columns=["normalized_job_title", "n_postings", "companies", "source_urls"])

    return {"summary": summary_df, "top": top, "rare": rare_df, "counts": norm_counts}


def _plots(result: dict, out_dir: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    top = result["top"]
    fig, ax = plt.subplots(figsize=(9, max(3, 0.32 * len(top) + 1)))
    ax.barh(top["normalized_job_title"][::-1], top["n_postings"][::-1], color="#3b6ea5")
    ax.set_xlabel("Postings")
    ax.set_title(f"Top {len(top)} normalized titles")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(out_dir / "rq1_top20_titles.png", dpi=150)
    plt.close(fig)

    counts = result["counts"].values
    fig, ax = plt.subplots(figsize=(6, 4.5))
    ax.loglog(range(1, len(counts) + 1), counts, marker="o", linestyle="none", markersize=3, color="#3b6ea5")
    ax.set_xlabel("Title rank (log)")
    ax.set_ylabel("Postings (log)")
    ax.set_title("Rank-frequency of titles")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(out_dir / "rq1_rank_frequency.png", dpi=150)
    plt.close(fig)


def write_rq1(clean_path: str | Path, out_dir: str | Path, analysis_set: str | Path | None = None) -> dict:
    """Compute title stats, write 3 tables + 2 charts to out_dir, return the status object.

    With `analysis_set` (CSV with job_id, from python -m src.tasks) only those postings are used.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    clean = read_clean(clean_path)
    if analysis_set:
        p = Path(analysis_set)
        p = p if p.is_absolute() else Path(__file__).resolve().parents[2] / p
        clean = clean[clean["job_id"].isin(set(pd.read_csv(p, dtype=str)["job_id"]))]
    result = compute_rq1(clean)
    result["summary"].to_csv(out_dir / "rq1_summary.csv", index=False, encoding="utf-8")
    result["top"].to_csv(out_dir / "rq1_top20_titles.csv", index=False, encoding="utf-8")
    result["rare"].to_csv(out_dir / "rq1_rare_titles.csv", index=False, encoding="utf-8")
    _plots(result, out_dir)
    return {"RQ1": {"status": "completed", "artifacts": list(ARTIFACTS)}}


def run(context):
    """Pipeline entry point: reads paths['clean'], writes to paths['rq1']."""
    return write_rq1(context.paths["clean"], context.paths["rq1"], context.options.get("analysis_set"))


def main(argv: Optional[list[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Job title statistics from the clean table.")
    parser.add_argument("--clean", default="data/processed/jobs_clean.parquet")
    parser.add_argument("--out", default="reports/analysis/rq1")
    args = parser.parse_args(argv)
    status = write_rq1(args.clean, args.out)
    print(json.dumps(status, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

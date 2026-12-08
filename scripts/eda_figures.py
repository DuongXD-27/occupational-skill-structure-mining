"""Exploratory tables and figures of the analysis set (report section 3.7).

    python scripts/eda_figures.py            # after python -m src.tasks

Writes to reports/eda/: roles_by_source.csv, role_summary.csv, eda_weeks.png,
eda_skills_by_role.png.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.analysis.plots import INK_MUTED, _style_axes  # noqa: E402

ROLES = ["DA", "DE", "DS", "MLE", "AIE"]
SOURCES = ["ITviec", "TopCV", "CareerViet", "JobsGO"]
SOURCE_COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600"]
VI_CHARS = set("ăâđêôơưàáạảãằắặẳẵầấậẩẫèéẹẻẽềếệểễìíịỉĩòóọỏõồốộổỗờớợởỡùúụủũừứựửữỳýỵỷỹ")


def is_vietnamese(text: str) -> bool:
    """Rough check: at least 5% of letters carry Vietnamese diacritics."""
    letters = [c for c in str(text).lower() if c.isalpha()]
    return bool(letters) and sum(c in VI_CHARS for c in letters) / len(letters) >= 0.05


def load(clean: Path, skills: Path, analysis_set: Path) -> pd.DataFrame:
    roles = pd.read_csv(analysis_set, dtype=str)[["job_id", "role"]]
    jobs = pd.read_parquet(clean)
    sk = pd.read_parquet(skills)[["job_id", "skill_count"]].rename(columns={"skill_count": "n_skills"})
    df = roles.merge(jobs.drop(columns=["skill_count"], errors="ignore"), on="job_id").merge(sk, on="job_id", how="left")
    df["text"] = df["job_description"].fillna("") + " " + df["job_requirements"].fillna("")
    df["vietnamese"] = df["text"].map(is_vietnamese)
    df["posted"] = pd.to_datetime(df["posted_date"], errors="coerce")
    return df


def weeks_figure(df: pd.DataFrame, path: Path) -> None:
    d = df.dropna(subset=["posted"]).copy()
    d["week"] = d["posted"].dt.to_period("W").dt.start_time
    tab = d.pivot_table(index="week", columns="source", values="job_id", aggfunc="count").fillna(0)
    fig, ax = plt.subplots(figsize=(8.5, 3.4))
    fig.patch.set_facecolor("white")
    bottom = None
    for src, color in zip(SOURCES, SOURCE_COLORS):
        if src not in tab:
            continue
        ax.bar(tab.index, tab[src], width=5, bottom=bottom, color=color, label=src,
               edgecolor="white", linewidth=0.8)
        bottom = tab[src] if bottom is None else bottom + tab[src]
    ax.set_ylabel("postings", fontsize=9, color=INK_MUTED)
    ax.set_xlabel("posting week (week start, 2026)", fontsize=9, color=INK_MUTED)
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%d/%m"))
    _style_axes(ax)
    ax.legend(fontsize=8, frameon=False, loc="upper left", ncol=4)
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)


def skills_figure(df: pd.DataFrame, path: Path) -> None:
    groups = [df.loc[df["role"] == r, "n_skills"].dropna() for r in ROLES]
    fig, ax = plt.subplots(figsize=(7.5, 3.0))
    fig.patch.set_facecolor("white")
    box = ax.boxplot(groups, vert=False, patch_artist=True, widths=0.55,
                     medianprops={"color": "#0d47a1", "linewidth": 2.2},
                     flierprops={"marker": "o", "markersize": 3, "markerfacecolor": "#9a9a96",
                                 "markeredgecolor": "none"})
    for patch in box["boxes"]:
        patch.set(facecolor="#cfe2fb", edgecolor="#257de0", linewidth=1.4)
    for part in ("whiskers", "caps"):
        for line in box[part]:
            line.set(color="#257de0", linewidth=1.2)
    for i, g in enumerate(groups, 1):
        m = g.median()
        ax.text(m, i + 0.36, f"{m:g}", ha="center", fontsize=8, color="#333333")
    ax.set_yticks(range(1, len(ROLES) + 1), [f"{r} ({len(g)} postings)" for r, g in zip(ROLES, groups)],
                  fontsize=8.5, color=INK_MUTED)
    ax.set_xlabel("skills extracted per posting", fontsize=9, color=INK_MUTED)
    _style_axes(ax)
    ax.invert_yaxis()
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--clean", default=str(ROOT / "data/processed/jobs_clean.parquet"))
    ap.add_argument("--skills", default=str(ROOT / "data/features/job_skills.parquet"))
    ap.add_argument("--analysis-set", default=str(ROOT / "reports/tasks/analysis_set.csv"))
    ap.add_argument("--out", default=str(ROOT / "reports/eda"))
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    df = load(Path(a.clean), Path(a.skills), Path(a.analysis_set))

    by_source = pd.crosstab(df["role"], df["source"]).reindex(index=ROLES, columns=SOURCES, fill_value=0)
    by_source["Total"] = by_source.sum(axis=1)
    by_source.loc["Total"] = by_source.sum()
    by_source.to_csv(out / "roles_by_source.csv")

    summary = df.groupby("role").agg(postings=("job_id", "size"),
                                     vietnamese_share=("vietnamese", "mean"),
                                     median_skills=("n_skills", "median"),
                                     missing_posted_date=("posted", lambda s: int(s.isna().sum())))
    summary = summary.reindex(ROLES)
    summary.loc["All"] = [len(df), df["vietnamese"].mean(), df["n_skills"].median(), int(df["posted"].isna().sum())]
    summary.round(3).to_csv(out / "role_summary.csv")

    weeks_figure(df, out / "eda_weeks.png")
    skills_figure(df, out / "eda_skills_by_role.png")
    print(by_source.to_string())
    print(summary.round(3).to_string())


if __name__ == "__main__":
    main()

"""Synthetic postings with a known structure, used by the tests.

Python and SQL are deliberately shared across families: a pair that co-occurs only
because both skills are common must not show up as associated.
"""
import numpy as np
import pandas as pd

from . import config

# Four job families with their own core skills: the ground truth.
FAMILIES = {
    "computer_vision": {
        "core": ["Python", "PyTorch", "OpenCV", "Computer Vision", "YOLO"],
        "titles": ["Computer Vision Engineer", "AI Engineer", "ML Engineer"],
    },
    "llm": {
        "core": ["Python", "LLM", "RAG", "Vector Database", "LangChain"],
        "titles": ["AI Engineer", "GenAI Engineer", "ML Engineer"],
    },
    "data_engineering": {
        "core": ["Python", "SQL", "Spark", "Airflow", "AWS", "Kafka"],
        "titles": ["Data Engineer", "Senior Data Engineer"],
    },
    "data_analysis": {
        "core": ["SQL", "Power BI", "Excel", "Tableau", "Statistics"],
        "titles": ["Data Analyst", "Business Intelligence Analyst"],
    },
}

# Skills that belong to no family (pure noise).
FILLER = ["Git", "Docker", "Linux", "Agile", "English", "Jira", "Communication"]


def generate_jobs(n=400, noise=0.15, drop=0.2, seed=config.RANDOM_SEED):
    """`n` postings from FAMILIES.

    noise: chance of adding one core skill from another family
    drop:  chance of leaving out each core skill
    `true_family` is the answer key; clustering must never see it.
    """
    rng = np.random.default_rng(seed)
    fam_names = list(FAMILIES)
    all_core = sorted({s for f in FAMILIES.values() for s in f["core"]})

    rows = []
    for i in range(n):
        fam = fam_names[i % len(fam_names)]
        spec = FAMILIES[fam]

        skills = [s for s in spec["core"] if rng.random() > drop]
        # every posting gets a few generic skills
        skills += list(rng.choice(FILLER, size=rng.integers(1, 3), replace=False))
        # sometimes one core skill of another family
        if rng.random() < noise:
            foreign = [x for x in all_core if x not in spec["core"]]
            skills.append(str(rng.choice(foreign)))

        rows.append({
            "job_id": f"job_{i:04d}",
            "true_family": fam,
            "normalized_job_title": str(rng.choice(spec["titles"])),
            "extracted_skills": sorted(set(skills)),
        })

    return pd.DataFrame(rows)


def build_matrix(df, min_skill_count=config.MIN_SKILL_COUNT):
    """Job x skill 0/1 matrix; skills below the threshold are dropped here once."""
    skills = sorted({s for row in df["extracted_skills"] for s in row})
    M = pd.DataFrame(
        [[1 if s in set(row) else 0 for s in skills] for row in df["extracted_skills"]],
        index=df["job_id"], columns=skills, dtype=int,
    )
    kept = M.loc[:, M.sum() >= min_skill_count]
    if kept.shape[1] == 0:
        raise ValueError(
            f"no skill reaches min_skill_count={min_skill_count}; "
            "the filtered matrix has no skill columns")
    return kept

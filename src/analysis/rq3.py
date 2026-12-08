"""Do job titles describe the work? Skill dispersion within and similarity between titles."""

import numpy as np
import pandas as pd
from sklearn.metrics.pairwise import cosine_similarity

from . import config


def _mean_pairwise_jaccard(X):
    """Mean Jaccard over all pairs of rows (vectorised with X @ X.T)."""
    if len(X) < 2:
        return np.nan
    shared = X @ X.T
    per_row = X.sum(axis=1)
    union = per_row[:, None] + per_row[None, :] - shared
    with np.errstate(divide="ignore", invalid="ignore"):
        jaccard = np.where(union > 0, shared / union, 0.0)
    upper = np.triu_indices(len(X), k=1)
    return float(jaccard[upper].mean())


def compute_title_dispersion(M, titles, min_postings=config.MIN_POSTINGS_PER_TITLE):
    """dispersion = 1 - mean Jaccard within a title; high means the title says little.

    Titles under the threshold are returned in `skipped`, not silently dropped.
    """
    rows, skipped = [], []
    for title, group in M.groupby(titles.reindex(M.index).values):
        if len(group) < min_postings:
            skipped.append({"title": title, "n_postings": len(group)})
            continue
        mean_j = _mean_pairwise_jaccard(group.values.astype(float))
        rows.append({"title": title, "n_postings": len(group), "dispersion": round(1 - mean_j, 4)})
    disp = pd.DataFrame(rows, columns=["title", "n_postings", "dispersion"])
    return (disp.sort_values("dispersion", ascending=False).reset_index(drop=True),
            pd.DataFrame(skipped, columns=["title", "n_postings"]))


def bootstrap_baseline(M, group_size, iterations=config.BOOTSTRAP_ITERATIONS, seed=config.RANDOM_SEED):
    """Dispersion of random groups of the same size (small groups are noisier)."""
    rng = np.random.default_rng(seed)
    X = M.values.astype(float)
    values = []
    for _ in range(iterations):
        idx = rng.choice(len(X), size=group_size, replace=False)
        values.append(1 - _mean_pairwise_jaccard(X[idx]))
    return {
        "group_size": group_size,
        "mean": round(float(np.mean(values)), 4),
        "p5": round(float(np.percentile(values, 5)), 4),
        "p95": round(float(np.percentile(values, 95)), 4),
    }


def add_baselines(dispersion, M, iterations=config.BOOTSTRAP_ITERATIONS):
    """informative=False: the title is no tighter than a random group."""
    out = dispersion.copy()
    base = {n: bootstrap_baseline(M, n, iterations) for n in out["n_postings"].unique()}
    out["baseline_mean"] = out["n_postings"].map(lambda n: base[n]["mean"])
    out["baseline_p5"] = out["n_postings"].map(lambda n: base[n]["p5"])
    out["baseline_p95"] = out["n_postings"].map(lambda n: base[n]["p95"])
    out["informative"] = out["dispersion"] < out["baseline_p5"]
    return out


def compute_title_similarity(M, titles, min_postings=config.MIN_POSTINGS_PER_TITLE):
    """Cosine between title profiles (share of the title's postings asking for each skill).

    1 = same job under two names, 0 = unrelated.
    """
    profiles = M.groupby(titles.reindex(M.index).values).mean()
    counts = titles.reindex(M.index).value_counts()
    profiles = profiles.loc[[t for t in profiles.index if counts.get(t, 0) >= min_postings]]
    if len(profiles) < 2:
        return pd.DataFrame(columns=["title_a", "title_b", "cosine"])
    S = cosine_similarity(profiles.values)
    rows = [{"title_a": profiles.index[i], "title_b": profiles.index[j], "cosine": round(float(S[i, j]), 4)}
            for i in range(len(profiles)) for j in range(i + 1, len(profiles))]
    return pd.DataFrame(rows).sort_values("cosine", ascending=False).reset_index(drop=True)


def notable_title_pairs(M, titles, similarity, top=5, threshold=0.5):
    """Explain the top cosines: skills both titles ask for and skills only one does.

    A title "asks for" a skill when at least `threshold` of its postings do.
    """
    if similarity.empty:
        return pd.DataFrame(columns=["title_a", "title_b", "cosine",
                                     "shared_skills", "only_title_a", "only_title_b"])
    profiles = M.groupby(titles.reindex(M.index).values).mean()
    rows = []
    for _, pair in similarity.head(top).iterrows():
        a = profiles.loc[pair["title_a"]] >= threshold
        b = profiles.loc[pair["title_b"]] >= threshold
        rows.append({
            "title_a": pair["title_a"], "title_b": pair["title_b"], "cosine": pair["cosine"],
            "shared_skills": ", ".join(profiles.columns[a & b]),
            "only_title_a": ", ".join(profiles.columns[a & ~b]),
            "only_title_b": ", ".join(profiles.columns[~a & b]),
        })
    return pd.DataFrame(rows)


def title_profiles(M, titles, min_postings=config.MIN_POSTINGS_PER_TITLE, top=10):
    """Top `top` skills by share for each title above the threshold (long format)."""
    t = titles.reindex(M.index)
    counts = t.value_counts()
    rows = []
    for title, group in M.groupby(t.values):
        if counts.get(title, 0) < min_postings:
            continue
        share = group.mean().sort_values(ascending=False).head(top)
        for rank, (skill, v) in enumerate(share.items(), 1):
            rows.append({"title": title, "n_postings": int(counts[title]), "rank": rank,
                         "skill": skill, "share": round(float(v), 4)})
    return pd.DataFrame(rows, columns=["title", "n_postings", "rank", "skill", "share"])


def flag_title_pairs(similarity, thresholds=config.TITLE_SIMILARITY_THRESHOLDS):
    """Title pairs above each threshold; `level` is the highest one passed."""
    if similarity.empty:
        return pd.DataFrame(columns=["title_a", "title_b", "cosine", "level"])
    out = similarity[similarity["cosine"] >= min(thresholds)].copy()
    out["level"] = out["cosine"].map(lambda c: max(t for t in thresholds if c >= t))
    return out.reset_index(drop=True)


def title_profile_matrix(M, titles, min_postings=config.MIN_POSTINGS_PER_TITLE):
    """Title x skill share matrix for titles above the threshold (heatmap/dendrogram)."""
    t = titles.reindex(M.index)
    counts = t.value_counts()
    profiles = M.groupby(t.values).mean()
    return profiles.loc[[x for x in profiles.index if counts.get(x, 0) >= min_postings]]


def run_rq3(M, titles, iterations=config.BOOTSTRAP_ITERATIONS):
    disp, skipped = compute_title_dispersion(M, titles)
    if len(disp) < config.MIN_TITLES_FOR_RQ3:
        return {
            "status": (f"only {len(disp)} title(s) reach {config.MIN_POSTINGS_PER_TITLE} postings; "
                       f"at least {config.MIN_TITLES_FOR_RQ3} are needed"),
            "skipped_titles": skipped,
            "dispersion": disp,
        }
    similarity = compute_title_similarity(M, titles)
    return {
        "status": "ok",
        "dispersion": add_baselines(disp, M, iterations),
        "skipped_titles": skipped,
        "title_similarity": similarity,
        "notable": notable_title_pairs(M, titles, similarity),
        "profiles": title_profiles(M, titles),
        "flagged": flag_title_pairs(similarity),
        "profile_matrix": title_profile_matrix(M, titles),
    }
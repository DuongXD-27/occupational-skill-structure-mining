"""Skill demand and which skills go together."""

import itertools

import networkx as nx
import numpy as np
import pandas as pd

from . import config


def compute_skill_frequency(M):
    """Number and share of postings that mention each skill."""
    n_jobs = len(M)
    counts = M.sum()
    out = pd.DataFrame({"skill": M.columns, "n_postings": counts.values})
    out["share"] = (out["n_postings"] / n_jobs).round(4)
    return out.sort_values("n_postings", ascending=False).reset_index(drop=True)


def skills_per_posting(M):
    per_job = M.sum(axis=1)
    return {
        "mean": round(float(per_job.mean()), 2),
        "median": float(per_job.median()),
        "p10": float(per_job.quantile(0.10)),
        "p90": float(per_job.quantile(0.90)),
        "postings_below_min": int((per_job < config.MIN_SKILLS_PER_POSTING).sum()),
    }


def compute_cooccurrence(M, min_joint=config.MIN_COOCCURRENCE):
    """Postings that mention both skills, for pairs with at least `min_joint`."""
    joint = M.T.values @ M.values
    names = list(M.columns)
    rows = []
    for i, j in itertools.combinations(range(len(names)), 2):
        n_both = int(joint[i, j])
        if n_both >= min_joint:
            rows.append({"skill_a": names[i], "skill_b": names[j], "joint": n_both})
    # explicit columns: with no qualifying pair, sort_values would raise KeyError
    return pd.DataFrame(rows, columns=["skill_a", "skill_b", "joint"]).sort_values(
        "joint", ascending=False).reset_index(drop=True)


def compute_associations(M, pairs=None):
    """Lift, NPMI and Jaccard for each pair."""
    if pairs is None:
        pairs = compute_cooccurrence(M)
    if pairs.empty:
        return pairs.assign(lift=[], npmi=[], jaccard=[])

    n_jobs = len(M)
    counts = M.sum()
    n_a = pairs["skill_a"].map(counts)
    n_b = pairs["skill_b"].map(counts)
    p_a, p_b = n_a / n_jobs, n_b / n_jobs
    p_ab = pairs["joint"] / n_jobs
    p_indep = p_a * p_b

    out = pairs.copy()
    out["lift"] = (p_ab / p_indep).round(3)
    # NPMI = PMI / -log p(a,b); p(a,b) = 1 gives 0/0, which is NPMI = 1 by definition
    with np.errstate(divide="ignore", invalid="ignore"):
        npmi = np.log(p_ab / p_indep) / -np.log(p_ab)
    out["npmi"] = npmi.where(p_ab < 1, 1.0).round(3)
    out["jaccard"] = (pairs["joint"] / (n_a + n_b - pairs["joint"])).round(3)
    return out.sort_values("npmi", ascending=False).reset_index(drop=True)


def detect_communities(assoc, weight="npmi", min_weight=0.0, skills=None):
    """Greedy-modularity groups over positive associations.

    Skills in `skills` without any qualifying pair become singleton groups.
    """
    edges = assoc[assoc[weight] > min_weight] if not assoc.empty else assoc
    G = nx.Graph()
    nodes = set(skills) if skills is not None else set()
    if not assoc.empty:
        nodes |= set(assoc["skill_a"]) | set(assoc["skill_b"])
    G.add_nodes_from(sorted(nodes))
    for _, r in edges.iterrows():
        G.add_edge(r["skill_a"], r["skill_b"], weight=float(r[weight]))
    groups = nx.community.greedy_modularity_communities(G, weight="weight")
    return {skill: i for i, group in enumerate(groups) for skill in group}


def top_pairs_by_metric(assoc, top=config.TOP_PAIRS_PER_METRIC):
    """Top pairs by lift, NPMI and Jaccard, long format."""
    if assoc.empty:
        return pd.DataFrame(columns=["metric", "rank", "skill_a", "skill_b", "joint", "value"])
    parts = []
    for metric in ("lift", "npmi", "jaccard"):
        t = assoc.sort_values([metric, "joint"], ascending=False).head(top)
        parts.append(pd.DataFrame({
            "metric": metric, "rank": range(1, len(t) + 1),
            "skill_a": t["skill_a"].values, "skill_b": t["skill_b"].values,
            "joint": t["joint"].values, "value": t[metric].values,
        }))
    return pd.concat(parts, ignore_index=True)


def negative_pairs(M, min_expected=config.MIN_COOCCURRENCE, top=config.TOP_PAIRS_PER_METRIC):
    """Pairs that co-occur less than chance (lift < 1).

    Only pairs expected to meet at least `min_expected` times; otherwise "rare together"
    just means both skills are rare.
    """
    n_jobs = len(M)
    n = M.sum()
    joint = M.T.values @ M.values
    names = list(M.columns)
    rows = []
    for i, j in itertools.combinations(range(len(names)), 2):
        expected = n.iloc[i] * n.iloc[j] / n_jobs
        if expected < min_expected:
            continue
        lift = joint[i, j] / expected
        if lift >= 1:
            continue
        rows.append({"skill_a": names[i], "skill_b": names[j], "joint": int(joint[i, j]),
                     "expected": round(float(expected), 2), "lift": round(float(lift), 3)})
    out = pd.DataFrame(rows, columns=["skill_a", "skill_b", "joint", "expected", "lift"])
    return out.sort_values(["lift", "expected"], ascending=[True, False]).head(top).reset_index(drop=True)


def run_rq2(M):
    assoc = compute_associations(M)
    return {
        "skill_frequency": compute_skill_frequency(M),
        "skills_per_posting": skills_per_posting(M),
        "pairs": assoc,
        "top_pairs": top_pairs_by_metric(assoc),
        "negative_pairs": negative_pairs(M),
        "communities": detect_communities(assoc, skills=M.columns),
    }
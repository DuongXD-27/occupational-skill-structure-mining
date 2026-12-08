"""Skill-based clustering with titles hidden; titles are only joined afterwards."""

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import (
    adjusted_rand_score,
    davies_bouldin_score,
    normalized_mutual_info_score,
    silhouette_score,
)

from . import config


def check_minimum_size(n, minimum=config.MIN_POSTINGS_FOR_CLUSTERING):
    if n < minimum:
        return False, f"RQ4 not run: needs at least {minimum} valid records, currently {n}."
    return True, f"RQ4 can run: {n} records (minimum {minimum})."


def _fit(X, k, seed):
    """K-Means on L2-normalised rows.

    For unit vectors squared Euclidean distance is 2 - 2*cosine, so this clusters by
    cosine (same measure as the silhouette) and long postings are not split from short ones.
    """
    return KMeans(n_clusters=k, n_init=10, random_state=seed).fit_predict(_unit_rows(X))


def _unit_rows(X):
    """L2-normalise each row; all-zero rows stay zero."""
    X = np.asarray(X, dtype=float)
    n = np.linalg.norm(X, axis=1, keepdims=True)
    return X / np.where(n == 0, 1.0, n)


def shuffled_baseline(M, k, iterations=config.SHUFFLE_ITERATIONS,
                      stability_iterations=config.SHUFFLE_STABILITY_ITERATIONS,
                      seed=config.RANDOM_SEED):
    """Shuffle each skill column independently and recluster at the same k.

    Skill frequencies stay, co-occurrence is destroyed. Real structure has to beat this.
    One row per shuffle.
    """
    rng = np.random.default_rng(seed)
    X = M.values.astype(float)
    rows = []
    for i in range(iterations):
        Xs = np.column_stack([rng.permutation(X[:, j]) for j in range(X.shape[1])])
        labels = _fit(Xs, k, seed + i)
        sil = float(silhouette_score(Xs, labels, metric="cosine")) if len(set(labels)) > 1 else np.nan
        rows.append({"iteration": i, "k": k, "silhouette": round(sil, 4),
                     "stability": round(compute_stability(Xs, k, stability_iterations, seed=seed + i), 4)})
    return pd.DataFrame(rows)


def compute_stability(X, k, iterations=config.STABILITY_ITERATIONS,
                      frac=config.STABILITY_SAMPLE_FRAC, seed=config.RANDOM_SEED):
    """Mean ARI between clusterings of two overlapping subsamples, scored on the overlap.

    ARI compares pairs ("are these two jobs together?"), so arbitrary label ids don't matter.
    """
    rng = np.random.default_rng(seed)
    n = len(X)
    size = int(n * frac)
    scores = []
    for _ in range(iterations):
        a = rng.choice(n, size=size, replace=False)
        b = rng.choice(n, size=size, replace=False)
        common = np.intersect1d(a, b)
        if len(common) < k:
            continue
        # a different init seed per fit, so stability also covers K-Means init noise
        seed_a, seed_b = (int(v) for v in rng.integers(0, 2**31 - 1, size=2))
        labels_a = pd.Series(_fit(X[a], k, seed_a), index=a)
        labels_b = pd.Series(_fit(X[b], k, seed_b), index=b)
        scores.append(adjusted_rand_score(labels_a[common], labels_b[common]))
    return float(np.mean(scores)) if scores else np.nan


def run_clustering(M, k_min=config.K_MIN, k_max=config.K_MAX,
                   stability_iterations=config.STABILITY_ITERATIONS, seed=config.RANDOM_SEED):
    """Score every k in the range. Titles are not an input here."""
    X = M.values.astype(float)
    rows = []
    labels_by_k = {}  # kept so run_rq4 does not refit
    for k in range(k_min, k_max + 1):
        labels = _fit(X, k, seed)
        labels_by_k[k] = labels
        rows.append({
            "k": k,
            "silhouette": round(float(silhouette_score(X, labels, metric="cosine")), 4),
            "davies_bouldin": round(float(davies_bouldin_score(X, labels)), 4),
            "stability": round(compute_stability(X, k, stability_iterations, seed=seed), 4),
        })
    return pd.DataFrame(rows), labels_by_k


def select_k(sweep, margin=config.STABILITY_TIE_MARGIN, silhouette_margin=config.SILHOUETTE_TIE_MARGIN):
    """Highest stability; ties (within margin) go to silhouette, then to the smaller k.

    Without the silhouette step, synthetic data with 4 planted families picks k=3:
    stability saturates at 1.0 for both, silhouette separates them (0.41 vs 0.54).
    """
    best = sweep["stability"].max()
    cand = sweep[sweep["stability"] >= best - margin]
    best_sil = cand["silhouette"].max()
    cand = cand[cand["silhouette"] >= best_sil - silhouette_margin]
    return int(cand.sort_values("k").iloc[0]["k"])


def cluster_profiles(M, labels, top=5):
    """Most common skills per cluster, read before titles are joined."""
    profiles = M.groupby(labels).mean()
    return pd.DataFrame([
        {"cluster": c, "n_jobs": int((labels == c).sum()),
         "top_skills": ", ".join(profiles.loc[c].sort_values(ascending=False).head(top).index)}
        for c in sorted(profiles.index)
    ])


def _with_titles(labels, titles, M):
    """Cluster labels and titles of postings that have a title."""
    t = titles.reindex(M.index)
    has = t.notna().values
    return np.asarray(labels)[has], t.values[has]


def unblind(labels, titles, M):
    """Top titles per cluster, for interpretation only."""
    lab, tit = _with_titles(labels, titles, M)
    df = pd.DataFrame({"cluster": lab, "title": tit})
    return (df.groupby("cluster")["title"]
            .apply(lambda s: ", ".join(s.value_counts().head(3).index))
            .reset_index(name="titles_after_unblinding"))


def compare_to_titles(labels, titles, M):
    """ARI/NMI between clusters and titles: near 1 means titles match the skill structure."""
    lab, tit = _with_titles(labels, titles, M)
    if len(tit) == 0:
        raise ValueError("no posting has a title; cannot compare clusters to titles")
    return {
        "ari": round(float(adjusted_rand_score(tit, lab)), 4),
        "nmi": round(float(normalized_mutual_info_score(tit, lab)), 4),
        "n_compared": int(len(tit)),
    }


def cluster_title_crosstab(labels, titles, M):
    """Cluster x title counts. Only call after the labels are fixed."""
    lab, tit = _with_titles(labels, titles, M)
    return pd.crosstab(pd.Series(tit, name="title"), pd.Series(lab, name="cluster"))


def cluster_examples(M, labels, titles=None, n=3):
    """The `n` postings closest (cosine) to each cluster centroid."""
    X = M.values.astype(float)
    labels = np.asarray(labels)
    norm = np.linalg.norm(X, axis=1)
    rows = []
    for c in sorted(set(labels)):
        idx = np.where(labels == c)[0]
        centroid = X[idx].mean(axis=0)
        denom = norm[idx] * np.linalg.norm(centroid)
        cos = X[idx] @ centroid / np.where(denom == 0, 1, denom)
        for rank, i in enumerate(idx[np.argsort(-cos)][:n], 1):
            jid = M.index[i]
            rows.append({
                "cluster": int(c), "rank": rank, "job_id": jid,
                "title": None if titles is None else titles.get(jid),
                "cosine_to_centroid": round(float(cos[list(idx).index(i)]), 4),
                "skills": ", ".join(M.columns[X[i] > 0]),
            })
    return pd.DataFrame(rows)


def hierarchical_labels(M, k, metric=config.HIERARCHICAL_METRIC, method=config.HIERARCHICAL_LINKAGE):
    """Hierarchical clustering cut at k clusters (labels 0..k-1), as a check on K-Means.

    Jaccard suits binary skill vectors: two postings both lacking a skill are not similar.
    """
    from scipy.cluster.hierarchy import fcluster, linkage
    from scipy.spatial.distance import pdist

    X = M.values.astype(bool)
    Z = linkage(pdist(X, metric=metric), method=method)
    labels = fcluster(Z, t=k, criterion="maxclust")
    _, labels = np.unique(labels, return_inverse=True)
    return labels


def _internal_scores(X, labels):
    """Silhouette (cosine) and Davies-Bouldin; None for a single cluster."""
    if len(set(labels)) < 2:
        return None, None
    return (round(float(silhouette_score(X, labels, metric="cosine")), 4),
            round(float(davies_bouldin_score(X, labels)), 4))


def compare_methods(M, kmeans_labels, hier_labels, titles=None):
    """K-Means vs hierarchical at the same k.

    Also reports the largest cluster share: average linkage often makes one giant
    cluster plus singletons, which can still score a decent silhouette.
    """
    X = M.values.astype(float)
    rows = []
    for name, labels in (("kmeans", kmeans_labels), ("hierarchical", hier_labels)):
        labels = np.asarray(labels)
        sil, db = _internal_scores(X, labels)
        sizes = pd.Series(labels).value_counts()
        row = {
            "method": name,
            "k": int(len(sizes)),
            "silhouette": sil,
            "davies_bouldin": db,
            "largest_cluster_share": round(float(sizes.max() / len(labels)), 4),
            "singleton_clusters": int((sizes == 1).sum()),
        }
        if titles is not None:
            row.update({f"{m}_vs_titles": v for m, v in compare_to_titles(labels, titles, M).items()
                        if m != "n_compared"})
        rows.append(row)
    agreement = {
        "ari_between_methods": round(float(adjusted_rand_score(kmeans_labels, hier_labels)), 4),
        "nmi_between_methods": round(float(normalized_mutual_info_score(kmeans_labels, hier_labels)), 4),
    }
    return pd.DataFrame(rows), agreement


def pca_coordinates(M, labels):
    """2-D PCA for plotting only; never an input to clustering."""
    xy = PCA(n_components=2, random_state=config.RANDOM_SEED).fit_transform(M.values.astype(float))
    return pd.DataFrame({"job_id": M.index, "x": xy[:, 0], "y": xy[:, 1], "cluster": labels})


def run_rq4(M, titles=None, stability_iterations=config.STABILITY_ITERATIONS):
    """Clustering first, titles last. Do not reorder these steps."""
    ok, message = check_minimum_size(len(M))
    if not ok:
        return {"status": "skipped", "message": message}

    sweep, labels_by_k = run_clustering(M, stability_iterations=stability_iterations)
    k = select_k(sweep)
    labels = labels_by_k[k]                  # clusters are fixed here
    hier = hierarchical_labels(M, k)

    result = {
        "status": "ok",
        "message": message,
        "sweep": sweep,
        "chosen_k": k,
        "scores": sweep.loc[sweep["k"] == k, ["silhouette", "davies_bouldin"]].iloc[0].to_dict(),
        "profiles": cluster_profiles(M, labels),
        "pca": pca_coordinates(M, labels),
        "labels": pd.Series(labels, index=M.index, name="cluster"),
        "hierarchical_labels": pd.Series(hier, index=M.index, name="cluster_hierarchical"),
    }

    # everything above was computed with titles hidden
    if titles is not None:
        result["unblinded"] = unblind(labels, titles, M)
        result["agreement"] = compare_to_titles(labels, titles, M)
        result["crosstab"] = cluster_title_crosstab(labels, titles, M)
    result["examples"] = cluster_examples(M, labels, titles)
    result["method_comparison"], result["method_agreement"] = compare_methods(M, labels, hier, titles)

    sh = shuffled_baseline(M, k)
    result["shuffled"] = sh
    real = sweep.loc[sweep["k"] == k].iloc[0]
    result["vs_shuffled"] = {
        "k": k,
        "silhouette_real": float(real["silhouette"]),
        "silhouette_shuffled_mean": round(float(sh["silhouette"].mean()), 4),
        "silhouette_shuffled_max": round(float(sh["silhouette"].max()), 4),
        "stability_real": float(real["stability"]),
        "stability_shuffled_mean": round(float(sh["stability"].mean()), 4),
        "stability_shuffled_max": round(float(sh["stability"].max()), 4),
        # real structure only counts if it beats every shuffle
        "structure_above_shuffled": bool(real["silhouette"] > sh["silhouette"].max()
                                         and real["stability"] > sh["stability"].max()),
    }
    return result
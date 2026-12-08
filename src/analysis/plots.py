"""Figures for the skill, title and clustering analyses."""

import matplotlib
matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap

from .config import MIN_COOCCURRENCE as MIN_COOC

# Colour-blind safe categorical palette, used in fixed order; markers back up colour.
COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#4a3aa7"]
MARKERS = ["o", "s", "^", "D"]
INK_MUTED = "#52514e"
INK_LIGHT = "#8a8a86"
OTHER_COLOR = "#b5b4af"   # merged "other" group: grey, not a fifth colour

SEQUENTIAL = LinearSegmentedColormap.from_list(
    "blue", ["#f4f8fd", "#cde2fb", "#86b6ef", "#3987e5", "#256abf", "#104281", "#0d366b"])
DIVERGING = LinearSegmentedColormap.from_list(
    "blue_red", ["#104281", "#3987e5", "#f0efec", "#e66767", "#a8302f"])


def _style_axes(ax):
    ax.grid(True, color="#e8e8e4", linewidth=0.6)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#d8d8d4")
    ax.tick_params(colors=INK_LIGHT, labelsize=8)


def _save(fig, path):
    path = str(path)
    fig.savefig(path, dpi=150, facecolor=fig.get_facecolor())
    plt.close(fig)
    return path


def _short(s, max_len=28):
    s = str(s)
    return s if len(s) <= max_len else s[: max_len - 1] + "…"


def _scatter_panel(ax, pca, labels, title, max_legend=8, sort_legend=False):
    """One PCA scatter coloured by `labels`; legend sorted by name or by size."""
    values = pd.Series(labels).values
    groups = pd.Series(labels).value_counts().index[:max_legend]
    if sort_legend:
        groups = sorted(groups)
    for i, name in enumerate(groups):
        pts = pca[values == name]
        ax.scatter(pts["x"], pts["y"], s=34, c=COLORS[i % len(COLORS)],
                   marker=MARKERS[(i // len(COLORS)) % len(MARKERS)],
                   edgecolors="white", linewidths=0.7, label=str(name))
    ax.set_title(title, fontsize=11, color="#0b0b0b", pad=10)
    ax.set_xlabel("PC1", fontsize=9, color=INK_MUTED)
    ax.set_ylabel("PC2", fontsize=9, color=INK_MUTED)
    _style_axes(ax)
    ax.legend(fontsize=8, frameon=False, labelcolor=INK_MUTED, loc="upper center",
              bbox_to_anchor=(0.5, -0.13), ncol=2, handletextpad=0.3, columnspacing=1.0)


def plot_pca(result, titles, path="reports/analysis/rq4_pca.png"):
    """Two PCA panels side by side: coloured by cluster and by employer title."""
    pca = result["pca"]
    ari = result.get("agreement", {}).get("ari")
    fig, (left, right) = plt.subplots(1, 2, figsize=(11, 5.4), sharex=True, sharey=True)
    fig.patch.set_facecolor("#fcfcfb")
    _scatter_panel(left, pca, pca["cluster"].map(lambda c: f"Cluster {c}"),
                   "Clusters (titles hidden)", sort_legend=True)
    _scatter_panel(right, pca, titles.reindex(pca["job_id"]), "Coloured by job title")
    head = "Skill clusters vs job titles"
    if ari is not None:
        head += f"      ARI = {ari:.3f}"
    fig.suptitle(head, fontsize=12, color="#0b0b0b", y=0.99)
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    return _save(fig, path)


def plot_k_sweep(sweep, chosen_k, path="reports/analysis/rq4_sweep_k.png"):
    """Stability, silhouette and Davies-Bouldin by k, one panel each."""
    metrics = [("stability", "Stability (higher is better)"),
               ("silhouette", "Silhouette (higher is better)"),
               ("davies_bouldin", "Davies-Bouldin (lower is better)")]
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.6))
    fig.patch.set_facecolor("#fcfcfb")
    for ax, (col, label) in zip(axes, metrics):
        ax.plot(sweep["k"], sweep[col], color=COLORS[0], linewidth=2, marker="o", markersize=5,
                markeredgecolor="white", markeredgewidth=0.7)
        ax.axvline(chosen_k, color=INK_LIGHT, linewidth=1, linestyle="--")
        ax.annotate(f"k = {chosen_k}", xy=(chosen_k, ax.get_ylim()[1]), xytext=(4, -10),
                    textcoords="offset points", fontsize=8, color=INK_MUTED)
        ax.set_title(label, fontsize=10, color="#0b0b0b")
        ax.set_xlabel("number of clusters (k)", fontsize=9, color=INK_MUTED)
        _style_axes(ax)
    fig.tight_layout()
    return _save(fig, path)


def plot_top_skills(freq, path, top=30):
    """Horizontal bars: share of postings asking for each of the top skills."""
    d = freq.head(top).iloc[::-1]
    fig, ax = plt.subplots(figsize=(7.5, 0.24 * len(d) + 1.2))
    fig.patch.set_facecolor("#fcfcfb")
    ax.barh(d["skill"], d["share"] * 100, color=COLORS[0], height=0.7)
    for y, (v, n) in enumerate(zip(d["share"], d["n_postings"])):
        ax.text(v * 100 + 0.5, y, f"{v * 100:.0f}%  ({n})", va="center", fontsize=7, color=INK_MUTED)
    ax.set_xlabel("% of valid postings asking for the skill", fontsize=9, color=INK_MUTED)
    ax.set_title(f"Top {len(d)} requested skills", fontsize=11, color="#0b0b0b")
    _style_axes(ax)
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", labelsize=8, colors=INK_MUTED)
    ax.set_xlim(0, min(100, d["share"].max() * 100 * 1.25 + 5))
    fig.tight_layout()
    return _save(fig, path)


def plot_association_heatmap(M, assoc, path, top=20):
    """NPMI among the most common skills; hatched cells are below the co-occurrence threshold."""
    import numpy as np
    from matplotlib.patches import Rectangle
    names = list(M.sum().sort_values(ascending=False).head(top).index)
    pos = {s: i for i, s in enumerate(names)}
    grid = np.full((len(names), len(names)), np.nan)
    for a, b, v in assoc[["skill_a", "skill_b", "npmi"]].itertuples(index=False):
        if a in pos and b in pos:
            grid[pos[a], pos[b]] = grid[pos[b], pos[a]] = v
    fig, ax = plt.subplots(figsize=(8, 7))
    fig.patch.set_facecolor("#fcfcfb")
    ax.set_facecolor("#fcfcfb")
    # hatch, so missing pairs are not confused with NPMI ~ 0 (light grey)
    ax.add_patch(Rectangle((-0.5, -0.5), len(names), len(names), facecolor="#fcfcfb",
                           hatch="////", edgecolor="#dedcd6", linewidth=0, zorder=0))
    img = ax.imshow(np.ma.masked_invalid(grid), cmap=DIVERGING, vmin=-1, vmax=1, zorder=1)
    ax.set_xticks(range(len(names)), [_short(s, 18) for s in names], rotation=60, ha="right", fontsize=7)
    ax.set_yticks(range(len(names)), [_short(s, 18) for s in names], fontsize=7)
    ax.tick_params(colors=INK_MUTED, length=0)
    for side in ax.spines.values():
        side.set_visible(False)
    bar = fig.colorbar(img, ax=ax, shrink=0.7)
    bar.set_label("NPMI  (-1 avoid each other, 0 independent, 1 always together)", fontsize=8, color=INK_MUTED)
    bar.ax.tick_params(labelsize=7, colors=INK_LIGHT)
    ax.set_title(f"Association among the {len(names)} most common skills (hatched: < {MIN_COOC} co-occurrences)",
                 fontsize=10, color="#0b0b0b")
    fig.tight_layout()
    return _save(fig, path)


def plot_skill_network(M, assoc, communities, path, max_nodes=40, min_npmi=0.1):
    """Co-occurrence network: node size = postings, edge width = NPMI, colour = community."""
    import networkx as nx
    from matplotlib.lines import Line2D
    if assoc.empty:
        return None
    G = nx.Graph()
    for a, b, v in assoc[["skill_a", "skill_b", "npmi"]].itertuples(index=False):
        if v > min_npmi:   # drop near-independent edges
            G.add_edge(a, b, w=float(v))
    if G.number_of_nodes() == 0:
        return None
    freq = M.sum()
    keep = sorted(G.nodes, key=lambda s: -freq.get(s, 0))[:max_nodes]
    G = G.subgraph(keep).copy()
    G.remove_nodes_from([n for n in list(G.nodes) if G.degree(n) == 0])
    if G.number_of_nodes() == 0:
        return None

    big = pd.Series([communities.get(n) for n in G.nodes]).value_counts().index[:len(COLORS)]
    comm_color = {c: COLORS[i] for i, c in enumerate(big)}
    colors = [comm_color.get(communities.get(n), OTHER_COLOR) for n in G.nodes]
    sizes = [40 + 400 * freq[n] / freq.max() for n in G.nodes]

    pos = nx.spring_layout(G, weight="w", seed=42, k=1.2 / max(1, G.number_of_nodes()) ** 0.5)
    fig, ax = plt.subplots(figsize=(10, 8))
    fig.patch.set_facecolor("#fcfcfb")
    ax.set_facecolor("#fcfcfb")
    nx.draw_networkx_edges(G, pos, ax=ax, edge_color="#c9c8c3",
                           width=[0.5 + 2.5 * G[u][v]["w"] for u, v in G.edges])
    nx.draw_networkx_nodes(G, pos, ax=ax, node_color=colors, node_size=sizes,
                           edgecolors="white", linewidths=1)
    nx.draw_networkx_labels(G, pos, ax=ax, font_size=7, font_color="#0b0b0b",
                            labels={n: _short(n, 20) for n in G.nodes})
    legend = [Line2D([], [], marker="o", ls="", color=COLORS[i], label=f"Community {c}")
              for i, c in enumerate(big)]
    if OTHER_COLOR in colors:
        legend.append(Line2D([], [], marker="o", ls="", color=OTHER_COLOR, label="Other communities"))
    ax.legend(handles=legend, fontsize=8, frameon=False, labelcolor=INK_MUTED, loc="lower left")
    ax.set_title(f"Skill co-occurrence network (edges: NPMI > {min_npmi}, >= {MIN_COOC} times; "
                 "larger node = more postings)", fontsize=10, color="#0b0b0b")
    ax.axis("off")
    fig.tight_layout()
    return _save(fig, path)


def plot_dispersion(dispersion, path):
    """Each title's skill dispersion (dot) against the 5-95% band of random groups of the same size."""
    d = dispersion.sort_values("dispersion").reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(8, 0.35 * len(d) + 1.8))
    fig.patch.set_facecolor("#fcfcfb")
    y = list(range(len(d)))
    if {"baseline_p5", "baseline_p95"} <= set(d.columns):
        ax.hlines(y, d["baseline_p5"], d["baseline_p95"], color="#d8d7d2", linewidth=6,
                  label="random, same size (5-95%)")
        ax.scatter(d["baseline_mean"], y, marker="|", s=90, color=INK_LIGHT)
    inf = d["informative"].astype(bool) if "informative" in d.columns else pd.Series(True, index=d.index)
    if inf.any():
        ax.scatter(d.loc[inf, "dispersion"], [y[i] for i in d.index[inf]], s=55, color=COLORS[0],
                   edgecolors="white", linewidths=0.8, zorder=3, label="more consistent than random")
    if (~inf).any():
        ax.scatter(d.loc[~inf, "dispersion"], [y[i] for i in d.index[~inf]], s=55, color=COLORS[1],
                   marker="s", edgecolors="white", linewidths=0.8, zorder=3, label="not different from random")
    ax.set_yticks(y, [f"{_short(t)}  (n={n})" for t, n in zip(d["title"], d["n_postings"])], fontsize=8)
    ax.set_xlabel("dispersion = 1 - mean Jaccard between postings of a title (low = consistent)",
                  fontsize=9, color=INK_MUTED)
    ax.set_title("Are titles more consistent in skills than random groups?", fontsize=11, color="#0b0b0b")
    _style_axes(ax)
    ax.tick_params(axis="y", colors=INK_MUTED)
    ax.legend(fontsize=8, frameon=False, labelcolor=INK_MUTED, loc="upper center",
              bbox_to_anchor=(0.5, -0.12 - 0.6 / max(len(d), 1)), ncol=3)
    fig.tight_layout()
    return _save(fig, path)


def plot_title_dendrogram(profile_matrix, path):
    """Average-linkage tree of titles by skill profile (cosine distance)."""
    from scipy.cluster.hierarchy import dendrogram, linkage
    if len(profile_matrix) < 2:
        return None
    Z = linkage(profile_matrix.values, method="average", metric="cosine")
    fig, ax = plt.subplots(figsize=(8, 0.35 * len(profile_matrix) + 1.4))
    fig.patch.set_facecolor("#fcfcfb")
    dendrogram(Z, labels=[_short(t, 34) for t in profile_matrix.index], orientation="right",
               ax=ax, color_threshold=0, above_threshold_color=COLORS[0], leaf_font_size=8)
    ax.set_xlabel("cosine distance between skill profiles", fontsize=9, color=INK_MUTED)
    ax.set_title("Which titles are close in skills", fontsize=11, color="#0b0b0b")
    _style_axes(ax)
    ax.grid(axis="y", visible=False)
    fig.tight_layout()
    return _save(fig, path)


def _title_matrix(similarity):
    names = sorted(set(similarity["title_a"]) | set(similarity["title_b"]))
    S = pd.DataFrame(1.0, index=names, columns=names)
    for a, b, c in similarity[["title_a", "title_b", "cosine"]].itertuples(index=False):
        S.loc[a, b] = S.loc[b, a] = c
    return S


def plot_title_similarity(similarity, path):
    """Cosine matrix between titles (sequential 0-1 scale)."""
    if similarity.empty:
        return None
    S = _title_matrix(similarity)
    fig, ax = plt.subplots(figsize=(0.45 * len(S) + 3, 0.45 * len(S) + 2.2))
    fig.patch.set_facecolor("#fcfcfb")
    img = ax.imshow(S.values, cmap=SEQUENTIAL, vmin=0, vmax=1)
    labels = [_short(t, 22) for t in S.index]
    ax.set_xticks(range(len(S)), labels, rotation=60, ha="right", fontsize=7)
    ax.set_yticks(range(len(S)), labels, fontsize=7)
    ax.tick_params(colors=INK_MUTED, length=0)
    for side in ax.spines.values():
        side.set_visible(False)
    if len(S) <= 15:
        for i in range(len(S)):
            for j in range(len(S)):
                if i != j:
                    v = S.values[i, j]
                    ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=6,
                            color="white" if v > 0.6 else "#0b0b0b")
    bar = fig.colorbar(img, ax=ax, shrink=0.7)
    bar.set_label("skill-profile cosine", fontsize=8, color=INK_MUTED)
    bar.ax.tick_params(labelsize=7, colors=INK_LIGHT)
    ax.set_title("Similarity between titles", fontsize=11, color="#0b0b0b")
    fig.tight_layout()
    return _save(fig, path)


def plot_title_profiles(profile_matrix, path, top=15):
    """Title x skill: share of the title's postings asking for the skill."""
    if profile_matrix.empty:
        return None
    cols = profile_matrix.mean().sort_values(ascending=False).head(top).index
    P = profile_matrix[cols]
    fig, ax = plt.subplots(figsize=(0.5 * len(cols) + 3.5, 0.4 * len(P) + 2.2))
    fig.patch.set_facecolor("#fcfcfb")
    img = ax.imshow(P.values, cmap=SEQUENTIAL, vmin=0, vmax=1, aspect="auto")
    ax.set_xticks(range(len(cols)), [_short(s, 16) for s in cols], rotation=60, ha="right", fontsize=7)
    ax.set_yticks(range(len(P)), [_short(t, 30) for t in P.index], fontsize=7)
    ax.tick_params(colors=INK_MUTED, length=0)
    for side in ax.spines.values():
        side.set_visible(False)
    bar = fig.colorbar(img, ax=ax, shrink=0.7)
    bar.set_label("share of the title's postings asking for the skill", fontsize=8, color=INK_MUTED)
    bar.ax.tick_params(labelsize=7, colors=INK_LIGHT)
    ax.set_title("Skill profile of each title", fontsize=11, color="#0b0b0b")
    fig.tight_layout()
    return _save(fig, path)


def plot_cluster_by_title(crosstab, path, max_titles=25):
    """Cluster x title heatmap: how each title's postings spread over the clusters."""
    if crosstab.empty:
        return None
    ct = crosstab.loc[crosstab.sum(axis=1).sort_values(ascending=False).index[:max_titles]]
    share = ct.div(ct.sum(axis=1), axis=0)
    fig, ax = plt.subplots(figsize=(0.6 * ct.shape[1] + 4, 0.32 * len(ct) + 1.8))
    fig.patch.set_facecolor("#fcfcfb")
    img = ax.imshow(share.values, cmap=SEQUENTIAL, vmin=0, vmax=1, aspect="auto")
    ax.set_xticks(range(ct.shape[1]), [f"Cluster {c}" for c in ct.columns], fontsize=8)
    ax.set_yticks(range(len(ct)), [f"{_short(t, 30)}  (n={int(n)})" for t, n in ct.sum(axis=1).items()],
                  fontsize=7)
    ax.tick_params(colors=INK_MUTED, length=0)
    for side in ax.spines.values():
        side.set_visible(False)
    bar = fig.colorbar(img, ax=ax, shrink=0.7)
    bar.set_label("share of the title's postings in the cluster", fontsize=8, color=INK_MUTED)
    bar.ax.tick_params(labelsize=7, colors=INK_LIGHT)
    ax.set_title("Which clusters each title falls into", fontsize=11, color="#0b0b0b")
    fig.tight_layout()
    return _save(fig, path)
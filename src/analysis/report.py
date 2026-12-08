"""Run the skill (RQ2), title (RQ3) and clustering (RQ4) analyses and write tables/figures.

Pipeline entry point: `src.analysis.report:run`. A step that does not meet its minimum
sample size is `skipped` with a reason and writes no result tables.
"""
from pathlib import Path

import pandas as pd

from . import config, loaders, plots, quality, rq2, rq3, rq4


def _write(table, out_dir, name, written, log):
    path = Path(out_dir) / f"{name}.csv"
    table.to_csv(path, index=False, encoding="utf-8-sig")
    written.append(path.name)
    log(f"  {path}   ({len(table)} rows)")


def _plot(fn, out_dir, name, files, log, *args):
    """Draw one figure; plot functions return None when there is not enough data."""
    path = fn(*args, Path(out_dir) / name)
    if path:
        files.append(name)
        log(f"  {path}")


def write_analysis(M, titles, out_dir, log=print, stability_iterations=config.STABILITY_ITERATIONS):
    """M: job x skill matrix (job_id index, skill-name columns)."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    status = {}

    # ------------------------------------------------------------- RQ2
    log("RQ2: skill demand and structure")
    r2 = rq2.run_rq2(M)
    files = []
    _write(r2["skill_frequency"], out, "rq2_skill_frequency", files, log)
    _write(pd.DataFrame([r2["skills_per_posting"]]), out, "rq2_skills_per_posting", files, log)
    if not r2["pairs"].empty:
        _write(r2["pairs"], out, "rq2_skill_pairs", files, log)
        _write(pd.DataFrame(sorted(r2["communities"].items(), key=lambda kv: (kv[1], kv[0])),
                            columns=["skill", "community"]), out, "rq2_skill_communities", files, log)
        _write(r2["top_pairs"], out, "rq2_top_pairs_by_metric", files, log)
        _plot(plots.plot_association_heatmap, out, "rq2_association_heatmap.png", files, log, M, r2["pairs"])
        _plot(plots.plot_skill_network, out, "rq2_cooccurrence_network.png", files, log,
              M, r2["pairs"], r2["communities"])
    else:
        log(f"  no pair reaches {config.MIN_COOCCURRENCE} co-occurrences; skipping pairs and communities")
    _write(r2["negative_pairs"], out, "rq2_negative_pairs", files, log)
    _plot(plots.plot_top_skills, out, "rq2_top_skills.png", files, log, r2["skill_frequency"])
    status["RQ2"] = {"status": "completed", "artifacts": files}

    # ------------------------------------------------------------- RQ3
    log("\nRQ3: title consistency")
    r3 = rq3.run_rq3(M, titles)
    if r3["status"] != "ok":
        log(f"  SKIPPED: {r3['status']}")
        status["RQ3"] = {"status": "skipped", "reason": f"RQ3: {r3['status']}", "artifacts": []}
    else:
        files = []
        _write(r3["dispersion"], out, "rq3_title_dispersion", files, log)
        _write(r3["title_similarity"], out, "rq3_title_similarity", files, log)
        _write(r3["notable"], out, "rq3_notable_pairs", files, log)
        _write(r3["profiles"], out, "rq3_title_profiles", files, log)
        _write(r3["flagged"], out, "rq3_flagged_pairs", files, log)
        _plot(plots.plot_dispersion, out, "rq3_dispersion_vs_baseline.png", files, log, r3["dispersion"])
        _plot(plots.plot_title_dendrogram, out, "rq3_title_dendrogram.png", files, log, r3["profile_matrix"])
        _plot(plots.plot_title_similarity, out, "rq3_title_similarity.png", files, log, r3["title_similarity"])
        _plot(plots.plot_title_profiles, out, "rq3_title_profiles.png", files, log, r3["profile_matrix"])
        if r3.get("skipped_titles") is not None and len(r3["skipped_titles"]):
            _write(r3["skipped_titles"], out, "rq3_skipped_titles", files, log)
        status["RQ3"] = {"status": "completed", "artifacts": files}

    # ------------------------------------------------------------- RQ4
    log("\nRQ4: clustering")
    r4 = rq4.run_rq4(M, titles=titles, stability_iterations=stability_iterations)
    log(f"  {r4['message']}")
    if r4["status"] == "skipped":
        status["RQ4"] = {"status": "skipped", "reason": r4["message"], "artifacts": []}
    else:
        files = []
        log(f"  chosen k = {r4['chosen_k']}")
        _write(r4["sweep"], out, "rq4_k_sweep", files, log)
        _write(r4["profiles"], out, "rq4_cluster_profiles", files, log)
        _write(pd.concat([r4["labels"], r4["hierarchical_labels"]], axis=1).reset_index(),
               out, "rq4_cluster_assignment", files, log)
        _write(r4["examples"], out, "rq4_cluster_examples", files, log)
        _write(r4["method_comparison"], out, "rq4_method_comparison", files, log)
        _write(pd.DataFrame([r4["method_agreement"]]), out, "rq4_method_agreement", files, log)
        _write(r4["pca"], out, "rq4_pca_coordinates", files, log)
        _write(r4["shuffled"], out, "rq4_shuffled_baseline", files, log)
        _write(pd.DataFrame([r4["vs_shuffled"]]), out, "rq4_vs_shuffled", files, log)
        if "unblinded" in r4:
            _write(r4["profiles"].merge(r4["unblinded"], on="cluster"), out, "rq4_clusters_with_titles", files, log)
            _write(pd.DataFrame([r4["agreement"]]), out, "rq4_agreement", files, log)
            _write(r4["crosstab"].reset_index(), out, "rq4_cluster_title_crosstab", files, log)
            _plot(plots.plot_cluster_by_title, out, "rq4_cluster_title_heatmap.png", files, log, r4["crosstab"])
        log(f"  {plots.plot_pca(r4, titles, out / 'rq4_pca.png')}")
        log(f"  {plots.plot_k_sweep(r4['sweep'], r4['chosen_k'], out / 'rq4_sweep_k.png')}")
        files += ["rq4_pca.png", "rq4_sweep_k.png"]
        status["RQ4"] = {"status": "completed", "artifacts": files}

    return status


def load_titles(clean_path):
    """normalized_job_title of valid postings (relevance=true, duplicate=false)."""
    ok = quality.valid_records(_read_table(clean_path))
    return ok.set_index("job_id")["normalized_job_title"]


def _read_table(path):
    return pd.read_parquet(path) if str(path).endswith(".parquet") else pd.read_json(path, lines=True)


def run_quality_checks(clean_path, skills_path, out_dir, log=print):
    """Run the 8 quality checks, write quality_checks.csv, return the failures."""
    checks = quality.run_checks(_read_table(clean_path), _read_table(skills_path))
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    _write(checks, out_dir, "quality_checks", [], log)
    return quality.failed(checks)


ROOT = Path(__file__).resolve().parents[2]


def restrict_to_analysis_set(M, titles, analysis_set, out_dir):
    """Keep only the analysis set written by `python -m src.tasks` (passed the keyword rule
    and has a Data/AI role, human or model label).

    Relative paths are from the repo root. Writes analysis_set_used.json (hash, counts).
    """
    import hashlib
    import json
    p = Path(analysis_set)
    p = p if p.is_absolute() else ROOT / p
    if not p.is_file():
        raise FileNotFoundError(f"Analysis set {p} not found; run python -m src.tasks first.")
    ids = set(pd.read_csv(p, dtype=str)["job_id"])
    M2 = M.loc[M.index.isin(ids)]
    t2 = titles.loc[titles.index.isin(ids)]
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    (Path(out_dir) / "analysis_set_used.json").write_text(json.dumps({
        "path": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
        "jobs_in_set": len(ids), "jobs_in_matrix_before": int(len(M)), "jobs_used": int(len(M2)),
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return M2, t2


def run(context):
    """Pipeline entry point (`analysis` stage).

    Quality checks run first; any failure skips all steps unless the option
    `enforce_quality_checks` is false (only for test runs on sample data).
    """
    paths = context.paths
    options = dict(context.options)
    errors = run_quality_checks(paths["clean"], paths["skills"], paths["analysis"], log=lambda *_: None)
    if errors and options.get("enforce_quality_checks", True):
        reason = "quality checks failed (quality_checks.csv): " + "; ".join(errors)
        return {rq: {"status": "skipped", "reason": reason, "artifacts": []} for rq in ("RQ2", "RQ3", "RQ4")}
    M = loaders.load_skill_matrix(paths["matrix"], taxonomy_path=paths["taxonomy"])
    titles = load_titles(paths["clean"])
    if options.get("analysis_set"):
        M, titles = restrict_to_analysis_set(M, titles, options["analysis_set"], paths["analysis"])
    return write_analysis(
        M, titles, paths["analysis"], log=lambda *_: None,
        stability_iterations=options.get("stability_iterations", config.STABILITY_ITERATIONS),
    )

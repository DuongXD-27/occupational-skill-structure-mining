"""Run tasks 1-3 on the cleaned, skill-tagged data and build the app bundle.

    python -m src.tasks --config config/pipeline.json
    python -m src.tasks --config config/pipeline.json --iterations 1000   # quick run

Inputs: clean table, skills and taxonomy (paths from the pipeline config), human role labels
(data/labels/role_labels.csv), labelling sample with strata weights (data/labels/role_sample.csv)
and gold requirement levels (data/evaluation/gold_levels.csv).
Outputs go to reports/tasks/ (task1/, task2/, task3/, analysis_set.csv, summary.json, app_bundle.pkl).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import pickle
import time
from pathlib import Path

import pandas as pd

from . import core_skills, recommend, requirement_level, role_classifier
from .common import BOOTSTRAP_ITERATIONS, DATA_ROLES, ROLE_NAMES, ROLES, ROOT, load_human_labels, load_task_data, write_json

BUNDLE_VERSION = 1


def _paths(config: Path) -> dict:
    cfg = json.loads(config.read_text(encoding="utf-8"))
    base = config.parent
    return {k: (base / v).resolve() for k, v in cfg["paths"].items()}


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).exists() else ""


def run(
    config: Path = ROOT / "config/pipeline.json",
    labels_path: Path = ROOT / "data/labels/role_labels.csv",
    gold_path: Path = ROOT / "data/evaluation/gold_jobs.reviewed.jsonl",
    gold_levels_path: Path = ROOT / "data/evaluation/gold_levels.csv",
    out: Path = ROOT / "reports/tasks",
    iterations: int = BOOTSTRAP_ITERATIONS,
    stability_iterations: int = core_skills.STABILITY_ITERATIONS,
    log=print,
    sample_path: Path = ROOT / "data/labels/role_sample.csv",
) -> dict:
    t0 = time.time()
    p = _paths(Path(config))
    out = Path(out)
    (out / "task1").mkdir(parents=True, exist_ok=True)
    (out / "task2").mkdir(parents=True, exist_ok=True)
    (out / "task3").mkdir(parents=True, exist_ok=True)

    data = load_task_data(p["clean"], p["skills"], p["taxonomy"], cache_path=out / "cache/excluded_skills.parquet")
    human = load_human_labels(labels_path)
    basis = "human" if len(human) else "weak"
    log(f"[tasks] {len(data.jobs)} postings ({int(data.jobs['valid'].sum())} valid); human labels: {len(human)}; basis: {basis}")

    # ---------------- task 1: role identification
    t1 = role_classifier.evaluate(data, human if len(human) else None, iterations=iterations)
    t1.scores.to_csv(out / "task1/scores.csv", index=False)
    t1.per_class.to_csv(out / "task1/per_class.csv", index=False)
    t1.predictions.to_csv(out / "task1/test_predictions.csv", index=False)
    for name, m in t1.confusions.items():
        m.to_csv(out / f"task1/confusion_{name.replace('@', '_')}.csv")
    k = max(2, t1.predictions["true"].nunique())
    role_classifier.nmf_topics(data, k).to_csv(out / "task1/nmf_topics.csv", index=False)
    final_method = role_classifier.best_supervised(t1.scores)
    model = role_classifier.fit_final_model(data, human if len(human) else None, final_method)
    roles_all = role_classifier.assign_roles(data, model, human if len(human) else None)
    roles_all.to_csv(out / "task1/job_roles.csv", index=False)
    # stage-2 filter: analysis set for the market analysis and tasks 2-3
    roles_all.loc[roles_all["analysis_set"], ["job_id", "role", "role_source"]].to_csv(
        out / "analysis_set.csv", index=False)
    cv, filt = None, None
    if len(human):
        cv, oof = role_classifier.cross_validate(data, human, iterations=iterations)
        cv.to_csv(out / "task1/cv_scores.csv", index=False)
        oof.to_csv(out / "task1/cv_predictions.csv", index=False)
        if Path(sample_path).exists():
            filt = role_classifier.filter_evaluation(pd.read_csv(sample_path, dtype={"job_id": str}), human, oof,
                                                     final_method)
            write_json(filt, out / "task1/filter_evaluation.json")
    best1 = t1.scores[t1.scores["method"] != "title_rule"].iloc[0].to_dict() if len(t1.scores) > 1 else {}
    log(f"[tasks] task 1: best {best1.get('method')} macro-F1 {best1.get('macro_f1', float('nan')):.3f}; "
        f"title baseline {t1.scores.set_index('method').loc['title_rule', 'macro_f1']:.3f}")

    # ---------------- task 2A: requirement level
    if not Path(gold_levels_path).exists() and Path(gold_path).exists():
        requirement_level.draft_gold_levels(gold_path, gold_levels_path)
        log(f"[tasks] wrote {gold_levels_path}: fill in the level column and rerun")
    gl = requirement_level.load_gold_levels(gold_levels_path)
    t2a = requirement_level.evaluate(gl, iterations=min(iterations, 2000))
    level_method = t2a.get("best_method", "section_keyword")
    clf = requirement_level.fit_sentence_classifier(gl) if level_method == "sentence_clf" else None
    valid = data.valid
    mentions = requirement_level.job_mentions(valid)
    mentions["level"] = requirement_level.apply_levels(mentions, level_method, clf)
    mentions.to_parquet(out / "task2/mentions.parquet", index=False)
    levels = requirement_level.job_skill_levels(mentions, mentions["level"])
    levels.to_parquet(out / "task2/job_skill_levels.parquet", index=False)
    t2a["applied_method"] = level_method
    t2a["level_counts"] = levels["level"].value_counts().to_dict()
    write_json(t2a, out / "task2/requirement_level.json")

    # ---------------- task 2B: role skill profiles
    vroles = roles_all[roles_all["valid"]][["job_id", "role", "role_source"]]
    table, sizes = core_skills.role_skill_table(levels, vroles, iterations=stability_iterations)
    table.to_csv(out / "task2/role_skills.csv", index=False)
    sizes.to_csv(out / "task2/role_sizes.csv", index=False)
    t2b = core_skills.summary(table)
    write_json({"thresholds": {"core_min_required": core_skills.CORE_MIN_REQUIRED,
                               "nice_min_present": core_skills.NICE_MIN_PRESENT,
                               "distinctive_min_lift": core_skills.DISTINCTIVE_MIN_LIFT,
                               "min_role_jobs": core_skills.MIN_ROLE_JOBS,
                               "stability_min": core_skills.STABILITY_MIN,
                               "stability_iterations": stability_iterations},
                "role_sizes": sizes.to_dict("records"), "roles": t2b}, out / "task2/core_skills.json")

    # ---------------- task 3: matching and recommendation
    core = {r: v["core"] for r, v in t2b.items()}
    public = recommend.load_public_list()
    split = dict(zip(data.jobs["job_id"], data.jobs["split"]))
    t3 = recommend.evaluate(levels, vroles, split, core, public, iterations=iterations)
    write_json(t3, out / "task3/recommendation.json")

    # ---------------- app bundle (fitted on all valid postings)
    profiles = recommend.RoleProfiles.from_levels(levels, vroles, core)
    sets = levels.groupby("job_id")["skill"].apply(list)
    ids = [j for j in vroles["job_id"] if j in sets.index]
    role_of = dict(zip(vroles["job_id"], vroles["role"]))
    rec = recommend.Recommender([sets[j] for j in ids], [role_of[j] for j in ids], profiles, public)
    # {role: {title: count}} built directly; groupby().apply(value_counts).to_dict() gives tuple keys
    title_of = dict(zip(data.jobs["job_id"], data.jobs["normalized_title"]))
    vt = roles_all[roles_all["valid"]].assign(t=lambda d: d["job_id"].map(title_of).fillna("").astype(str).str.strip())
    titles = {str(r): {str(k): int(v) for k, v in g.loc[g["t"] != "", "t"].value_counts().head(12).items()}
              for r, g in vt.groupby("role")}
    sources = data.valid.merge(vroles, on="job_id").groupby(["role", "source"]).size().unstack(fill_value=0)

    acceptance = {
        "task1_better_than_title": t1.scores.loc[t1.scores["better_than_title"] == True, "method"].tolist(),
        "task2_roles_with_stable_core": [r for r, v in t2b.items() if v["core"]],
        "task3_better_than_popularity": [m for m, v in t3["methods"].items() if v.get("better_than_popularity")],
    }
    bundle = {
        "version": BUNDLE_VERSION,
        "built_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "basis": basis,
        "roles": ROLES, "data_roles": DATA_ROLES, "role_names": ROLE_NAMES,
        "role_model": model,
        "level_method": level_method, "level_classifier": clf,
        "taxonomy_path": str(p["taxonomy"]),
        "profiles": profiles,
        "recommender": rec,
        "role_skills": table,
        "core_summary": t2b,
        "role_sizes": sizes,
        "titles": titles,
        "sources": sources.to_dict("index"),
        "acceptance": acceptance,
        "task1_scores": t1.scores,
        "task3": t3,
        "n_valid": int(data.jobs["valid"].sum()),
        "inputs": {"clean_sha256": _sha(p["clean"]), "labels_sha256": _sha(labels_path),
                   "taxonomy_sha256": _sha(p["taxonomy"])},
    }
    with (out / "app_bundle.pkl").open("wb") as f:
        pickle.dump(bundle, f)

    summary = {
        "built_at": bundle["built_at"], "basis": basis, "n_jobs": len(data.jobs), "n_valid": bundle["n_valid"],
        "n_human_labels": len(human), "notes": t1.notes,
        "task1": {"best": best1, "ari": t1.ari, "role_distribution_valid": vroles["role"].value_counts().to_dict(),
                  "final_method": final_method, "analysis_set_n": int(roles_all["analysis_set"].sum()),
                  "cv": None if cv is None else cv[["method", "n", "macro_f1", "ci_low", "ci_high", "diff_vs_title",
                                                     "diff_ci_low", "diff_ci_high"]].to_dict("records"),
                  "filter": filt,
                  "final_model_trained_on": model.trained_on},
        "task2a": {k: v for k, v in t2a.items() if k != "methods"} | {"methods": {m: {"macro_f1": v["macro_f1"], "ci": v["macro_f1_ci"]} for m, v in t2a.get("methods", {}).items()}},
        "task2b": {r: {k: v[k] for k in ("n_jobs", "core", "distinctive")} for r, v in t2b.items()},
        "task3": {m: {"recall_at_5": v["recall_at_k"], "ci": v["ci"]} for m, v in t3["methods"].items()} | {"n_cases": t3["n_cases"]},
        "acceptance": acceptance,
        "inputs": bundle["inputs"],
        "seconds": round(time.time() - t0, 1),
    }
    write_json(summary, out / "summary.json")
    log(f"[tasks] done in {summary['seconds']} s; results in {out}")
    return summary


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Run tasks 1-3")
    ap.add_argument("--config", default=str(ROOT / "config/pipeline.json"))
    ap.add_argument("--labels", default=str(ROOT / "data/labels/role_labels.csv"))
    ap.add_argument("--sample", default=str(ROOT / "data/labels/role_sample.csv"), help="labelling sample (strata, weights)")
    ap.add_argument("--gold", default=str(ROOT / "data/evaluation/gold_jobs.reviewed.jsonl"))
    ap.add_argument("--gold-levels", default=str(ROOT / "data/evaluation/gold_levels.csv"))
    ap.add_argument("--out", default=str(ROOT / "reports/tasks"))
    ap.add_argument("--iterations", type=int, default=BOOTSTRAP_ITERATIONS, help="bootstrap resamples for confidence intervals")
    ap.add_argument("--stability-iterations", type=int, default=core_skills.STABILITY_ITERATIONS)
    a = ap.parse_args(argv)
    run(Path(a.config), Path(a.labels), Path(a.gold), Path(a.gold_levels), Path(a.out),
        a.iterations, a.stability_iterations, sample_path=Path(a.sample))


if __name__ == "__main__":
    main()

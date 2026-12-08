"""Tasks 1-3 and the app on small synthetic data (no real data needed)."""
import json

import numpy as np
import pandas as pd
import pytest

from src.tasks import common, core_skills, recommend, requirement_level as rl, role_classifier
from src.tasks.common import TaskData, skill_matrix, split_of, title_rule_role

# ---------------------------------------------------------------- synthetic data

PROFILES = {
    "DA": (["SQL", "Power BI", "Tableau", "Microsoft Excel", "Data Visualization"],
           "Build dashboards and reports in Power BI and Tableau, analyse KPI with SQL and Excel for business teams."),
    "DE": (["SQL", "Apache Spark", "Apache Airflow", "ETL", "Data Warehouse"],
           "Design ETL pipelines with Apache Spark and Airflow, maintain the data warehouse and data lake."),
    "DS": (["Python", "Statistics", "Machine Learning", "A/B Testing", "SQL"],
           "Build statistical and predictive models, run A/B testing experiments, forecast demand with Python."),
    "MLE": (["Python", "PyTorch", "Docker", "Kubernetes", "Machine Learning"],
            "Train and deploy deep learning models with PyTorch, serve them with Docker and Kubernetes in production."),
    "AIE": (["Python", "Large Language Models", "Retrieval-Augmented Generation", "LangChain", "FastAPI"],
            "Build LLM applications with RAG and LangChain, integrate the OpenAI API behind a FastAPI service."),
    "OTHER": (["Java", "Spring Boot", "React", "Docker"],
              "Develop web applications with Java Spring Boot and React for our e-commerce platform."),
}
TITLES = {"DA": "Data Analyst", "DE": "Data Engineer", "DS": "Data Scientist", "MLE": "Machine Learning Engineer",
          "AIE": "AI Engineer (LLM)", "OTHER": "Java Developer"}


def synthetic(n_per_role=30, seed=0, misleading_titles=0.2):
    rng = np.random.default_rng(seed)
    rows, skills, truth = [], [], []
    roles = list(PROFILES)
    for role in roles:
        base, text = PROFILES[role]
        for i in range(n_per_role):
            keep = [s for s in base if rng.random() < 0.85] or base[:1]
            noise = [s for s in ("Git", "Communication", "English") if rng.random() < 0.3]
            title = TITLES[role]
            if rng.random() < misleading_titles:                # misleading title
                title = TITLES[roles[(roles.index(role) + 1) % len(roles)]]
            jid = f"{role.lower()}{i:03d}"
            rows.append({"job_id": jid, "source": ["ITviec", "TopCV"][i % 2], "title": title, "normalized_title": title,
                         "description": text, "requirements": "Requirements:\n- " + "\n- ".join(keep),
                         "valid": role != "OTHER"})
            skills.append(sorted(set(keep + noise)))
            truth.append(role)
    jobs = pd.DataFrame(rows)
    jobs["text"] = jobs["description"] + "\n" + jobs["requirements"]
    jobs["weak_role"] = jobs["title"].map(title_rule_role)
    jobs["split"] = jobs["job_id"].map(split_of)
    jobs["skills"] = skills
    data = TaskData(jobs=jobs, M=skill_matrix(jobs["job_id"], skills))
    human = pd.DataFrame({"job_id": jobs["job_id"], "role": truth, "unsure": False})
    return data, human


# ---------------------------------------------------------------- chung

@pytest.mark.parametrize("title,role", [
    ("Senior Data Analyst (SQL, Power BI)", "DA"), ("Chuyên viên phân tích dữ liệu", "DA"),
    ("Data Engineer (Spark)", "DE"), ("Kỹ sư dữ liệu", "DE"), ("Data Scientist - Machine Learning", "DS"),
    ("CVCC Kiểm định Mô hình Rủi ro", "DS"), ("Machine Learning Engineer", "MLE"), ("AI/ML Engineer", "MLE"),
    ("AI Engineer (LLM, RAG)", "AIE"), ("Kỹ sư AI", "AIE"), ("Java Developer", "OTHER"), ("Nhân viên kinh doanh", "OTHER"),
])
def test_title_rule(title, role):
    assert title_rule_role(title) == role


def test_split_is_deterministic_and_close_to_share():
    ids = [f"job{i}" for i in range(4000)]
    s = [split_of(j) for j in ids]
    assert s == [split_of(j) for j in ids]
    assert 0.27 < s.count("test") / len(s) < 0.33


def test_macro_f1_and_bootstrap():
    t = ["DA", "DA", "DE", "DE"]
    assert common.macro_f1(t, t) == 1.0
    assert common.macro_f1(t, ["DA", "DA", "DA", "DA"]) == pytest.approx((2 / 3 + 0) / 2)
    s = common.score_predictions(t * 10, t * 10, iterations=200)
    assert s["macro_f1"] == 1.0 and s["macro_f1_ci"] == [1.0, 1.0]
    d = common.paired_difference_ci(t * 10, t * 10, ["DA"] * 40, iterations=200)
    assert d["better"] and d["diff"] > 0


def test_legacy_ba_label_becomes_other(tmp_path):
    p = tmp_path / "role_labels.csv"
    pd.DataFrame({"job_id": ["a", "b", "c"], "primary": ["BA", "DA", ""], "status": ["single", "agreed", "conflict"],
                  "unsure": ["False", "True", "False"]}).to_csv(p, index=False)
    h = common.load_human_labels(p)
    assert dict(zip(h["job_id"], h["role"])) == {"a": "OTHER", "b": "DA"}


# ---------------------------------------------------------------- task 1

def test_task1_with_human_labels_beats_majority_and_title():
    data, human = synthetic()
    r = role_classifier.evaluate(data, human, iterations=200)
    s = r.scores.set_index("method")
    assert r.basis == "human"
    assert s.loc["skills_logreg@human", "macro_f1"] > s.loc["majority", "macro_f1"]
    assert s.loc["text_tfidf_logreg@human", "macro_f1"] > s.loc["title_rule", "macro_f1"]
    assert {"kmeans_cosine", "hierarchical_jaccard", "nmf_topics"} <= set(s.index)
    assert set(r.predictions["job_id"]) == set(data.jobs.loc[data.jobs["split"] == "test", "job_id"])


def test_task1_without_labels_runs_on_weak_labels():
    data, _ = synthetic(n_per_role=12)
    r = role_classifier.evaluate(data, None, iterations=50)
    assert r.basis == "weak" and r.notes
    assert r.scores.set_index("method").loc["title_rule", "macro_f1"] == 1.0


def test_final_model_and_role_assignment(tmp_path):
    data, human = synthetic(n_per_role=15)
    m = role_classifier.fit_final_model(data, human.iloc[::2], "skills_logreg")
    assert m.trained_on == "human" and m.features == "skills"
    m.save(tmp_path / "m.pkl")
    m2 = role_classifier.RoleModel.load(tmp_path / "m.pkl")
    a = role_classifier.assign_roles(data, m2, human.iloc[::2])
    hs = a[a["role_source"] == "human"]
    assert (hs["role"].values == human.set_index("job_id").loc[hs["job_id"], "role"].values).all()
    assert (a["analysis_set"] == (a["valid"] & (a["role"] != "OTHER"))).all()
    p = m2.predict_proba([PROFILES["DE"][1]], [PROFILES["DE"][0]]).iloc[0]
    assert p.idxmax() == "DE"
    t = role_classifier.fit_final_model(data, None, "text_tfidf_logreg")
    assert t.trained_on == "weak" and t.predict_proba([PROFILES["DA"][1]], [[]]).iloc[0].idxmax() == "DA"


def test_best_supervised_picks_human_trained_method():
    scores = pd.DataFrame([
        {"method": "skills_rf@weak", "family": "supervised", "trained_on": "weak", "macro_f1": 0.9},
        {"method": "text_tfidf_logreg@human", "family": "supervised", "trained_on": "human", "macro_f1": 0.7},
        {"method": "skills_logreg@human", "family": "supervised", "trained_on": "human", "macro_f1": 0.6},
        {"method": "title_rule", "family": "baseline", "trained_on": "none", "macro_f1": 0.95}])
    assert role_classifier.best_supervised(scores) == "text_tfidf_logreg"
    assert role_classifier.best_supervised(scores.iloc[[0, 3]]) == "skills_logreg"


def test_cross_validation_predicts_every_labeled_job_once():
    data, human = synthetic(n_per_role=12)
    cv, oof = role_classifier.cross_validate(data, human, iterations=100)
    assert len(oof) == len(human) and oof["job_id"].is_unique
    assert set(cv["method"]) == {"title_rule", "skills_logreg", "skills_rf", "text_tfidf_logreg"}
    s = cv.set_index("method")
    assert s.loc["skills_logreg", "n"] == len(human) and s.loc["skills_logreg", "macro_f1"] > 0.8


def test_filter_evaluation_two_stages():
    sample = pd.DataFrame({"job_id": list("abcdefgh"),
                           "stratum": ["kept"] * 6 + ["excluded"] * 2,
                           "source": ["S"] * 8, "weight": [1.0] * 6 + [10.0, 10.0]})
    human = pd.DataFrame({"job_id": list("abcdefgh"), "role": ["DA", "DE", "AIE", "OTHER", "OTHER", "DA", "OTHER", "DE"]})
    oof = pd.DataFrame({"job_id": list("abcdef"), "m": ["DA", "DE", "OTHER", "OTHER", "DA", "DA"]})
    f = role_classifier.filter_evaluation(sample, human, oof, "m")
    assert f["stage1"]["kept_precision"] == pytest.approx(4 / 6)
    assert f["stage1"]["excluded_data_rate"] == 0.5 and f["stage1"]["excluded_data_estimated_count"] == 10.0
    s2 = f["stage2"]
    assert s2["passed_n"] == 4 and s2["precision_after"] == pytest.approx(3 / 4)
    assert s2["data_ai_retained"] == pytest.approx(3 / 4) and s2["other_removed"] == pytest.approx(1 / 2)


# ---------------------------------------------------------------- task 2A

def test_levels_from_sections_and_keywords():
    doc = rl.make_document("j", "Data Engineer",
                           "About the team\nWe use Kafka and dbt every day.",
                           "Requirements:\n- Strong experience with Python and SQL\n- Docker\nNice to have:\n- Kubernetes\n"
                           "- Terraform is a plus")
    ms = rl.add_context(doc, rl.MentionFinder().find(doc))
    lv = {m["skill"]: rl.level_section_keyword(m) for m in ms}
    assert lv["Python"] == "required" and lv["SQL"] == "required" and lv["Docker"] == "required"
    assert lv["Kubernetes"] == "preferred" and lv["Terraform"] == "preferred"
    assert lv["Apache Kafka"] == "mentioned"
    assert {m["field"] for m in ms} <= {"description", "requirements"}


def test_vietnamese_headers_and_inline_cues():
    doc = rl.make_document("j", "", "", "Yêu cầu:\n- Thành thạo SQL\n- Biết Python là lợi thế\nƯu tiên:\n- Có kinh nghiệm Airflow")
    lv = {m["skill"]: rl.level_section_keyword(m) for m in rl.add_context(doc, rl.MentionFinder().find(doc))}
    assert lv == {"SQL": "required", "Python": "preferred", "Apache Airflow": "preferred"}


def test_mentions_keep_every_occurrence_and_strongest_level_wins():
    jobs = pd.DataFrame([{"job_id": "j", "title": "x", "description": "We use Python.",
                          "requirements": "Requirements:\n- Python"}])
    m = rl.job_mentions(jobs)
    assert (m["skill"] == "Python").sum() == 2
    lv = rl.job_skill_levels(m, rl.apply_levels(m, "section_keyword"))
    assert lv.set_index("skill").loc["Python", "level"] == "required"


def test_gold_levels_draft_roundtrip_and_evaluation(tmp_path):
    gold = tmp_path / "gold.jsonl"
    recs = []
    for i in range(12):
        title, d, q = "Data Engineer", "We use Kafka.", "Requirements:\n- SQL\nNice to have:\n- Docker"
        text = f"{title}\n{d}\n{q}"
        anns = [{"canonical_name": s, "start": text.index(e), "end": text.index(e) + len(e), "evidence": e}
                for s, e in (("Apache Kafka", "Kafka"), ("SQL", "SQL"), ("Docker", "Docker"))]
        recs.append({"job_id": f"g{i}", "raw_job_title": title, "job_description": d, "job_requirements": q,
                     "text": text, "annotations": anns})
    gold.write_text("\n".join(json.dumps(r) for r in recs), encoding="utf-8")
    out = tmp_path / "levels.csv"
    df = rl.draft_gold_levels(gold, out)
    assert len(df) == 36 and set(df["draft_level"]) == {"mentioned", "required", "preferred"}
    assert rl.evaluate(rl.load_gold_levels(out))["status"] == "no_gold_levels"
    filled = pd.read_csv(out, dtype=str).fillna("")
    filled["level"] = filled["draft_level"]
    filled.loc[0, "note"] = "checked"
    filled.to_csv(out, index=False)
    again = rl.draft_gold_levels(gold, out)               # rerun keeps what reviewers filled in
    assert (again["level"] == again["draft_level"]).all() and again.loc[0, "note"] == "checked"
    ev = rl.evaluate(rl.load_gold_levels(out), iterations=100)
    assert ev["status"] == "ok" and ev["methods"]["section_keyword"]["macro_f1"] == 1.0


# ---------------------------------------------------------------- task 2B

def _levels_roles(n=40):
    rows, roles = [], []
    for r, (sk, _) in PROFILES.items():
        for i in range(n):
            j = f"{r}{i}"
            roles.append({"job_id": j, "role": r})
            for k, s in enumerate(sk):
                lv = "required" if k < 2 else ("preferred" if k == 4 else ("required" if i % 3 else "mentioned"))
                rows.append({"job_id": j, "skill": s, "level": lv})
    return pd.DataFrame(rows), pd.DataFrame(roles)


def test_core_nice_distinctive_and_stability():
    levels, roles = _levels_roles()
    t, sizes = core_skills.role_skill_table(levels, roles, iterations=100)
    s = core_skills.summary(t)
    assert set(s) == set(common.DATA_ROLES)                       # OTHER is not profiled
    assert s["DE"]["core"][:2] == ["Apache Spark", "SQL"] or set(s["DE"]["core"][:2]) == {"SQL", "Apache Spark"}
    assert "Data Warehouse" in s["DE"]["nice_to_have"]
    assert "Apache Airflow" in s["DE"]["distinctive"] and "Data Warehouse" not in s["DE"]["core"]
    # SQL is required in every DE posting but 1/4 elsewhere: lift 4, so distinctive
    row = t[(t["role"] == "DE") & (t["skill"] == "SQL")].iloc[0]
    assert row["lift"] == pytest.approx(4.0) and row["core_stability"] == 1.0
    assert sizes.set_index("role").loc["DA", "analysed"]


def test_small_role_is_not_analysed():
    levels, roles = _levels_roles()
    ds = roles["role"] == "DS"
    roles = roles[~ds | roles["job_id"].isin(roles.loc[ds, "job_id"].head(10))]
    t, sizes = core_skills.role_skill_table(levels, roles, iterations=20)
    assert "DS" not in set(t["role"]) and not sizes.set_index("role").loc["DS", "analysed"]


# ---------------------------------------------------------------- task 3

def test_profiles_match_and_recommendation():
    levels, roles = _levels_roles()
    prof = recommend.RoleProfiles.from_levels(levels, roles, {"DE": ["SQL", "Apache Spark"]})
    m = prof.match(["SQL", "Apache Spark", "Apache Airflow"])
    assert m.iloc[0]["role"] == "DE" and m.iloc[0]["core_coverage"] == 1.0
    sets = levels.groupby("job_id")["skill"].apply(list)
    rr = dict(zip(roles["job_id"], roles["role"]))
    rec = recommend.Recommender([sets[j] for j in sets.index], [rr[j] for j in sets.index], prof)
    out = rec.recommend(["Apache Spark", "Apache Airflow"], "role_aware", 3)
    assert "ETL" in out and "Apache Spark" not in out


def test_masked_evaluation_beats_popularity():
    levels, roles = _levels_roles()
    split = {j: ("test" if i % 3 == 0 else "train") for i, j in enumerate(roles["job_id"])}
    cases = recommend.masked_cases(levels, list(roles["job_id"]))
    assert cases == recommend.masked_cases(levels, list(roles["job_id"]))
    assert all(len(m) == 2 and not set(m) & set(g) for _, g, m in cases)
    ev = recommend.evaluate(levels, roles, split, iterations=200)
    assert ev["methods"]["role_aware"]["recall_at_k"] > ev["methods"]["popularity"]["recall_at_k"]


# ---------------------------------------------------------------- full run and app

def test_end_to_end_run_and_app(tmp_path):
    data, human = synthetic(n_per_role=25)
    j = data.jobs
    clean = pd.DataFrame({
        "job_id": j["job_id"], "source": j["source"], "raw_job_title": j["title"], "normalized_job_title": j["title"],
        "job_description": j["description"], "job_requirements": j["requirements"],
        "relevance_flag": j["valid"], "duplicate_flag": False,
    })
    (tmp_path / "data").mkdir()
    clean.to_parquet(tmp_path / "data/clean.parquet")
    v = j[j["valid"]]
    pd.DataFrame({"job_id": v["job_id"], "extracted_skills": v["skills"], "skill_count": v["skills"].map(len)}) \
        .to_parquet(tmp_path / "data/skills.parquet")
    from src.parser.skill_extractor import DEFAULT_TAXONOMY
    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"paths": {"clean": "data/clean.parquet", "skills": "data/skills.parquet",
                                         "taxonomy": str(DEFAULT_TAXONOMY)}}))
    labels = tmp_path / "role_labels.csv"
    pd.DataFrame({"job_id": human["job_id"], "primary": human["role"], "status": "single"}).to_csv(labels, index=False)
    from src.tasks.run import run
    out = tmp_path / "out"
    sample = tmp_path / "sample.csv"
    pd.DataFrame({"job_id": human["job_id"], "batch": "B1", "stratum": np.where(j["valid"], "kept", "excluded"),
                  "source": j["source"], "weight": 1.0}).to_csv(sample, index=False)
    s = run(cfg, labels, tmp_path / "nogold.jsonl", tmp_path / "gl.csv", out,
            iterations=100, stability_iterations=50, log=lambda *_: None, sample_path=sample)
    assert s["basis"] == "human" and (out / "app_bundle.pkl").exists()
    assert (out / "task1/cv_scores.csv").exists() and (out / "task1/filter_evaluation.json").exists()
    aset = pd.read_csv(out / "analysis_set.csv")
    assert len(aset) == s["task1"]["analysis_set_n"] and "OTHER" not in set(aset["role"])
    assert (out / "task1/scores.csv").exists() and (out / "task2/role_skills.csv").exists()

    from app.server import Navigator
    nav = Navigator(out / "app_bundle.pkl")
    r = nav.analyze("Java Developer", PROFILES["DE"][1], "Requirements:\n- SQL\n- Apache Spark\nNice to have:\n- Docker")
    assert r["role"] == "DE" and r["title_misleading"]
    lv = {x["skill"]: x["level"] for x in r["skills"]}
    assert lv["SQL"] == "required" and lv["Docker"] == "preferred"
    assert nav.match(["SQL", "Power BI", "Tableau"])["ranking"][0]["role"] == "DA"
    assert nav.role("DE")["n_jobs"] > 0
    titles = nav.role("DE")["titles"]           # common titles: non-empty {title: count}
    assert titles and all(isinstance(k, str) and isinstance(v, int) for k, v in titles.items())
    json.dumps(nav.meta())


def test_analysis_restricted_to_two_stage_set(tmp_path):
    from src.analysis.report import restrict_to_analysis_set
    M = pd.DataFrame({"SQL": [1, 0, 1], "Python": [0, 1, 1]}, index=pd.Index(["a", "b", "c"], name="job_id"))
    titles = pd.Series(["Data Analyst", "AI Engineer", "Java Dev"], index=M.index)
    p = tmp_path / "aset.csv"
    pd.DataFrame({"job_id": ["a", "b"], "role": ["DA", "AIE"]}).to_csv(p, index=False)
    M2, t2 = restrict_to_analysis_set(M, titles, str(p), tmp_path / "out")
    assert list(M2.index) == ["a", "b"] and list(t2.index) == ["a", "b"]
    used = json.loads((tmp_path / "out/analysis_set_used.json").read_text(encoding="utf-8"))
    assert used["jobs_used"] == 2 and used["jobs_in_matrix_before"] == 3
    with pytest.raises(FileNotFoundError):
        restrict_to_analysis_set(M, titles, str(tmp_path / "missing.csv"), tmp_path / "out")

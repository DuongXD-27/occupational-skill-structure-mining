# Data/AI Job Skills in Vietnam (2026)

IT4142E Data Science, group 5.

We collected Data/AI job postings from four Vietnamese job boards (ITviec, TopCV, CareerViet,
JobsGO), cleaned them, extracted skills with a fixed skill taxonomy, and used the result to:

1. tell which role a posting really is (data analyst, data engineer, data scientist, ML engineer,
   AI application engineer, or not a Data/AI job), from its content rather than its title;
2. find the core, nice-to-have and distinctive skills of each role;
3. match a person's skills to roles and suggest what to learn next.

A small web app, **Skill Navigator**, puts the three together. The full write-up is in
`report/` (Vietnamese and English).

## Repository layout

```text
config/       pipeline settings, location mapping, hashes of the frozen dataset
data/
  sample/       45 postings used to build the taxonomy (the gold set must not overlap them)
  labels/       300 human role labels and the labelling sample with strata weights
  evaluation/   gold skill labels for 50 postings and their requirement levels
src/
  crawler/      the four crawlers
  cleaner/      cleaning, deduplication, Data/AI relevance rule, title statistics
  parser/       skill extraction and its evaluation against the gold set
  tasks/        tasks 1-3 (role identification, skill profiles, recommendation)
  analysis/     skill pairs, title consistency, clustering
  pipeline/     runs the stages and checks the data passed between them
scripts/      merge crawl batches, check the frozen data, extra figures
app/          Skill Navigator (standard library server + one HTML page)
taxonomy/     246 canonical skills with aliases
tests/        automated tests
report/       report_vi.tex/.pdf and report_en.tex/.pdf
```

## Setup

Python 3.10 or newer.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pytest -q                # about 2 minutes, all tests should pass
```

`requirements.txt` pins the library versions used for the reported numbers. Other versions
should run, but tie order in some tables and model scores may differ slightly.

## Data

Job postings are used for this course only and are **not published**, so `data/raw/`,
`data/processed/` and `data/features/` are not in the repository. To reproduce the results,
get `data/raw/jobs_raw.jsonl` from the team (2,406 postings) and place it there.

To collect it again instead (results will differ, postings change every day):

```bash
playwright install chromium                                    # once, for JobsGO
python -m src.crawler.main --source itviec
python -m src.crawler.main --source topcv
python -m src.crawler.main --source careerviet
python -m src.crawler.main --source jobsgo --engine browser
python scripts/combine_raw.py data/raw/pilot/jobs_pilot.jsonl data/raw/itviec/*.jsonl \
    data/raw/topcv/*.jsonl data/raw/careerviet/*.jsonl data/raw/jobsgo/*.jsonl \
    --output data/raw/jobs_raw.jsonl
```

The crawlers only read public pages, wait 1.5-4 s between requests and stop as soon as a site
blocks them.

## Reproducing the results

Run from the repository root, in this order. Every step uses fixed seeds, so the numbers come
out the same each time.

```bash
# 1. Clean the raw postings and extract skills (about 30 s)
python -m src.pipeline --config config/pipeline.json --stage clean
python -m src.pipeline --config config/pipeline.json --stage extract
python scripts/freeze_data.py --check            # should print "Matches the frozen data."

# 2. Score the skill extractor on the held-out half of the gold set
python -m src.parser evaluate --gold data/evaluation/gold_jobs.reviewed.jsonl \
    --subset holdout --output-dir reports/skill_extraction/holdout

# 3. Tasks 1-3; also writes the analysis set (398 postings) and the app bundle (about 2.5 min)
python -m src.tasks --config config/pipeline.json

# 4. Market analysis on the analysis set (about 2 min)
python -m src.pipeline --config config/pipeline_analysis_set.json --stage rq1
python -m src.pipeline --config config/pipeline_analysis_set.json --stage analysis
python scripts/rq4_role_recovery.py
python scripts/eda_figures.py

# 5. Open the app at http://127.0.0.1:8765
python -m app.server
```

## Where to find each result

| Result in the report | File |
|---|---|
| Postings kept by cleaning and filtering | `reports/integration/latest_run.json` |
| Skill extractor precision / recall / F1 | `reports/skill_extraction/holdout/metrics.json` |
| Role identification scores (fixed split, cross-validation) | `reports/tasks/task1/scores.csv`, `cv_scores.csv` |
| Error of the two filter stages | `reports/tasks/task1/filter_evaluation.json` |
| Required / preferred / mentioned classification | `reports/tasks/task2/requirement_level.json` |
| Core, nice-to-have and distinctive skills | `reports/tasks/task2/core_skills.json`, `role_skills.csv` |
| Next-skill recommendation (Recall@5) | `reports/tasks/task3/recommendation.json` |
| Summary of all three tasks | `reports/tasks/summary.json` |
| Title fragmentation | `reports/analysis/rq1_analysis_set/rq1_summary.csv` |
| Skill frequency, skill pairs, title consistency, clusters | `reports/analysis/rq2_rq4_data_ai/` |
| Do clusters recover the roles | `reports/analysis/rq2_rq4_data_ai/rq4_role_recovery.csv` |
| Exploratory tables and figures | `reports/eda/` |

## Labels

- `data/labels/role_labels.csv`: one role per posting for the 300-posting sample (primary and
  optional secondary role). 60 postings were labelled by two people independently
  (Cohen's kappa 0.78); disagreements were settled in a meeting.
- `data/labels/role_sample.csv`: how the sample was drawn (source x kept/excluded strata) and the
  weight of each posting, used to estimate the filter error.
- `data/evaluation/gold_jobs.reviewed.jsonl`: skill labels with evidence spans for 50 postings
  (704 labels). 18 postings were labelled by two people independently (kappa 0.73).
- `data/evaluation/gold_levels.csv`: whether each gold skill is required, preferred or only
  mentioned in the posting.

The gold set is split by a hash of `job_id` into a tuning half and a held-out half. Only the
tuning half was looked at while improving the taxonomy; the reported scores use the held-out half.

## Building the report

```bash
cd report
latexmk -xelatex report_vi.tex
latexmk -xelatex report_en.tex
```

"""All analysis thresholds and parameters live here, not in the analysis modules."""

RANDOM_SEED = 42

# Skill frequency and pairs
MIN_SKILL_COUNT = 3        # skills in fewer postings are treated as noise
MIN_COOCCURRENCE = 5       # below 5 joint postings lift is unstable

# Titles
MIN_POSTINGS_PER_TITLE = 5     # 5 postings give 10 pairs to compare
MIN_TITLES_FOR_RQ3 = 3         # fewer qualifying titles: the title analysis is skipped
MIN_SKILLS_PER_POSTING = 2     # one skill leaves nothing to compare
BOOTSTRAP_ITERATIONS = 1000    # random groups per title size

# Clustering
MIN_POSTINGS_FOR_CLUSTERING = 300   # below this, clusters are noise
K_MIN, K_MAX = 2, 15
STABILITY_ITERATIONS = 100          # resamples per k
STABILITY_SAMPLE_FRAC = 0.8         # each resample keeps 80% of postings
STABILITY_TIE_MARGIN = 0.02         # stability within this margin is a tie
SILHOUETTE_TIE_MARGIN = 0.02        # then silhouette; then the smaller k

# Shuffled baseline: each skill column shuffled independently, reclustered at the chosen k
SHUFFLE_ITERATIONS = 20
SHUFFLE_STABILITY_ITERATIONS = 20

# Tables and figures
TOP_PAIRS_PER_METRIC = 30
TOP_SKILLS_CHART = 30
HEATMAP_SKILLS = 20

# Title pairs flagged as "same job, different name" at these cosine levels
TITLE_SIMILARITY_THRESHOLDS = (0.70, 0.80, 0.90)

# Hierarchical clustering as a check on K-Means
HIERARCHICAL_METRIC = "jaccard"     # suits binary skill vectors
HIERARCHICAL_LINKAGE = "average"    # ward needs Euclidean distance

# Quality checks before analysis (see quality.py)
QC_MIN_MEAN_SKILLS = 3.0            # mean < 3 skills per posting: weak extraction
QC_MAX_ZERO_SKILL_SHARE = 0.10      # > 10% postings with no skill
QC_MAX_RESIDUAL_DUP_SHARE = 0.02    # > 2% residual duplicates (company + title + text)
QC_MAX_SKILL_SHARE = 0.90           # a skill in > 90% of postings: alias too broad
QC_MIN_MEDIAN_TEXT_CHARS = 300      # very short text: crawler missed content
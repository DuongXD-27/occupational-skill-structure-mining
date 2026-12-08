"""Load the extractor output as the job x skill matrix the analysis expects.

The handover has job_id as a column and taxonomy skill_ids (SK0001...) as columns;
the analysis wants job_id as index and readable skill names, cells 0/1. All conversion
and validation happens here once.
"""
import re

import pandas as pd

from . import config

NON_SKILL_COLUMNS = {"job_id", "skill_count", "source", "crawl_timestamp",
                     "parser_version", "taxonomy_version"}


class MatrixProblem(ValueError):
    """Raised when the matrix cannot be analysed as is."""


# posting id under any common name
ID_COLUMNS = ("job_id", "jobid", "id", "posting_id", "vacancy_id", "doc_id")

# skill_001, sk_001, SK0001: a short prefix plus digits
CODE_PATTERN = re.compile(r"^[a-z_]{1,8}_?\d{2,}$", re.IGNORECASE)


def _looks_like_a_code(name):
    """True if the column name is a code rather than a skill name."""
    return bool(CODE_PATTERN.match(str(name)))


def _set_job_id_index(df):
    """Move the posting id to the index, whatever it is called.

    Without it every cluster label and PCA point loses its link to a posting.
    """
    if df.index.name in ID_COLUMNS:
        df.index.name = "job_id"
        return df

    found = [c for c in df.columns if str(c).lower() in ID_COLUMNS]
    if found:
        df = df.set_index(found[0])
        df.index.name = "job_id"
        return df

    # a non-numeric first column with one distinct value per row is an id
    first = df.columns[0]
    if df[first].dtype == object and df[first].nunique() == len(df):
        df = df.set_index(first)
        df.index.name = "job_id"
        return df

    raise MatrixProblem(
        "No posting identifier found. Expected one of "
        f"{', '.join(ID_COLUMNS)} as a column or as the index; "
        f"got columns {list(df.columns[:6])}... "
        "Without it, results cannot be traced back to a posting.")


def load_taxonomy(path="taxonomy/skills_taxonomy.csv"):
    """Return {skill_id: canonical name} from the taxonomy CSV."""
    tax = pd.read_csv(path)
    cols = {c.lower(): c for c in tax.columns}

    code_col = next((cols[c] for c in ("skill_id", "skill_code", "code", "id")
                     if c in cols), tax.columns[0])
    name_col = next((cols[c] for c in ("skill_name", "canonical_name", "name", "skill")
                     if c in cols), tax.columns[1])

    return dict(zip(tax[code_col].astype(str), tax[name_col].astype(str)))


def _to_binary(df, source="matrix"):
    """Cast cells to int 0/1; fail on missing or non-binary values."""
    def _column(col):
        if col.dtype == bool:
            return col.astype(int)
        num = pd.to_numeric(col, errors="coerce")
        bad = col[num.isna() | ~num.isin([0, 1])]
        if len(bad):
            raise MatrixProblem(
                f"{source}: column {col.name!r} has non-binary or missing cells "
                f"{list(pd.unique(bad.astype(str)))[:5]}; only 0/1 or true/false are allowed")
        return num.astype(int)

    return df.apply(_column)


def _filter_skills(M, min_skill_count, source="matrix"):
    """Drop skills below the threshold; fail if none is left."""
    kept = M.loc[:, M.sum() >= min_skill_count]
    if kept.shape[1] == 0:
        raise MatrixProblem(
            f"{source}: no skill reaches min_skill_count={min_skill_count}; "
            "the filtered matrix has no skill columns")
    return kept


def load_skill_matrix(path="data/features/job_skill_matrix.parquet",
                      taxonomy_path="taxonomy/skills_taxonomy.csv",
                      min_skill_count=config.MIN_SKILL_COUNT):
    """Read the extractor matrix: job_id index, skill-name columns, 0/1 cells."""
    df = pd.read_parquet(path)
    df = _set_job_id_index(df)

    df = df.drop(columns=NON_SKILL_COLUMNS, errors="ignore")

    # codes must be mapped to names through the taxonomy
    if any(_looks_like_a_code(c) for c in df.columns):
        try:
            mapping = load_taxonomy(taxonomy_path)
        except FileNotFoundError as exc:
            raise MatrixProblem(
                f"Skill columns are taxonomy codes but the taxonomy {taxonomy_path} "
                "is missing; cannot convert codes to names.") from exc
        unknown = [c for c in df.columns if _looks_like_a_code(c) and str(c) not in mapping]
        if unknown:
            raise MatrixProblem(
                f"Skill codes not found in taxonomy {taxonomy_path}: {unknown[:5]}")
        df = df.rename(columns=lambda c: mapping.get(str(c), str(c)))

    # validate before casting, so 1.9 or "abc" never silently become 1 or 0
    df = _to_binary(df, path)

    validate_matrix(df)
    return _filter_skills(df, min_skill_count, path)


def load_from_job_skills(path="data/features/job_skills.parquet",
                         min_skill_count=config.MIN_SKILL_COUNT):
    """Build the matrix from job_skills.parquet (job_id + skill list)."""
    df = pd.read_parquet(path)
    if "extracted_skills" not in df.columns:
        raise MatrixProblem(
            f"{path} has no `extracted_skills` column. Found: {list(df.columns)}")

    rows = df.set_index("job_id")["extracted_skills"]
    rows = rows.apply(lambda v: [] if v is None else list(v))

    skills = sorted({s for row in rows for s in row})
    if not skills:
        raise MatrixProblem(
            f"{path}: `extracted_skills` is empty on every record. "
            "The extractor has not run yet.")

    M = pd.DataFrame([[1 if s in set(row) else 0 for s in skills] for row in rows],
                     index=rows.index, columns=skills, dtype=int)
    M.index.name = "job_id"
    validate_matrix(M)
    return _filter_skills(M, min_skill_count, path)


def validate_matrix(M):
    """Fail loudly on matrices that would give plausible but meaningless results."""
    problems = []

    if M.empty:
        problems.append("the matrix has no rows")
    if M.shape[1] == 0:
        problems.append("the matrix has no skill columns")

    bad = sorted(set(pd.unique(M.values.ravel())) - {0, 1})
    if bad:
        problems.append(f"cells must be 0 or 1, found {bad[:5]}")

    if M.index.duplicated().any():
        n = int(M.index.duplicated().sum())
        problems.append(f"{n} job_id values appear more than once")

    if (M.sum(axis=1) == 0).all():
        problems.append("every posting has zero skills — the extractor produced nothing")

    if problems:
        raise MatrixProblem("Cannot analyse this matrix: " + "; ".join(problems))

    return warn_about(M)


def warn_about(M):
    """Non-blocking notes that change how the results should be read."""
    notes = []
    counts = M.sum(axis=1)

    thin = int((counts < config.MIN_SKILLS_PER_POSTING).sum())
    if thin:
        notes.append(f"{thin} postings have fewer than "
                     f"{config.MIN_SKILLS_PER_POSTING} skills; they count in skill "
                     "frequency but are excluded from similarity and clustering")

    if counts.mean() < 3:
        notes.append(f"mean skills per posting is {counts.mean():.1f} — below 3 suggests "
                     "weak extraction, which inflates dispersion and weakens every "
                     "association")

    if len(M) < config.MIN_POSTINGS_FOR_CLUSTERING:
        notes.append(f"{len(M)} postings is below the {config.MIN_POSTINGS_FOR_CLUSTERING} "
                     "needed for RQ4")

    if any(_looks_like_a_code(c) for c in M.columns):
        notes.append("some columns are still taxonomy codes, not names — "
                     "results will be hard to read")

    return notes


def check_titles(titles, M, min_postings=config.MIN_POSTINGS_PER_TITLE):
    """(ok, message): does any title have enough postings for the title analysis?"""
    t = titles.reindex(M.index)

    if t.isna().all():
        return False, "normalized_job_title is empty on every posting"

    missing = int(t.isna().sum())
    counts = t.value_counts()
    qualifying = int((counts >= min_postings).sum())

    if qualifying == 0:
        return False, (f"no title reaches {min_postings} postings "
                       f"(largest group: {int(counts.max())}). RQ3 cannot run")

    msg = f"{qualifying} titles reach {min_postings} postings"
    if missing:
        msg += f"; {missing} postings have no title"
    return True, msg

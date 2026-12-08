"""Data/AI relevance filter (rule QR-06).

1. Title exclusion gate: non-Data/AI roles (pure IT, sales, HR, design...) are dropped.
1b. Non-technical role nouns ("Content Marketing (AI)") are dropped unless the title also
    has a data/technical role word.
2. Strict path, used for every source: keep only if the title has a Data/AI term, or the
   text names >= 3 distinct Data/AI skills, 2 of them not generic tools (flag
   BODY_EVIDENCE_ONLY). Otherwise NO_DATA_AI_EVIDENCE.
   Without a source, the old whitelist rule runs instead (kept for the first reports).
3. Text checks: description < 50 chars -> DESCRIPTION_TOO_SHORT; both fields short ->
   INSUFFICIENT_TEXT. Missing/scrape-error handling follows QR-01.
"""

from __future__ import annotations

import re
from typing import Optional

from src.data_ai_terms import has_body_evidence, is_data_ai_title

# Sources the rule was checked on. All of them take the strict path.
KNOWN_SOURCES = frozenset({"ITviec", "TopCV", "CareerViet", "JobsGO"})

# ---------------------------------------------------------------------------
# Step 1: Exclusion patterns  (applied to normalized_job_title, case-insensitive)
# Each tuple: (regex_pattern, exclusion_reason)
# ---------------------------------------------------------------------------

_EXCLUSION_RULES: list[tuple[re.Pattern, str]] = [
    # Data Entry (checked before generic IT to catch "data input" correctly)
    (re.compile(r"\b(data\s+entry|data\s+input|nh[aậ]p\s+li[eệ]u)\b", re.IGNORECASE), "DATA_ENTRY_ROLE"),

    # Pure IT – no Data/AI
    (re.compile(
        # "AI Software Engineer" or "Back-End Developer (Python, AI/ML)" are Data/AI roles,
        # so they must not be caught here.
        r"\b((?<!\bai\s)(?<!\bml\s)software\s+engineer(?!\s*\(?\s*(ai|ml|data|llm)\b)|"
        r"web\s+developer|front[\s-]?end\s+developer|"
        r"back[\s-]?end\s+developer(?!\s*\([^)]*\b(ai/ml|machine\s+learning|llm)\b)|mobile\s+developer|android\s+developer|ios\s+developer|"
        r"devops\s+engineer|site\s+reliability|sre\b|system\s+admin|sysadmin|"
        r"network\s+engineer|qa\s+engineer|quality\s+assurance|tester\b|"
        r"sap\s+(specialist|mm|fico|hcm|sd|pp|wm|consultant)|erp\s+consultant)\b",
        re.IGNORECASE), "NOT_DATA_AI_ROLE"),

    # Sales / Marketing / HR
    (re.compile(
        r"\b(sales\s+(executive|manager|representative|engineer)|"
        r"marketing\s+(manager|executive|specialist)|"
        r"business\s+development|account\s+manager|"
        r"human\s+resources|hr\s+(manager|executive|specialist)|recruiter|"
        r"talent\s+acquisition|monetization\s+specialist|"
        r"growth\s+hacker|brand\s+manager)\b",
        re.IGNORECASE), "NOT_DATA_AI_ROLE"),

    # Finance / Operations / Legal
    (re.compile(
        r"\b(accountant|chief\s+accountant|financial\s+analyst(?!\s+data)|"
        r"logistics|supply\s+chain|(?<!\bai\s)operations\s+manager|"
        r"legal\s+counsel|compliance\s+officer|paralegal)\b",
        re.IGNORECASE), "NOT_DATA_AI_ROLE"),

    # Design
    (re.compile(
        r"\b(ui/ux\s+designer|graphic\s+designer|visual\s+designer|"
        r"product\s+designer(?!\s+(ai|data))|illustrator|animator)\b",
        re.IGNORECASE), "NOT_DATA_AI_ROLE"),

    # General management / Scholarship
    (re.compile(
        r"\b(general\s+manager|chief\s+executive|ceo\b|coo\b|"
        r"project\s+manager(?!\s+(data|ai|ml))|program\s+manager(?!\s+(data|ai))|"
        r"scholarship|internship\s+(ba|qa)\b)\b",
        re.IGNORECASE), "NOT_DATA_AI_ROLE"),
]

# Step 1b: non-technical role nouns ("Nhân Viên Kinh Doanh - Giải Pháp AI").
# Excluded only when the title has no data/technical role word.
_NON_TECH_ROLE_RE = re.compile(
    r"\b(content|copywriter|biên\s+kịch|designer|thiết\s+kế|graphic|chăm\s+sóc\s+khách\s+hàng|"
    r"customer\s+service|kinh\s+doanh|sales|presale|bán\s+hàng|telesales?|đào\s+tạo|giảng\s+viên|"
    r"trainer|tuyển\s+dụng|nhân\s+sự|kế\s+toán|cố\s+vấn|marketing|truyền\s+thông|thu\s+mua|"
    r"lễ\s+tân|hành\s+chính|creator)\b",
    re.IGNORECASE,
)
_TECH_ROLE_RE = re.compile(
    r"\b(data|dữ\s+liệu|analyst|analytics|phân\s+tích|engineer|kỹ\s+sư|scientist|developer|"
    r"lập\s+trình|machine\s+learning|ml|nlp|llm|mlops|business\s+intelligence|bi|thống\s+kê|"
    r"research|researcher|nghiên\s+cứu)\b",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Step 2: Whitelist keywords (scan title + JD + requirements)
# ---------------------------------------------------------------------------

_WHITELIST_KEYWORDS = [
    # Languages / frameworks
    "python", "r language", "sql", "spark", "hadoop", "kafka", "airflow", "dbt",
    "pandas", "numpy", "scikit-learn", "tensorflow", "pytorch", "keras",
    # AI/ML concepts
    "machine learning", "deep learning", "neural network", "nlp", "llm", "gpt",
    "computer vision", "data pipeline", "etl", "elt", "data warehouse", "data lake",
    # BI tools
    "power bi", "tableau", "looker", "metabase", "superset",
    # Job family titles
    "data analyst", "data engineer", "data scientist", "data architect",
    "bi analyst", "analytics engineer", "mlops", "llmops",
    # Modern AI
    "vector database", "embedding", "rag", "fine-tuning", "fine tuning",
    # Statistics
    "statistics", "regression", "classification", "clustering",
    "recommendation system", "recommendation engine",
    # Broad data
    "data analysis", "data mining", "data science", "data quality",
    "feature engineering", "model training", "model deployment",
    "business intelligence", "business analytics",
    # Vietnamese (TopCV)
    "phân tích dữ liệu", "kỹ sư dữ liệu", "khoa học dữ liệu", "học máy", "trí tuệ nhân tạo",
    "dữ liệu lớn", "kho dữ liệu", "trực quan hóa dữ liệu", "xử lý ngôn ngữ tự nhiên", "thị giác máy tính",
]

# Pre-compile for speed (word-boundary aware where possible)
_WHITELIST_RE = re.compile(
    "|".join(
        r"\b" + re.escape(kw) + r"\b"
        for kw in sorted(_WHITELIST_KEYWORDS, key=len, reverse=True)  # longest first
    ),
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def classify_relevance(
    normalized_job_title: Optional[str],
    raw_job_title: Optional[str],
    job_description: Optional[str],
    job_requirements: Optional[str],
    source: Optional[str] = None,
) -> tuple[bool, Optional[str], list[str]]:
    """
    Classify a job posting for Data/AI relevance.

    Returns
    -------
    (relevance_flag, exclusion_reason, quality_flags)
        relevance_flag   : bool
        exclusion_reason : str | None
        quality_flags    : list[str]
    """
    flags: list[str] = []
    jd = (job_description or "").strip()
    jr = (job_requirements or "").strip()
    title_norm = (normalized_job_title or "").strip()
    title_raw = (raw_job_title or "").strip()

    # --- both text fields absent ---
    if not jd and not jr:
        return False, "INSUFFICIENT_TEXT", ["MISSING_TEXT_FIELDS"]

    # --- both text fields too short ---
    if len(jd) < 30 and len(jr) < 30:
        return False, "SCRAPE_ERROR", ["SCRAPE_FAILED"]

    # --- Step 4 pre-check: short description ---
    if len(jd) < 50:
        flags.append("DESCRIPTION_TOO_SHORT")

    # --- Step 1: Exclusion Title Gate ---
    check_title = title_norm or title_raw
    for exclusion_pattern, reason in _EXCLUSION_RULES:
        if check_title and exclusion_pattern.search(check_title):
            # Check for ambiguous titles (Data/AI token + exclusion token)
            if _WHITELIST_RE.search(check_title):
                flags.append("AMBIGUOUS_CLASSIFICATION")
            return False, reason, flags

    # --- Step 1b: non-technical role without any data/technical role word ---
    if check_title and _NON_TECH_ROLE_RE.search(check_title) and not _TECH_ROLE_RE.search(check_title):
        return False, "NOT_DATA_AI_ROLE", flags

    # --- Strict path (all sources) ---
    if source is not None:
        if is_data_ai_title(title_raw) or is_data_ai_title(title_norm):
            return True, None, flags
        if has_body_evidence(jd, jr):
            flags.append("BODY_EVIDENCE_ONLY")
            return True, None, flags
        return False, "NO_DATA_AI_EVIDENCE", flags

    # --- Step 2: Whitelist Check ---
    combined = " ".join([title_raw, jd, jr])
    if _WHITELIST_RE.search(combined):
        return True, None, flags

    # --- Step 3: Explicit default — retain, flag for manual review ---
    flags.append("MANUAL_REVIEW_REQUIRED")
    return True, None, flags

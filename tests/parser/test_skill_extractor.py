import csv
import json

import pytest

from src.parser import SkillExtractor, extract_skills
from src.parser.skill_extractor import DEFAULT_TAXONOMY, normalize_text

FIELDNAMES = ["skill_id", "canonical_name", "abbreviation", "aliases", "skill_group", "observed_count"]


@pytest.fixture(scope="module")
def extractor():
    return SkillExtractor()


@pytest.mark.parametrize("text,expected", [
    ("Python, SQL, PyTorch, Docker", {"Python", "SQL", "PyTorch", "Docker"}),
    ("postgres, Postgre SQL; sklearn; PowerBI", {"PostgreSQL", "scikit-learn", "Power BI"}),
    ("NLP ML DL LLM RAG AWS GCP OCR", {"Natural Language Processing", "Machine Learning", "Deep Learning",
        "Large Language Models", "Retrieval-Augmented Generation", "Amazon Web Services", "Google Cloud Platform", "Optical Character Recognition"}),
    ("Experience in Python, SQL Server and Power BI.", {"Python", "Microsoft SQL Server", "Power BI"}),
    ("SQL Server, SQL Server. Power BI, Power BI.", {"Microsoft SQL Server", "Power BI"}),
    ("SQL and SQL Server; BI and Power BI", {"SQL", "Microsoft SQL Server", "Business Intelligence", "Power BI"}),
    ("BigQuery ML, BigQuery ML", {"BigQuery ML"}),
    ("Prompt Caching and Prompt Caching", {"Prompt Caching"}),
    ("Claude Code and Claude Code", {"Claude Code"}),
    ("C++ C# R&D", {"C++", "C#"}),
    ("C/C++ and R/Python", {"C", "C++", "R", "Python"}),
    ("Go, Python; we go to work", {"Go", "Python"}),
    ("c r go javascript pythons sqlserver", set()),
    ("Send us your CV.", set()),
    ("Experience with CV models and OpenCV", {"Computer Vision"}),
    ("Computer vision experience with OpenCV.", {"Computer Vision"}),
    ("Python Python python", {"Python"}),
    ("PYTHON and Power\tBI", {"Python", "Power BI"}),
    ("Ｐｙｔｈｏｎ", {"Python"}),
    ("Kubernetes and SageMaker", {"Kubernetes", "Amazon SageMaker"}),
    ("ETL / ELT", {"ETL", "ELT"}),
    ("", set()),
])
def test_extraction(extractor, text, expected):
    assert set(extractor.extract(text)) == expected


def test_public_api_and_normalization():
    assert extract_skills("Python") == ["Python"]
    assert normalize_text("Ｐｙｔｈｏｎ") == "Python"
    with pytest.raises(TypeError):
        extract_skills(None)


def test_taxonomy_is_only_vocabulary(tmp_path):
    rows = list(csv.DictReader(DEFAULT_TAXONOMY.open(encoding="utf-8-sig")))
    # OpenCV is not in the taxonomy; adding it to a custom taxonomy is enough (no vocabulary in code).
    assert not any(r["canonical_name"] == "OpenCV" for r in rows)
    rows.append(dict(skill_id="TEST_OPENCV", canonical_name="OpenCV", abbreviation="", aliases="",
                     skill_group="Vision", observed_count="0"))
    path = tmp_path / "taxonomy.csv"
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)
    assert set(extract_skills("Computer vision experience with OpenCV.", path)) == {"Computer Vision", "OpenCV"}
    rows.append(dict(rows[-1]))
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDNAMES)
        writer.writeheader(); writer.writerows(rows)
    with pytest.raises(ValueError, match="duplicate"):
        SkillExtractor(path)


@pytest.mark.xfail(strict=True, reason="Negation is not handled (known limitation).")
def test_negation_known_limitation(extractor):
    assert extractor.extract("Python is not required.") == []


@pytest.mark.xfail(strict=True, reason="Capitalised 'Go' at sentence start still matches the language.")
def test_capitalized_go_known_limitation(extractor):
    assert extractor.extract("Go to the office.") == []


@pytest.mark.xfail(strict=True, reason="CV uses whole-document context; 'send your CV' is not separated.")
def test_mixed_resume_and_vision_context(extractor):
    assert extractor.extract("Send us your CV. Work with OpenCV.") == []

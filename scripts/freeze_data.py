"""Record sha256 hashes of the main inputs and outputs in config/data_freeze.json.

    python scripts/freeze_data.py --check    # do the current files match the frozen data?
    python scripts/freeze_data.py --note "..." --force   # freeze again

data/ is not in git, but this small manifest is, so anyone can check they run on the frozen
dataset. Reported results come only from runs where --check matches.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "config/data_freeze.json"
FILES = [
    "data/raw/jobs_raw.jsonl",
    "data/processed/jobs_clean.parquet",
    "data/processed/jobs_clean.quality_flags.jsonl",
    "data/features/job_skills.parquet",
    "data/features/job_skill_matrix.parquet",
    "taxonomy/skills_taxonomy.csv",
    "config/pipeline.json",
    "config/location_mapping.csv",
    "src/cleaner/relevance.py",
    "src/data_ai_terms.py",
    "src/cleaner/duplicates.py",
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _counts() -> dict:
    try:
        import pandas as pd
        c = pd.read_parquet(ROOT / "data/processed/jobs_clean.parquet")
        v = c[c["relevance_flag"].astype(bool) & ~c["duplicate_flag"].astype(bool)]
        return {"raw_records": int(len(c)), "valid_records": int(len(v)),
                "valid_by_source": {k: int(n) for k, n in v["source"].value_counts().sort_index().items()}}
    except Exception as e:  # hashes are still written without pandas or files
        return {"error": str(e)}


def _git_head() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return ""


def snapshot() -> dict:
    files = {}
    for rel in FILES:
        p = ROOT / rel
        files[rel] = {"sha256": sha256(p), "bytes": p.stat().st_size} if p.exists() else None
    return files


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--note", default="")
    ap.add_argument("--force", action="store_true", help="overwrite the existing freeze")
    a = ap.parse_args(argv)
    now = snapshot()
    if a.check:
        if not MANIFEST.exists():
            print("No freeze yet (config/data_freeze.json).")
            return 1
        frozen = json.loads(MANIFEST.read_text(encoding="utf-8"))["files"]
        bad = [rel for rel, v in frozen.items() if (now.get(rel) or {}).get("sha256") != (v or {}).get("sha256")]
        for rel in bad:
            print(f"DIFFERENT: {rel}")
        print("Matches the frozen data." if not bad else f"{len(bad)} file(s) differ from the freeze.")
        return 0 if not bad else 2
    missing = [rel for rel, v in now.items() if v is None]
    if missing:
        print("Missing files: " + ", ".join(missing))
        return 1
    if MANIFEST.exists() and not a.force:
        print("Already frozen; use --force to freeze again (and give a reason in --note).")
        return 1
    doc = {"frozen_at": dt.datetime.now(dt.timezone.utc).isoformat(), "note": a.note, "git_head": _git_head(),
           "python": sys.version.split()[0], "counts": _counts(), "files": now}
    MANIFEST.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Wrote {MANIFEST.relative_to(ROOT)}: {doc['counts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

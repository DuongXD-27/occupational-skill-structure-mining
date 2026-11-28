"""Chốt dữ liệu: ghi mã băm sha256 của mọi tệp đầu vào và đầu ra chính vào config/data_freeze.json.

    python scripts/freeze_data.py --note "chốt sau khi duyệt tin ITviec bị loại"
    python scripts/freeze_data.py --check      # kiểm tra tệp hiện tại còn khớp bản chốt không

Tệp manifest nhỏ và được commit (thư mục data/ thì không), nên ai cũng kiểm được mình đang chạy trên
đúng bộ dữ liệu đã chốt. Kết quả báo cáo cuối chỉ được lấy từ lần chạy mà --check trả về khớp.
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
    "config/pipeline_itviec.json",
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
    except Exception as e:  # thiếu pandas hay tệp: vẫn ghi được mã băm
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
    ap.add_argument("--force", action="store_true", help="ghi đè bản chốt cũ")
    a = ap.parse_args(argv)
    now = snapshot()
    if a.check:
        if not MANIFEST.exists():
            print("Chưa có bản chốt (config/data_freeze.json).")
            return 1
        frozen = json.loads(MANIFEST.read_text(encoding="utf-8"))["files"]
        bad = [rel for rel, v in frozen.items() if (now.get(rel) or {}).get("sha256") != (v or {}).get("sha256")]
        for rel in bad:
            print(f"KHÁC: {rel}")
        print("Khớp bản chốt." if not bad else f"{len(bad)} tệp khác bản chốt.")
        return 0 if not bad else 2
    missing = [rel for rel, v in now.items() if v is None]
    if missing:
        print("Thiếu tệp: " + ", ".join(missing))
        return 1
    if MANIFEST.exists() and not a.force:
        print("Đã có bản chốt; thêm --force nếu thật sự muốn chốt lại (và ghi lý do vào --note).")
        return 1
    doc = {"frozen_at": dt.datetime.now(dt.timezone.utc).isoformat(), "note": a.note, "git_head": _git_head(),
           "python": sys.version.split()[0], "counts": _counts(), "files": now}
    MANIFEST.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Đã ghi {MANIFEST.relative_to(ROOT)}: {doc['counts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

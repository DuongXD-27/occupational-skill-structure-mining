"""Mốc LLM cho Nhiệm vụ 1: một mô hình ngôn ngữ đọc hướng dẫn gán nhãn rồi tự gán vai trò cho từng tin.

Đóng vai "người đọc bản mô tả nhóm việc rồi tự áp vào tin". LLM đọc kỹ hơn người mới, nên đây là mốc
khó hơn người dùng thật. Giống người gán, LLM không thấy chức danh và tên công ty (trừ khi --with-title).

    set ANTHROPIC_API_KEY=...            (Windows)   |   export ANTHROPIC_API_KEY=...   (Linux/macOS)
    python -m src.tasks.llm_baseline                     # các tin có nhãn người thuộc tập test
    python -m src.tasks.llm_baseline --all-labeled       # mọi tin có nhãn người
    python -m src.tasks.llm_baseline --dry-run           # chỉ in lời nhắc của tin đầu tiên

Kết quả ghi nối vào data/labels/llm_role_predictions.csv (job_id, role, reason, model, prompt_sha256);
tin đã có dự đoán của cùng mô hình và cùng lời nhắc thì không gọi lại. ``python -m src.tasks`` tự đọc tệp này.

Lưu ý dữ liệu: lời nhắc gửi văn bản tin tuyển dụng tới API bên ngoài. Chỉ chạy khi nhóm đồng ý điều đó
nằm trong phạm vi "thu thập để phân tích, không cung cấp ra bên ngoài" mà giảng viên cho phép.
Chỉ dùng thư viện chuẩn (urllib), không cần cài thêm gói.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from .common import ROLES, ROOT, load_human_labels, load_task_data, split_of

API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = os.environ.get("LLM_MODEL", "claude-sonnet-5-5")
GUIDELINE = ROOT / "config/role_guideline_data_ai.md"
OUT = ROOT / "data/labels/llm_role_predictions.csv"
MAX_CHARS = 6000

SYSTEM = """Bạn là người gán nhãn vai trò cho tin tuyển dụng, làm đúng theo hướng dẫn dưới đây.
Chỉ dựa vào nội dung tin. Trả lời đúng một dòng JSON: {"role": "<một trong DA, DE, DS, MLE, AIE, OTHER>", "reason": "<tối đa 25 từ>"}

"""


def build_prompt(description: str, requirements: str, title: str = "") -> str:
    d = (description or "").strip()[:MAX_CHARS]
    q = (requirements or "").strip()[:MAX_CHARS]
    head = f"Chức danh: {title.strip()}\n\n" if title else ""
    return f"{head}Mô tả công việc:\n{d or '(trống)'}\n\nYêu cầu:\n{q or '(trống)'}\n\nVai trò chính của tin này là gì?"


def parse_role(text: str) -> tuple[str, str]:
    m = re.search(r"\{.*\}", text, re.S)
    if m:
        try:
            obj = json.loads(m.group(0))
            role = str(obj.get("role", "")).strip().upper()
            if role in ROLES:
                return role, str(obj.get("reason", ""))
        except json.JSONDecodeError:
            pass
    for r in ROLES:
        if re.search(rf"\b{r}\b", text):
            return r, text.strip()[:200]
    return "", text.strip()[:200]


def call_api(system: str, prompt: str, model: str, api_key: str, retries: int = 4) -> str:
    body = json.dumps({"model": model, "max_tokens": 200, "temperature": 0, "system": system,
                       "messages": [{"role": "user", "content": prompt}]}).encode("utf-8")
    req = urllib.request.Request(API_URL, data=body, method="POST", headers={
        "content-type": "application/json", "x-api-key": api_key, "anthropic-version": "2023-06-01"})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return "".join(b.get("text", "") for b in data.get("content", []))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 529) and attempt < retries - 1:
                time.sleep(2 ** attempt * 5)
                continue
            raise RuntimeError(f"API lỗi {e.code}: {e.read()[:300]!r}") from e
    raise RuntimeError("API không trả lời")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Mốc LLM zero-shot cho Nhiệm vụ 1")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--labels", default=str(ROOT / "data/labels/role_labels.csv"))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--all-labeled", action="store_true", help="mọi tin có nhãn người, không chỉ tập test")
    ap.add_argument("--with-title", action="store_true", help="cho LLM thấy chức danh (người gán thì không thấy)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    guideline = GUIDELINE.read_text(encoding="utf-8")
    system = SYSTEM + guideline
    prompt_sha = hashlib.sha256((system + ("|title" if a.with_title else "")).encode("utf-8")).hexdigest()[:16]
    human = load_human_labels(a.labels)
    if human.empty:
        raise SystemExit("Chưa có nhãn người (data/labels/role_labels.csv): mốc LLM chỉ chấm trên tin có nhãn.")
    ids = set(human["job_id"])
    if not a.all_labeled:
        ids = {j for j in ids if split_of(j) == "test"}
    data = load_task_data(cache_path=ROOT / "reports/tasks/cache/excluded_skills.parquet")
    jobs = data.jobs[data.jobs["job_id"].isin(ids)]

    out = Path(a.out)
    done = set()
    if out.exists():
        with out.open(encoding="utf-8") as f:
            done = {(r["job_id"], r["model"], r["prompt_sha256"]) for r in csv.DictReader(f)}
    todo = [r for r in jobs.itertuples() if (r.job_id, a.model, prompt_sha) not in done]
    if a.limit:
        todo = todo[: a.limit]
    if a.dry_run:
        r = todo[0] if todo else next(jobs.itertuples())
        print(system[:1500], "...\n---\n", build_prompt(r.description, r.requirements, r.title if a.with_title else ""))
        return
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise SystemExit("Thiếu biến môi trường ANTHROPIC_API_KEY.")
    new = not out.exists()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["job_id", "role", "reason", "model", "prompt_sha256"])
        if new:
            w.writeheader()
        for i, r in enumerate(todo, 1):
            text = call_api(system, build_prompt(r.description, r.requirements, r.title if a.with_title else ""), a.model, key)
            role, reason = parse_role(text)
            w.writerow({"job_id": r.job_id, "role": role, "reason": reason, "model": a.model, "prompt_sha256": prompt_sha})
            f.flush()
            print(f"{i}/{len(todo)} {r.job_id} -> {role or '?'}")


if __name__ == "__main__":
    main()

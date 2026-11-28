"""Dựng tools/role_labeling/index.html để gán nhãn vai trò trên máy, không cần mạng.

    python tools/role_labeling/build.py --clean data/processed/jobs_clean.parquet

Trang nhúng văn bản các tin trong data/labels/role_sample.csv, nên index.html KHÔNG được commit
(.gitignore đã chặn). Chia sẻ file này cho thành viên qua thư mục chung của nhóm.
Hướng dẫn: report/main.tex phụ lục D
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent

# Phạm vi Data/AI (từ 28/11/2026): bỏ lớp BA của bản 07/11. BA nghiệp vụ là OTHER; BA mà việc chính là
# SQL/dashboard là DA. Câu hỏi khi gán: đầu ra chính của người này là gì? (config/role_guideline_data_ai.md)
ROLES = [
    ("DA", "Phân tích dữ liệu & BI", "Báo cáo, dashboard, phân tích trả lời câu hỏi kinh doanh; BA làm SQL/dashboard"),
    ("DE", "Kỹ nghệ dữ liệu", "Pipeline, ETL/ELT, kho/hồ dữ liệu, nền tảng dữ liệu, governance, chất lượng dữ liệu"),
    ("DS", "Khoa học dữ liệu", "Mô hình thống kê/dự đoán để ra quyết định, A/B test, mô hình rủi ro/tín dụng"),
    ("MLE", "Kỹ sư học máy (gồm MLOps)", "Huấn luyện, tối ưu, triển khai, vận hành mô hình ML/DL và nền tảng phục vụ mô hình"),
    ("AIE", "Kỹ sư ứng dụng AI (LLM)", "Xây sản phẩm trên mô hình có sẵn: LLM API, RAG, agent, prompt, đánh giá/an toàn AI"),
    ("OTHER", "Không phải Data/AI", "Phần mềm, QA, DevOps, DBA, BA nghiệp vụ, sản phẩm, kinh doanh; chỉ DÙNG AI làm công cụ"),
]


SAMPLE_ID = "role-sample-v2"


def _s(v) -> str:
    """Chuỗi đã cắt khoảng trắng; None/NaN thành chuỗi rỗng (pandas mới đọc ô trống thành NaN)."""
    return v.strip() if isinstance(v, str) else ""


def build_data(clean: pd.DataFrame, sample: pd.DataFrame) -> dict:
    by_id = clean.set_index("job_id")
    jobs = []
    for r in sample.itertuples():
        row = by_id.loc[r.job_id]
        jobs.append({
            "id": r.job_id,
            "b": r.batch,
            "d": _s(row.get("job_description")),
            "q": _s(row.get("job_requirements")),
        })
    return {"version": "role-labels-v1", "sample": SAMPLE_ID, "guideline": "data-ai-v2", "roles": ROLES, "jobs": jobs}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--clean", default=str(ROOT / "data/processed/jobs_clean.parquet"))
    ap.add_argument("--sample", default=str(ROOT / "data/labels/role_sample.csv"))
    ap.add_argument("--out", default=str(HERE / "index.html"))
    a = ap.parse_args()
    data = build_data(pd.read_parquet(a.clean), pd.read_csv(a.sample))
    html = (HERE / "template.html").read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    html = html.replace("/*__DATA__*/", payload).replace("/*__APP__*/", (HERE / "app.js").read_text(encoding="utf-8"))
    Path(a.out).write_text(html, encoding="utf-8")
    print(f"{a.out}: {len(data['jobs'])} tin")


if __name__ == "__main__":
    main()

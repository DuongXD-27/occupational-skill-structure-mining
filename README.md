# Khai Phá Cấu Trúc Kỹ Năng Nghề Nghiệp Data/AI (Occupational Skill Structure Mining)

**Học phần:** IT4142E - Khoa học Dữ liệu (Data Science)  
**Kho lưu trữ:** [DuongXD-27/occupational-skill-structure-mining](https://github.com/DuongXD-27/occupational-skill-structure-mining)

---

## 1. Tổng quan dự án

Dự án **"Vietnam Data & AI Job Skill Landscape 2026: Khai phá cấu trúc nghề nghiệp và nhu cầu kỹ năng Data/AI tại Việt Nam năm 2026 từ dữ liệu tuyển dụng trực tuyến tự thu thập"** tập trung xây dựng một pipeline Khoa học Dữ liệu hoàn chỉnh từ đầu đến cuối (end-to-end):
- Thu thập dữ liệu tin tuyển dụng thực tế trong lĩnh vực Dữ liệu và Trí tuệ nhân tạo (Data/AI) từ các cổng tuyển dụng công khai.
- Làm sạch, chuẩn hóa và kiểm soát chất lượng dữ liệu theo quy chuẩn chặt chẽ.
- Trích xuất kỹ năng kỹ thuật dựa trên bộ từ vựng kỹ năng (taxonomy) được kiểm chứng thực nghiệm.
- Phân tích thống kê mô tả, tần suất kỹ năng, độ đồng xuất hiện (co-occurrence) và độ phân tán nội bộ chức danh.
- Phân cụm việc làm dựa trên không gian kỹ năng thuần túy và đối chiếu các cụm phát hiện được với chức danh thị trường thực tế.

---

## 2. Cấu trúc thư mục

```text
├── report/main.tex      # BÁO CÁO DUY NHẤT: phạm vi, quy định, quyết định, phương pháp, kết quả
├── config/              # Cấu hình đường ống, bảng ánh xạ địa điểm
├── data/
│   ├── sample/          # 45 tin mẫu dùng xây taxonomy
│   ├── pilot/           # Đợt thu 30/09/2026 (252 tin)
│   ├── evaluation/      # Gold kỹ năng 50 tin, góp ý rà soát, tệp duyệt
│   └── labels/          # Mẫu và tệp gán nhãn vai trò
├── notebooks/           # EDA và phân tích
├── scripts/             # Gộp đợt thu, đếm lại taxonomy, gộp nhãn, chạy phân tích
├── src/                 # crawler, cleaner, parser, analysis, pipeline, tasks (Nhiệm vụ 1–3)
├── app/                 # Ứng dụng web Skill Navigator (chỉ dùng thư viện chuẩn)
├── taxonomy/            # 246 kỹ năng chuẩn, danh sách công cụ ngoài taxonomy
├── tests/               # Kiểm thử
└── tools/               # Trang duyệt gold và trang gán nhãn vai trò (chạy offline)
```

Dữ liệu thô, dữ liệu đã xử lý và đầu ra phân tích (`data/raw/`, `data/processed/`, `data/features/`,
`reports/`) được sinh khi chạy và không có trên GitHub.

---

## 3. Tài liệu

Toàn bộ phạm vi, lược đồ dữ liệu, quy tắc chất lượng, hướng dẫn gán nhãn (kỹ năng và vai trò), đặc tả
phân tích, giao thức đánh giá, nhật ký quyết định và kết quả nằm trong **một tài liệu duy nhất**:
[`report/main.tex`](report/main.tex). Biên dịch bằng XeLaTeX:

```bash
cd report && latexmk -xelatex main.tex
```

Khi có quyết định mới, sửa trực tiếp báo cáo và ghi vào phụ lục «Nhật ký quyết định».
Không tạo thêm tệp README hay Markdown rải rác trong repo.

---

## 4. Hướng dẫn chạy và kiểm thử

### Kiểm tra tính nhất quán của Taxonomy
Chạy script sau từ thư mục gốc của repository để xác thực rằng toàn bộ 246 kỹ năng trong taxonomy đều xuất hiện trong tập dữ liệu mẫu và có số lần quan sát chính xác:

```bash
python scripts/recount_taxonomy.py --check
```

### Thu thập dữ liệu mẫu
Để chạy crawler thu thập dữ liệu mẫu từ ITviec:

```bash
python src/crawler/sample_crawler.py
```
Dữ liệu thu thập sẽ được ghi vào `data/sample/sample_jobs.jsonl` và nhật ký sẽ ghi vào `data/sample/crawl_log_sample.csv`.

### Điều phối pipeline và kiểm thử tích hợp

```powershell
python -m pip install -r requirements.txt
python -m pytest tests/integration -q
python -m src.pipeline --config config/pipeline.json --stage extract
```

Khung tích hợp nằm ở `src/pipeline/`, hỗ trợ chạy riêng `clean`, `rq1`, `extract`,
`analysis` hoặc toàn chuỗi với `--stage all`. Cấu hình `config/pipeline.json` gọi
module thật của cleaner/RQ1 (`src/cleaner`), parser (`src/parser`) và phân tích
(`src/analysis`). Kiểm thử tích hợp dùng module giả lập, không thay thế nghiệm thu nghiên cứu.

Phân công, hợp đồng giữa các khâu và API bàn giao: `report/main.tex` mục 4.1.

### Trích xuất kỹ năng và đánh giá

```powershell
python -m pip install -r requirements.txt
python -m pytest tests/parser -q
python -m src.parser preview --input data/sample/sample_jobs.jsonl --output-dir data/features/development
python -m src.parser evaluate --gold data/evaluation/gold_jobs.draft.jsonl --output-dir reports/skill_extraction/tune --subset tune
```

Recount và pipeline dùng chung matcher trong `src/parser/`. Gold kỹ năng, quy trình duyệt, chia
tune/holdout và kết quả P/R/F1: `report/main.tex` mục 4.4 và 5.1. Nhãn nháp do trợ lý gán, chờ người duyệt.

### Gán nhãn vai trò (mẫu v2, bốn nguồn)

```powershell
python scripts/sample_role_labeling.py                  # data/labels/role_sample.csv: 300 tin theo tầng nguồn × hợp lệ/bị loại
python tools/role_labeling/build.py                     # tools/role_labeling/index.html (không commit)
python scripts/merge_role_labels.py                     # gộp tệp JSON trong data/labels/role_reviews/, tính kappa
```

Vai trò: DA, DE, DS, MLE, AIE, OTHER. Hướng dẫn: `config/role_guideline_data_ai.md`.

### Nhiệm vụ 1–3 và ứng dụng web

```powershell
python scripts/freeze_data.py --check                   # đang chạy trên đúng bộ dữ liệu đã chốt?
python -m src.tasks --config config/pipeline_itviec.json
python -m app.server                                    # mở http://127.0.0.1:8765
```

`python -m src.tasks` đọc bảng sạch và kỹ năng của đường ống, nhãn người ở `data/labels/role_labels.csv`
(chưa có thì chạy trên nhãn yếu suy từ chức danh, chỉ để thử) và mức yêu cầu do người duyệt điền ở
`data/evaluation/gold_levels.csv` (lần đầu chạy sẽ tạo bản nháp). Kết quả ghi vào `reports/tasks/`:

| Thư mục/tệp | Nội dung |
|---|---|
| `task1/scores.csv` | Nhiệm vụ 1: macro-F1, khoảng tin cậy 95%, hiệu so với mốc chức danh của từng phương pháp |
| `task1/per_class.csv`, `confusion_*.csv`, `job_roles.csv` | F1 từng vai trò, ma trận nhầm, vai trò gán cho mọi tin |
| `task2/requirement_level.json` | Nhiệm vụ 2A: F1 của ba cách xác định mức bắt buộc/ưu tiên/chỉ nhắc |
| `task2/role_skills.csv`, `core_skills.json` | Nhiệm vụ 2B: kỹ năng cốt lõi, có thì tốt, đặc trưng và độ ổn định |
| `task3/recommendation.json` | Nhiệm vụ 3: Recall@5 khi che kỹ năng, so với mốc phổ biến nhất |
| `summary.json`, `app_bundle.pkl` | Tóm tắt, điều kiện chấp nhận; gói dữ liệu cho ứng dụng |

Mốc LLM (tuỳ chọn, cần `ANTHROPIC_API_KEY`, gửi văn bản tin ra API bên ngoài):
`python -m src.tasks.llm_baseline`. Mốc danh sách kỹ năng công khai cho Nhiệm vụ 3: điền
`config/public_role_skills.csv` (role, rank, skill, source) trước khi xem kết quả.


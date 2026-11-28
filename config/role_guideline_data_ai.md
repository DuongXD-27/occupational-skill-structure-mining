# Hướng dẫn gán vai trò cho tin tuyển dụng Data/AI (bản data-ai-v2, 28/11/2026)

Dùng cho người gán (tools/role_labeling) và cho mốc LLM (src/tasks/llm_baseline.py). Chỉ đọc phần mô tả
và yêu cầu của tin; chức danh và tên công ty bị ẩn để không bị tên gọi dẫn dắt.

**Câu hỏi quyết định: đầu ra chính hằng ngày của người này là gì?** Chọn một vai trò chính; nếu tin thật
sự lai hai việc ngang nhau thì thêm vai trò phụ. Phân vân thì đánh dấu "phân vân" và ghi lý do.

## Sáu vai trò

| Mã | Vai trò | Đầu ra chính | Dấu hiệu |
|---|---|---|---|
| DA | Phân tích dữ liệu & BI | Báo cáo, dashboard, phân tích trả lời câu hỏi kinh doanh | SQL để truy vấn, Excel, Power BI, Tableau, Looker, KPI, insight, đề xuất cho kinh doanh |
| DE | Kỹ nghệ dữ liệu | Đường ống và nền tảng dữ liệu cho người khác dùng | ETL/ELT, pipeline, Spark, Airflow, dbt, kho/hồ dữ liệu, mô hình hoá dữ liệu cho phân tích, chất lượng và quản trị dữ liệu |
| DS | Khoa học dữ liệu | Mô hình thống kê/dự đoán để ra quyết định | Thống kê, A/B test, dự báo, mô hình rủi ro/tín dụng, kiểm định mô hình, phân khúc khách hàng |
| MLE | Kỹ sư học máy (gồm MLOps) | Mô hình ML/DL được huấn luyện, tối ưu và chạy trong sản phẩm | Huấn luyện, fine-tune, PyTorch/TensorFlow, computer vision, NLP, triển khai và vận hành mô hình, nền tảng phục vụ mô hình (inference, MLOps, LLMOps) |
| AIE | Kỹ sư ứng dụng AI (LLM) | Tính năng/sản phẩm xây trên mô hình có sẵn | Gọi LLM API, RAG, embedding, vector DB, agent, prompt, đánh giá và an toàn hệ thống AI |
| OTHER | Không phải việc Data/AI | Mọi thứ khác | Phát triển phần mềm, kiểm thử, DevOps, bảo mật, BA nghiệp vụ, DBA, quản lý sản phẩm/dự án, kinh doanh |

## Các cặp dễ nhầm

- **DA và DE.** Viết SQL để *trả lời câu hỏi* là DA; viết pipeline để *đưa dữ liệu đến nơi người khác dùng* là DE.
  Dashboard là sản phẩm cuối thì DA; kho dữ liệu là sản phẩm cuối thì DE.
- **DA và DS.** Mô tả chuyện đã xảy ra (báo cáo, phân tích nguyên nhân) là DA; dự đoán hay ước lượng tác động
  bằng mô hình là DS.
- **DS và MLE.** Mô hình để *ra quyết định* (một báo cáo, một chính sách tín dụng) là DS; mô hình *chạy trong sản
  phẩm* và cần triển khai, theo dõi là MLE.
- **MLE và AIE.** Tự huấn luyện hay fine-tune mô hình là MLE; dùng mô hình có sẵn qua API, RAG, agent là AIE.
  Vận hành nền tảng phục vụ mô hình (LLM inference platform, RAG pipeline, giám sát mô hình) là MLE.
- **AIE và OTHER.** AI là *đối tượng* của công việc (làm ra tính năng AI) thì AIE; AI chỉ là *công cụ* giúp làm
  việc nhanh hơn (Copilot, Cursor, Claude Code, ChatGPT; "biết dùng AI là lợi thế") thì OTHER.
  Kiểm thử hay đánh giá mà phạm vi *chỉ gồm hệ thống AI* (red-teaming, jailbreak, an toàn LLM) là AIE;
  QA hay bảo mật chung có thêm ứng dụng AI trong danh sách đối tượng là OTHER.
- **DE và OTHER (DBA).** Dữ liệu phục vụ *phân tích, báo cáo, mô hình* là Data; dữ liệu phục vụ *ứng dụng chạy*
  (thiết kế bảng cho ứng dụng, tối ưu truy vấn cho API, backup, HA, replication, quản trị CSDL) là OTHER.
- **DA và OTHER (BA).** BA viết BRD/SRS, user story, quy trình là OTHER; BA mà việc chính là SQL và dashboard là DA.
- **Phần Data/AI dưới khoảng 1/3 công việc** (backend có làm thêm vài báo cáo; dev "biết tích hợp LLM API là
  lợi thế") thì OTHER.

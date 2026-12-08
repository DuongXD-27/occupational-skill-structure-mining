from src.data_ai_terms import body_skill_evidence, fold, has_body_evidence, is_data_ai_title


def test_fold_removes_vietnamese_accents():
    assert fold("Chuyên Viên Phân Tích Dữ Liệu") == "chuyen vien phan tich du lieu"


def test_titles_with_data_ai_terms():
    for t in ["Data Analyst", "Chuyên Viên Phân Tích Dữ Liệu", "Chuyen vien phan tich du lieu",
              "Kỹ Sư AI / AI Engineer", "A.I Engineer Intern", "Chuyên viên BI", "MLOps Engineer",
              "Kỹ sư học máy", "Senior Risk Modeling - Kiểm định mô hình", "CV Quản lý rủi ro mô hình", "Chuyên viên phân tích định lượng",
              "Business Intelligence Executive", "Big Data Engineer"]:
        assert is_data_ai_title(t), t


def test_titles_without_data_ai_terms():
    for t in ["Điều Dưỡng Viên", "Tài Xế Xe Tải - Bằng B2", "Quản Lý Nhà Hàng", "Chuyên Viên C&B",
              "Nhân Viên Telesale - 100% Data Có Sẵn", "Nhân viên kinh doanh - data khách hàng sẵn",
              "Data Entry Clerk", "Kế Toán Tổng Hợp", "Software Engineer", "Giám đốc nhà máy"]:
        assert not is_data_ai_title(t), t


def test_body_evidence_needs_three_skills_two_specific():
    assert has_body_evidence("Thành thạo Python, SQL; biết Airflow là lợi thế")
    assert not has_body_evidence("Thành thạo Python và SQL")                     # only 2 skills
    assert not has_body_evidence("Dùng SQL, Power BI và Python làm báo cáo tài chính")  # 1 specific skill
    assert not has_body_evidence("Sử dụng SQL và Power BI để làm báo cáo")      # generic tools only
    assert not has_body_evidence("Thành thạo Excel, báo cáo thống kê kho")
    assert body_skill_evidence("pyspark và kho dữ liệu") == ["data warehouse", "spark"]

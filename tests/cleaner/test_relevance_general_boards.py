from src.cleaner.relevance import classify_relevance

LONG = "Mô tả công việc chi tiết " * 5


def run(title, jd=LONG, jr=LONG, source="CareerViet"):
    return classify_relevance(title, title, jd, jr, source=source)


def test_general_board_keeps_data_title():
    rel, reason, flags = run("Chuyên Viên Phân Tích Dữ Liệu (BI)")
    assert rel and reason is None and "BODY_EVIDENCE_ONLY" not in flags


def test_general_board_rejects_without_evidence():
    rel, reason, _ = run("Điều Dưỡng Viên", jr=LONG + " Có chứng chỉ hành nghề. Báo cáo cho trưởng khoa.")
    assert not rel and reason == "NO_DATA_AI_EVIDENCE"


def test_general_board_keeps_body_evidence_with_flag():
    rel, reason, flags = run("Chuyên viên Khối Quản trị rủi ro",
                             jr=LONG + " Thành thạo Python, SQL, scikit-learn và Airflow để xây mô hình.")
    assert rel and "BODY_EVIDENCE_ONLY" in flags


def test_general_board_has_no_keep_by_default():
    # Old flow would keep this with MANUAL_REVIEW_REQUIRED; general boards must not.
    rel, reason, flags = run("Nhân viên vận hành", jd=LONG, jr=LONG)
    assert not rel and "MANUAL_REVIEW_REQUIRED" not in flags


def test_telesale_with_data_word_rejected():
    rel, reason, _ = run("Nhân Viên Telesale - 100% Data Có Sẵn", jr=LONG + " data có sẵn, lương cao")
    assert not rel


def test_itviec_uses_the_same_strict_rule():
    # 26/11/2026: bốn nguồn lọc cùng một luật.
    rel, reason, _ = classify_relevance("Backend Developer (Java)", "Backend Developer (Java)", LONG,
                                        LONG + " Biết dùng ChatGPT, AI là lợi thế.", source="ITviec")
    assert not rel and reason in ("NO_DATA_AI_EVIDENCE", "NOT_DATA_AI_ROLE")
    rel, _, _ = classify_relevance("Senior Data Engineer", "Senior Data Engineer", LONG, LONG, source="ITviec")
    assert rel


def test_without_source_runs_original_rule():
    rel, reason, flags = classify_relevance("Nhân viên vận hành", "Nhân viên vận hành", LONG, LONG)
    assert rel and "MANUAL_REVIEW_REQUIRED" in flags


def test_ai_software_engineer_titles_are_not_excluded():
    for title in ["AI Software Engineer", "Jr/Mid AI Software Engineer (Python/ AI Integration)",
                  "Principal Software Engineer (LLM Agents)", "Senior Back-End Developer (Python, AI/ML, Integration)",
                  "AI Operations Manager"]:
        rel, reason, _ = classify_relevance(title, title, LONG, LONG, source="ITviec")
        assert rel, (title, reason)


def test_plain_software_titles_still_excluded():
    for title in ["Software Engineer (Java)", "Backend Developer (Java/Spring Boot/SQL/Kafka)",
                  "AI-Augmented Software Engineer (.NET & AI Agents)"]:
        rel, _, _ = classify_relevance(title, title, LONG, LONG + " Python, SQL, Kafka", source="ITviec")
        assert not rel, title

import pandas as pd

from src.cleaner.duplicates import detect_cross_source_duplicates

JD = ("Xây dựng và vận hành pipeline dữ liệu trên Spark và Airflow cho khối dữ liệu ngân hàng, "
      "thiết kế kho dữ liệu, đảm bảo chất lượng dữ liệu, phối hợp với đội phân tích. ") * 3
REQ = "Tối thiểu 3 năm kinh nghiệm Python, SQL, Spark, Kafka; ưu tiên có kinh nghiệm ngân hàng. " * 3
OTHER = "Phát triển dashboard Power BI cho phòng bán lẻ, viết SQL, phân tích doanh số theo vùng. " * 6


def frame(rows):
    df = pd.DataFrame(rows)
    df["duplicate_flag"] = False
    df["duplicate_group_id"] = None
    df["quality_flags"] = [[] for _ in range(len(df))]
    return df


def test_same_posting_on_two_sites_is_flagged_and_earliest_kept():
    df = frame([
        dict(job_id="b", source="CareerViet", crawl_timestamp="2026-11-13", job_description=JD,
             job_requirements=REQ, normalized_location="Hà Nội"),
        dict(job_id="a", source="ITviec", crawl_timestamp="2026-11-03", job_description=JD,
             job_requirements=REQ, normalized_location="Hà Nội"),
        dict(job_id="c", source="TopCV", crawl_timestamp="2026-11-12", job_description=OTHER,
             job_requirements=OTHER, normalized_location="Hà Nội"),
    ])
    detect_cross_source_duplicates(df)
    got = df.set_index("job_id")
    assert not got.at["a", "duplicate_flag"]
    assert got.at["b", "duplicate_flag"] and got.at["b", "duplicate_group_id"] == "a"
    assert "DUPLICATE_CROSS_SOURCE" in got.at["b", "quality_flags"]
    assert not got.at["c", "duplicate_flag"]


def test_same_source_and_different_city_not_flagged():
    df = frame([
        dict(job_id="a", source="ITviec", crawl_timestamp="1", job_description=JD, job_requirements=REQ,
             normalized_location="Hà Nội"),
        dict(job_id="b", source="ITviec", crawl_timestamp="2", job_description=JD, job_requirements=REQ,
             normalized_location="Hà Nội"),
        dict(job_id="c", source="JobsGO", crawl_timestamp="3", job_description=JD, job_requirements=REQ,
             normalized_location="Hồ Chí Minh"),
    ])
    detect_cross_source_duplicates(df)
    assert not df["duplicate_flag"].any()

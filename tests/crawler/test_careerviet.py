"""Kiểm thử offline cho CareerViet. HTML mẫu tự dựng theo cấu trúc khảo sát
ngày 2026-11-13 (không chép nội dung tin thật)."""

import json

from src.crawler import careerviet
from src.crawler.main import CrawlerRunner
from tests.crawler.test_crawler import SCHEMA_22

LISTING = """<html><head><title>Tuyển dụng 124 việc làm Data Analyst - CareerViet.vn</title></head><body>
<h1>124 việc làm Data Analyst</h1>
<div class="job-item"><h2><a class="job_link" data-id="35C8D283"
  href="/vi/tim-viec-lam/data-analyst-tableau.35C8D283.html?utm=x" title="DATA ANALYST (TABLEAU)">DATA ANALYST (TABLEAU)</a></h2></div>
<div class="job-item"><h2><a class="job_link" data-id="35C8D78A"
  href="https://careerviet.vn/vi/tim-viec-lam/chuyen-vien-esg-data-analyst.35C8D78A.html" title="Chuyên Viên ESG (Data Analyst)">Chuyên Viên ESG</a></h2></div>
<div class="job-item"><a href="/vi/nha-tuyen-dung/acme.1.html">Công ty</a></div>
<div class="pagination"><ul><li class="active"><a role="button">1</a></li><li><a role="button">2</a></li><li><a role="button">3</a></li></ul></div>
</body></html>"""

JOB_LD = {
    "@context": "http://schema.org/",
    "@type": "JobPosting",
    "title": "DATA ANALYST (TABLEAU)",
    "description": "<ul><li>Xây dựng dashboard Tableau</li></ul><p>Yêu cầu công việc</p>"
                   "<ul><li>3 năm kinh nghiệm SQL</li></ul><p>Quyền lợi</p><ul><li>Thưởng</li></ul>",
    "datePosted": "2026-11-12T20:00:13.595Z",
    "hiringOrganization": {"@type": "Organization", "name": "HCI Group"},
    "jobLocation": {"@type": "Place", "address": {
        "@type": "PostalAddress", "addressLocality": "Hà Nội", "addressRegion": "Quận Thanh Xuân"}},
    "experienceRequirements": {"@type": "OccupationalExperienceRequirements", "monthsOfExperience": 36},
    "identifier": {"@type": "PropertyValue", "value": "35C8D283"},
}

DETAIL = f"""<html><head><script type="application/ld+json">{json.dumps(JOB_LD, ensure_ascii=False)}</script></head>
<body><h1> DATA ANALYST (TABLEAU) </h1>
<div class="detail-row reset-bullet"><h2 class="detail-title">Mô tả Công việc</h2>
<div><ul><li>Xây dựng  dashboard Tableau</li><li>Viết SQL</li></ul></div></div>
<div class="detail-row reset-bullet"><h2 class="detail-title">Yêu Cầu Công Việc</h2>
<div><p>Yêu cầu công việc</p><ul><li>3 năm kinh nghiệm SQL</li></ul>
<p>Quyền lợi</p><ul><li>Thưởng nóng</li></ul></div></div>
<div class="detail-row info-place-detail"><h2 class="detail-title">Địa điểm làm việc</h2>
<div class="place-name"><div class="place"> Hà Nội </div></div></div>
</body></html>"""


def test_listing_cards_and_total():
    cards, total = careerviet.parse_listing(LISTING)
    assert cards == [
        ("https://careerviet.vn/vi/tim-viec-lam/data-analyst-tableau.35C8D283.html", "DATA ANALYST (TABLEAU)"),
        ("https://careerviet.vn/vi/tim-viec-lam/chuyen-vien-esg-data-analyst.35C8D78A.html", "Chuyên Viên ESG (Data Analyst)"),
    ]
    assert total == 124
    assert careerviet.source_job_id_from_url(cards[0][0]) == "35C8D283"


def test_page_url_pattern():
    seed = "https://careerviet.vn/viec-lam/data-analyst-k-vi.html"
    assert careerviet.page_url(seed, 1) == seed
    assert careerviet.page_url(seed, 2) == "https://careerviet.vn/viec-lam/data-analyst-k-trang-2-vi.html"


def test_detail_record_22_fields_and_benefits_removed():
    url = "https://careerviet.vn/vi/tim-viec-lam/data-analyst-tableau.35C8D283.html?utm=x"
    ok, rec, err = careerviet.parse_careerviet_html(DETAIL, url, "2026-11-13T00:00:00+00:00")
    assert ok, err
    assert list(rec) == SCHEMA_22
    assert rec["source"] == "CareerViet"
    assert rec["source_url"] == "https://careerviet.vn/vi/tim-viec-lam/data-analyst-tableau.35C8D283.html"
    assert rec["source_job_id"] == "35C8D283"
    assert rec["raw_job_title"] == " DATA ANALYST (TABLEAU) "
    assert rec["company"] == "HCI Group"
    assert rec["raw_location"] == " Hà Nội "
    assert rec["raw_experience"] == "36 months"
    assert rec["posted_date"] == "2026-11-12"
    assert "dashboard Tableau" in rec["job_description"]
    assert "3 năm kinh nghiệm SQL" in rec["job_requirements"]
    assert "Thưởng nóng" not in rec["job_requirements"]


def test_detail_without_text_rejected():
    ok, rec, err = careerviet.parse_careerviet_html(
        "<h1>Data Engineer</h1>", "https://careerviet.vn/vi/tim-viec-lam/x.ABC12345.html", "t"
    )
    assert not ok and rec is None and "job_description" in err


class _Fetcher:
    def __init__(self, pages):
        self.pages = pages

    def fetch(self, url):
        return self.pages.get(url, (404, "", None))

    def sleep_polite(self, *a):
        pass


def test_runner_crawls_careerviet(tmp_path):
    seed = "https://careerviet.vn/viec-lam/data-analyst-k-vi.html"
    d1 = "https://careerviet.vn/vi/tim-viec-lam/data-analyst-tableau.35C8D283.html"
    pages = {seed: (200, LISTING, None), d1: (200, DETAIL, None)}
    r = CrawlerRunner(
        str(tmp_path / "out.jsonl"),
        str(tmp_path / "log.csv"),
        source="careerviet",
        parser_version=careerviet.PARSER_VERSION,
        seed_urls=[seed],
    )
    r.fetcher = r.listing.fetcher = _Fetcher(pages)
    r.run()
    rows = [json.loads(line) for line in (tmp_path / "out.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1 and rows[0]["source"] == "CareerViet"

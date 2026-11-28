"""Kiểm thử offline cho JobsGO. HTML mẫu tự dựng theo cấu trúc khảo sát
ngày 2026-11-13 (không chép nội dung tin thật)."""

import json

from src.crawler import jobsgo
from src.crawler.main import CrawlerRunner
from tests.crawler.test_crawler import SCHEMA_22

LISTING = """<html><head><title>Tuyển dụng 26 việc làm Data Analyst T11/2026 | JobsGO</title></head><body>
<div class="job-card" data-id="2156676"><h3 class="job-title"><a
  href="https://jobsgo.vn/viec-lam/data-analytics-executive-supervisor-29319016376.html#rc=job_list__item"
  title="Data Analytics Executive / Supervisor">Data Analytics Executive</a></h3></div>
<div class="job-card" data-id="2181435"><h3 class="job-title"><a
  href="https://jobsgo.vn/viec-lam/ky-su-ai-ai-engineer-29655218837.html"
  title="Kỹ Sư AI / AI Engineer">Kỹ Sư AI</a></h3></div>
</body></html>"""

JOB_LD = {
    "@context": "https://schema.org",
    "@type": "JobPosting",
    "title": "Kỹ Sư AI / AI Engineer",
    "datePosted": "2026-11-05T10:55:17+0700",
    "identifier": {"@type": "PropertyValue", "name": "Công Ty Cổ Phần I-soft", "value": "2181435"},
    "hiringOrganization": {"@type": "Organization", "name": "Công Ty Cổ Phần I-soft"},
    "description": "<p><strong>Mô tả công việc</strong></p><ul><li>Triển khai Computer Vision</li></ul>"
                   "<p><strong>Yêu cầu công việc</strong></p><ul><li>Thành thạo Python</li></ul>"
                   "<p><strong>Quyền lợi được hưởng</strong></p><ul><li>Thưởng dự án</li></ul>",
    "jobLocation": [{"@type": "Place", "address": {
        "@type": "PostalAddress", "addressLocality": "Thủ Đức", "addressRegion": "Hồ Chí Minh"}}],
    "experienceRequirements": {"@type": "OccupationalExperienceRequirements", "monthsOfExperience": 12},
}

DETAIL = f"""<html><head><script type="application/ld+json">{json.dumps(JOB_LD, ensure_ascii=False)}</script></head>
<body><h1> Kỹ Sư AI / AI Engineer </h1>
<div class="job-detail-card">
<h3 class="section-title">Mô tả công việc:</h3>
<div><ul><li>Triển khai  Computer Vision</li></ul></div>
<h3 class="section-title">Yêu cầu công việc:</h3>
<div><ul><li>Thành thạo Python</li></ul></div>
<h3 class="section-title">Quyền lợi được hưởng:</h3>
<div><ul><li>Thưởng dự án</li></ul></div>
</div></body></html>"""


def test_listing_cards_and_total():
    cards, total = jobsgo.parse_listing(LISTING)
    assert cards == [
        ("https://jobsgo.vn/viec-lam/data-analytics-executive-supervisor-29319016376.html", "Data Analytics Executive / Supervisor"),
        ("https://jobsgo.vn/viec-lam/ky-su-ai-ai-engineer-29655218837.html", "Kỹ Sư AI / AI Engineer"),
    ]
    assert total == 26
    assert jobsgo.source_job_id_from_url(cards[1][0]) == "29655218837"


def test_page_url_pattern():
    seed = "https://jobsgo.vn/tim-viec-lam-data-scientist.html"
    assert jobsgo.page_url(seed, 1) == seed
    assert jobsgo.page_url(seed, 2) == "https://jobsgo.vn/tim-viec-lam-data-scientist.html?p=2"


def test_detail_record_22_fields_and_benefits_removed():
    url = "https://jobsgo.vn/viec-lam/ky-su-ai-ai-engineer-29655218837.html#rc=x"
    ok, rec, err = jobsgo.parse_jobsgo_html(DETAIL, url, "2026-11-13T00:00:00+00:00")
    assert ok, err
    assert list(rec) == SCHEMA_22
    assert rec["source"] == "JobsGO"
    assert rec["source_url"] == "https://jobsgo.vn/viec-lam/ky-su-ai-ai-engineer-29655218837.html"
    assert rec["source_job_id"] == "29655218837"
    assert rec["raw_job_title"] == " Kỹ Sư AI / AI Engineer "
    assert rec["company"] == "Công Ty Cổ Phần I-soft"
    assert rec["raw_location"] == "Thủ Đức, Hồ Chí Minh"
    assert rec["raw_experience"] == "12 months"
    assert rec["posted_date"] == "2026-11-05"
    assert "Computer Vision" in rec["job_description"]
    assert "Python" in rec["job_requirements"]
    assert "Thưởng dự án" not in rec["job_requirements"]


def test_detail_without_text_rejected():
    ok, rec, err = jobsgo.parse_jobsgo_html(
        "<h1>Data Engineer</h1>", "https://jobsgo.vn/viec-lam/x-12345678.html", "t"
    )
    assert not ok and rec is None and "job_description" in err


class _Fetcher:
    def __init__(self, pages):
        self.pages = pages

    def fetch(self, url):
        return self.pages.get(url, (404, "", None))

    def sleep_polite(self, *a):
        pass


def test_runner_crawls_jobsgo(tmp_path):
    seed = "https://jobsgo.vn/tim-viec-lam-data-analyst.html"
    d1 = "https://jobsgo.vn/viec-lam/ky-su-ai-ai-engineer-29655218837.html"
    pages = {seed: (200, LISTING, None), d1: (200, DETAIL, None)}
    r = CrawlerRunner(
        str(tmp_path / "out.jsonl"),
        str(tmp_path / "log.csv"),
        source="jobsgo",
        parser_version=jobsgo.PARSER_VERSION,
        seed_urls=[seed],
    )
    r.fetcher = r.listing.fetcher = _Fetcher(pages)
    r.run()
    rows = [json.loads(line) for line in (tmp_path / "out.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1 and rows[0]["source"] == "JobsGO"

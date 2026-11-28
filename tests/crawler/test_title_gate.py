"""Lọc thẻ tin theo chức danh ở trang tìm kiếm của các trang đa ngành."""
from src.crawler import careerviet, jobsgo


class StubFetcher:
    def __init__(self, pages):
        self.pages = pages          # url -> html
        self.calls = []

    def fetch(self, url, **_):
        self.calls.append(url)
        html = self.pages.get(url)
        return (200, html, None) if html else (404, None, "not found")

    def sleep_polite(self):
        pass


def jobsgo_page(titles, start):
    cards = "".join(
        f'<div class="job-card" data-id="{start + i}"><h3 class="job-title">'
        f'<a href="https://jobsgo.vn/viec-lam/x-{start + i}.html" title="{t}">{t}</a></h3></div>'
        for i, t in enumerate(titles))
    return f"<html><head><title>Tuyển dụng</title></head><body>{cards}</body></html>"


def test_jobsgo_skips_off_topic_cards_and_stops_on_fallback_pages():
    seed = "https://jobsgo.vn/viec-lam-data-scientist.html"
    pages = {
        seed: jobsgo_page(["Data Scientist", "Điều Dưỡng Viên"], 29000000000),
        seed + "?p=2": jobsgo_page(["Tài Xế Xe Tải", "Quản Lý Nhà Hàng"], 29100000000),
        seed + "?p=3": jobsgo_page(["Thợ Cơ Khí", "Kế Toán"], 29200000000),
        seed + "?p=4": jobsgo_page(["Data Engineer"], 29300000000),
    }
    f = StubFetcher(pages)
    crawler = jobsgo.JobsGOListingCrawler(f, [seed])
    got = [t for _, _, t in crawler.iter_job_targets()]
    assert got == ["Data Scientist"]
    assert crawler.total_off_topic_skipped == 5
    assert seed + "?p=4" not in f.calls          # dừng sau 2 trang lệch chủ đề liên tiếp


def test_jobsgo_gate_can_be_disabled():
    seed = "https://jobsgo.vn/viec-lam-data-scientist.html"
    f = StubFetcher({seed: jobsgo_page(["Data Scientist", "Điều Dưỡng Viên"], 29000000000)})
    crawler = jobsgo.JobsGOListingCrawler(f, [seed], title_gate=False)
    assert len(list(crawler.iter_job_targets())) == 2


def test_careerviet_gate_applies():
    assert careerviet.CareerVietListingCrawler(StubFetcher({}), []).title_gate is True

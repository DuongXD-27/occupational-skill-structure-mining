"""
Main CLI entrypoint for the Data & AI Job Crawler.
Supports CLI arguments for output data, logs, and max job limit.
Maintains in-memory deduplication and writes records in the 22-field schema (report/main.tex §3.3).
Outputs full summary metrics upon completion.
"""

import argparse
import csv
import json
import os
import sys
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set

from src.crawler.fetcher import AccessBlockedError, PoliteFetcher, detect_block
from src.crawler.listing import DEFAULT_SEED_URLS, ListingCrawler
from src.crawler.parser import parse_job_html
from src.crawler import careerviet, jobsgo, topcv

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

LOG_HEADER = [
    "source",
    "source_url",
    "crawl_timestamp",
    "status",
    "http_status",
    "error_type",
    "error_message",
    "parser_version",
]


class CrawlerRunner:
    """Orchestrates listing discovery, detail page fetching, parsing, and logging."""

    def __init__(
        self,
        output_data: str,
        output_log: str,
        max_jobs: Optional[int] = None,
        parser_version: str = "v0.3",
        delay_min: float = 1.5,
        delay_max: float = 2.5,
        seed_urls: Optional[List[str]] = None,
        source: str = "itviec",
        include_broad: bool = False,
        title_gate: bool = True,
        engine: str = "http",
        headless: bool = True,
        user_data_dir: Optional[str] = None,
        resume: bool = False,
        max_pages_per_seed: Optional[int] = None,
    ):
        self.output_data = output_data
        self.output_log = output_log
        self.max_jobs = max_jobs
        self.parser_version = parser_version
        self.resume = resume
        if engine == "browser":
            from src.crawler.browser_fetcher import BrowserFetcher

            self.fetcher = BrowserFetcher(
                delay_min=delay_min,
                delay_max=delay_max,
                headless=headless,
                user_data_dir=user_data_dir,
            )
        elif engine == "http":
            self.fetcher = PoliteFetcher(delay_min=delay_min, delay_max=delay_max)
        else:
            raise ValueError(f"Engine không hỗ trợ: {engine}")
        if source == "topcv":
            self.source_name = topcv.SOURCE
            self.listing = topcv.TopCVListingCrawler(self.fetcher, seed_urls, include_broad=include_broad)
            if max_pages_per_seed is not None:
                self.listing.max_pages_per_seed = max_pages_per_seed
            self.parse = topcv.parse_topcv_html
        elif source == "careerviet":
            self.source_name = careerviet.SOURCE
            self.listing = careerviet.CareerVietListingCrawler(
                self.fetcher,
                seed_urls,
                max_pages_per_seed=max_pages_per_seed or 50,
            )
            self.parse = careerviet.parse_careerviet_html
        elif source == "jobsgo":
            self.source_name = jobsgo.SOURCE
            self.listing = jobsgo.JobsGOListingCrawler(
                self.fetcher,
                seed_urls,
                max_pages_per_seed=max_pages_per_seed or 20,
            )
            self.parse = jobsgo.parse_jobsgo_html
        elif source == "itviec":
            self.source_name = "ITviec"
            self.listing = ListingCrawler(self.fetcher, seed_urls=seed_urls)
            self.parse = parse_job_html
        else:
            raise ValueError(f"Nguồn không hỗ trợ: {source}")
        if source in ("topcv", "careerviet", "jobsgo"):
            # Trang đa ngành: bỏ thẻ tin không có từ khoá Data/AI trong chức danh.
            self.listing.title_gate = title_gate

        # In-memory deduplication sets
        self.seen_urls: Set[str] = set()
        self.seen_job_ids: Set[str] = set()

        # Metrics tracking
        self.saved_records_count = 0
        self.failed_requests_count = 0
        self.blocked: Optional[AccessBlockedError] = None

    def init_storage(self):
        """Prepare output files and write header to log CSV.

        With `resume=True`, load the already-collected records, keep the log and
        append only new records; otherwise both files are recreated.
        """
        out_dir = os.path.dirname(self.output_data)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        log_dir = os.path.dirname(self.output_log)
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)

        if self.resume and os.path.exists(self.output_data):
            with open(self.output_data, encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    record = json.loads(line)
                    self.seen_urls.add(record["source_url"])
                    self.seen_job_ids.add(record["job_id"])
                    self.saved_records_count += 1
            if not os.path.exists(self.output_log):
                with open(self.output_log, "w", encoding="utf-8", newline="") as f:
                    csv.writer(f).writerow(LOG_HEADER)
            print(f"[Tiếp tục] Đã nạp {self.saved_records_count} bản ghi từ {self.output_data}")
            return

        with open(self.output_log, "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(LOG_HEADER)

        with open(self.output_data, "w", encoding="utf-8") as f:
            pass

    def log_result(
        self,
        source_url: str,
        status: str,
        http_status: Optional[int] = None,
        error_type: Optional[str] = None,
        error_message: Optional[str] = None,
        crawl_timestamp: Optional[str] = None,
    ):
        """Append a record to the crawl log CSV according to Schema §15."""
        ts = crawl_timestamp or datetime.now(timezone.utc).isoformat()
        if status == "FAILURE":
            self.failed_requests_count += 1

        with open(self.output_log, "a", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([
                self.source_name,
                source_url,
                ts,
                status,
                http_status if http_status is not None else "",
                error_type or "",
                error_message or "",
                self.parser_version,
            ])

    def print_summary(self):
        """Print post-run summary metrics as required by project specifications."""
        print("\n" + "=" * 60)
        print("         BÁO CÁO TỔNG KẾT THU THẬP DỮ LIỆU (CRAWL SUMMARY)        ")
        print("=" * 60)
        print("\n1. Số trang danh sách đã quét theo từng URL hạt giống:")
        for seed_url, pages in self.listing.pages_scanned_per_seed.items():
            print(f"   - {seed_url}: {pages} trang")

        print(f"\n2. Tổng số URL chi tiết phát hiện được: {self.listing.total_discovered_urls}")
        print(f"3. Tổng số URL trùng lặp đã bỏ qua: {self.listing.total_duplicates_skipped}")
        print(f"4. Tổng số bản ghi ghi thành công vào dataset ({self.output_data}): {self.saved_records_count}")
        print(f"5. Tổng số yêu cầu thất bại ghi nhận trong log ({self.output_log}): {self.failed_requests_count}")
        print("=" * 60 + "\n")

    def run(self):
        """Execute the crawling workflow."""
        self.init_storage()
        print(f"=== Bắt đầu thu thập dữ liệu việc làm Data & AI ===")
        print(f"Dữ liệu đích: {self.output_data}")
        print(f"Nhật ký crawl: {self.output_log}")
        print(f"Giới hạn số tin: {self.max_jobs or 'Toàn bộ khả dụng (Exhaustive)'}")
        print(f"Phiên bản parser: {self.parser_version}\n")

        # --max-jobs giới hạn số bản ghi lưu được (kiểm tra ở vòng lặp dưới), không giới hạn
        # số URL mục tiêu: một trang chi tiết lỗi không được chiếm chỗ của tin hợp lệ.
        job_targets = self.listing.iter_job_targets()

        try:
            try:
                self._crawl(job_targets)
            except AccessBlockedError as exc:
                # Nguồn chặn truy cập (HTTP 401/403/503 hoặc thử thách chống bot):
                # dừng toàn bộ đợt thu thập, không thử vượt qua (report/main.tex §1.4, §3.1).
                self.blocked = exc
                print(f"\n[DỪNG] {exc}. Kết thúc đợt thu thập theo quy định nguồn dữ liệu.")
                self.log_result(
                    source_url=exc.url,
                    status="FAILURE",
                    http_status=exc.status,
                    error_type="ACCESS_BLOCKED",
                    error_message=exc.reason,
                )
        finally:
            close = getattr(self.fetcher, "close", None)
            if callable(close):
                close()

        self.print_summary()

    def _crawl(self, job_targets):
        for detail_url, source_job_key, card_title in job_targets:
            if self.max_jobs is not None and self.saved_records_count >= self.max_jobs:
                print(f"\nĐã đạt chỉ tiêu tối đa {self.max_jobs} bản ghi. Kết thúc.")
                break

            # In-memory deduplication check
            if detail_url in self.seen_urls:
                continue
            self.seen_urls.add(detail_url)

            crawl_timestamp = datetime.now(timezone.utc).isoformat()
            status_code, html, net_err = self.fetcher.fetch(detail_url)

            block_reason = detect_block(status_code, html)
            if block_reason:
                raise AccessBlockedError(detail_url, status_code, block_reason)

            if status_code != 200 or not html:
                print(f"[{self.saved_records_count + 1}] THẤT BẠI: {detail_url} (HTTP {status_code}: {net_err})")
                self.log_result(
                    source_url=detail_url,
                    status="FAILURE",
                    http_status=status_code,
                    error_type="HTTP_ERROR",
                    error_message=net_err or f"HTTP status {status_code}",
                    crawl_timestamp=crawl_timestamp,
                )
                self.fetcher.sleep_polite()
                continue

            try:
                is_valid, record, val_err = self.parse(
                    html=html,
                    url=detail_url,
                    crawl_timestamp=crawl_timestamp,
                    parser_version=self.parser_version,
                    source_job_id=source_job_key,
                    fallback_title=card_title,
                )
            except Exception as exc:
                print(f"[{self.saved_records_count + 1}] LỖI PARSER: {detail_url} ({exc})")
                self.log_result(
                    source_url=detail_url,
                    status="FAILURE",
                    http_status=status_code,
                    error_type="PARSE_ERROR",
                    error_message=str(exc),
                    crawl_timestamp=crawl_timestamp,
                )
                self.fetcher.sleep_polite()
                continue

            if not is_valid or not record:
                print(f"[{self.saved_records_count + 1}] KHÔNG ĐẠT SCHEMA: {detail_url} ({val_err})")
                self.log_result(
                    source_url=detail_url,
                    status="FAILURE",
                    http_status=status_code,
                    error_type="VALIDATION_ERROR",
                    error_message=val_err,
                    crawl_timestamp=crawl_timestamp,
                )
                self.fetcher.sleep_polite()
                continue

            job_id = record["job_id"]
            if job_id in self.seen_job_ids:
                print(f"  -> Trùng job_id {job_id}, bỏ qua.")
                continue
            self.seen_job_ids.add(job_id)

            with open(self.output_data, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

            self.saved_records_count += 1
            self.log_result(
                source_url=detail_url,
                status="SUCCESS",
                http_status=200,
                error_type=None,
                error_message=None,
                crawl_timestamp=crawl_timestamp,
            )

            print(
                f"[{self.saved_records_count}] Lưu OK: {record['raw_job_title']} | "
                f"exp={repr(record['raw_experience'])} | {record['company']}"
            )

            self.fetcher.sleep_polite()


def parse_args():
    parser = argparse.ArgumentParser(
        description="Data & AI Job Crawler (ITviec, TopCV, CareerViet, JobsGO) - Capstone Project 2026"
    )
    parser.add_argument(
        "--source",
        choices=("itviec", "topcv", "careerviet", "jobsgo"),
        default="itviec",
        help="Nguồn thu thập (mặc định: itviec).",
    )
    parser.add_argument(
        "--include-broad",
        action="store_true",
        help="TopCV: thêm từ khóa rộng 'data', 'ai' (nhiều tin ngoài phạm vi, cleaner sẽ lọc)",
    )
    parser.add_argument(
        "--no-title-gate",
        action="store_true",
        help="TopCV/CareerViet/JobsGO: mở cả tin có chức danh không chứa từ khoá Data/AI",
    )
    parser.add_argument(
        "--output-data",
        type=str,
        default=None,
        help="File JSONL đầu ra (mặc định: data/raw/<nguồn>/jobs_<nguồn>_<ngày>.jsonl; "
             "không ghi đè file pilot đã commit)",
    )
    parser.add_argument(
        "--output-log",
        type=str,
        default=None,
        help="File log CSV (mặc định: data/raw/<nguồn>/crawl_log_<nguồn>_<ngày>.csv; "
             "mỗi đợt thu một file theo ngày)",
    )
    parser.add_argument(
        "--max-jobs",
        type=int,
        default=None,
        help="Số lượng tin tối đa cần thu thập (mặc định: None = toàn bộ khả dụng)",
    )
    parser.add_argument(
        "--parser-version",
        type=str,
        default=None,
        help="Phiên bản parser ghi vào log/record (mặc định theo nguồn)",
    )
    parser.add_argument(
        "--engine",
        choices=("http", "browser"),
        default=None,
        help="Cách tải trang: http (requests) hoặc browser (Chrome thật qua Playwright). "
             "Mặc định: http, riêng JobsGO dùng browser.",
    )
    parser.add_argument(
        "--max-pages-per-seed",
        type=int,
        default=None,
        help="Số trang tìm kiếm tối đa cho mỗi từ khóa (mặc định theo nguồn)",
    )
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Hiện cửa sổ trình duyệt (mặc định: headless)",
    )
    parser.add_argument(
        "--user-data-dir",
        type=str,
        default=None,
        help="Thư mục hồ sơ Chrome để giữ cookie giữa các lần chạy (tuỳ chọn)",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Nạp bản ghi đã có trong --output-data và chỉ thu thêm tin mới",
    )
    parser.add_argument(
        "--delay-min",
        type=float,
        default=None,
        help="Thời gian chờ tối thiểu giữa các request (giây; mặc định http 1.5, browser 2.0)",
    )
    parser.add_argument(
        "--delay-max",
        type=float,
        default=None,
        help="Thời gian chờ tối đa giữa các request (giây; mặc định http 2.5, browser 4.0)",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    if args.engine is None:
        args.engine = "browser" if args.source == "jobsgo" else "http"
    if args.delay_min is None:
        args.delay_min = 2.0 if args.engine == "browser" else 1.5
    if args.delay_max is None:
        args.delay_max = 4.0 if args.engine == "browser" else 2.5
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    if args.source == "topcv":
        output_data = args.output_data or f"data/raw/topcv/jobs_topcv_{day}.jsonl"
        output_log = args.output_log or f"data/raw/topcv/crawl_log_topcv_{day}.csv"
        parser_version = args.parser_version or topcv.PARSER_VERSION
    elif args.source == "careerviet":
        output_data = args.output_data or f"data/raw/careerviet/jobs_careerviet_{day}.jsonl"
        output_log = args.output_log or f"data/raw/careerviet/crawl_log_careerviet_{day}.csv"
        parser_version = args.parser_version or careerviet.PARSER_VERSION
    elif args.source == "jobsgo":
        output_data = args.output_data or f"data/raw/jobsgo/jobs_jobsgo_{day}.jsonl"
        output_log = args.output_log or f"data/raw/jobsgo/crawl_log_jobsgo_{day}.csv"
        parser_version = args.parser_version or jobsgo.PARSER_VERSION
    else:
        output_data = args.output_data or f"data/raw/itviec/jobs_itviec_{day}.jsonl"
        output_log = args.output_log or f"data/raw/itviec/crawl_log_itviec_{day}.csv"
        parser_version = args.parser_version or "v0.4"  # v0.4: location/experience from JSON-LD
    runner = CrawlerRunner(
        output_data=output_data,
        output_log=output_log,
        max_jobs=args.max_jobs,
        parser_version=parser_version,
        delay_min=args.delay_min,
        delay_max=args.delay_max,
        source=args.source,
        include_broad=args.include_broad,
        title_gate=not args.no_title_gate,
        engine=args.engine,
        headless=not args.headed,
        user_data_dir=args.user_data_dir,
        resume=args.resume,
        max_pages_per_seed=args.max_pages_per_seed,
    )
    runner.run()
    if runner.blocked is not None:
        sys.exit(2)


if __name__ == "__main__":
    main()

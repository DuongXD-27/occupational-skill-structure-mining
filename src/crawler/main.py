"""Crawler CLI: listing -> detail pages -> 22-field JSONL + crawl log CSV."""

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
            raise ValueError(f"Unsupported engine: {engine}")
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
            raise ValueError(f"Unsupported source: {source}")
        if source in ("topcv", "careerviet", "jobsgo"):
            # General boards: skip cards whose title has no Data/AI term.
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
            print(f"[resume] loaded {self.saved_records_count} records from {self.output_data}")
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
        """Append one row to the crawl log CSV."""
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
        print("         CRAWL SUMMARY        ")
        print("=" * 60)
        print("\n1. Listing pages scanned per seed URL:")
        for seed_url, pages in self.listing.pages_scanned_per_seed.items():
            print(f"   - {seed_url}: {pages} trang")

        print(f"\n2. Detail URLs discovered: {self.listing.total_discovered_urls}")
        print(f"3. Duplicate URLs skipped: {self.listing.total_duplicates_skipped}")
        print(f"4. Records saved ({self.output_data}): {self.saved_records_count}")
        print(f"5. Failed requests logged ({self.output_log}): {self.failed_requests_count}")
        print("=" * 60 + "\n")

    def run(self):
        """Execute the crawling workflow."""
        self.init_storage()
        print(f"=== Data & AI job crawl ===")
        print(f"Output: {self.output_data}")
        print(f"Log: {self.output_log}")
        print(f"Max jobs: {self.max_jobs or 'all'}")
        print(f"Parser version: {self.parser_version}\n")

        # --max-jobs caps saved records, not target URLs, so failed pages don't use up the quota.
        job_targets = self.listing.iter_job_targets()

        try:
            try:
                self._crawl(job_targets)
            except AccessBlockedError as exc:
                # Blocked (401/403/503 or bot challenge): stop the whole run, never work around it.
                self.blocked = exc
                print(f"\n[STOP] {exc}. Ending the crawl.")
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
                print(f"\nReached {self.max_jobs} records, done.")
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
                print(f"[{self.saved_records_count + 1}] FAILED: {detail_url} (HTTP {status_code}: {net_err})")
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
                print(f"[{self.saved_records_count + 1}] PARSER ERROR: {detail_url} ({exc})")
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
                print(f"[{self.saved_records_count + 1}] SCHEMA ERROR: {detail_url} ({val_err})")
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
                print(f"  -> duplicate job_id {job_id}, skipped.")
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
                f"[{self.saved_records_count}] saved: {record['raw_job_title']} | "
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
        help="Source to crawl (default: itviec).",
    )
    parser.add_argument(
        "--include-broad",
        action="store_true",
        help="TopCV: also search the broad keywords 'data', 'ai' (the cleaner filters the noise)",
    )
    parser.add_argument(
        "--no-title-gate",
        action="store_true",
        help="TopCV/CareerViet/JobsGO: also open postings whose title has no Data/AI term",
    )
    parser.add_argument(
        "--output-data",
        type=str,
        default=None,
        help="Output JSONL (default: data/raw/<source>/jobs_<source>_<date>.jsonl)",
    )
    parser.add_argument(
        "--output-log",
        type=str,
        default=None,
        help="Crawl log CSV (default: data/raw/<source>/crawl_log_<source>_<date>.csv)",
    )
    parser.add_argument(
        "--max-jobs",
        type=int,
        default=None,
        help="Max records to save (default: all)",
    )
    parser.add_argument(
        "--parser-version",
        type=str,
        default=None,
        help="Parser version written to records/log (default: per source)",
    )
    parser.add_argument(
        "--engine",
        choices=("http", "browser"),
        default=None,
        help="http (requests) or browser (Chrome via Playwright). Default: http; JobsGO uses browser.",
    )
    parser.add_argument(
        "--max-pages-per-seed",
        type=int,
        default=None,
        help="Max search pages per keyword (default: per source)",
    )
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Show the browser window (default: headless)",
    )
    parser.add_argument(
        "--user-data-dir",
        type=str,
        default=None,
        help="Chrome profile dir to keep cookies between runs (optional)",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Load records already in --output-data and only add new ones",
    )
    parser.add_argument(
        "--delay-min",
        type=float,
        default=None,
        help="Min delay between requests in seconds (default: http 1.5, browser 2.0)",
    )
    parser.add_argument(
        "--delay-max",
        type=float,
        default=None,
        help="Max delay between requests in seconds (default: http 2.5, browser 4.0)",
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

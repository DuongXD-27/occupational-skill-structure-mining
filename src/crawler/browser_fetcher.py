"""
Browser-backed fetcher (Playwright + Chrome) for sources that render the page
with JavaScript or refuse plain HTTP clients. Exposes the same interface as
`PoliteFetcher` so `CrawlerRunner`, `ListingCrawler` and `TopCVListingCrawler`
can use it unchanged.

The browser is a real local Chrome/Chromium launched in automation-safe mode
(`navigator.webdriver == false`, normal desktop User-Agent). It does not solve
CAPTCHAs; if the source serves a bot challenge the crawler stops, as required by
report/main.tex §1.4 and §3.1.
"""

from __future__ import annotations

import random
import sys
import time
from typing import Optional, Tuple

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

DESKTOP_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/142.0.0.0 Safari/537.36"
)

# Tài nguyên không cần cho dữ liệu (ảnh, video, font) và các miền quảng cáo/theo dõi.
_BLOCKED_RESOURCE_TYPES = {"image", "media", "font"}
_BLOCKED_HOSTS = (
    "google-analytics.com",
    "googletagmanager.com",
    "googlesyndication.com",
    "googleadservices.com",
    "doubleclick.net",
    "facebook.net",
    "facebook.com",
    "tiktok.com",
    "clarity.ms",
    "useinsider.com",
    "woorank.com",
    "dmca.com",
    "zzcdn.me",
)


class BrowserFetcher:
    """Fetch pages with a real browser session, keeping cookies between requests."""

    def __init__(
        self,
        delay_min: float = 2.0,
        delay_max: float = 4.0,
        headless: bool = True,
        channel: Optional[str] = "chrome",
        user_data_dir: Optional[str] = None,
        timeout_ms: int = 60000,
        render_wait_ms: int = 500,
        block_resources: bool = True,
    ):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:  # pragma: no cover - dependency error path
            raise RuntimeError(
                "Playwright chưa được cài. Chạy: python -m pip install playwright"
            ) from exc

        self.delay_min = delay_min
        self.delay_max = delay_max
        self.timeout_ms = timeout_ms
        self.render_wait_ms = render_wait_ms
        self.last_url: Optional[str] = None

        self._playwright = sync_playwright().start()
        launch_args = {"channel": channel} if channel else {}
        browser_type = self._playwright.chromium
        common = dict(
            headless=headless,
            args=["--disable-blink-features=AutomationControlled"],
            **launch_args,
        )
        if user_data_dir:
            self._context = browser_type.launch_persistent_context(
                user_data_dir,
                viewport={"width": 1366, "height": 900},
                locale="vi-VN",
                timezone_id="Asia/Ho_Chi_Minh",
                user_agent=DESKTOP_USER_AGENT,
                **common,
            )
            self._browser = None
        else:
            self._browser = browser_type.launch(**common)
            self._context = self._browser.new_context(
                viewport={"width": 1366, "height": 900},
                locale="vi-VN",
                timezone_id="Asia/Ho_Chi_Minh",
                user_agent=DESKTOP_USER_AGENT,
            )
        self._context.set_default_timeout(timeout_ms)
        self._page = self._context.new_page()
        if block_resources:
            self._page.route("**/*", self._route)

    @staticmethod
    def _route(route):
        request = route.request
        if request.resource_type in _BLOCKED_RESOURCE_TYPES:
            route.abort()
        elif any(host in request.url for host in _BLOCKED_HOSTS):
            route.abort()
        else:
            route.continue_()

    def sleep_polite(self, delay_min: Optional[float] = None, delay_max: Optional[float] = None):
        d_min = delay_min if delay_min is not None else self.delay_min
        d_max = delay_max if delay_max is not None else self.delay_max
        time.sleep(random.uniform(d_min, d_max))

    def fetch(
        self,
        url: str,
        max_retries: int = 2,
    ) -> Tuple[Optional[int], Optional[str], Optional[str]]:
        """Load `url` in the browser and return (status, rendered_html, error)."""
        from playwright.sync_api import Error as PlaywrightError

        last_error = None
        for attempt in range(max_retries + 1):
            try:
                response = self._page.goto(
                    url,
                    referer=self.last_url,
                    wait_until="domcontentloaded",
                    timeout=self.timeout_ms,
                )
                status = response.status if response is not None else None
                if status == 429:
                    backoff = 10.0 * (attempt + 1)
                    print(f"  [BrowserFetcher] HTTP 429. Chờ {backoff:.1f}s rồi thử lại...")
                    time.sleep(backoff)
                    continue
                if self.render_wait_ms:
                    self._page.wait_for_timeout(self.render_wait_ms)
                html = self._page.content()
                self.last_url = url
                return status, html, None
            except PlaywrightError as exc:
                last_error = str(exc)
                if attempt == max_retries:
                    break
                time.sleep(random.uniform(3.0, 5.0))
        return None, None, last_error

    def close(self):
        try:
            self._context.close()
        finally:
            if self._browser is not None:
                self._browser.close()
            self._playwright.stop()

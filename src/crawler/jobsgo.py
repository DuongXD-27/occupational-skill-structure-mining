"""
JobsGO — nguồn thứ tư (yêu cầu bổ sung 2026-11-13).

Cấu trúc trang khảo sát ngày 2026-11-13:
- Trang tìm kiếm: https://jobsgo.vn/tim-viec-lam-<slug>.html, mỗi trang tối đa 50 thẻ
  `div.job-card[data-id]`; link chi tiết ở `h3.job-title a[href]` dạng
  https://jobsgo.vn/viec-lam/<slug>-<id>.html. Các trang nhiều kết quả dùng tham số
  `?p=N` (quan sát trên trang Data Scientist); trang ít kết quả trả lại cùng thẻ.
- Trang chi tiết có JSON-LD `JobPosting` (title, description, datePosted,
  hiringOrganization, jobLocation, experienceRequirements, identifier) và khối
  `div.job-detail-card` với các tiêu đề "Mô tả công việc", "Yêu cầu công việc",
  "Quyền lợi được hưởng". Parser chỉ lấy hai phần đầu.

JobsGO chặn HTTP client thường bằng Cloudflare, nên nguồn này cần chạy với
`--engine browser`. Trường thô giữ nguyên văn bản nguồn.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, Generator, List, Optional, Set, Tuple

from bs4 import BeautifulSoup, Tag

from src.crawler.fetcher import AccessBlockedError, PoliteFetcher, detect_block
from src.data_ai_terms import is_data_ai_title
from src.crawler.parser import element_raw_text, raw_or_none, rendered_text

SOURCE = "JobsGO"
BASE_URL = "https://jobsgo.vn"
PARSER_VERSION = "jobsgo-v0.1"

SEED_KEYWORDS = [
    "data-analyst",
    "phan-tich-du-lieu",
    "data-engineer",
    "ky-su-du-lieu",
    "data-scientist",
    "khoa-hoc-du-lieu",
    "data-architect",
    "analytics-engineer",
    "big-data",
    "business-intelligence",
    "ai-engineer",
    "tri-tue-nhan-tao",
    "machine-learning",
    "machine-learning-engineer",
    "computer-vision",
    "nlp",
    "llm",
    "generative-ai",
]

DETAIL_ID_PATTERN = re.compile(r"-(\d+)\.html(?:\?|#|$)")
TITLE_COUNT_PATTERN = re.compile(r"(\d+)\s+việc làm", re.IGNORECASE)
DESCRIPTION_HEADINGS = ("mô tả công việc",)
REQUIREMENT_HEADINGS = ("yêu cầu công việc",)
BENEFIT_HEADINGS = ("quyền lợi được hưởng", "quyền lợi")


def seed_urls() -> List[str]:
    # Trang canonical `/viec-lam-<slug>.html` mới phân trang đúng bằng `?p=N`;
    # `/tim-viec-lam-<slug>.html` chỉ trả trang đầu (đã kiểm chứng 13/11/2026).
    return [f"{BASE_URL}/viec-lam-{k}.html" for k in SEED_KEYWORDS]


def page_url(seed: str, page: int) -> str:
    return seed if page <= 1 else f"{seed}?p={page}"


def canonical_detail_url(href: str) -> Optional[str]:
    if not href:
        return None
    url = href.split("#")[0].split("?")[0].strip()
    if url.startswith("/"):
        url = BASE_URL + url
    url = url.replace("https://www.jobsgo.vn/", BASE_URL + "/")
    return url if "/viec-lam/" in url and DETAIL_ID_PATTERN.search(url) else None


def source_job_id_from_url(url: str) -> Optional[str]:
    match = DETAIL_ID_PATTERN.search(url)
    return match.group(1) if match else None


class JobsGOListingCrawler:
    """Duyệt trang tìm kiếm JobsGO, dừng khi hết thẻ hoặc không còn tin mới."""

    def __init__(
        self,
        fetcher: PoliteFetcher,
        seed_urls_: Optional[List[str]] = None,
        max_pages_per_seed: int = 20,
        title_gate: bool = True,
    ):
        self.fetcher = fetcher
        self.seed_urls = seed_urls_ or seed_urls()
        self.max_pages_per_seed = max_pages_per_seed
        self.visited_urls: Set[str] = set()
        self.pages_scanned_per_seed: Dict[str, int] = {}
        self.total_discovered_urls = 0
        self.total_duplicates_skipped = 0
        # Lọc thẻ theo chức danh (src/data_ai_terms.py): thẻ không có từ khoá Data/AI không
        # được mở trang chi tiết; dừng từ khoá sau 2 trang liên tiếp không có thẻ nào khớp
        # (JobsGO trả tin bất kỳ khi hết kết quả). Tắt bằng title_gate=False.
        self.title_gate = title_gate
        self.total_off_topic_skipped = 0

    def iter_job_targets(
        self, max_jobs: Optional[int] = None
    ) -> Generator[Tuple[str, Optional[str], Optional[str]], None, None]:
        yielded = 0
        for seed in self.seed_urls:
            self.pages_scanned_per_seed[seed] = 0
            empty_streak = 0
            print(f"\n[JobsGO] Bắt đầu từ khóa: {seed}")
            off_topic_pages = 0
            for page in range(1, self.max_pages_per_seed + 1):
                current = page_url(seed, page)
                status, html, error = self.fetcher.fetch(current)
                self.pages_scanned_per_seed[seed] += 1
                reason = detect_block(status, html)
                if reason:
                    raise AccessBlockedError(current, status, reason)
                if status != 200 or not html:
                    print(f"[JobsGO] Dừng tại {current} (HTTP {status}, error={error})")
                    break
                cards, _ = parse_listing(html)
                new = 0
                on_topic = 0
                for detail_url, title in cards:
                    self.total_discovered_urls += 1
                    if self.title_gate and title and not is_data_ai_title(title):
                        self.total_off_topic_skipped += 1
                        continue
                    on_topic += 1
                    if detail_url in self.visited_urls:
                        self.total_duplicates_skipped += 1
                        continue
                    self.visited_urls.add(detail_url)
                    new += 1
                    yield detail_url, source_job_id_from_url(detail_url), title
                    yielded += 1
                    if max_jobs is not None and yielded >= max_jobs:
                        return
                print(f"[JobsGO] {current}: {len(cards)} thẻ ({new} mới, {len(cards) - on_topic} lệch chủ đề)")
                if self.title_gate and cards and on_topic == 0:
                    off_topic_pages += 1
                    if off_topic_pages >= 2:
                        print("[JobsGO] Dừng từ khoá: 2 trang liên tiếp không có tin Data/AI")
                        break
                else:
                    off_topic_pages = 0
                if not cards:
                    break
                if page > 1 and new == 0:
                    empty_streak += 1
                    if empty_streak >= 2:
                        break
                else:
                    empty_streak = 0
                self.fetcher.sleep_polite()


def parse_listing(html: str) -> Tuple[List[Tuple[str, Optional[str]]], Optional[int]]:
    """Trả về [(detail_url, card_title)] và tổng số tin nếu trang khai báo."""
    soup = BeautifulSoup(html, "html.parser")
    cards: List[Tuple[str, Optional[str]]] = []
    for card in soup.select("div.job-card[data-id]"):
        link = card.select_one("h3.job-title a[href]") or card.select_one("a[href*='/viec-lam/']")
        if link is None:
            continue
        url = canonical_detail_url(link.get("href", ""))
        if not url:
            continue
        title = raw_or_none(link.get("title")) or element_raw_text(link)
        cards.append((url, title))
    total = None
    for node in (soup.find("h1"), soup.find("title")):
        if node is None:
            continue
        match = TITLE_COUNT_PATTERN.search(node.get_text(" ", strip=True))
        if match:
            total = int(match.group(1))
            break
    return cards, total


def _job_posting(soup: BeautifulSoup) -> Dict[str, Any]:
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or script.get_text() or "")
        except (ValueError, TypeError):
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return item
    return {}


def _sections(card: Tag) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for heading in card.select("h3.section-title"):
        key = " ".join(heading.get_text(" ", strip=True).lower().rstrip(":").split())
        parts = []
        for sibling in heading.next_siblings:
            if isinstance(sibling, Tag) and sibling.name == "h3" and "section-title" in (sibling.get("class") or []):
                break
            parts.append(sibling)
        holder = BeautifulSoup("", "html.parser").new_tag("div")
        for part in parts:
            holder.append(part.__copy__() if isinstance(part, Tag) else type(part)(str(part)))
        text = raw_or_none(rendered_text(holder))
        if text and key not in out:
            out[key] = text
    return out


def _description_from_ld(job: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
    description = job.get("description")
    if not isinstance(description, str) or not description.strip():
        return None, None
    soup = BeautifulSoup(description, "html.parser")
    description_parts: List[str] = []
    requirement_parts: List[str] = []
    current = description_parts
    for child in list(soup.children):
        text = " ".join(child.get_text(" ", strip=True).lower().rstrip(":").split()) if isinstance(child, Tag) else ""
        if text in DESCRIPTION_HEADINGS:
            current = description_parts
            continue
        if text in REQUIREMENT_HEADINGS:
            current = requirement_parts
            continue
        if text in BENEFIT_HEADINGS:
            current = []
            continue
        if isinstance(child, Tag):
            current.append(str(child))
        elif str(child).strip():
            current.append(str(child))
    desc = raw_or_none(rendered_text(BeautifulSoup("".join(description_parts), "html.parser")))
    req = raw_or_none(rendered_text(BeautifulSoup("".join(requirement_parts), "html.parser")))
    return desc, req


def _location_from_ld(job: Dict[str, Any]) -> Optional[str]:
    locations = job.get("jobLocation")
    parts: List[str] = []
    for loc in locations if isinstance(locations, list) else [locations]:
        if not isinstance(loc, dict):
            continue
        address = loc.get("address")
        if not isinstance(address, dict):
            continue
        for key in ("addressLocality", "addressRegion"):
            value = address.get(key)
            if isinstance(value, str) and value.strip() and value not in parts:
                parts.append(value)
    return raw_or_none(", ".join(parts)) if parts else None


def _experience_from_ld(job: Dict[str, Any]) -> Optional[str]:
    exp = job.get("experienceRequirements")
    if isinstance(exp, list):
        exp = exp[0] if exp else None
    if not isinstance(exp, dict):
        return raw_or_none(exp) if isinstance(exp, str) else None
    months = exp.get("monthsOfExperience")
    if isinstance(months, (int, float)) and not isinstance(months, bool):
        return f"{int(months) if float(months).is_integer() else months} months"
    return raw_or_none(exp.get("description"))


def parse_jobsgo_html(
    html: str,
    url: str,
    crawl_timestamp: str,
    parser_version: str = PARSER_VERSION,
    source_job_id: Optional[str] = None,
    fallback_title: Optional[str] = None,
) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
    """Bóc trang chi tiết JobsGO thành bản ghi 22 trường."""
    soup = BeautifulSoup(html, "html.parser")
    job = _job_posting(soup)
    url = canonical_detail_url(url) or url

    raw_job_title = (
        element_raw_text(soup.select_one("h1"))
        or raw_or_none(job.get("title"))
        or raw_or_none(fallback_title)
    )
    org = job.get("hiringOrganization")
    company = raw_or_none(org.get("name")) if isinstance(org, dict) else None
    if not company:
        company = element_raw_text(soup.select_one(".company-title, .company-name"))

    raw_location = _location_from_ld(job)
    raw_experience = _experience_from_ld(job)
    posted = job.get("datePosted")
    posted_date = posted[:10] if isinstance(posted, str) and re.match(r"\d{4}-\d{2}-\d{2}", posted) else None

    card = soup.select_one("div.job-detail-card")
    sections = _sections(card) if card is not None else {}
    job_description = next((v for k, v in sections.items() if k in DESCRIPTION_HEADINGS), None)
    job_requirements = next((v for k, v in sections.items() if k in REQUIREMENT_HEADINGS), None)
    if not job_description and not job_requirements:
        job_description, job_requirements = _description_from_ld(job)

    if not raw_job_title:
        return False, None, "Missing mandatory field: raw_job_title"
    if not job_description and not job_requirements:
        return False, None, "Missing both job_description and job_requirements"

    record = {
        "job_id": hashlib.sha256(url.encode()).hexdigest()[:16],
        "source": SOURCE,
        "source_job_id": source_job_id or source_job_id_from_url(url),
        "source_url": url,
        "crawl_timestamp": crawl_timestamp,
        "parser_version": parser_version,
        "raw_job_title": raw_job_title,
        "normalized_job_title": None,
        "company": company,
        "raw_location": raw_location,
        "normalized_location": None,
        "posted_date": posted_date,
        "raw_experience": raw_experience,
        "job_description": job_description,
        "job_requirements": job_requirements,
        "job_text": None,
        "relevance_flag": None,
        "exclusion_reason": None,
        "duplicate_flag": None,
        "duplicate_group_id": None,
        "extracted_skills": None,
        "skill_count": None,
    }
    return True, record, None

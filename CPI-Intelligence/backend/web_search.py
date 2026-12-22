"""External web evidence retrieval, source validation, date extraction, and grounded hybrid synthesis."""

from __future__ import annotations

import html
import logging
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, quote_plus, urlparse

import httpx

from backend.evidence import EvidenceRecord, ExternalWebSource, HybridWebEvidence

logger = logging.getLogger("cpi_intelligence.web_search")

OFFICIAL_DOMAINS = (
    "mospi.gov.in",
    "rbi.org.in",
    "pib.gov.in",
    "kseb.in",
    "spb.kerala.gov.in",
    "kerala.gov.in",
    "tn.gov.in",
    "karnataka.gov.in",
    "agmarknet.gov.in",
    "imd.gov.in",
    "agriwelfare.gov.in",
    ".gov.in",
    ".nic.in",
)

REPUTED_PRESS_DOMAINS = (
    "thehindu.com",
    "newindianexpress.com",
    "indianexpress.com",
    "livemint.com",
    "business-standard.com",
    "economictimes.indiatimes.com",
    "reuters.com",
    "moneycontrol.com",
    "financialexpress.com",
    "deccanherald.com",
    "ndtv.com",
)

MONTH_NAME_MAP = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


def extract_domain(url: str) -> str:
    """Safely parse and normalize hostname from URL."""
    try:
        host = (urlparse(url).hostname or "").lower().strip()
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


def classify_source_tier(domain: str) -> tuple[str, bool]:
    """Classify domain credibility tier and whether it is trusted for policy/economic context."""
    if not domain:
        return "unverified", False
    if any(domain == d or domain.endswith(d) for d in OFFICIAL_DOMAINS):
        return "official_government_rbi", True
    if any(domain == d or domain.endswith("." + d) for d in REPUTED_PRESS_DOMAINS):
        return "reputed_financial_press", True
    return "unverified", False


def extract_publication_date(text: str = "", published_raw: Optional[str] = None) -> tuple[Optional[str], Optional[str]]:
    """Extract ISO date (YYYY-MM-DD or YYYY-MM) and monthly period (YYYY-MM) from RSS or prose."""
    for candidate in [published_raw or "", text or ""]:
        c = candidate.strip()
        if not c:
            continue

        # 1. Explicit ISO YYYY-MM-DD
        iso_full = re.search(r"\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b", c)
        if iso_full:
            yr, mo, dy = int(iso_full.group(1)), int(iso_full.group(2)), int(iso_full.group(3))
            if 1 <= mo <= 12 and 1 <= dy <= 31:
                return f"{yr:04d}-{mo:02d}-{dy:02d}", f"{yr:04d}-{mo:02d}"

        # 2. RFC 2822 RSS date (e.g. 'Tue, 15 Sep 2026 08:30:00 GMT')
        try:
            dt = parsedate_to_datetime(c)
            if dt is not None:
                return dt.strftime("%Y-%m-%d"), dt.strftime("%Y-%m")
        except Exception:
            pass

        # 3. 'September 15, 2026' or '15 Sep 2026'
        m_names = "|".join(sorted(MONTH_NAME_MAP.keys(), key=len, reverse=True))
        mdy = re.search(rf"\b({m_names})\s+(\d{{1,2}}),?\s+(\d{{4}})\b", c, flags=re.IGNORECASE)
        if mdy:
            mo = MONTH_NAME_MAP[mdy.group(1).lower()]
            dy = int(mdy.group(2))
            yr = int(mdy.group(3))
            if 1 <= dy <= 31:
                return f"{yr:04d}-{mo:02d}-{dy:02d}", f"{yr:04d}-{mo:02d}"

        dmy = re.search(rf"\b(\d{{1,2}})\s+({m_names})\s+(\d{{4}})\b", c, flags=re.IGNORECASE)
        if dmy:
            dy = int(dmy.group(1))
            mo = MONTH_NAME_MAP[dmy.group(2).lower()]
            yr = int(dmy.group(3))
            if 1 <= dy <= 31:
                return f"{yr:04d}-{mo:02d}-{dy:02d}", f"{yr:04d}-{mo:02d}"

        # 4. Month YYYY (e.g. 'October 2026')
        my = re.search(rf"\b({m_names})\s+(\d{{4}})\b", c, flags=re.IGNORECASE)
        if my:
            mo = MONTH_NAME_MAP[my.group(1).lower()]
            yr = int(my.group(2))
            return f"{yr:04d}-{mo:02d}", f"{yr:04d}-{mo:02d}"

    return None, None


def validate_web_source(
    raw_item: dict[str, Any],
    *,
    target_start_period: Optional[str] = None,
    target_end_period: Optional[str] = None,
) -> ExternalWebSource:
    """Validate URL, domain credibility, snippet presence, and publication date window."""
    title = str(raw_item.get("title", "")).strip()
    url = str(raw_item.get("url", "")).strip()
    snippet = str(raw_item.get("snippet", "")).strip()
    pub_raw = raw_item.get("published_at")
    domain = str(raw_item.get("domain") or extract_domain(url)).lower().strip()

    tier, trusted_domain = classify_source_tier(domain)
    extracted_date, extracted_period = extract_publication_date(f"{title} {snippet}", published_raw=pub_raw)

    rejection: Optional[str] = None
    trusted = trusted_domain
    date_in_scope = True

    if not url or not domain or not title:
        trusted = False
        rejection = "Missing required URL, domain, or title metadata."
    elif not trusted_domain:
        rejection = f"Domain '{domain}' is not in verified official government/RBI or financial press sources."
    elif not snippet and len(title) < 15:
        trusted = False
        rejection = "Insufficient factual context in external web item."

    if extracted_period and target_start_period and target_end_period:
        date_in_scope = target_start_period <= extracted_period <= target_end_period
        if not date_in_scope and rejection is None:
            rejection = (
                f"Publication period {extracted_period} falls outside requested window "
                f"{target_start_period} to {target_end_period}."
            )

    return ExternalWebSource(
        title=title or "Untitled Source",
        url=url,
        domain=domain,
        credibility_tier=tier,  # type: ignore[arg-type]
        trusted=trusted and date_in_scope,
        extracted_date=extracted_date,
        extracted_period=extracted_period,
        date_in_scope=date_in_scope,
        snippet=snippet or title,
        rejection_reason=rejection,
    )


def build_hybrid_search_queries(question: str) -> list[str]:
    """Build focused search queries for policy, RBI, tariff, monsoon, or APMC supply context."""
    lower = question.lower()
    queries: list[str] = []
    if "kerala" in lower and ("fuel" in lower or "lpg" in lower or "kseb" in lower):
        queries.append("Kerala fuel inflation 2026")
        queries.append("Kerala KSEB electricity tariff 2026")
        queries.append("RBI inflation bulletin 2026 India CPI")
    elif ("tamil nadu" in lower or "karnataka" in lower) and ("vegetable" in lower or "spice" in lower or "mandi" in lower):
        queries.append("Tamil Nadu Karnataka vegetable prices monsoon 2026")
        queries.append("Tamil Nadu vegetable prices inflation 2026")
        queries.append("Karnataka APMC vegetable prices 2026")
    else:
        cleaned = re.sub(r"[^\w\s-]", " ", question).strip()
        queries.append(f"{cleaned} MoSPI RBI India CPI")
    return queries


def _unwrap_bing_url(raw_url: str) -> str:
    """Extract canonical publisher URL from Bing News redirect links."""
    try:
        parsed = urlparse(raw_url)
        if "bing.com" in (parsed.hostname or "").lower() and "apiclick.aspx" in parsed.path:
            qs = parse_qs(parsed.query)
            if "url" in qs and qs["url"]:
                return qs["url"][0]
    except Exception:
        pass
    return raw_url


def _strip_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _http_get_rss(url: str, timeout_seconds: float = 8.0) -> str:
    """Fetch RSS XML via httpx with retries and Windows SChannel curl fallback."""
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0"}
    last_exc: Exception | None = None
    for _ in range(2):
        try:
            resp = httpx.get(url, headers=headers, timeout=timeout_seconds, follow_redirects=True)
            resp.raise_for_status()
            return resp.text
        except Exception as exc:
            last_exc = exc

    curl_bin = shutil.which("curl.exe") or shutil.which("curl")
    if curl_bin:
        proc = subprocess.run(
            [curl_bin, "-s", "-L", "--max-time", str(int(timeout_seconds)), "-A", headers["User-Agent"], url],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip().startswith("<"):
            return proc.stdout

    assert last_exc is not None
    raise last_exc


def _parse_rss_xml(xml_text: str) -> list[dict[str, Any]]:
    """Parse Bing or Google News RSS <channel><item> entries into normalized dicts."""
    root = ET.fromstring(xml_text)
    items: list[dict[str, Any]] = []
    for item in root.findall("./channel/item")[:10]:
        title = _strip_html(item.findtext("title") or "")
        raw_link = (item.findtext("link") or "").strip()
        canon_url = _unwrap_bing_url(raw_link)
        pub_date = (item.findtext("pubDate") or "").strip()
        desc = _strip_html(item.findtext("description") or "")
        source_el = item.find("source")
        source_url = source_el.attrib.get("url", "") if source_el is not None else ""
        final_url = canon_url or source_url
        domain = extract_domain(final_url) or extract_domain(source_url)
        items.append(
            {
                "title": title,
                "url": final_url,
                "domain": domain,
                "published_at": pub_date,
                "snippet": desc or title,
            }
        )
    return items


def _default_rss_fetcher(query: str, timeout_seconds: float = 8.0) -> list[dict[str, Any]]:
    """Fetch live news RSS via Bing News (primary) with Google News RSS fallback."""
    providers = [
        f"https://www.bing.com/news/search?q={quote_plus(query)}&format=rss",
        f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=en-IN&gl=IN&ceid=IN:en",
    ]
    last_exc: Exception | None = None
    for feed_url in providers:
        try:
            xml_text = _http_get_rss(feed_url, timeout_seconds=timeout_seconds)
            parsed = _parse_rss_xml(xml_text)
            if parsed:
                return parsed
        except Exception as exc:
            last_exc = exc
    if last_exc is not None:
        raise last_exc
    return []


class WebSearchClient:
    """Bounded external web search client with source validation and offline fault tolerance."""

    def __init__(
        self,
        fetcher: Optional[Callable[[str], list[dict[str, Any]]]] = None,
        timeout_seconds: float = 8.0,
    ) -> None:
        self.fetcher = fetcher
        self.timeout_seconds = timeout_seconds

    def search_and_validate(
        self,
        queries: list[str],
        *,
        target_start_period: Optional[str] = None,
        target_end_period: Optional[str] = None,
        max_sources: int = 5,
    ) -> tuple[list[ExternalWebSource], int, bool, Optional[str]]:
        """Execute search queries, validate domain credibility & dates, and return clean results."""
        raw_results: list[dict[str, Any]] = []
        any_succeeded = False
        last_error: Optional[str] = None

        for q in queries:
            try:
                if self.fetcher is not None:
                    hits = self.fetcher(q)
                else:
                    hits = _default_rss_fetcher(q, timeout_seconds=self.timeout_seconds)
                any_succeeded = True
                raw_results.extend(hits)
            except Exception as exc:
                logger.warning("External web search failed (%s).", type(exc).__name__)
                last_error = f"External web retrieval unavailable ({type(exc).__name__})."

        web_available = any_succeeded
        web_error = None if any_succeeded else last_error

        validated: list[ExternalWebSource] = []
        rejected_count = 0
        seen_urls: set[str] = set()

        for item in raw_results:
            src = validate_web_source(
                item,
                target_start_period=target_start_period,
                target_end_period=target_end_period,
            )
            if not src.trusted:
                rejected_count += 1
                continue
            if src.url in seen_urls:
                continue
            seen_urls.add(src.url)
            validated.append(src)
            if len(validated) >= max_sources:
                break

        return validated, rejected_count, web_available, web_error


def synthesize_hybrid_evidence(
    *,
    question: str,
    sql_records: list[EvidenceRecord],
    missing_sql_notes: list[str],
    search_queries: list[str],
    validated_sources: list[ExternalWebSource],
    rejected_source_count: int,
    web_available: bool,
    web_error: Optional[str],
) -> HybridWebEvidence:
    """Build strictly grounded SQL + External Web synthesis without fabricating missing facts."""
    sql_complete = len(sql_records) > 0 and len(missing_sql_notes) == 0

    lines: list[str] = []
    if sql_records:
        sample = sql_records[:6]
        sql_preview = "; ".join(
            f"{r.geography} {r.sector} {r.category} ({r.period}): {r.value:.2f}"
            + ("%" if r.measure_id == "INFLATION_RATE" else "")
            for r in sample
            if r.value is not None
        )
        lines.append(f"SQL CPI Database Metrics ({len(sql_records)} records): {sql_preview}.")
    else:
        lines.append("SQL CPI Database Metrics: No matching CPI observations exist in the loaded dataset for this selection.")

    if missing_sql_notes:
        lines.append(f"SQL Dataset Gaps: {'; '.join(missing_sql_notes)}")

    if validated_sources:
        web_preview = " | ".join(
            f"[{s.credibility_tier}, {s.extracted_date or 'date unspecified'}] {s.title} ({s.domain}): {s.snippet}"
            for s in validated_sources[:4]
        )
        lines.append(f"External Web Context ({len(validated_sources)} verified source(s)): {web_preview}")
    elif not web_available:
        lines.append(f"External Web Context: {web_error or 'External web search is unavailable offline; no external sources fabricated.'}")
    else:
        lines.append("External Web Context: No trusted, in-period external articles matched the query.")

    return HybridWebEvidence(
        search_queries=search_queries,
        web_available=web_available,
        web_error=web_error,
        validated_sources=validated_sources,
        rejected_source_count=rejected_source_count,
        sql_coverage_complete=sql_complete,
        missing_sql_notes=missing_sql_notes,
        synthesis_summary="\n".join(lines),
    )

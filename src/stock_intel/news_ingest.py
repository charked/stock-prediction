"""Permitted Indian financial & regulatory RSS ingestion, company matching, and baseline events."""

from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import html
import json
import re
from typing import Any
import urllib.request
import xml.etree.ElementTree as ET

from stock_intel.config import DatabaseConfig
from stock_intel.db import get_connection, init_all_schemas
from stock_intel.repositories import upsert_data_source

RSS_FEEDS: dict[str, dict[str, Any]] = {
    "rbi_press_releases": {
        "url": "https://rbi.org.in/pressreleases_rss.xml",
        "is_official_filing": True,
        "category": "REGULATORY_MACRO",
    },
    "et_markets": {
        "url": "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms",
        "is_official_filing": False,
        "category": "MARKET_NEWS",
    },
    "mint_markets": {
        "url": "https://www.livemint.com/rss/markets",
        "is_official_filing": False,
        "category": "MARKET_NEWS",
    },
    "bs_markets": {
        "url": "https://www.business-standard.com/rss/markets-106.rss",
        "is_official_filing": False,
        "category": "MARKET_NEWS",
    },
}

STOPWORD_SYMBOLS = {
    "ALL", "AND", "ARE", "BUT", "FOR", "GAS", "GET", "HAS", "HER", "HIM",
    "HIS", "HOW", "NEW", "NOT", "NOW", "OIL", "ONE", "OUR", "OUT", "OWN",
    "RED", "RUN", "SEE", "SET", "SHE", "SUN", "THE", "TOP", "TWO", "USE",
    "WAY", "WHO", "WHY", "WIN", "YES", "YOU",
}

COMPANY_ALIASES: dict[str, str] = {
    "sbi": "SBIN",
    "state bank": "SBIN",
    "maruti": "MARUTI",
    "l&t": "LT",
    "larsen": "LT",
    "bajaj finance": "BAJFINANCE",
    "bharti airtel": "BHARTIARTL",
    "kotak bank": "KOTAKBANK",
    "axis bank": "AXISBANK",
    "adani ports": "ADANIPORTS",
}

EVENT_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ORDER_WIN", ("order win", "wins order", "contract", "awarded", "bagged", "deal worth")),
    ("EARNINGS", ("q1", "q2", "q3", "q4", "quarterly", "profit", "revenue", "ebitda", "results")),
    ("M_AND_A", ("acquire", "acquisition", "merger", "stake", "buyout", "joint venture")),
    ("EXPANSION", ("expansion", "capex", "new plant", "capacity", "launch", "commission")),
    ("LITIGATION", ("litigation", "fraud", "probe", "penalty", "fine", "investigation", "raid")),
    ("REGULATORY", ("rbi", "sebi", "regulatory", "approval", "circular", "guideline")),
    ("POLICY", ("government", "ministry", "cabinet", "policy", "pli", "budget", "tariff")),
)

POSITIVE_KEYWORDS = (
    "surge", "gain", "growth", "profit", "order win", "bags", "awarded",
    "approval", "upgrade", "bullish", "expansion", "beat", "strong", "rise",
)
NEGATIVE_KEYWORDS = (
    "fall", "drop", "loss", "decline", "fraud", "penalty", "probe", "downgrade",
    "bearish", "litigation", "default", "weak", "slump", "cut", "warning",
)


@dataclass(frozen=True)
class RssItem:
    """Parsed RSS item."""

    title: str
    url: str
    summary: str
    published_at: datetime | None


def _clean_text(raw: str | None) -> str:
    if not raw:
        return ""
    no_tags = re.sub(r"<[^>]+>", " ", html.unescape(raw))
    return re.sub(r"\s+", " ", no_tags).strip()


def _parse_pubdate(raw: str | None) -> datetime | None:
    if not raw or not raw.strip():
        return None
    try:
        dt = parsedate_to_datetime(raw.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (TypeError, ValueError):
        return None


def parse_rss_xml(xml_bytes: bytes) -> list[RssItem]:
    """Parse RSS XML bytes into a list of RssItem objects."""
    root = ET.fromstring(xml_bytes)
    items: list[RssItem] = []
    for node in root.findall(".//item"):
        title = _clean_text(node.findtext("title"))
        link = (node.findtext("link") or "").strip()
        summary = _clean_text(node.findtext("description"))
        pub_dt = _parse_pubdate(node.findtext("pubDate"))
        if title and link:
            items.append(RssItem(title=title, url=link, summary=summary, published_at=pub_dt))
    return items


def classify_event_and_sentiment(text: str) -> tuple[str, str, float, float]:
    """Rule-based baseline classifier returning (event_type, sentiment, score, materiality)."""
    lower = text.lower()

    event_type = "GENERAL"
    for candidate_type, keywords in EVENT_RULES:
        if any(kw in lower for kw in keywords):
            event_type = candidate_type
            break

    pos_hits = sum(1 for kw in POSITIVE_KEYWORDS if kw in lower)
    neg_hits = sum(1 for kw in NEGATIVE_KEYWORDS if kw in lower)

    if pos_hits > neg_hits:
        sentiment = "positive"
        score = min(0.90, 0.55 + 0.10 * (pos_hits - neg_hits))
    elif neg_hits > pos_hits:
        sentiment = "negative"
        score = min(0.90, 0.55 + 0.10 * (neg_hits - pos_hits))
    else:
        sentiment = "neutral"
        score = 0.50

    materiality = 0.75 if event_type != "GENERAL" else 0.35
    return event_type, sentiment, round(score, 4), materiality


def _normalize_company_name(name: str) -> str:
    cleaned = re.sub(
        r"\b(limited|ltd\.?|corporation|corp\.?|incorporated|inc\.?)\b",
        "",
        name.lower(),
    )
    return re.sub(r"\s+", " ", cleaned).strip()


def match_securities_in_text(
    text: str,
    securities: list[tuple[int, str, str]],
) -> list[tuple[int, float, str]]:
    """Return [(security_id, relevance_score, match_method)] for matched NSE companies."""
    lower = text.lower()
    matches: list[tuple[int, float, str]] = []
    matched_ids: set[int] = set()
    symbol_to_id = {sym: sid for sid, sym, _ in securities}

    for alias, target_symbol in COMPANY_ALIASES.items():
        sid = symbol_to_id.get(target_symbol)
        if sid is not None and re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", lower):
            matches.append((sid, 0.95, "alias"))
            matched_ids.add(sid)

    for sec_id, symbol, company_name in securities:
        if sec_id in matched_ids:
            continue
        short_name = _normalize_company_name(company_name)
        if len(short_name) >= 5 and re.search(rf"\b{re.escape(short_name)}\b", lower):
            matches.append((sec_id, 1.0, "company_name"))
            matched_ids.add(sec_id)
            continue

        if (
            len(symbol) >= 3
            and symbol not in STOPWORD_SYMBOLS
            and re.search(rf"\b{re.escape(symbol)}\b", text)
        ):
            matches.append((sec_id, 0.85, "exact_symbol"))
            matched_ids.add(sec_id)

    return matches


def _fetch_rss_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read()


def ingest_rss_news(
    feeds: dict[str, dict[str, Any]] | None = None,
    config: DatabaseConfig | None = None,
) -> dict[str, int]:
    """Fetch verified RSS feeds, store deduplicated news, classify events, and link securities."""
    init_all_schemas(config=config)
    active_feeds = feeds or RSS_FEEDS

    with get_connection(config) as conn:
        sec_rows = conn.execute(
            """
            SELECT id, symbol, company_name
            FROM securities
            WHERE exchange = 'NSE' AND is_eligible = TRUE;
            """
        ).fetchall()
    securities = [(int(r[0]), str(r[1]), str(r[2])) for r in sec_rows]

    feeds_fetched = 0
    items_parsed = 0
    new_items_inserted = 0
    events_created = 0
    security_links_created = 0

    for feed_name, meta in active_feeds.items():
        source_id = upsert_data_source(
            name=feed_name,
            source_type="rss_feed",
            base_url=meta["url"],
            notes=f"Verified RSS feed ({meta['category']})",
            config=config,
        )
        try:
            xml_bytes = _fetch_rss_bytes(meta["url"])
            rss_items = parse_rss_xml(xml_bytes)
            feeds_fetched += 1
        except Exception:
            continue

        items_parsed += len(rss_items)

        with get_connection(config) as conn:
            with conn.transaction():
                for item in rss_items:
                    inserted = conn.execute(
                        """
                        INSERT INTO news_items (
                            source_id, url, headline, summary, published_at,
                            is_official_filing, raw_payload
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
                        ON CONFLICT (url) DO NOTHING
                        RETURNING id;
                        """,
                        (
                            source_id,
                            item.url,
                            item.title,
                            item.summary,
                            item.published_at,
                            bool(meta["is_official_filing"]),
                            json.dumps({"title": item.title, "url": item.url}),
                        ),
                    ).fetchone()

                    if inserted is None:
                        continue

                    news_id = int(inserted[0])
                    new_items_inserted += 1

                    combined_text = f"{item.title}. {item.summary}"
                    event_type, sentiment, sent_score, materiality = classify_event_and_sentiment(
                        combined_text
                    )
                    ev_row = conn.execute(
                        """
                        INSERT INTO market_events (
                            news_item_id, event_type, category, sentiment_label,
                            sentiment_score, impact_direction, materiality_score,
                            confidence_score, model_version
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'rule_baseline_v1')
                        RETURNING id;
                        """,
                        (
                            news_id,
                            event_type,
                            meta["category"],
                            sentiment,
                            sent_score,
                            sentiment,
                            materiality,
                            0.60,
                        ),
                    ).fetchone()
                    assert ev_row is not None
                    event_id = int(ev_row[0])
                    events_created += 1

                    for sec_id, rel_score, method in match_securities_in_text(
                        combined_text, securities
                    ):
                        conn.execute(
                            """
                            INSERT INTO event_securities (
                                event_id, security_id, relevance_score, match_method
                            )
                            VALUES (%s, %s, %s, %s)
                            ON CONFLICT (event_id, security_id) DO NOTHING;
                            """,
                            (event_id, sec_id, rel_score, method),
                        )
                        security_links_created += 1

    return {
        "feeds_fetched": feeds_fetched,
        "items_parsed": items_parsed,
        "new_items_inserted": new_items_inserted,
        "events_created": events_created,
        "security_links_created": security_links_created,
    }

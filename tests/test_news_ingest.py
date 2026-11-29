"""Unit and integration tests for Phase 8 RSS news ingestion and event matching."""

import pytest

from stock_intel.db import get_connection
from stock_intel.news_ingest import (
    classify_event_and_sentiment,
    ingest_rss_news,
    match_securities_in_text,
    parse_rss_xml,
)


def test_parse_rss_xml() -> None:
    xml_data = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>TCS wins major order worth $500M</title>
        <link>https://example.com/news/1</link>
        <description>&lt;p&gt;Tata Consultancy Services expands deal.&lt;/p&gt;</description>
        <pubDate>Sun, 29 Nov 2026 10:00:00 +0530</pubDate>
      </item>
    </channel></rss>"""
    items = parse_rss_xml(xml_data)
    assert len(items) == 1
    assert items[0].title == "TCS wins major order worth $500M"
    assert items[0].summary == "Tata Consultancy Services expands deal."
    assert items[0].published_at is not None


def test_classify_event_and_sentiment() -> None:
    ev_type, sentiment, score, materiality = classify_event_and_sentiment(
        "Reliance Industries wins order worth Rs 5,000 crore, shares surge"
    )
    assert ev_type == "ORDER_WIN"
    assert sentiment == "positive"
    assert score > 0.5
    assert materiality > 0.5


def test_match_securities_in_text() -> None:
    secs = [
        (1, "RELIANCE", "Reliance Industries Limited"),
        (2, "TCS", "Tata Consultancy Services Limited"),
        (3, "ALL", "Some All Word Company"),
        (4, "SBIN", "State Bank of India"),
    ]
    matches = match_securities_in_text(
        "Reliance Industries, TCS, and SBI report strong growth across all segments",
        secs,
    )
    matched_ids = {m[0] for m in matches}
    assert matched_ids == {1, 2, 4}


@pytest.mark.live
def test_ingest_rss_news_live() -> None:
    summary = ingest_rss_news()
    assert summary["feeds_fetched"] >= 3
    assert summary["items_parsed"] >= 50

    with get_connection() as conn:
        news_cnt = conn.execute("SELECT COUNT(*) FROM news_items;").fetchone()
        ev_cnt = conn.execute("SELECT COUNT(*) FROM market_events;").fetchone()
    assert news_cnt is not None and news_cnt[0] >= 50
    assert ev_cnt is not None and ev_cnt[0] >= 50

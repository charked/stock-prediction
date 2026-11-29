"""Provider-agnostic LLM client abstraction (Gemini REST + deterministic fallback)."""

import json
import os
from typing import Any, Protocol
import urllib.request


class LLMClient(Protocol):
    """Minimal interface for structured JSON generation."""

    provider_name: str
    model_name: str

    def generate_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Generate a parsed JSON dictionary from prompts."""
        ...


class DeterministicEvidenceClient:
    """Zero-cost local client that formats verified DB evidence into a structured report."""

    provider_name = "deterministic_local"
    model_name = "evidence_formatter_v1"

    def generate_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        evidence = json.loads(user_prompt)
        sec = evidence["security"]
        price = evidence.get("latest_price") or {}
        fund = evidence.get("fundamentals") or {}
        events = evidence.get("recent_events") or []

        symbol = sec["symbol"]
        name = sec["company_name"]
        sector = sec.get("sector") or "Unclassified"
        close_px = price.get("close_price")
        trade_dt = price.get("trade_date")

        roe = fund.get("roe")
        net_margin = fund.get("net_margin")
        pe = fund.get("pe_ratio")
        score = fund.get("fundamental_score")

        summary = (
            f"{name} ({symbol}, Sector: {sector}) last closed at INR {close_px} on {trade_dt}. "
            f"Composite fundamental score is {score}/100 (ROE: {roe}, Net Margin: {net_margin}, P/E: {pe})."
        )
        bull_case = (
            f"Fundamental score of {score}/100 with ROE={roe} and Net Margin={net_margin}. "
            f"Tracked {len(events)} recent news/filing events."
        )
        bear_case = (
            "Price-only quantitative baseline models currently show low out-of-sample calibration; "
            "valuation and sector headwinds must be monitored."
        )
        risks = (
            "Earnings disappointment, margin compression, regulatory/macro shifts, "
            "or adverse sector rotation."
        )
        invalidation = (
            "Thesis is invalidated if ROE or net margins deteriorate materially over two "
            "consecutive quarters or if price breaks long-term trend on negative fundamental news."
        )
        citations = [
            {"source": ev["source"], "url": ev["url"], "headline": ev["headline"]}
            for ev in events[:5]
            if ev.get("url")
        ]
        return {
            "summary": summary,
            "bull_case": bull_case,
            "bear_case": bear_case,
            "risks": risks,
            "invalidation_conditions": invalidation,
            "citations": citations,
        }


class GeminiRESTClient:
    """Gemini API client using standard HTTPS REST calls (no extra SDK required)."""

    provider_name = "gemini"

    def __init__(self, api_key: str, model_name: str = "gemini-2.5-flash") -> None:
        self.api_key = api_key
        self.model_name = model_name

    def generate_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model_name}:generateContent?key={self.api_key}"
        )
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
            },
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        text = body["candidates"][0]["content"]["parts"][0]["text"]
        return dict(json.loads(text))


def get_llm_client() -> LLMClient:
    """Return GeminiRESTClient if GEMINI_API_KEY is configured, else DeterministicEvidenceClient."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if api_key:
        return GeminiRESTClient(api_key=api_key)
    return DeterministicEvidenceClient()

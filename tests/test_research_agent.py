"""Tests for Phase 9 evidence-backed AI research agent and caching."""

from stock_intel.llm_client import DeterministicEvidenceClient
from stock_intel.research_agent import (
    build_company_evidence,
    generate_company_research_report,
)


def test_build_company_evidence() -> None:
    ev = build_company_evidence("TCS")
    assert ev["security"]["symbol"] == "TCS"
    assert ev["latest_price"] is not None
    assert ev["fundamentals"] is not None
    assert ev["fundamentals"]["fundamental_score"] is not None


def test_generate_and_cache_research_report() -> None:
    client = DeterministicEvidenceClient()
    first = generate_company_research_report("RELIANCE", llm_client=client, use_cache=False)
    assert first["cached"] is False
    assert "RELIANCE" in first["summary"]
    assert len(first["invalidation_conditions"]) > 10

    second = generate_company_research_report("RELIANCE", llm_client=client, use_cache=True)
    assert second["cached"] is True
    assert second["summary"] == first["summary"]

"""Integration tests for Phase 13 FastAPI endpoints."""

from fastapi.testclient import TestClient

from stock_intel.api import app

client = TestClient(app)


def test_health_endpoint() -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_dashboard_root_serves_html() -> None:
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers.get("content-type", "")


def test_overview_and_stocks_endpoints() -> None:
    ov = client.get("/api/overview")
    assert ov.status_code == 200
    data = ov.json()
    assert data["nifty50"] is not None
    assert len(data["top_stocks"]) >= 5

    stocks = client.get("/api/stocks?q=TCS")
    assert stocks.status_code == 200
    assert any(s["symbol"] == "TCS" for s in stocks.json())


def test_stock_detail_and_ledger_endpoints() -> None:
    report_resp = client.post("/api/stocks/RELIANCE/report")
    assert report_resp.status_code == 200
    assert "RELIANCE" in report_resp.json()["summary"]

    detail = client.get("/api/stocks/RELIANCE?horizon=126")
    assert detail.status_code == 200
    body = detail.json()
    assert body["evidence"]["security"]["symbol"] == "RELIANCE"
    assert len(body["price_history"]) > 0
    assert body["research_report"] is not None
    assert body["recommendation"]["horizon_days"] == 126

    ledger = client.get("/api/ledger")
    assert ledger.status_code == 200
    assert "items" in ledger.json()

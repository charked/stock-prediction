"""Integration tests for schema initialization and securities CRUD."""

from stock_intel.db import init_schema
from stock_intel.repositories import list_securities, upsert_data_source, upsert_security


def test_schema_and_sample_securities() -> None:
    """Verify schema creation, sample company upserts, and duplicate prevention."""
    # Running init_schema twice confirms it is idempotent.
    init_schema()
    init_schema()

    source_id = upsert_data_source(
        name="manual_seed",
        source_type="seed",
        notes="Phase 2 sample NSE equities",
    )
    assert source_id > 0

    samples = [
        ("RELIANCE", "INE002A01018", "Reliance Industries Limited", "Energy"),
        ("TCS", "INE467B01029", "Tata Consultancy Services Limited", "IT"),
        ("HDFCBANK", "INE040A01034", "HDFC Bank Limited", "Financial Services"),
    ]

    first_ids = [
        upsert_security(
            symbol=symbol,
            isin=isin,
            company_name=name,
            sector=sector,
            source_id=source_id,
        )
        for symbol, isin, name, sector in samples
    ]
    # Re-inserting the same symbols should update in place and return the same IDs.
    second_ids = [
        upsert_security(
            symbol=symbol,
            isin=isin,
            company_name=name,
            sector=sector,
            source_id=source_id,
        )
        for symbol, isin, name, sector in samples
    ]
    assert first_ids == second_ids

    rows = list_securities(exchange="NSE", instrument_type="EQUITY")
    symbols = [r["symbol"] for r in rows]
    assert "HDFCBANK" in symbols
    assert "RELIANCE" in symbols
    assert "TCS" in symbols

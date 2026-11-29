"""Unit and integration tests for NSE stock universe import."""

from datetime import date
from pathlib import Path

import pytest

from stock_intel.db import get_connection
from stock_intel.universe import (
    classify_nse_series,
    import_nse_equity_universe,
    is_valid_isin,
    parse_nse_equity_csv,
)


def test_is_valid_isin() -> None:
    assert is_valid_isin("INE002A01018") is True
    assert is_valid_isin("US0378331005") is False
    assert is_valid_isin("INE123") is False


def test_classify_nse_series() -> None:
    assert classify_nse_series("EQ") == ("EQUITY", True)
    assert classify_nse_series("BE") == ("EQUITY", False)
    assert classify_nse_series("BZ") == ("EQUITY", False)
    assert classify_nse_series("SM") == ("SME", False)
    assert classify_nse_series("ETF") == ("ETF", False)
    assert classify_nse_series("REIT") == ("REIT", False)


def test_parse_nse_equity_csv_handles_spaces_and_errors() -> None:
    sample_csv = (
        "SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n"
        "RELIANCE,Reliance Industries Limited,EQ,29-NOV-1977,10,1,INE002A01018,10\n"
        "BADROW,Broken Company,EQ,NOT-A-DATE,10,1,INE000000001,10\n"
    )
    rows, errors = parse_nse_equity_csv(sample_csv)
    assert len(rows) == 1
    assert len(errors) == 1
    assert rows[0].symbol == "RELIANCE"
    assert rows[0].listing_date == date(1977, 11, 29)
    assert rows[0].is_eligible is True


def test_import_nse_equity_universe_from_local_csv(tmp_path: Path) -> None:
    csv_file = tmp_path / "EQUITY_L.csv"
    csv_file.write_text(
        "SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n"
        "RELIANCE,Reliance Industries Limited,EQ,29-NOV-1977,10,1,INE002A01018,10\n"
        "21STCENMGM,21st Century Management Services Limited,BE,03-MAY-1995,10,1,INE253B01015,10\n",
        encoding="utf-8",
    )
    summary = import_nse_equity_universe(csv_path=csv_file)
    assert summary["valid_rows"] == 2
    assert summary["invalid_rows"] == 0
    assert summary["eligible_eq"] == 1
    assert summary["surveillance_be_bz"] == 1

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT symbol, series, listing_date, is_eligible
            FROM securities
            WHERE exchange = 'NSE' AND symbol = 'RELIANCE';
            """
        ).fetchone()
        assert row is not None
        assert row[0] == "RELIANCE"
        assert row[1] == "EQ"
        assert row[2] == date(1977, 11, 29)
        assert row[3] is True


@pytest.mark.live
def test_import_nse_equity_universe_live() -> None:
    summary = import_nse_equity_universe()
    assert summary["valid_rows"] > 2000
    assert summary["invalid_rows"] == 0
    assert summary["eligible_eq"] > 2000

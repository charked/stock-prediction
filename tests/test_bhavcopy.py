"""Unit and integration tests for NSE UDiFF Bhavcopy ingestion."""

from datetime import date
from pathlib import Path
import zipfile

import pytest

from stock_intel.bhavcopy import (
    build_udiff_bhavcopy_url,
    ingest_udiff_bhavcopy,
    ingest_udiff_bhavcopy_range,
    iter_weekdays,
    parse_udiff_bhavcopy_zip,
)
from stock_intel.db import get_connection


def test_build_udiff_bhavcopy_url() -> None:
    url = build_udiff_bhavcopy_url(date(2026, 11, 27))
    assert url.endswith("BhavCopy_NSE_CM_0_0_0_20261127_F_0000.csv.zip")


def test_parse_udiff_bhavcopy_zip_filters_and_validates(tmp_path: Path) -> None:
    csv_content = (
        "TradDt,Sgmt,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,PrvsClsgPric,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd\n"
        "2026-11-27,CM,RELIANCE,EQ,1300.0,1315.0,1295.0,1310.0,1298.0,5000000,6500000000,120000\n"
        "2026-11-27,CM,BADSTOCK,EQ,100.0,90.0,110.0,95.0,100.0,1000,95000,10\n"
        "2026-11-27,CM,SGBJUN28,GB,12400.0,12690.0,12400.0,12646.0,12305.0,991,12459085,35\n"
    )
    zip_path = tmp_path / "sample_bhavcopy.csv.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("sample.csv", csv_content)

    rows, skipped = parse_udiff_bhavcopy_zip(
        zip_path,
        symbol_to_id={"RELIANCE": 1, "BADSTOCK": 2},
    )
    assert len(rows) == 1
    assert skipped == 1
    assert rows[0].security_id == 1
    assert rows[0].volume == 5000000


@pytest.mark.live
def test_ingest_udiff_bhavcopy_real_day() -> None:
    target = date(2026, 11, 27)
    result = ingest_udiff_bhavcopy(target)
    assert result["status"] == "SUCCESS"
    assert int(result["rows_upserted"]) > 2000

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT s.symbol, dp.trade_date, dp.open_price, dp.close_price, dp.volume
            FROM daily_prices dp
            JOIN securities s ON s.id = dp.security_id
            WHERE s.symbol = 'RELIANCE' AND dp.trade_date = %s;
            """,
            (target,),
        ).fetchone()
        assert row is not None
        assert row[0] == "RELIANCE"
        assert row[3] > 0
        assert row[4] >= 0


def test_iter_weekdays_skips_weekends() -> None:
    # 2026-11-27 is Friday, 2026-11-28 is Saturday, 2026-11-29 is Sunday, 2026-11-30 is Monday.
    days = list(iter_weekdays(date(2026, 11, 27), date(2026, 11, 30)))
    assert days == [date(2026, 11, 27), date(2026, 11, 30)]


@pytest.mark.live
def test_ingest_udiff_bhavcopy_range_incremental() -> None:
    start = date(2026, 11, 23)
    end = date(2026, 11, 27)

    first_run = ingest_udiff_bhavcopy_range(start, end, delay_seconds=0.3)
    assert first_run["days_ingested"] + first_run["days_holiday"] + first_run["days_skipped_existing"] == 5

    # Running the exact same range again should skip all 5 weekdays.
    second_run = ingest_udiff_bhavcopy_range(start, end, delay_seconds=0.0)
    assert second_run["days_ingested"] == 0
    assert second_run["days_holiday"] == 0
    assert second_run["days_skipped_existing"] == 5

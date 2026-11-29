"""Tests for corporate-action split adjustment and ISIN symbol-rename tracking."""

from datetime import date
from pathlib import Path
import zipfile

from stock_intel.bhavcopy import parse_udiff_bhavcopy_zip
from stock_intel.corporate_actions import compute_adjusted_close_series


def test_compute_adjusted_close_series_removes_fake_split_drop() -> None:
    # 5-for-1 split on 2026-06-01: pre-split price 500 -> 100 adjusted.
    raw_prices = [
        (date(2026, 5, 29), 500.0),
        (date(2026, 6, 1), 102.0),
        (date(2026, 6, 2), 104.0),
    ]
    splits = [(date(2026, 6, 1), 5.0)]
    adjusted = compute_adjusted_close_series(raw_prices, splits)
    assert adjusted[0] == (date(2026, 5, 29), 100.0)
    assert adjusted[1] == (date(2026, 6, 1), 102.0)
    assert adjusted[2] == (date(2026, 6, 2), 104.0)


def test_bhavcopy_isin_matching_detects_symbol_rename(tmp_path: Path) -> None:
    csv_content = (
        "TradDt,Sgmt,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,PrvsClsgPric,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd\n"
        "2026-11-27,CM,INE999A01018,NEWNAME,EQ,100.0,105.0,99.0,104.0,100.0,50000,5200000,200\n"
    )
    zip_path = tmp_path / "rename.csv.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("rename.csv", csv_content)

    renames: list[tuple[int, str, str, date]] = []
    rows, skipped = parse_udiff_bhavcopy_zip(
        zip_path,
        symbol_to_id={"OLDNAME": 42},
        isin_to_sec={"INE999A01018": (42, "OLDNAME")},
        detected_renames=renames,
    )
    assert skipped == 0
    assert len(rows) == 1
    assert rows[0].security_id == 42
    assert renames == [(42, "OLDNAME", "NEWNAME", date(2026, 11, 27))]

"""NSE stock universe download, validation, classification, and PostgreSQL import."""

import csv
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import io
from pathlib import Path
import urllib.request

from stock_intel.config import DatabaseConfig, PROJECT_ROOT
from stock_intel.db import get_connection, init_all_schemas
from stock_intel.repositories import upsert_data_source

NSE_EQUITY_LIST_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"

SERIES_CLASSIFICATION: dict[str, tuple[str, bool]] = {
    "EQ": ("EQUITY", True),
    "BE": ("EQUITY", False),
    "BZ": ("EQUITY", False),
    "SM": ("SME", False),
    "ST": ("SME", False),
    "ETF": ("ETF", False),
    "REIT": ("REIT", False),
    "INVIT": ("INVIT", False),
}


@dataclass(frozen=True)
class NseSecurityRow:
    """Validated row from NSE's EQUITY_L.csv."""

    symbol: str
    company_name: str
    series: str
    listing_date: date
    paid_up_value: Decimal
    market_lot: int
    isin: str
    face_value: Decimal
    instrument_type: str
    is_eligible: bool


def is_valid_isin(isin: str) -> bool:
    """Return True if ISIN is a 12-character alphanumeric string starting with 'IN'."""
    cleaned = isin.strip().upper()
    return len(cleaned) == 12 and cleaned.startswith("IN") and cleaned.isalnum()


def classify_nse_series(series: str) -> tuple[str, bool]:
    """Map an NSE series code to (instrument_type, is_eligible)."""
    return SERIES_CLASSIFICATION.get(series.strip().upper(), ("OTHER", False))


def _parse_decimal(value: str) -> Decimal | None:
    try:
        return Decimal(value.strip())
    except (InvalidOperation, ValueError):
        return None


def parse_nse_equity_csv(csv_text: str) -> tuple[list[NseSecurityRow], list[str]]:
    """Parse and validate NSE EQUITY_L.csv content, returning (valid_rows, errors)."""
    reader = csv.DictReader(io.StringIO(csv_text))
    if not reader.fieldnames:
        return [], ["CSV file has no header row."]

    # NSE headers often contain leading spaces (e.g. ' SERIES').
    reader.fieldnames = [name.strip() for name in reader.fieldnames]

    valid_rows: list[NseSecurityRow] = []
    errors: list[str] = []

    for line_num, raw in enumerate(reader, start=2):
        symbol = (raw.get("SYMBOL") or "").strip().upper()
        company_name = (raw.get("NAME OF COMPANY") or "").strip()
        series = (raw.get("SERIES") or "").strip().upper()
        isin = (raw.get("ISIN NUMBER") or "").strip().upper()
        listing_str = (raw.get("DATE OF LISTING") or "").strip()
        paid_up = _parse_decimal(raw.get("PAID UP VALUE") or "")
        face_val = _parse_decimal(raw.get("FACE VALUE") or "")

        try:
            market_lot = int((raw.get("MARKET LOT") or "").strip())
        except ValueError:
            market_lot = 0

        try:
            listing_date = datetime.strptime(listing_str, "%d-%b-%Y").date()
        except ValueError:
            errors.append(f"Line {line_num} ({symbol}): invalid listing date '{listing_str}'")
            continue

        if not symbol or not company_name:
            errors.append(f"Line {line_num}: missing symbol or company name")
            continue
        if not is_valid_isin(isin):
            errors.append(f"Line {line_num} ({symbol}): invalid ISIN '{isin}'")
            continue
        if paid_up is None or face_val is None or market_lot <= 0:
            errors.append(f"Line {line_num} ({symbol}): invalid numeric values")
            continue

        instrument_type, is_eligible = classify_nse_series(series)
        valid_rows.append(
            NseSecurityRow(
                symbol=symbol,
                company_name=company_name,
                series=series,
                listing_date=listing_date,
                paid_up_value=paid_up,
                market_lot=market_lot,
                isin=isin,
                face_value=face_val,
                instrument_type=instrument_type,
                is_eligible=is_eligible,
            )
        )

    return valid_rows, errors


def download_nse_equity_csv(output_dir: Path | None = None) -> Path:
    """Download NSE EQUITY_L.csv and save a dated raw copy for provenance."""
    target_dir = output_dir or RAW_DATA_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / f"nse_equity_l_{date.today().isoformat()}.csv"

    req = urllib.request.Request(
        NSE_EQUITY_LIST_URL,
        headers={"User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        content = resp.read()

    target_path.write_bytes(content)
    return target_path


def import_nse_equity_universe(
    csv_path: Path | None = None,
    config: DatabaseConfig | None = None,
) -> dict[str, int]:
    """Import NSE EQUITY_L.csv into PostgreSQL and return summary counts."""
    init_all_schemas(config=config)
    path = csv_path or download_nse_equity_csv()
    csv_text = path.read_text(encoding="utf-8", errors="replace")

    valid_rows, errors = parse_nse_equity_csv(csv_text)
    source_id = upsert_data_source(
        name="nse_equity_l",
        source_type="exchange_csv",
        base_url=NSE_EQUITY_LIST_URL,
        notes="Official NSE mainboard equity master list",
        config=config,
    )

    upsert_sql = """
        INSERT INTO securities (
            symbol, isin, company_name, exchange, instrument_type,
            series, listing_date, face_value, paid_up_value, market_lot,
            is_eligible, source_id
        )
        VALUES (%s, %s, %s, 'NSE', %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (exchange, symbol) DO UPDATE
        SET isin = EXCLUDED.isin,
            company_name = EXCLUDED.company_name,
            instrument_type = EXCLUDED.instrument_type,
            series = EXCLUDED.series,
            listing_date = EXCLUDED.listing_date,
            face_value = EXCLUDED.face_value,
            paid_up_value = EXCLUDED.paid_up_value,
            market_lot = EXCLUDED.market_lot,
            is_eligible = EXCLUDED.is_eligible,
            source_id = EXCLUDED.source_id,
            updated_at = NOW();
    """

    params = [
        (
            row.symbol,
            row.isin,
            row.company_name,
            row.instrument_type,
            row.series,
            row.listing_date,
            row.face_value,
            row.paid_up_value,
            row.market_lot,
            row.is_eligible,
            source_id,
        )
        for row in valid_rows
    ]

    with get_connection(config) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.executemany(upsert_sql, params)

    eligible_eq = sum(1 for r in valid_rows if r.is_eligible)
    return {
        "valid_rows": len(valid_rows),
        "invalid_rows": len(errors),
        "eligible_eq": eligible_eq,
        "surveillance_be_bz": len(valid_rows) - eligible_eq,
    }

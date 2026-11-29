"""NSE UDiFF daily Bhavcopy downloader, validator, and PostgreSQL ingester."""

import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import io
from pathlib import Path
import time
from typing import Iterator
import urllib.error
import urllib.request
import zipfile

from stock_intel.config import DatabaseConfig, PROJECT_ROOT
from stock_intel.db import get_connection, init_all_schemas
from stock_intel.repositories import upsert_data_source

NSE_UDIFF_URL_TEMPLATE = (
    "https://nsearchives.nseindia.com/content/cm/"
    "BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip"
)
RAW_BHAVCOPY_DIR = PROJECT_ROOT / "data" / "raw" / "bhavcopy"
ALLOWED_SERIES = {"EQ", "BE", "BZ"}


@dataclass(frozen=True)
class DailyPriceRow:
    """Validated daily OHLCV record ready for database insertion."""

    security_id: int
    trade_date: date
    open_price: Decimal
    high_price: Decimal
    low_price: Decimal
    close_price: Decimal
    prev_close: Decimal | None
    volume: int
    turnover_value: Decimal | None
    trades_count: int | None


def build_udiff_bhavcopy_url(trade_date: date) -> str:
    """Return the official NSE UDiFF CM Bhavcopy URL for a given date."""
    return NSE_UDIFF_URL_TEMPLATE.format(ymd=trade_date.strftime("%Y%m%d"))


def download_udiff_bhavcopy(
    trade_date: date,
    output_dir: Path | None = None,
) -> Path | None:
    """Download the UDiFF Bhavcopy zip for trade_date; return None on HTTP 404."""
    target_dir = output_dir or RAW_BHAVCOPY_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / f"BhavCopy_NSE_CM_{trade_date.strftime('%Y%m%d')}.csv.zip"

    url = build_udiff_bhavcopy_url(trade_date)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            target_path.write_bytes(resp.read())
        return target_path
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def _to_decimal(value: str | None) -> Decimal | None:
    if value is None or not value.strip():
        return None
    try:
        return Decimal(value.strip())
    except InvalidOperation:
        return None


def _to_int(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None
    try:
        return int(Decimal(value.strip()))
    except (InvalidOperation, ValueError):
        return None


def parse_udiff_bhavcopy_zip(
    zip_path: Path,
    symbol_to_id: dict[str, int],
    isin_to_sec: dict[str, tuple[int, str]] | None = None,
    detected_renames: list[tuple[int, str, str, date]] | None = None,
) -> tuple[list[DailyPriceRow], int]:
    """Parse an NSE UDiFF Bhavcopy zip and return (valid_rows, skipped_invalid)."""
    with zipfile.ZipFile(zip_path, "r") as zf:
        csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if not csv_names:
            return [], 0
        raw_text = zf.read(csv_names[0]).decode("utf-8", errors="replace")

    reader = csv.DictReader(io.StringIO(raw_text))
    valid_rows: list[DailyPriceRow] = []
    skipped_invalid = 0

    for raw in reader:
        if (raw.get("Sgmt") or "").strip().upper() != "CM":
            continue
        series = (raw.get("SctySrs") or "").strip().upper()
        if series not in ALLOWED_SERIES:
            continue

        symbol = (raw.get("TckrSymb") or "").strip().upper()
        isin = (raw.get("ISIN") or "").strip().upper()

        security_id: int | None = None
        if isin_to_sec is not None and isin in isin_to_sec:
            security_id, old_symbol = isin_to_sec[isin]
            if symbol and old_symbol != symbol and detected_renames is not None:
                try:
                    eff_dt = date.fromisoformat((raw.get("TradDt") or "").strip())
                except ValueError:
                    eff_dt = date.today()
                detected_renames.append((security_id, old_symbol, symbol, eff_dt))
        else:
            security_id = symbol_to_id.get(symbol)

        if security_id is None:
            continue

        try:
            trade_date = date.fromisoformat((raw.get("TradDt") or "").strip())
        except ValueError:
            skipped_invalid += 1
            continue

        open_p = _to_decimal(raw.get("OpnPric"))
        high_p = _to_decimal(raw.get("HghPric"))
        low_p = _to_decimal(raw.get("LwPric"))
        close_p = _to_decimal(raw.get("ClsPric"))
        prev_close = _to_decimal(raw.get("PrvsClsgPric"))
        volume = _to_int(raw.get("TtlTradgVol"))
        turnover = _to_decimal(raw.get("TtlTrfVal"))
        trades = _to_int(raw.get("TtlNbOfTxsExctd"))

        if (
            open_p is None
            or high_p is None
            or low_p is None
            or close_p is None
            or volume is None
            or open_p <= 0
            or high_p <= 0
            or low_p <= 0
            or close_p <= 0
            or high_p < low_p
            or volume < 0
        ):
            skipped_invalid += 1
            continue

        valid_rows.append(
            DailyPriceRow(
                security_id=security_id,
                trade_date=trade_date,
                open_price=open_p,
                high_price=high_p,
                low_price=low_p,
                close_price=close_p,
                prev_close=prev_close,
                volume=volume,
                turnover_value=turnover,
                trades_count=trades,
            )
        )

    return valid_rows, skipped_invalid


def _load_nse_lookup_maps(
    config: DatabaseConfig | None = None,
) -> tuple[dict[str, tuple[int, str]], dict[str, int]]:
    with get_connection(config) as conn:
        rows = conn.execute(
            "SELECT id, symbol, isin FROM securities WHERE exchange = 'NSE';"
        ).fetchall()
    isin_to_sec: dict[str, tuple[int, str]] = {}
    symbol_to_id: dict[str, int] = {}
    for sec_id, symbol, isin in rows:
        sym = str(symbol)
        sid = int(sec_id)
        symbol_to_id[sym] = sid
        if isin:
            isin_to_sec[str(isin).strip().upper()] = (sid, sym)
    return isin_to_sec, symbol_to_id


def _log_ingestion(
    source_id: int,
    target_date: date,
    status: str,
    rows_processed: int,
    started_at: datetime,
    error_message: str | None = None,
    config: DatabaseConfig | None = None,
) -> None:
    sql = """
        INSERT INTO ingestion_logs (
            source_id, run_name, target_date, status, rows_processed,
            error_message, started_at, finished_at
        )
        VALUES (%s, 'nse_udiff_bhavcopy', %s, %s, %s, %s, %s, NOW());
    """
    with get_connection(config) as conn:
        with conn.transaction():
            conn.execute(
                sql,
                (source_id, target_date, status, rows_processed, error_message, started_at),
            )


def ingest_udiff_bhavcopy(
    trade_date: date,
    zip_path: Path | None = None,
    config: DatabaseConfig | None = None,
) -> dict[str, object]:
    """Download, validate, and upsert one day's NSE UDiFF Bhavcopy into PostgreSQL."""
    init_all_schemas(config=config)
    started_at = datetime.now(timezone.utc)
    source_id = upsert_data_source(
        name="nse_udiff_bhavcopy",
        source_type="exchange_csv",
        base_url="https://nsearchives.nseindia.com/content/cm/",
        notes="Official NSE daily UDiFF CM Bhavcopy (unadjusted raw OHLCV)",
        config=config,
    )

    try:
        path = zip_path or download_udiff_bhavcopy(trade_date)
        if path is None:
            _log_ingestion(
                source_id=source_id,
                target_date=trade_date,
                status="HOLIDAY_OR_NO_DATA",
                rows_processed=0,
                started_at=started_at,
                config=config,
            )
            return {"status": "HOLIDAY_OR_NO_DATA", "rows_upserted": 0, "skipped_invalid": 0}

        isin_to_sec, symbol_to_id = _load_nse_lookup_maps(config=config)
        detected_renames: list[tuple[int, str, str, date]] = []
        valid_rows, skipped_invalid = parse_udiff_bhavcopy_zip(
            path,
            symbol_to_id=symbol_to_id,
            isin_to_sec=isin_to_sec,
            detected_renames=detected_renames,
        )

        upsert_sql = """
            INSERT INTO daily_prices (
                security_id, trade_date, open_price, high_price, low_price,
                close_price, prev_close, adj_close, volume, turnover_value, trades_count, source_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (security_id, trade_date) DO UPDATE
            SET open_price = EXCLUDED.open_price,
                high_price = EXCLUDED.high_price,
                low_price = EXCLUDED.low_price,
                close_price = EXCLUDED.close_price,
                prev_close = EXCLUDED.prev_close,
                adj_close = COALESCE(daily_prices.adj_close, EXCLUDED.adj_close),
                volume = EXCLUDED.volume,
                turnover_value = EXCLUDED.turnover_value,
                trades_count = EXCLUDED.trades_count,
                source_id = EXCLUDED.source_id,
                ingested_at = NOW();
        """
        params = [
            (
                r.security_id,
                r.trade_date,
                r.open_price,
                r.high_price,
                r.low_price,
                r.close_price,
                r.prev_close,
                r.close_price,
                r.volume,
                r.turnover_value,
                r.trades_count,
                source_id,
            )
            for r in valid_rows
        ]
        with get_connection(config) as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    for sec_id, old_sym, new_sym, eff_dt in detected_renames:
                        cur.execute(
                            """
                            INSERT INTO security_symbol_history (
                                security_id, old_symbol, new_symbol, effective_date, source_id, notes
                            )
                            VALUES (%s, %s, %s, %s, %s, 'Detected via ISIN match in UDiFF Bhavcopy')
                            ON CONFLICT (security_id, old_symbol, new_symbol) DO NOTHING;
                            """,
                            (sec_id, old_sym, new_sym, eff_dt, source_id),
                        )
                        cur.execute(
                            "UPDATE securities SET symbol = %s, updated_at = NOW() WHERE id = %s;",
                            (new_sym, sec_id),
                        )
                    cur.executemany(upsert_sql, params)

        _log_ingestion(
            source_id=source_id,
            target_date=trade_date,
            status="SUCCESS",
            rows_processed=len(valid_rows),
            started_at=started_at,
            config=config,
        )
        return {
            "status": "SUCCESS",
            "rows_upserted": len(valid_rows),
            "skipped_invalid": skipped_invalid,
        }
    except Exception as exc:
        _log_ingestion(
            source_id=source_id,
            target_date=trade_date,
            status="FAILED",
            rows_processed=0,
            started_at=started_at,
            error_message=str(exc),
            config=config,
        )
        raise


def iter_weekdays(start_date: date, end_date: date) -> Iterator[date]:
    """Yield Monday-Friday dates from start_date through end_date inclusive."""
    current = start_date
    while current <= end_date:
        if current.weekday() < 5:
            yield current
        current += timedelta(days=1)


def get_completed_bhavcopy_dates(
    config: DatabaseConfig | None = None,
) -> set[date]:
    """Return dates already marked SUCCESS or HOLIDAY_OR_NO_DATA in ingestion_logs."""
    with get_connection(config) as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT target_date
            FROM ingestion_logs
            WHERE run_name = 'nse_udiff_bhavcopy'
              AND status IN ('SUCCESS', 'HOLIDAY_OR_NO_DATA')
              AND target_date IS NOT NULL;
            """
        ).fetchall()
    return {row[0] for row in rows}


def ingest_udiff_bhavcopy_range(
    start_date: date,
    end_date: date,
    delay_seconds: float = 0.5,
    config: DatabaseConfig | None = None,
) -> dict[str, int]:
    """Incrementally ingest NSE UDiFF Bhavcopies for weekdays in [start_date, end_date]."""
    init_all_schemas(config=config)
    completed = get_completed_bhavcopy_dates(config=config)

    days_ingested = 0
    days_holiday = 0
    days_skipped_existing = 0

    for idx, day in enumerate(iter_weekdays(start_date, end_date)):
        if day in completed:
            days_skipped_existing += 1
            continue

        if idx > 0 and delay_seconds > 0:
            time.sleep(delay_seconds)

        result = ingest_udiff_bhavcopy(day, config=config)
        if result["status"] == "SUCCESS":
            days_ingested += 1
        elif result["status"] == "HOLIDAY_OR_NO_DATA":
            days_holiday += 1

    return {
        "days_ingested": days_ingested,
        "days_holiday": days_holiday,
        "days_skipped_existing": days_skipped_existing,
    }

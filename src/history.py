"""History persistence (data/history.json) and previous-trading-day comparison."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from src.config import HISTORY_FILE


@dataclass
class ExitedStock:
    """A stock that was overbought or oversold on the previous trading day but exited today."""

    category: str  # "과매수 이탈" or "과매도 이탈"
    ticker: str
    company_name: str
    prev_rsi: float
    curr_rsi: float | None
    prev_close: float
    curr_close: float | None
    price_change_pct: float | None
    price_direction: str  # "상승", "하락", "보합", or "미확인"


@dataclass
class DayComparison:
    """Comparison results between today and the most recent previous trading day."""

    prev_trade_date: str | None
    overbought_new: set[str]
    overbought_maintained: set[str]
    overbought_exited: list[ExitedStock]
    oversold_new: set[str]
    oversold_maintained: set[str]
    oversold_exited: list[ExitedStock]


def load_history(path: Path = HISTORY_FILE) -> dict[str, Any]:
    """Load history.json or return an empty schema."""
    if not path.exists():
        return {"schema_version": 1, "records": {}}
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if "records" not in data or not isinstance(data["records"], dict):
        return {"schema_version": 1, "records": {}}
    return data


def save_history(history: dict[str, Any], path: Path = HISTORY_FILE) -> None:
    """Persist history.json with deterministic sorted keys."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Sort records chronologically by date key
    sorted_records = dict(sorted(history.get("records", {}).items()))
    payload = {
        "schema_version": history.get("schema_version", 1),
        "records": sorted_records,
    }
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def get_previous_trading_record(
    history: dict[str, Any], current_trade_date: str
) -> dict[str, Any] | None:
    """Return the most recent non-holiday record strictly before `current_trade_date`."""
    records: dict[str, Any] = history.get("records", {})
    prior_dates = sorted(
        d
        for d, rec in records.items()
        if d < current_trade_date and not rec.get("is_holiday", False)
    )
    if not prior_dates:
        return None
    return records[prior_dates[-1]]


def get_previously_flagged_tickers(prev_record: dict[str, Any] | None) -> set[str]:
    """Return all tickers that were overbought or oversold on the previous trading day."""
    if not prev_record:
        return set()
    ob = {item["ticker"] for item in prev_record.get("overbought", [])}
    os_ = {item["ticker"] for item in prev_record.get("oversold", [])}
    return ob | os_


def _build_exited_stock(
    category: str,
    prev_item: dict[str, Any],
    curr_metrics: dict[str, dict[str, Any]],
) -> ExitedStock:
    ticker = str(prev_item["ticker"])
    prev_rsi = float(prev_item["rsi"])
    prev_close = float(prev_item["close"])
    curr = curr_metrics.get(ticker)

    if curr and curr.get("close") is not None:
        curr_close = float(curr["close"])
        curr_rsi = float(curr["rsi"]) if curr.get("rsi") is not None else None
        if prev_close > 0:
            pct = ((curr_close - prev_close) / prev_close) * 100.0
        else:
            pct = None

        if curr_close > prev_close:
            direction = "상승"
        elif curr_close < prev_close:
            direction = "하락"
        else:
            direction = "보합"
    else:
        curr_close = None
        curr_rsi = None
        pct = None
        direction = "미확인"

    return ExitedStock(
        category=category,
        ticker=ticker,
        company_name=str(prev_item.get("company_name", ticker)),
        prev_rsi=prev_rsi,
        curr_rsi=curr_rsi,
        prev_close=prev_close,
        curr_close=curr_close,
        price_change_pct=pct,
        price_direction=direction,
    )


def compare_with_previous_day(
    prev_record: dict[str, Any] | None,
    curr_overbought: list[dict[str, Any]],
    curr_oversold: list[dict[str, Any]],
    curr_all_metrics: dict[str, dict[str, Any]],
) -> DayComparison:
    """Compare today's overbought/oversold sets against the previous trading day."""
    curr_ob_set = {item["ticker"] for item in curr_overbought}
    curr_os_set = {item["ticker"] for item in curr_oversold}

    if not prev_record:
        return DayComparison(
            prev_trade_date=None,
            overbought_new=curr_ob_set,
            overbought_maintained=set(),
            overbought_exited=[],
            oversold_new=curr_os_set,
            oversold_maintained=set(),
            oversold_exited=[],
        )

    prev_ob_map = {item["ticker"]: item for item in prev_record.get("overbought", [])}
    prev_os_map = {item["ticker"]: item for item in prev_record.get("oversold", [])}
    prev_ob_set = set(prev_ob_map.keys())
    prev_os_set = set(prev_os_map.keys())

    ob_exited = [
        _build_exited_stock("과매수 이탈", prev_ob_map[t], curr_all_metrics)
        for t in sorted(prev_ob_set - curr_ob_set)
    ]
    os_exited = [
        _build_exited_stock("과매도 이탈", prev_os_map[t], curr_all_metrics)
        for t in sorted(prev_os_set - curr_os_set)
    ]

    return DayComparison(
        prev_trade_date=str(prev_record.get("trade_date")),
        overbought_new=curr_ob_set - prev_ob_set,
        overbought_maintained=curr_ob_set & prev_ob_set,
        overbought_exited=ob_exited,
        oversold_new=curr_os_set - prev_os_set,
        oversold_maintained=curr_os_set & prev_os_set,
        oversold_exited=os_exited,
    )

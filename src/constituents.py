"""Fetch latest S&P 500 constituents and consolidate multi-class shares into single companies."""

from __future__ import annotations

from dataclasses import dataclass, field
from io import StringIO
import logging

import pandas as pd
import requests

from src.config import (
    BACKUP_SP500_CSV_URL,
    HTTP_HEADERS,
    HTTP_TIMEOUT_SECONDS,
    KNOWN_MULTI_CLASS_GROUPS,
    TICKER_TO_MULTI_CLASS_GROUP,
    WIKIPEDIA_SP500_URL,
)

logger = logging.getLogger(__name__)


@dataclass
class CompanyConstituent:
    """A single S&P 500 company unit (with any multi-class tickers consolidated)."""

    representative_ticker: str  # Yahoo Finance compatible ticker (e.g., GOOGL, BRK-B)
    company_name: str
    sector: str
    cik: str | None = None
    all_tickers: list[str] = field(default_factory=list)
    is_multi_class: bool = False


def normalize_yahoo_ticker(symbol: str) -> str:
    """Convert S&P 500 ticker format (e.g. BRK.B) to Yahoo Finance format (BRK-B)."""
    return symbol.strip().upper().replace(".", "-")


def _fetch_from_wikipedia() -> pd.DataFrame:
    """Fetch S&P 500 constituent table from Wikipedia."""
    resp = requests.get(
        WIKIPEDIA_SP500_URL,
        headers=HTTP_HEADERS,
        timeout=HTTP_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    tables = pd.read_html(StringIO(resp.text))
    if not tables:
        raise ValueError("No HTML tables found on Wikipedia S&P 500 page.")

    df = tables[0].copy()
    required_cols = {"Symbol", "Security"}
    if not required_cols.issubset(set(df.columns)):
        raise ValueError(f"Unexpected Wikipedia columns: {list(df.columns)}")

    result = pd.DataFrame(
        {
            "symbol": df["Symbol"].astype(str).map(normalize_yahoo_ticker),
            "security": df["Security"].astype(str).str.strip(),
            "sector": (
                df["GICS Sector"].astype(str).str.strip()
                if "GICS Sector" in df.columns
                else ""
            ),
            "cik": (
                df["CIK"].astype(str).str.strip().str.zfill(10)
                if "CIK" in df.columns
                else ""
            ),
        }
    )
    # Clean invalid CIK values
    result["cik"] = result["cik"].replace({"0000000nan": "", "000000None": "", "nan": ""})
    result = result.drop_duplicates(subset=["symbol"]).reset_index(drop=True)
    if len(result) < 480:
        raise ValueError(f"Suspiciously few S&P 500 constituents from Wikipedia: {len(result)}")
    return result


def _fetch_from_backup_csv() -> pd.DataFrame:
    """Fetch S&P 500 constituents from GitHub datasets backup CSV."""
    resp = requests.get(
        BACKUP_SP500_CSV_URL,
        headers=HTTP_HEADERS,
        timeout=HTTP_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    df = pd.read_csv(StringIO(resp.text))
    if "Symbol" not in df.columns:
        raise ValueError(f"Unexpected backup CSV columns: {list(df.columns)}")

    name_col = "Security" if "Security" in df.columns else "Name"
    sector_col = "GICS Sector" if "GICS Sector" in df.columns else "Sector"

    result = pd.DataFrame(
        {
            "symbol": df["Symbol"].astype(str).map(normalize_yahoo_ticker),
            "security": df[name_col].astype(str).str.strip() if name_col in df.columns else "",
            "sector": df[sector_col].astype(str).str.strip() if sector_col in df.columns else "",
            "cik": "",
        }
    )
    result = result.drop_duplicates(subset=["symbol"]).reset_index(drop=True)
    if len(result) < 480:
        raise ValueError(f"Suspiciously few S&P 500 constituents from backup CSV: {len(result)}")
    return result


def _clean_company_name(name: str) -> str:
    """Remove trailing share-class suffixes like '(Class A)' from consolidated company names."""
    for suffix in (" (Class A)", " (Class B)", " (Class C)", " Class A", " Class B", " Class C"):
        if name.endswith(suffix):
            return name[: -len(suffix)].strip()
    return name


def _choose_representative_ticker(tickers: list[str], group_key: str | None) -> str:
    """Choose a consistent representative ticker for a multi-class company."""
    if group_key and group_key in KNOWN_MULTI_CLASS_GROUPS:
        preferred: list[str] = KNOWN_MULTI_CLASS_GROUPS[group_key]["preferred_order"]  # type: ignore[assignment]
        for candidate in preferred:
            if candidate in tickers:
                return candidate

    # General heuristic: prefer ticker ending with 'A' or 'L' (voting Class A), else alphabetical
    sorted_tickers = sorted(tickers)
    for t in sorted_tickers:
        if t.endswith("A") or t.endswith("L"):
            return t
    return sorted_tickers[0]


def consolidate_multi_class_companies(df: pd.DataFrame) -> list[CompanyConstituent]:
    """Group multi-class share listings into single company units.

    Grouping priority:
    1. Explicit known multi-class group (GOOGL/GOOG, FOXA/FOX, NWSA/NWS, etc.)
    2. Identical SEC CIK number (catches any newly added dual-class S&P 500 companies)
    3. Individual ticker
    """
    groups: dict[str, list[dict[str, str]]] = {}

    for row in df.to_dict(orient="records"):
        sym = str(row["symbol"])
        cik = str(row.get("cik") or "").strip()

        if sym in TICKER_TO_MULTI_CLASS_GROUP:
            key = f"KNOWN:{TICKER_TO_MULTI_CLASS_GROUP[sym]}"
        elif cik and cik.isdigit():
            key = f"CIK:{cik}"
        else:
            key = f"SYM:{sym}"

        groups.setdefault(key, []).append(
            {
                "symbol": sym,
                "security": str(row.get("security") or sym),
                "sector": str(row.get("sector") or ""),
                "cik": cik,
            }
        )

    companies: list[CompanyConstituent] = []
    for key, rows in groups.items():
        tickers = [r["symbol"] for r in rows]
        known_key = key.split("KNOWN:", 1)[1] if key.startswith("KNOWN:") else None
        rep_ticker = _choose_representative_ticker(tickers, known_key)

        rep_row = next(r for r in rows if r["symbol"] == rep_ticker)
        if len(tickers) > 1 and known_key and known_key in KNOWN_MULTI_CLASS_GROUPS:
            company_name = str(KNOWN_MULTI_CLASS_GROUPS[known_key]["company_name"])
        elif len(tickers) > 1:
            company_name = _clean_company_name(rep_row["security"])
        else:
            company_name = rep_row["security"]

        companies.append(
            CompanyConstituent(
                representative_ticker=rep_ticker,
                company_name=company_name,
                sector=rep_row["sector"],
                cik=rep_row["cik"] or None,
                all_tickers=sorted(tickers, key=lambda t: (t != rep_ticker, t)),
                is_multi_class=len(tickers) > 1,
            )
        )

    return companies


def fetch_sp500_companies() -> tuple[list[CompanyConstituent], str]:
    """Fetch S&P 500 constituents (Wikipedia primary, GitHub CSV backup) and consolidate classes."""
    source = "Wikipedia"
    try:
        raw_df = _fetch_from_wikipedia()
        logger.info("Loaded %d raw S&P 500 listings from Wikipedia.", len(raw_df))
    except Exception as exc:
        logger.warning("Wikipedia S&P 500 fetch failed (%s). Falling back to backup CSV.", exc)
        raw_df = _fetch_from_backup_csv()
        source = "GitHub Datasets (Backup CSV)"
        logger.info("Loaded %d raw S&P 500 listings from backup CSV.", len(raw_df))

    companies = consolidate_multi_class_companies(raw_df)
    multi_class_count = sum(1 for c in companies if c.is_multi_class)
    logger.info(
        "Consolidated %d raw listings into %d unique companies (%d multi-class groups).",
        len(raw_df),
        len(companies),
        multi_class_count,
    )
    return companies, source

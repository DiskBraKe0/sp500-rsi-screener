"""Market cap retrieval, Top 100 selection, daily OHLCV download, and re-verification."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date, timedelta
import logging
import math
import time
from typing import Any

import pandas as pd
import yfinance as yf

from src.config import (
    MAX_RETRIES,
    MAX_WORKERS,
    MIN_TRADING_DAYS_FOR_RSI,
    OHLCV_LOOKBACK_DAYS,
    RETRY_BACKOFF_BASE_SECONDS,
    RSI_PERIOD,
    TOP_N_COMPANIES,
)
from src.constituents import CompanyConstituent
from src.rsi import calculate_wilder_rsi

logger = logging.getLogger(__name__)


@dataclass
class VerifiedStockMetric:
    """Verified daily price, market cap, and Wilder RSI(14) for a single company."""

    rank: int
    ticker: str
    company_name: str
    sector: str
    all_tickers: list[str]
    is_multi_class: bool
    market_cap: float
    close: float
    prev_close: float
    change_pct: float
    rsi: float
    trading_days_used: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "rank": self.rank,
            "ticker": self.ticker,
            "company_name": self.company_name,
            "sector": self.sector,
            "all_tickers": self.all_tickers,
            "is_multi_class": self.is_multi_class,
            "market_cap": round(self.market_cap, 2),
            "close": round(self.close, 2),
            "prev_close": round(self.prev_close, 2),
            "change_pct": round(self.change_pct, 2),
            "rsi": round(self.rsi, 2),
            "trading_days_used": self.trading_days_used,
        }


@dataclass
class UnverifiedCompany:
    """A company whose data could not be verified after retries."""

    ticker: str
    company_name: str
    reason: str
    rank: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "rank": self.rank,
            "ticker": self.ticker,
            "company_name": self.company_name,
            "reason": self.reason,
        }


@dataclass
class ScreeningDataset:
    """Complete result of Top 100 selection and OHLCV/RSI verification."""

    trade_date: date
    constituent_source: str
    total_sp500_companies: int
    multi_class_companies: list[CompanyConstituent]
    market_cap_verified_count: int
    market_cap_unverified: list[UnverifiedCompany]
    verified_top100: list[VerifiedStockMetric]
    unverified_top100: list[UnverifiedCompany]
    extra_metrics: dict[str, dict[str, Any]] = field(default_factory=dict)


def _is_valid_positive_number(val: Any) -> bool:
    if val is None:
        return False
    try:
        num = float(val)
        return math.isfinite(num) and num > 0.0
    except (TypeError, ValueError):
        return False


def _fetch_single_market_cap(company: CompanyConstituent) -> tuple[CompanyConstituent, float | None, str | None]:
    """Fetch total company market cap via Yahoo Finance without double-counting dual classes.

    Note: Yahoo Finance reports full company-wide market cap on each share class ticker
    (e.g., GOOGL already reflects all Alphabet share classes). Therefore we query the
    representative ticker first and only fall back to secondary class tickers if needed.
    """
    tickers_to_try = list(company.all_tickers) if company.all_tickers else [company.representative_ticker]
    last_error = "marketCap 미확인"

    for ticker in tickers_to_try:
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                tk = yf.Ticker(ticker)
                # Fast path: fast_info
                mcap = None
                try:
                    fi = tk.fast_info
                    mcap = fi.get("market_cap") if hasattr(fi, "get") else getattr(fi, "market_cap", None)
                except Exception:
                    mcap = None

                if _is_valid_positive_number(mcap):
                    return company, float(mcap), None

                # Fallback path: full .info
                info = tk.info or {}
                mcap = info.get("marketCap")
                if _is_valid_positive_number(mcap):
                    return company, float(mcap), None

                last_error = f"{ticker}: marketCap 값 없음"
            except Exception as exc:
                last_error = f"{ticker}: {type(exc).__name__}"

            if attempt < MAX_RETRIES:
                time.sleep(RETRY_BACKOFF_BASE_SECONDS * attempt)

    return company, None, last_error


def fetch_all_market_caps(
    companies: list[CompanyConstituent],
) -> tuple[list[tuple[CompanyConstituent, float]], list[UnverifiedCompany]]:
    """Concurrently fetch market caps for all S&P 500 companies with retries."""
    verified: list[tuple[CompanyConstituent, float]] = []
    unverified: list[UnverifiedCompany] = []

    logger.info("Fetching market caps for %d unique S&P 500 companies...", len(companies))
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(_fetch_single_market_cap, c): c for c in companies}
        for future in as_completed(futures):
            company, mcap, err = future.result()
            if mcap is not None:
                verified.append((company, mcap))
            else:
                unverified.append(
                    UnverifiedCompany(
                        ticker=company.representative_ticker,
                        company_name=company.company_name,
                        reason=err or "시가총액 조회 실패",
                    )
                )

    verified.sort(key=lambda item: item[1], reverse=True)
    logger.info(
        "Market cap retrieval complete: %d verified, %d unverified.",
        len(verified),
        len(unverified),
    )
    return verified, unverified


def _extract_close_series_from_batch(
    batch_df: pd.DataFrame, ticker: str, single_ticker: bool
) -> pd.Series | None:
    """Safely extract a daily Close Series for `ticker` from a yf.download DataFrame."""
    if batch_df is None or batch_df.empty:
        return None

    try:
        if single_ticker:
            if "Close" in batch_df.columns:
                series = batch_df["Close"]
            elif isinstance(batch_df.columns, pd.MultiIndex) and ticker in batch_df.columns.get_level_values(0):
                series = batch_df[ticker]["Close"]
            else:
                return None
        else:
            if isinstance(batch_df.columns, pd.MultiIndex):
                if ticker in batch_df.columns.get_level_values(0):
                    sub = batch_df[ticker]
                    if "Close" not in sub.columns:
                        return None
                    series = sub["Close"]
                elif ticker in batch_df.columns.get_level_values(-1) and "Close" in batch_df.columns.get_level_values(0):
                    series = batch_df["Close"][ticker]
                else:
                    return None
            else:
                return None

        if isinstance(series, pd.DataFrame):
            series = series.iloc[:, 0]
        return series
    except Exception:
        return None


def _clean_and_validate_close_series(
    raw_series: pd.Series | None,
    target_date: date,
    min_days: int = MIN_TRADING_DAYS_FOR_RSI,
) -> tuple[pd.Series | None, str | None]:
    """Normalize index to dates, filter <= target_date, and validate integrity."""
    if raw_series is None or raw_series.empty:
        return None, "일봉 데이터 없음"

    s = pd.to_numeric(raw_series, errors="coerce").dropna()
    s = s[s > 0.0]
    if s.empty:
        return None, "유효한 종가 데이터 없음"

    # Normalize timezone-aware timestamps to naive calendar dates
    idx = pd.to_datetime(s.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_convert("America/New_York").tz_localize(None)
    s.index = idx.normalize()
    s = s[~s.index.duplicated(keep="last")].sort_index()

    target_ts = pd.Timestamp(target_date)
    s = s[s.index <= target_ts]
    if s.empty:
        return None, f"{target_date.isoformat()} 이전 종가 데이터 없음"

    last_date = s.index[-1].date()
    if last_date != target_date:
        return None, f"기준 거래일({target_date.isoformat()}) 종가 누락 (최신일: {last_date.isoformat()})"

    if len(s) < min_days:
        return None, f"Wilder RSI 산출용 거래일 부족 ({len(s)}일 < {min_days}일)"

    return s, None


def _fetch_individual_close_series(
    ticker: str,
    start_date: date,
    end_date_exclusive: date,
    target_date: date,
    use_period: bool = False,
) -> tuple[pd.Series | None, str | None]:
    """Re-verify a single ticker's daily Close history directly via yf.Ticker.history."""
    last_reason = "개별 재조회 실패"
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            if use_period:
                hist = yf.Ticker(ticker).history(
                    period="6mo",
                    interval="1d",
                    auto_adjust=False,
                )
            else:
                hist = yf.Ticker(ticker).history(
                    start=start_date.isoformat(),
                    end=end_date_exclusive.isoformat(),
                    interval="1d",
                    auto_adjust=False,
                )
            if hist is not None and not hist.empty and "Close" in hist.columns:
                series, err = _clean_and_validate_close_series(hist["Close"], target_date)
                if series is not None:
                    return series, None
                last_reason = err or last_reason
            else:
                last_reason = "개별 조회 결과 비어 있음"
        except Exception as exc:
            last_reason = f"개별 조회 오류 ({type(exc).__name__})"

        if attempt < MAX_RETRIES:
            time.sleep(RETRY_BACKOFF_BASE_SECONDS * attempt)

    return None, last_reason


def _compute_metrics_from_close(close_series: pd.Series) -> tuple[float, float, float, float] | None:
    """Compute (close_today, close_prev, change_pct, wilder_rsi) from validated Close series."""
    rsi_series = calculate_wilder_rsi(close_series, period=RSI_PERIOD)
    close_today = float(close_series.iloc[-1])
    close_prev = float(close_series.iloc[-2])
    rsi_today = float(rsi_series.iloc[-1])

    if not all(math.isfinite(x) for x in (close_today, close_prev, rsi_today)):
        return None
    if close_prev <= 0.0:
        return None

    change_pct = ((close_today - close_prev) / close_prev) * 100.0
    return close_today, close_prev, change_pct, rsi_today


def build_top100_screening_dataset(
    companies: list[CompanyConstituent],
    constituent_source: str,
    target_date: date,
    extra_tickers: set[str] | None = None,
) -> ScreeningDataset:
    """Select Top 100 S&P 500 companies by market cap and verify daily Close + Wilder RSI(14)."""
    multi_class_companies = [c for c in companies if c.is_multi_class]
    mcap_verified, mcap_unverified = fetch_all_market_caps(companies)

    top_n = mcap_verified[:TOP_N_COMPANIES]
    top_tickers = [c.representative_ticker for c, _ in top_n]
    extra_only = sorted((extra_tickers or set()) - set(top_tickers))
    all_download_tickers = top_tickers + extra_only

    start_date = target_date - timedelta(days=OHLCV_LOOKBACK_DAYS)
    end_date_exclusive = target_date + timedelta(days=2)
    # Use period="6mo" for recent trading days so Yahoo Finance returns the latest regular close
    # immediately after 16:00 ET (start/end queries can lag until after midnight ET).
    use_period = (date.today() - target_date).days <= 5

    logger.info(
        "Downloading daily OHLCV for %d tickers (%s ~ %s, mode=%s)...",
        len(all_download_tickers),
        start_date.isoformat(),
        target_date.isoformat(),
        "period=6mo" if use_period else "start/end",
    )
    batch_df: pd.DataFrame | None = None
    try:
        if use_period:
            batch_df = yf.download(
                tickers=all_download_tickers,
                period="6mo",
                interval="1d",
                auto_adjust=False,
                group_by="ticker",
                progress=False,
                threads=True,
            )
        else:
            batch_df = yf.download(
                tickers=all_download_tickers,
                start=start_date.isoformat(),
                end=end_date_exclusive.isoformat(),
                interval="1d",
                auto_adjust=False,
                group_by="ticker",
                progress=False,
                threads=True,
            )
    except Exception as exc:
        logger.warning("Batch OHLCV download failed (%s). Will re-verify individually.", exc)

    single_ticker_mode = len(all_download_tickers) == 1

    verified_top100: list[VerifiedStockMetric] = []
    unverified_top100: list[UnverifiedCompany] = []

    for rank, (company, mcap) in enumerate(top_n, start=1):
        ticker = company.representative_ticker
        raw_series = _extract_close_series_from_batch(batch_df, ticker, single_ticker_mode)
        close_series, err = _clean_and_validate_close_series(raw_series, target_date)

        # Re-verify individually if batch data failed or was incomplete
        if close_series is None:
            logger.info("Re-verifying %s individually (batch issue: %s)...", ticker, err)
            close_series, err = _fetch_individual_close_series(
                ticker, start_date, end_date_exclusive, target_date, use_period=use_period
            )

        if close_series is None:
            unverified_top100.append(
                UnverifiedCompany(
                    rank=rank,
                    ticker=ticker,
                    company_name=company.company_name,
                    reason=err or "일봉 데이터 검증 실패",
                )
            )
            continue

        metrics = _compute_metrics_from_close(close_series)
        if metrics is None:
            unverified_top100.append(
                UnverifiedCompany(
                    rank=rank,
                    ticker=ticker,
                    company_name=company.company_name,
                    reason="RSI/등락률 수치 검증 실패 (결측치)",
                )
            )
            continue

        close_today, close_prev, change_pct, rsi_today = metrics
        verified_top100.append(
            VerifiedStockMetric(
                rank=rank,
                ticker=ticker,
                company_name=company.company_name,
                sector=company.sector,
                all_tickers=company.all_tickers,
                is_multi_class=company.is_multi_class,
                market_cap=mcap,
                close=close_today,
                prev_close=close_prev,
                change_pct=change_pct,
                rsi=rsi_today,
                trading_days_used=len(close_series),
            )
        )

    # Extra tickers (e.g., previously overbought/oversold tickers that dropped out of Top 100)
    extra_metrics: dict[str, dict[str, Any]] = {}
    for ticker in extra_only:
        raw_series = _extract_close_series_from_batch(batch_df, ticker, single_ticker_mode)
        close_series, _ = _clean_and_validate_close_series(raw_series, target_date)
        if close_series is None:
            close_series, _ = _fetch_individual_close_series(
                ticker, start_date, end_date_exclusive, target_date, use_period=use_period
            )
        if close_series is not None:
            metrics = _compute_metrics_from_close(close_series)
            if metrics is not None:
                close_today, close_prev, change_pct, rsi_today = metrics
                extra_metrics[ticker] = {
                    "ticker": ticker,
                    "close": round(close_today, 2),
                    "prev_close": round(close_prev, 2),
                    "change_pct": round(change_pct, 2),
                    "rsi": round(rsi_today, 2),
                }

    logger.info(
        "Top %d verification complete: %d verified, %d unverified.",
        len(top_n),
        len(verified_top100),
        len(unverified_top100),
    )

    return ScreeningDataset(
        trade_date=target_date,
        constituent_source=constituent_source,
        total_sp500_companies=len(companies),
        multi_class_companies=multi_class_companies,
        market_cap_verified_count=len(mcap_verified),
        market_cap_unverified=mcap_unverified,
        verified_top100=verified_top100,
        unverified_top100=unverified_top100,
        extra_metrics=extra_metrics,
    )

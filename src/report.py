"""Korean Markdown report generation for both trading days and NYSE holidays."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from src.config import RSI_OVERBOUGHT, RSI_OVERSOLD, TOP_N_COMPANIES
from src.history import DayComparison, ExitedStock
from src.market_calendar import KST_TZ, MarketDayStatus
from src.market_data import ScreeningDataset, VerifiedStockMetric


def format_market_cap(mcap: float) -> str:
    """Format USD market cap in readable T/B units (e.g., $3.45T, $182.4B)."""
    if mcap >= 1e12:
        return f"${mcap / 1e12:.2f}T"
    if mcap >= 1e9:
        return f"${mcap / 1e9:.1f}B"
    if mcap >= 1e6:
        return f"${mcap / 1e6:.1f}M"
    return f"${mcap:,.0f}"


def format_signed_pct(pct: float) -> str:
    """Format percentage change with explicit sign."""
    sign = "+" if pct > 0 else ""
    return f"{sign}{pct:.2f}%"


def generate_holiday_report(status: MarketDayStatus, now_kst: datetime | None = None) -> str:
    """Generate a concise Korean report when the previous US business day was an NYSE holiday."""
    now_kst = now_kst or datetime.now(KST_TZ)
    trade_date_str = status.target_date.isoformat()
    reason = status.reason_ko or "NYSE 공휴일 휴장"

    lines = [
        f"# S&P 500 시총 상위 100 Wilder RSI(14) 리포트 ({trade_date_str})",
        "",
        f"- **기준일 (미국 NYSE):** {trade_date_str}",
        f"- **리포트 생성 시각 (KST):** {now_kst.strftime('%Y-%m-%d %H:%M:%S KST')}",
        "- **개장 여부:** 휴장 (정규장 미개장)",
        f"- **휴장 사유:** {reason}",
        "",
        "> 직전 미국 영업일이 NYSE 정규장 휴장일이므로 RSI 스크리닝을 수행하지 않았습니다.",
    ]
    return "\n".join(lines) + "\n"


def _render_rsi_table(stocks: list[VerifiedStockMetric]) -> list[str]:
    """Render the standard 7-column Korean Markdown table for overbought/oversold stocks."""
    if not stocks:
        return ["해당 조건에 부합하는 종목이 없습니다."]

    lines = [
        "| 시총 순위 | 티커 | 기업명 | 시가총액 | 종가 | RSI(14) | 전일 대비 등락률(%) |",
        "| :---: | :---: | :--- | ---: | ---: | ---: | ---: |",
    ]
    for s in stocks:
        lines.append(
            f"| {s.rank} | `{s.ticker}` | {s.company_name} | "
            f"{format_market_cap(s.market_cap)} | ${s.close:,.2f} | "
            f"{s.rsi:.2f} | {format_signed_pct(s.change_pct)} |"
        )
    return lines


def _render_status_summary(
    new_tickers: set[str],
    maintained_tickers: set[str],
    prev_trade_date: str | None,
) -> list[str]:
    """Render 신규 진입 / 유지 classification summary."""
    if prev_trade_date is None:
        return [
            "- **직전 거래일 비교:** 최초 실행으로 직전 비교 기록이 없습니다. (전체 종목 신규 기록)"
        ]

    new_str = ", ".join(f"`{t}`" for t in sorted(new_tickers)) if new_tickers else "없음"
    maint_str = (
        ", ".join(f"`{t}`" for t in sorted(maintained_tickers))
        if maintained_tickers
        else "없음"
    )
    return [
        f"- **신규 진입 ({len(new_tickers)}):** {new_str}",
        f"- **유지 ({len(maintained_tickers)}):** {maint_str}",
    ]


def _render_exited_table(exited_stocks: list[ExitedStock]) -> list[str]:
    """Render the separate table for stocks exiting overbought/oversold zones."""
    if not exited_stocks:
        return ["직전 거래일 대비 이탈 종목이 없습니다."]

    lines = [
        "| 구분 | 티커 | 기업명 | 전일 RSI → 당일 RSI | 전일 종가 → 당일 종가 | 주가 등락 |",
        "| :---: | :---: | :--- | :---: | :---: | :---: |",
    ]
    for ex in exited_stocks:
        curr_rsi_str = f"{ex.curr_rsi:.2f}" if ex.curr_rsi is not None else "미확인"
        curr_close_str = f"${ex.curr_close:,.2f}" if ex.curr_close is not None else "미확인"
        if ex.price_change_pct is not None:
            dir_str = f"{ex.price_direction} ({format_signed_pct(ex.price_change_pct)})"
        else:
            dir_str = ex.price_direction

        lines.append(
            f"| {ex.category} | `{ex.ticker}` | {ex.company_name} | "
            f"{ex.prev_rsi:.2f} → {curr_rsi_str} | "
            f"${ex.prev_close:,.2f} → {curr_close_str} | {dir_str} |"
        )
    return lines


def generate_trading_day_report(
    dataset: ScreeningDataset,
    overbought: list[VerifiedStockMetric],
    oversold: list[VerifiedStockMetric],
    comparison: DayComparison,
    now_kst: datetime | None = None,
) -> str:
    """Generate full Korean Markdown screening report for a regular NYSE trading day."""
    now_kst = now_kst or datetime.now(KST_TZ)
    trade_date_str = dataset.trade_date.isoformat()
    prev_date_str = comparison.prev_trade_date or "없음 (최초 실행)"

    all_exited = comparison.overbought_exited + comparison.oversold_exited

    lines: list[str] = [
        f"# S&P 500 시총 상위 {TOP_N_COMPANIES} Wilder RSI(14) 일일 리포트 ({trade_date_str})",
        "",
        f"- **기준 거래일 (NYSE 종가 기준):** {trade_date_str}",
        f"- **직전 비교 거래일:** {prev_date_str}",
        f"- **리포트 생성 시각 (KST):** {now_kst.strftime('%Y-%m-%d %H:%M:%S KST')}",
        f"- **스크리닝 요약:** 과매수(RSI ≥ {RSI_OVERBOUGHT:.0f}) **{len(overbought)}개** / "
        f"과매도(RSI ≤ {RSI_OVERSOLD:.0f}) **{len(oversold)}개** / "
        f"직전일 대비 이탈 **{len(all_exited)}개**",
        "",
        f"## 1. 과매수 종목 (Wilder RSI(14) ≥ {RSI_OVERBOUGHT:.0f})",
        "",
        *_render_status_summary(
            comparison.overbought_new,
            comparison.overbought_maintained,
            comparison.prev_trade_date,
        ),
        "",
        *_render_rsi_table(overbought),
        "",
        f"## 2. 과매도 종목 (Wilder RSI(14) ≤ {RSI_OVERSOLD:.0f})",
        "",
        *_render_status_summary(
            comparison.oversold_new,
            comparison.oversold_maintained,
            comparison.prev_trade_date,
        ),
        "",
        *_render_rsi_table(oversold),
        "",
        "## 3. 직전 거래일 대비 이탈 종목",
        "",
    ]

    if comparison.prev_trade_date is None:
        lines.append("최초 실행으로 직전 거래일 비교 데이터가 없습니다.")
    else:
        lines.extend(_render_exited_table(all_exited))

    # Multi-class consolidation summary
    mc_summary = ", ".join(
        f"{c.company_name} ({'/'.join(c.all_tickers)} → `{c.representative_ticker}`)"
        for c in sorted(dataset.multi_class_companies, key=lambda x: x.representative_ticker)
    ) or "없음"

    unverified_top_tickers = [
        f"`{u.ticker}` ({u.reason})" for u in dataset.unverified_top100
    ]
    unverified_top_str = ", ".join(unverified_top_tickers) if unverified_top_tickers else "없음"

    lines.extend(
        [
            "",
            "---",
            "## 4. 데이터 검증 및 무결성 현황",
            "",
            f"- **구성 종목 출처:** {dataset.constituent_source} "
            f"(복수 클래스 통합 후 총 {dataset.total_sp500_companies}개 기업)",
            f"- **복수 클래스 통합 내역:** {mc_summary}",
            f"- **전체 시총 조회 현황:** 검증 완료 {dataset.market_cap_verified_count}개 / "
            f"미확인 {len(dataset.market_cap_unverified)}개",
            f"- **상위 {TOP_N_COMPANIES}개 대상 검증 완료 기업 수:** **{len(dataset.verified_top100)}개**",
            f"- **상위 {TOP_N_COMPANIES}개 대상 미확인 기업 수:** **{len(dataset.unverified_top100)}개**",
            f"- **미확인 티커 목록:** {unverified_top_str}",
        ]
    )

    if dataset.market_cap_unverified:
        mcap_unv_str = ", ".join(f"`{u.ticker}`" for u in dataset.market_cap_unverified)
        lines.append(f"- **시총 미확인 티커(전체 풀):** {mcap_unv_str}")

    return "\n".join(lines) + "\n"

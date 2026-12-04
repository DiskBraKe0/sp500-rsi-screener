"""CLI entry point for the daily S&P 500 Top 100 Wilder RSI(14) screener."""

from __future__ import annotations

import argparse
from datetime import date, datetime
import logging
import os
from pathlib import Path
import sys

from src.config import HISTORY_FILE, PROJECT_ROOT, REPORTS_DIR, RSI_OVERBOUGHT, RSI_OVERSOLD
from src.constituents import fetch_sp500_companies
from src.history import (
    compare_with_previous_day,
    get_previous_trading_record,
    get_previously_flagged_tickers,
    load_history,
    save_history,
)
from src.market_calendar import (
    KST_TZ,
    check_nyse_market_day,
    determine_previous_us_business_day,
)
from src.market_data import build_top100_screening_dataset
from src.notifier import send_notifications
from src.report import generate_holiday_report, generate_trading_day_report


def load_local_dotenv(env_path: Path | None = None) -> None:
    """Load key=value pairs from local .env file without overriding existing OS env vars."""
    path = env_path or (PROJECT_ROOT / ".env")
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="S&P 500 시총 상위 100개 기업 일일 Wilder RSI(14) 스크리너"
    )
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="기준 미국 거래일 수동 지정 (YYYY-MM-DD). 미지정 시 직전 미국 영업일 자동 계산.",
    )
    parser.add_argument(
        "--no-notify",
        action="store_true",
        help="알림 발송(Discord/Telegram) 생략 (파일 저장 및 콘솔 출력만 수행).",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="디버그 로그 출력.",
    )
    return parser.parse_args(argv)


def save_report_file(report_text: str, target_date: date, reports_dir: Path = REPORTS_DIR) -> Path:
    reports_dir.mkdir(parents=True, exist_ok=True)
    report_path = reports_dir / f"{target_date.isoformat()}.md"
    report_path.write_text(report_text, encoding="utf-8")
    return report_path


def run_pipeline(target_date: date, no_notify: bool = False) -> int:
    logger = logging.getLogger("main")
    now_kst = datetime.now(KST_TZ)
    trade_date_str = target_date.isoformat()

    logger.info("Target US business day: %s", trade_date_str)
    market_status = check_nyse_market_day(target_date)

    # 1. Handle NYSE holiday
    if not market_status.is_open:
        logger.info("NYSE closed on %s: %s", trade_date_str, market_status.reason_ko)
        report_text = generate_holiday_report(market_status, now_kst=now_kst)
        report_path = save_report_file(report_text, target_date)
        logger.info("Holiday report saved to %s", report_path)

        # Record holiday entry in history.json (does not overwrite previous trading day comparisons)
        history = load_history(HISTORY_FILE)
        history["records"][trade_date_str] = {
            "trade_date": trade_date_str,
            "is_holiday": True,
            "holiday_reason": market_status.reason_ko,
            "generated_at_kst": now_kst.isoformat(timespec="seconds"),
        }
        save_history(history, HISTORY_FILE)

        print("\n" + report_text)
        if not no_notify:
            send_notifications(report_text)
        return 0

    # 2. Load history & previous actual trading day record
    history = load_history(HISTORY_FILE)
    prev_record = get_previous_trading_record(history, trade_date_str)
    prev_flagged_tickers = get_previously_flagged_tickers(prev_record)

    # 3. Fetch S&P 500 constituents & consolidate multi-class shares
    companies, source = fetch_sp500_companies()

    # 4. Select Top 100 by market cap and verify OHLCV + Wilder RSI(14)
    dataset = build_top100_screening_dataset(
        companies=companies,
        constituent_source=source,
        target_date=target_date,
        extra_tickers=prev_flagged_tickers,
    )

    # 5. Filter Overbought (RSI >= 70) and Oversold (RSI <= 30)
    overbought = sorted(
        [s for s in dataset.verified_top100 if s.rsi >= RSI_OVERBOUGHT],
        key=lambda s: s.rsi,
        reverse=True,
    )
    oversold = sorted(
        [s for s in dataset.verified_top100 if s.rsi <= RSI_OVERSOLD],
        key=lambda s: s.rsi,
    )

    # Build lookup map for exited stock comparison (Top 100 + extra tickers)
    curr_all_metrics: dict[str, dict] = {
        s.ticker: s.to_dict() for s in dataset.verified_top100
    }
    for t, m in dataset.extra_metrics.items():
        curr_all_metrics.setdefault(t, m)

    overbought_dicts = [s.to_dict() for s in overbought]
    oversold_dicts = [s.to_dict() for s in oversold]

    # 6. Compare with previous actual trading day
    comparison = compare_with_previous_day(
        prev_record=prev_record,
        curr_overbought=overbought_dicts,
        curr_oversold=oversold_dicts,
        curr_all_metrics=curr_all_metrics,
    )

    # 7. Save cumulative history record
    history["records"][trade_date_str] = {
        "trade_date": trade_date_str,
        "is_holiday": False,
        "generated_at_kst": now_kst.isoformat(timespec="seconds"),
        "constituent_source": dataset.constituent_source,
        "total_sp500_companies": dataset.total_sp500_companies,
        "verified_count": len(dataset.verified_top100),
        "unverified_count": len(dataset.unverified_top100),
        "unverified_tickers": [u.to_dict() for u in dataset.unverified_top100],
        "overbought": overbought_dicts,
        "oversold": oversold_dicts,
        "universe_snapshot": {
            s.ticker: {
                "rank": s.rank,
                "company_name": s.company_name,
                "close": round(s.close, 2),
                "rsi": round(s.rsi, 2),
                "change_pct": round(s.change_pct, 2),
                "market_cap": round(s.market_cap, 2),
            }
            for s in dataset.verified_top100
        },
    }
    save_history(history, HISTORY_FILE)
    logger.info("Updated %s", HISTORY_FILE)

    # 8. Generate and save Korean Markdown report
    report_text = generate_trading_day_report(
        dataset=dataset,
        overbought=overbought,
        oversold=oversold,
        comparison=comparison,
        now_kst=now_kst,
    )
    report_path = save_report_file(report_text, target_date)
    logger.info("Report saved to %s", report_path)

    print("\n" + report_text)
    if not no_notify:
        send_telegram_report(report_text)

    return 0


def main(argv: list[str] | None = None) -> int:
    load_local_dotenv()
    args = parse_args(argv)
    setup_logging(verbose=args.verbose)

    if args.date:
        try:
            target_date = date.fromisoformat(args.date)
        except ValueError:
            print(f"오류: 잘못된 날짜 형식입니다: {args.date} (YYYY-MM-DD 형식 필요)", file=sys.stderr)
            return 2
    else:
        target_date = determine_previous_us_business_day()

    return run_pipeline(target_date=target_date, no_notify=args.no_notify)


if __name__ == "__main__":
    raise SystemExit(main())

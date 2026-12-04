"""NYSE market calendar verification and Korean holiday reason resolution."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import pandas as pd

ET_TZ = ZoneInfo("America/New_York")
KST_TZ = ZoneInfo("Asia/Seoul")

# Post-close settlement buffer (NYSE regular session closes at 16:00 ET)
MARKET_SETTLE_HOUR_ET = 17


@dataclass(frozen=True)
class MarketDayStatus:
    """Result of checking whether a US business day was a regular NYSE session."""

    target_date: date
    is_open: bool
    holiday_name_ko: str | None = None
    holiday_name_en: str | None = None
    reason_ko: str | None = None


def determine_previous_us_business_day(now_utc: datetime | None = None) -> date:
    """Determine the target US business day (Mon-Fri) for the current execution time.

    - Mon 09:00 KST (Sun 19:00/20:00 ET) -> Friday
    - Tue 09:00 KST (Mon 19:00/20:00 ET) -> Monday
    - Wed 09:00 KST (Tue 19:00/20:00 ET) -> Tuesday
    - Thu 09:00 KST (Wed 19:00/20:00 ET) -> Wednesday
    - Fri 09:00 KST (Thu 19:00/20:00 ET) -> Thursday
    """
    if now_utc is None:
        now_et = datetime.now(ET_TZ)
    else:
        now_et = now_utc.astimezone(ET_TZ)

    candidate = now_et.date()
    if candidate.weekday() < 5 and now_et.hour >= MARKET_SETTLE_HOUR_ET:
        return candidate

    # Step back to the most recent weekday strictly before today (ET)
    candidate -= timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate -= timedelta(days=1)
    return candidate


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date:
    """Return the n-th occurrence (1-indexed) of weekday (0=Mon..6=Sun) in month."""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + (n - 1) * 7)


def _last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    """Return the last occurrence of weekday (0=Mon..6=Sun) in month."""
    if month == 12:
        last = date(year, 12, 31)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
    offset = (last.weekday() - weekday) % 7
    return last - timedelta(days=offset)


def _observed_date(d: date) -> date:
    """Apply standard NYSE observed-holiday rule (Sat -> Fri, Sun -> Mon)."""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def _easter_sunday(year: int) -> date:
    """Compute Gregorian Easter Sunday using Meeus/Jones/Butcher algorithm."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _identify_nyse_holiday(target: date) -> tuple[str, str]:
    """Identify the Korean and English name of an NYSE holiday for a given date."""
    if target.weekday() >= 5:
        day_ko = "토요일" if target.weekday() == 5 else "일요일"
        day_en = "Saturday" if target.weekday() == 5 else "Sunday"
        return (f"주말 ({day_ko})", f"Weekend ({day_en})")

    year = target.year
    # Check current year and adjacent year (for Dec 31 observed New Year's Day)
    holidays_map: dict[date, tuple[str, str]] = {}

    for y in (year - 1, year, year + 1):
        # 1. New Year's Day (Jan 1, observed)
        nyd = _observed_date(date(y, 1, 1))
        holidays_map[nyd] = ("신정", "New Year's Day")

        # 2. Martin Luther King, Jr. Day (3rd Monday of Jan)
        mlk = _nth_weekday_of_month(y, 1, 0, 3)
        holidays_map[mlk] = ("마틴 루터 킹 주니어의 날", "Martin Luther King, Jr. Day")

        # 3. Washington's Birthday / Presidents' Day (3rd Monday of Feb)
        pres = _nth_weekday_of_month(y, 2, 0, 3)
        holidays_map[pres] = ("대통령의 날", "Washington's Birthday / Presidents' Day")

        # 4. Good Friday (2 days before Easter Sunday)
        good_friday = _easter_sunday(y) - timedelta(days=2)
        holidays_map[good_friday] = ("성금요일", "Good Friday")

        # 5. Memorial Day (Last Monday of May)
        memorial = _last_weekday_of_month(y, 5, 0)
        holidays_map[memorial] = ("메모리얼 데이 (현충일)", "Memorial Day")

        # 6. Juneteenth National Independence Day (Jun 19, observed; NYSE since 2022)
        if y >= 2022:
            juneteenth = _observed_date(date(y, 6, 19))
            holidays_map[juneteenth] = (
                "준틴스 (노예해방기념일)",
                "Juneteenth National Independence Day",
            )

        # 7. Independence Day (Jul 4, observed)
        indep = _observed_date(date(y, 7, 4))
        holidays_map[indep] = ("독립기념일", "Independence Day")

        # 8. Labor Day (1st Monday of Sep)
        labor = _nth_weekday_of_month(y, 9, 0, 1)
        holidays_map[labor] = ("노동절", "Labor Day")

        # 9. Thanksgiving Day (4th Thursday of Nov)
        thanksgiving = _nth_weekday_of_month(y, 11, 3, 4)
        holidays_map[thanksgiving] = ("추수감사절", "Thanksgiving Day")

        # 10. Christmas Day (Dec 25, observed)
        christmas = _observed_date(date(y, 12, 25))
        holidays_map[christmas] = ("크리스마스", "Christmas Day")

    if target in holidays_map:
        return holidays_map[target]

    # Known ad-hoc NYSE closures (e.g., National Day of Mourning)
    adhoc_known: dict[date, tuple[str, str]] = {
        date(2025, 1, 9): (
            "지미 카터 전 대통령 국가 애도의 날",
            "National Day of Mourning (President Jimmy Carter)",
        ),
    }
    if target in adhoc_known:
        return adhoc_known[target]

    return ("NYSE 임시 휴장일", "NYSE Unscheduled / Ad-hoc Market Closure")


def check_nyse_market_day(target_date: date) -> MarketDayStatus:
    """Check whether `target_date` was an actual NYSE regular trading session."""
    cal = xcals.get_calendar("XNYS")
    ts = pd.Timestamp(target_date)

    # Ensure date is within calendar bounds
    if ts < cal.first_session or ts > cal.last_session:
        # Fallback to weekday + holiday map if outside calendar range
        if target_date.weekday() < 5:
            ko, en = _identify_nyse_holiday(target_date)
            if ko != "NYSE 임시 휴장일":
                return MarketDayStatus(
                    target_date=target_date,
                    is_open=False,
                    holiday_name_ko=ko,
                    holiday_name_en=en,
                    reason_ko=f"{ko} ({en})",
                )
            return MarketDayStatus(target_date=target_date, is_open=True)

    if cal.is_session(ts):
        return MarketDayStatus(target_date=target_date, is_open=True)

    ko, en = _identify_nyse_holiday(target_date)
    return MarketDayStatus(
        target_date=target_date,
        is_open=False,
        holiday_name_ko=ko,
        holiday_name_en=en,
        reason_ko=f"{ko} ({en})",
    )

"""Configuration constants and domain mappings."""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
REPORTS_DIR = PROJECT_ROOT / "reports"
HISTORY_FILE = DATA_DIR / "history.json"

# Screening parameters
TOP_N_COMPANIES = 100
RSI_PERIOD = 14
RSI_OVERBOUGHT = 70.0
RSI_OVERSOLD = 30.0
MIN_TRADING_DAYS_FOR_RSI = 60  # Minimum trading days required for Wilder RSI convergence
OHLCV_LOOKBACK_DAYS = 180  # Calendar days (~125 trading days)

# Data fetching parameters
MAX_WORKERS = 8
MAX_RETRIES = 3
RETRY_BACKOFF_BASE_SECONDS = 1.5
HTTP_TIMEOUT_SECONDS = 20

# Wikipedia & backup constituent sources
WIKIPEDIA_SP500_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
BACKUP_SP500_CSV_URL = (
    "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
)
HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36"
    )
}

# Known multi-class share groups: canonical company key -> preferred representative ticker order
# Even when CIK is available from Wikipedia, this guarantees consistent representative ticker selection.
KNOWN_MULTI_CLASS_GROUPS: dict[str, dict[str, object]] = {
    "ALPHABET": {
        "company_name": "Alphabet Inc.",
        "preferred_order": ["GOOGL", "GOOG"],
    },
    "FOX": {
        "company_name": "Fox Corporation",
        "preferred_order": ["FOXA", "FOX"],
    },
    "NEWS_CORP": {
        "company_name": "News Corp",
        "preferred_order": ["NWSA", "NWS"],
    },
    "BERKSHIRE_HATHAWAY": {
        "company_name": "Berkshire Hathaway",
        "preferred_order": ["BRK-B", "BRK-A"],
    },
    "BROWN_FORMAN": {
        "company_name": "Brown-Forman",
        "preferred_order": ["BF-B", "BF-A"],
    },
    "UNDER_ARMOUR": {
        "company_name": "Under Armour",
        "preferred_order": ["UAA", "UA"],
    },
    "DISCOVERY_WBD": {
        "company_name": "Warner Bros. Discovery",
        "preferred_order": ["WBD"],
    },
}

# Reverse lookup: ticker -> canonical group key
TICKER_TO_MULTI_CLASS_GROUP: dict[str, str] = {
    ticker: group_key
    for group_key, meta in KNOWN_MULTI_CLASS_GROUPS.items()
    for ticker in meta["preferred_order"]  # type: ignore[union-attr]
}

"""Central configuration for the Ganyan Intelligence Platform."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("GANYAN_DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = Path(os.environ.get("GANYAN_DB_PATH", str(DATA_DIR / "ganyan.sqlite")))
RAW_CACHE_DIR = DATA_DIR / "raw_cache"
ANALYTICS_DIR = DATA_DIR / "analytics"
MODELS_DIR = DATA_DIR / "models"
MEMORY_DIR = BASE_DIR / "memory"
FRONTEND_DIST_DIR = BASE_DIR / "frontend" / "dist"

# Ensure core directories exist
for _d in (DATA_DIR, RAW_CACHE_DIR, ANALYTICS_DIR, MODELS_DIR, MEMORY_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# TJK Domestic Hippodromes (Strict filter — foreign venues are always skipped)
DOMESTIC_TRACKS: dict[int, dict[str, str]] = {
    1: {"name": "Adana", "city": "Adana", "region": "Akdeniz"},
    2: {"name": "İzmir", "city": "İzmir", "region": "Ege"},
    3: {"name": "İstanbul", "city": "İstanbul", "region": "Marmara"},
    4: {"name": "Ankara", "city": "Ankara", "region": "İç Anadolu"},
    5: {"name": "Bursa", "city": "Bursa", "region": "Marmara"},
    6: {"name": "Elazığ", "city": "Elazığ", "region": "Doğu Anadolu"},
    7: {"name": "Diyarbakır", "city": "Diyarbakır", "region": "Güneydoğu Anadolu"},
    8: {"name": "Şanlıurfa", "city": "Şanlıurfa", "region": "Güneydoğu Anadolu"},
    9: {"name": "Kocaeli", "city": "Kocaeli", "region": "Marmara"},
    10: {"name": "Antalya", "city": "Antalya", "region": "Akdeniz"},
}

DOMESTIC_SEHIR_IDS: frozenset[int] = frozenset(DOMESTIC_TRACKS.keys())

# Canonical Turkish track name normalization map
TRACK_NAME_ALIASES: dict[str, int] = {
    "adana": 1,
    "yesiloba": 1,
    "yeşiloba": 1,
    "izmir": 2,
    "i̇zmir": 2,
    "sirinyer": 2,
    "şirinyer": 2,
    "istanbul": 3,
    "i̇stanbul": 3,
    "veliefendi": 3,
    "ankara": 4,
    "75. yil": 4,
    "bursa": 5,
    "osmangazi": 5,
    "elazig": 6,
    "elazığ": 6,
    "diyarbakir": 7,
    "diyarbakır": 7,
    "dbakir": 7,
    "sanliurfa": 8,
    "şanlıurfa": 8,
    "urfa": 8,
    "kocaeli": 9,
    "kartepe": 9,
    "antalya": 10,
}

# Coupon optimizer defaults (TL)
DEFAULT_UNIT_COST_TL = 1.25
DEFAULT_COUPON_BUDGETS: dict[str, float] = {
    "EKONOMIK": 150.0,
    "DENGELI": 500.0,
    "GENIS": 1500.0,
}

# TJK Scraper polite rate limiting
TJK_BASE_URL = "https://www.tjk.org"
TJK_CITY_CONCURRENCY = 1
TJK_REQUEST_DELAY_SEC = 4.0
TJK_DEFAULT_COOLDOWN_SEC = 1800

# Statistical learning guardrails
MIN_RULE_SAMPLE_SIZE = 30
MIN_RULE_EFFECT_DELTA = 0.05
MAX_LEARNED_RULE_LOG_ODDS_ADJ = 0.25
DEFAULT_STERN_GAMMA = 0.85

# Turkish timezone offset (UTC+3 permanent)
TURKEY_TZ_NAME = "Europe/Istanbul"


def normalize_track_sehir_id(name: str | None) -> int | None:
    """Resolve a track/city name to its domestic TJK SehirId, or None if foreign."""
    if not name:
        return None
    key = name.strip().lower()
    # Handle Turkish İ -> i̇ decomposition
    key_ascii = (
        key.replace("i̇", "i")
        .replace("ı", "i")
        .replace("ş", "s")
        .replace("ğ", "g")
        .replace("ü", "u")
        .replace("ö", "o")
        .replace("ç", "c")
    )
    if key in TRACK_NAME_ALIASES:
        return TRACK_NAME_ALIASES[key]
    for alias, sid in TRACK_NAME_ALIASES.items():
        alias_ascii = (
            alias.replace("i̇", "i")
            .replace("ı", "i")
            .replace("ş", "s")
            .replace("ğ", "g")
            .replace("ü", "u")
            .replace("ö", "o")
            .replace("ç", "c")
        )
        if alias_ascii == key_ascii or alias_ascii in key_ascii:
            return sid
    return None

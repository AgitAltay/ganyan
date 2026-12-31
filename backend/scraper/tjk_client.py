"""Polite, cache-first, MerlinCDN 429-respecting TJK async HTTP client."""

from __future__ import annotations

import asyncio
import logging
import re
import ssl
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from backend.config import (
    DB_PATH,
    DOMESTIC_TRACKS,
    RAW_CACHE_DIR,
    TJK_BASE_URL,
    TJK_DEFAULT_COOLDOWN_SEC,
    TJK_REQUEST_DELAY_SEC,
)
from backend.db.repository import get_state, set_state
from backend.db.schema import db_session
from backend.scraper.tjk_parser import (
    parse_city_html,
    parse_domestic_track_tabs,
    parse_time_to_seconds,
)

logger = logging.getLogger(__name__)

_PROGRAM_PAGE = "/TR/YarisSever/Info/Page/GunlukYarisProgrami"
_PROGRAM_CITY = "/TR/YarisSever/Info/Sehir/GunlukYarisProgrami"
_RESULTS_PAGE = "/TR/YarisSever/Info/Page/GunlukYarisSonuclari"
_RESULTS_CITY = "/TR/YarisSever/Info/Sehir/GunlukYarisSonuclari"
_WORKOUTS_DATA = "/TR/YarisSever/Query/DataRows/IdmanIstatistikleri"
_TRACK_CONDITIONS_DATA = "/TR/YarisSever/Query/DataRows/PistBilgileri"


class TjkRateLimitCooldownError(RuntimeError):
    """Raised when MerlinCDN enforces HTTP 429 cooldown (never bypass or hammer)."""

    def __init__(self, cooldown_until: str, retry_after_sec: int):
        self.cooldown_until = cooldown_until
        self.retry_after_sec = retry_after_sec
        super().__init__(
            f"TJK MerlinCDN hız sınırı (HTTP 429) aktif. Bekleme süresi bitişi: {cooldown_until} UTC ({retry_after_sec}s)."
        )


def _build_ssl_context() -> ssl.SSLContext:
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        return ssl.create_default_context()


def check_cooldown(db_path: Path | str | None = None) -> tuple[bool, str | None, int]:
    """Return (is_in_cooldown, cooldown_until_iso, remaining_seconds)."""
    with db_session(db_path or DB_PATH) as conn:
        until_str = get_state(conn, "tjk_cooldown_until")
    if not until_str:
        return False, None, 0
    try:
        until_dt = datetime.strptime(until_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        if until_dt > now:
            return True, until_str, int((until_dt - now).total_seconds())
    except ValueError:
        pass
    return False, None, 0


def record_cooldown(retry_after_sec: int, status_code: int = 429, db_path: Path | str | None = None) -> str:
    sec = max(60, int(retry_after_sec or TJK_DEFAULT_COOLDOWN_SEC))
    until_dt = datetime.now(timezone.utc) + timedelta(seconds=sec)
    until_iso = until_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    with db_session(db_path or DB_PATH) as conn:
        set_state(conn, "tjk_cooldown_until", until_iso)
        set_state(conn, "last_http_status", str(status_code))
        set_state(conn, "last_error", f"HTTP {status_code} Retry-After={sec}s")
    return until_iso


class TjkClient:
    """Polite sequential TJK HTTP client with permanent raw HTML cache and 429 guard."""

    def __init__(
        self,
        *,
        db_path: Path | str | None = None,
        cache_dir: Path | str | None = None,
        delay_sec: float = TJK_REQUEST_DELAY_SEC,
    ) -> None:
        self.db_path = Path(db_path) if db_path is not None else DB_PATH
        self.cache_dir = Path(cache_dir) if cache_dir is not None else RAW_CACHE_DIR
        self.delay_sec = max(0.0, delay_sec)
        self._client = httpx.AsyncClient(
            base_url=TJK_BASE_URL,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
            },
            follow_redirects=True,
            timeout=25.0,
            verify=_build_ssl_context(),
        )

    async def __aenter__(self) -> TjkClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def close(self) -> None:
        await self._client.aclose()

    def _cache_file(self, kind: str, race_date: date, suffix: str) -> Path:
        p = self.cache_dir / kind / f"{race_date.isoformat()}_{suffix}.html"
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    async def _request_text(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
        cache_file: Path | None = None,
        use_cache: bool = True,
    ) -> str:
        if use_cache and cache_file is not None and cache_file.exists():
            return cache_file.read_text(encoding="utf-8", errors="replace")

        in_cd, until_iso, rem = check_cooldown(self.db_path)
        if in_cd and until_iso:
            raise TjkRateLimitCooldownError(until_iso, rem)

        resp = await self._client.request(method, path, params=params, data=data, headers=extra_headers)
        if resp.status_code == 429:
            retry_after = TJK_DEFAULT_COOLDOWN_SEC
            raw_ra = resp.headers.get("retry-after")
            if raw_ra and raw_ra.isdigit():
                retry_after = int(raw_ra)
            until = record_cooldown(retry_after, status_code=429, db_path=self.db_path)
            raise TjkRateLimitCooldownError(until, retry_after)

        resp.raise_for_status()
        text = resp.text
        with db_session(self.db_path) as conn:
            set_state(conn, "last_http_status", str(resp.status_code))
            set_state(conn, "last_error", "")
            set_state(conn, "tjk_cooldown_until", "")

        if cache_file is not None and len(text) > 200:
            cache_file.write_text(text, encoding="utf-8")

        if self.delay_sec > 0:
            await asyncio.sleep(self.delay_sec)
        return text

    async def fetch_day(
        self,
        race_date: date,
        *,
        is_results: bool = False,
        only_sehir_id: int | None = None,
        force_refresh: bool = False,
    ) -> list[dict[str, Any]]:
        """Fetch domestic TJK race cards (program or results) sequentially for one date."""
        tjk_date = race_date.strftime("%d/%m/%Y")
        kind = "results" if is_results else "program"
        page_url = _RESULTS_PAGE if is_results else _PROGRAM_PAGE
        city_url = _RESULTS_CITY if is_results else _PROGRAM_CITY

        page_cache = self._cache_file(kind, race_date, "index")
        page_html = await self._request_text(
            "GET",
            page_url,
            params={"QueryParameter_Tarih": tjk_date},
            cache_file=page_cache,
            use_cache=not force_refresh,
        )
        tracks = parse_domestic_track_tabs(page_html)
        if only_sehir_id is not None:
            tracks = [(sid, name) for sid, name in tracks if sid == only_sehir_id]

        ist_today = datetime.now(timezone(timedelta(hours=3))).date()
        era = "today" if race_date == ist_today else ("past" if race_date < ist_today else "future")

        all_cards: list[dict[str, Any]] = []
        for sid, track_name in tracks:
            city_cache = self._cache_file(kind, race_date, f"sehir_{sid}")
            city_html = await self._request_text(
                "GET",
                city_url,
                params={
                    "SehirId": str(sid),
                    "QueryParameter_Tarih": tjk_date,
                    "SehirAdi": track_name,
                    "Era": era,
                },
                extra_headers={
                    "Referer": f"{TJK_BASE_URL}{page_url}?QueryParameter_Tarih={tjk_date}&Era={era}",
                },
                cache_file=city_cache,
                use_cache=not force_refresh,
            )
            cards = parse_city_html(
                city_html,
                race_date=race_date,
                sehir_id=sid,
                track_name=track_name,
                is_results=is_results,
                source="tjk_live",
            )
            all_cards.extend(cards)
        return all_cards

    async def fetch_track_conditions(self) -> list[dict[str, Any]]:
        """Fetch latest weather & track surface readings from TJK PistBilgileri."""
        html = await self._request_text(
            "POST",
            _TRACK_CONDITIONS_DATA,
            data={"PageNumber": "1"},
            extra_headers={
                "X-Requested-With": "XMLHttpRequest",
                "Referer": f"{TJK_BASE_URL}/TR/YarisSever/Query/Page/PistBilgileri",
            },
            use_cache=False,
        )
        row_re = re.compile(r"<tr[^>]*>([\s\S]*?)</tr>")
        cell_re = re.compile(r'<td class="sorgu-PistBilgileri-([^"]+)"[^>]*>([\s\S]*?)</td>')
        rows: list[dict[str, Any]] = []
        for tr in row_re.finditer(html):
            cells = {
                c.group(1): " ".join(re.sub(r"<[^>]+>", " ", c.group(2)).split())
                for c in cell_re.finditer(tr.group(1))
            }
            if cells:
                rows.append(cells)
        return rows

    async def fetch_recent_workouts(self, max_pages: int = 2) -> list[dict[str, Any]]:
        """Fetch recent morning workouts from TJK IdmanIstatistikleri."""
        row_re = re.compile(r"<tr[^>]*>([\s\S]*?)</tr>")
        cell_re = re.compile(r'<td class="sorgu-IdmanIstatistikleri-([^"]+)"[^>]*>([\s\S]*?)</td>')
        out: list[dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            html = await self._request_text(
                "POST",
                _WORKOUTS_DATA,
                data={"PageNumber": str(page)},
                extra_headers={
                    "X-Requested-With": "XMLHttpRequest",
                    "Referer": f"{TJK_BASE_URL}/TR/YarisSever/Query/Page/IdmanIstatistikleri",
                },
                use_cache=False,
            )
            for tr in row_re.finditer(html):
                cells = {
                    c.group(1): " ".join(re.sub(r"<[^>]+>", " ", c.group(2)).split())
                    for c in cell_re.finditer(tr.group(1))
                }
                if cells.get("ATADI"):
                    cells["sec_800"] = parse_time_to_seconds(cells.get("INFO800"))
                    cells["sec_400"] = parse_time_to_seconds(cells.get("INFO400"))
                    out.append(cells)
        return out

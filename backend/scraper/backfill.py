"""Resumable checkpointed TJK historical backfill & daily sync manager.

Uses TJK's official static report CDN (`medya-cdn.tjk.org` CSVs) as primary Tier-1
data ingestion (zero `www.tjk.org` HTTP 429 blocking, 2-decimal dual AGF, overweight kg,
exact distance & prize, surface-coded `Son 6`, eküri, and official 6'lı payouts),
enriched with Open-Meteo hippodrome weather and polite `www.tjk.org` workout/HTML lookups.
"""

from __future__ import annotations

import asyncio
import logging
import ssl
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx

from backend.config import DB_PATH
from backend.db.analytics import refresh_analytics_parquet
from backend.db.repository import (
    assign_altili_legs_for_day,
    get_state,
    get_track_id,
    set_state,
    utcnow_iso,
    upsert_race_card,
)
from backend.db.schema import db_session
from backend.scraper.tjk_cdn_csv import fetch_day_from_cdn_csv, normalize_horse_key
from backend.scraper.tjk_client import TjkClient, TjkRateLimitCooldownError, check_cooldown
from backend.scraper.weather import enrich_day_weather

logger = logging.getLogger(__name__)


def _ssl_ctx() -> ssl.SSLContext:
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        return ssl.create_default_context()


async def _enrich_live_workouts_and_conditions(
    race_date: date,
    *,
    db_path: Path,
) -> dict[str, Any]:
    """Politely enrich today's entries with morning 800m/400m workouts when www.tjk.org is not in cooldown."""
    in_cd, until_iso, _ = check_cooldown(db_path)
    if in_cd:
        return {"status": "cooldown_skipped", "cooldown_until": until_iso, "matched_workouts": 0}

    matched = 0
    try:
        async with TjkClient(db_path=db_path) as client:
            workouts = await client.fetch_recent_workouts(max_pages=2)
    except TjkRateLimitCooldownError as exc:
        return {"status": "cooldown", "cooldown_until": exc.cooldown_until, "matched_workouts": 0}
    except Exception as exc:
        logger.debug("Workout enrichment skipped: %s", exc)
        return {"status": "error", "error": str(exc), "matched_workouts": 0}

    if not workouts:
        return {"status": "empty", "matched_workouts": 0}

    # Build latest workout per normalized horse name
    by_horse: dict[str, dict[str, Any]] = {}
    for w in workouts:
        hk = normalize_horse_key(w.get("ATADI"))
        if hk and hk not in by_horse:
            by_horse[hk] = w

    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT re.id AS entry_id, h.name AS horse_name, r.breed
            FROM race_entries re
            JOIN races r ON r.id = re.race_id
            JOIN horses h ON h.id = re.horse_id
            WHERE r.race_date = ?
            """,
            (race_date.isoformat(),),
        ).fetchall()
        for row in rows:
            hk = normalize_horse_key(row["horse_name"])
            w = by_horse.get(hk)
            if not w:
                continue
            s800 = w.get("sec_800")
            s400 = w.get("sec_400")
            if s800 is None and s400 is None:
                continue
            par800 = 53.5 if row["breed"] == "INGILIZ" else 57.0
            if s800 is not None:
                score = max(35.0, min(96.0, round(72.0 + (par800 - float(s800)) * 4.5, 1)))
            else:
                par400 = 26.2 if row["breed"] == "INGILIZ" else 28.0
                score = max(35.0, min(96.0, round(72.0 + (par400 - float(s400)) * 8.0, 1)))
            conn.execute(
                """
                UPDATE race_entries
                SET workout_800_sec = COALESCE(?, workout_800_sec),
                    workout_400_sec = COALESCE(?, workout_400_sec),
                    workout_score = ?
                WHERE id = ?
                """,
                (s800, s400, score, int(row["entry_id"])),
            )
            matched += 1

    return {"status": "ok", "workouts_fetched": len(workouts), "matched_workouts": matched}


async def sync_single_day(
    race_date: date,
    *,
    is_results: bool = False,
    only_sehir_id: int | None = None,
    force_refresh: bool = False,
    enrich_external: bool = True,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Fetch and store TJK domestic program or results for a single race date (CDN CSV primary)."""
    target_db = Path(db_path) if db_path is not None else DB_PATH

    source_used = "tjk_official_csv"
    cards = await fetch_day_from_cdn_csv(
        race_date,
        is_results=is_results,
        only_sehir_id=only_sehir_id,
        force_refresh=force_refresh,
    )

    # Fallback to www.tjk.org HTML client ONLY if CDN CSV returned 0 cards and not in cooldown
    if not cards:
        in_cd, _, _ = check_cooldown(target_db)
        if not in_cd:
            try:
                async with TjkClient(db_path=target_db) as client:
                    cards = await client.fetch_day(
                        race_date,
                        is_results=is_results,
                        only_sehir_id=only_sehir_id,
                        force_refresh=force_refresh,
                    )
                    if cards:
                        source_used = "tjk_live_html"
            except TjkRateLimitCooldownError:
                raise
            except Exception as exc:
                logger.warning("HTML fallback failed for %s: %s", race_date, exc)

    entries_total = 0
    touched_tracks: set[int] = set()
    with db_session(target_db) as conn:
        for card in cards:
            upsert_race_card(conn, card, record_agf_snapshot=not is_results)
            entries_total += len(card["entries"])
            tid = get_track_id(conn, sehir_id=card["sehir_id"])
            if tid is not None:
                touched_tracks.add(tid)
        for tid in touched_tracks:
            assign_altili_legs_for_day(conn, race_date.isoformat(), tid)
        if cards:
            set_state(conn, "last_sync_at", utcnow_iso())

    weather_info: dict[str, Any] = {"status": "skipped"}
    workout_info: dict[str, Any] = {"status": "skipped"}
    if cards and enrich_external and not is_results:
        weather_info = enrich_day_weather(race_date.isoformat(), db_path=target_db)
        workout_info = await _enrich_live_workouts_and_conditions(race_date, db_path=target_db)

    if cards:
        refresh_analytics_parquet(db_path=target_db)

    return {
        "race_date": race_date.isoformat(),
        "mode": "results" if is_results else "program",
        "source": source_used,
        "races_synced": len(cards),
        "entries_synced": entries_total,
        "tracks_count": len(touched_tracks),
        "weather": weather_info,
        "workouts": workout_info,
    }


async def run_resumable_backfill(
    *,
    from_date: date,
    to_date: date,
    max_days_per_run: int = 180,
    ignore_cursor: bool = False,
    concurrency_days: int = 4,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Backfill historical domestic TJK results from official `medya-cdn.tjk.org` CSVs.

    Checkpoints cursor in `scraper_state` (`backfill_cursor_date`) and processes
    dates cleanly in bounded parallel batches with permanent local CSV caching.
    """
    target_db = Path(db_path) if db_path is not None else DB_PATH
    with db_session(target_db) as conn:
        saved_cursor = None if ignore_cursor else get_state(conn, "backfill_cursor_date")

    cursor = to_date
    if saved_cursor:
        try:
            c_date = date.fromisoformat(saved_cursor)
            if from_date <= c_date <= to_date:
                cursor = c_date
        except ValueError:
            pass

    target_dates: list[date] = []
    cur = cursor
    while cur >= from_date and len(target_dates) < max_days_per_run:
        target_dates.append(cur)
        cur -= timedelta(days=1)

    if not target_dates:
        return {
            "days_processed": 0,
            "days_with_races": 0,
            "races_ingested": 0,
            "entries_ingested": 0,
            "next_cursor_date": cursor.isoformat(),
            "paused_by_cooldown": False,
            "cooldown_until": None,
            "completed": True,
        }

    day_sem = asyncio.Semaphore(max(1, concurrency_days))
    days_processed = 0
    days_with_races = 0
    races_ingested = 0
    entries_ingested = 0

    async with httpx.AsyncClient(
        verify=_ssl_ctx(),
        timeout=20.0,
        follow_redirects=True,
        headers={"User-Agent": "GanyanIntelligence/2.0 (TJK Official CSV Backfill)"},
    ) as client:

        async def _fetch_one(d: date) -> tuple[date, list[dict[str, Any]]]:
            async with day_sem:
                cards = await fetch_day_from_cdn_csv(
                    d,
                    is_results=True,
                    force_refresh=False,
                    client=client,
                    concurrency=4,
                )
                return d, cards

        # Process in chunks of 10 days so SQLite commits steadily & cursor checkpoints cleanly
        chunk_size = 10
        for i in range(0, len(target_dates), chunk_size):
            batch = target_dates[i : i + chunk_size]
            results = await asyncio.gather(*[_fetch_one(d) for d in batch])
            with db_session(target_db) as conn:
                for d, cards in results:
                    days_processed += 1
                    if cards:
                        days_with_races += 1
                        touched: set[int] = set()
                        for card in cards:
                            upsert_race_card(conn, card, record_agf_snapshot=False)
                            entries_ingested += len(card["entries"])
                            tid = get_track_id(conn, sehir_id=card["sehir_id"])
                            if tid is not None:
                                touched.add(tid)
                        for tid in touched:
                            assign_altili_legs_for_day(conn, d.isoformat(), tid)
                        races_ingested += len(cards)
                oldest_in_batch = batch[-1]
                set_state(conn, "backfill_cursor_date", (oldest_in_batch - timedelta(days=1)).isoformat())
                set_state(conn, "last_sync_at", utcnow_iso())

    if races_ingested > 0:
        refresh_analytics_parquet(db_path=target_db)

    next_cursor = target_dates[-1] - timedelta(days=1)
    return {
        "days_processed": days_processed,
        "days_with_races": days_with_races,
        "races_ingested": races_ingested,
        "entries_ingested": entries_ingested,
        "date_from_fetched": target_dates[-1].isoformat(),
        "date_to_fetched": target_dates[0].isoformat(),
        "next_cursor_date": next_cursor.isoformat(),
        "paused_by_cooldown": False,
        "cooldown_until": None,
        "completed": next_cursor < from_date,
    }

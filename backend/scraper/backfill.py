"""Resumable checkpointed TJK historical backfill & daily sync manager."""

from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path
from typing import Any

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
from backend.scraper.tjk_client import TjkClient, TjkRateLimitCooldownError

logger = logging.getLogger(__name__)


async def sync_single_day(
    race_date: date,
    *,
    is_results: bool = False,
    only_sehir_id: int | None = None,
    force_refresh: bool = False,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Fetch and store TJK domestic program or results for a single race date."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    async with TjkClient(db_path=target_db) as client:
        cards = await client.fetch_day(
            race_date,
            is_results=is_results,
            only_sehir_id=only_sehir_id,
            force_refresh=force_refresh,
        )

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
        set_state(conn, "last_sync_at", utcnow_iso())

    if cards:
        refresh_analytics_parquet(db_path=target_db)

    return {
        "race_date": race_date.isoformat(),
        "mode": "results" if is_results else "program",
        "races_synced": len(cards),
        "entries_synced": entries_total,
        "tracks_count": len(touched_tracks),
    }


async def run_resumable_backfill(
    *,
    from_date: date,
    to_date: date,
    max_days_per_run: int = 30,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Backfill historical domestic TJK results backwards from to_date to from_date.

    Checkpoints cursor in scraper_state ('backfill_cursor_date') and pauses cleanly
    on HTTP 429 cooldown without hammering TJK.
    """
    target_db = Path(db_path) if db_path is not None else DB_PATH
    with db_session(target_db) as conn:
        saved_cursor = get_state(conn, "backfill_cursor_date")

    cursor = to_date
    if saved_cursor:
        try:
            c_date = date.fromisoformat(saved_cursor)
            if from_date <= c_date <= to_date:
                cursor = c_date
        except ValueError:
            pass

    days_processed = 0
    races_ingested = 0
    paused_by_cooldown = False
    cooldown_until: str | None = None

    async with TjkClient(db_path=target_db) as client:
        while cursor >= from_date and days_processed < max_days_per_run:
            try:
                cards = await client.fetch_day(cursor, is_results=True)
            except TjkRateLimitCooldownError as exc:
                paused_by_cooldown = True
                cooldown_until = exc.cooldown_until
                logger.warning("Backfill paused due to TJK 429 cooldown until %s", cooldown_until)
                break

            with db_session(target_db) as conn:
                touched: set[int] = set()
                for card in cards:
                    upsert_race_card(conn, card, record_agf_snapshot=False)
                    tid = get_track_id(conn, sehir_id=card["sehir_id"])
                    if tid is not None:
                        touched.add(tid)
                for tid in touched:
                    assign_altili_legs_for_day(conn, cursor.isoformat(), tid)
                set_state(conn, "backfill_cursor_date", (cursor - timedelta(days=1)).isoformat())

            races_ingested += len(cards)
            days_processed += 1
            cursor -= timedelta(days=1)

    if races_ingested > 0:
        refresh_analytics_parquet(db_path=target_db)

    return {
        "days_processed": days_processed,
        "races_ingested": races_ingested,
        "next_cursor_date": cursor.isoformat(),
        "paused_by_cooldown": paused_by_cooldown,
        "cooldown_until": cooldown_until,
        "completed": cursor < from_date and not paused_by_cooldown,
    }

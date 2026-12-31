"""Repository helpers for transactional SQLite operations."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.config import DOMESTIC_TRACKS, normalize_track_sehir_id
from backend.db.schema import db_session


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_state(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM scraper_state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_state(conn: sqlite3.Connection, key: str, value: str | None) -> None:
    conn.execute(
        """
        INSERT INTO scraper_state (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (key, value, utcnow_iso()),
    )


def get_track_id(conn: sqlite3.Connection, sehir_id: int | None = None, name: str | None = None) -> int | None:
    if sehir_id is not None:
        row = conn.execute("SELECT id FROM tracks WHERE sehir_id = ?", (sehir_id,)).fetchone()
        if row:
            return int(row["id"])
    resolved_sid = normalize_track_sehir_id(name)
    if resolved_sid is not None:
        row = conn.execute("SELECT id FROM tracks WHERE sehir_id = ?", (resolved_sid,)).fetchone()
        if row:
            return int(row["id"])
    return None


def upsert_horse(
    conn: sqlite3.Connection,
    *,
    name: str,
    breed: str,
    tjk_at_id: int | None = None,
    sex: str | None = None,
    birth_year: int | None = None,
    sire: str | None = None,
    dam: str | None = None,
    dam_sire: str | None = None,
) -> int:
    """Get or create a horse, prioritizing TJK's canonical AtId."""
    clean_name = " ".join(name.strip().upper().split())
    breed_norm = "ARAP" if str(breed).upper().startswith("ARAP") else "INGILIZ"
    now = utcnow_iso()

    row = None
    if tjk_at_id is not None:
        row = conn.execute("SELECT * FROM horses WHERE tjk_at_id = ?", (tjk_at_id,)).fetchone()
    if row is None:
        if tjk_at_id is not None:
            row = conn.execute(
                "SELECT * FROM horses WHERE name = ? AND breed = ? AND tjk_at_id IS NULL",
                (clean_name, breed_norm),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM horses WHERE name = ? AND breed = ?",
                (clean_name, breed_norm),
            ).fetchone()

    if row is not None:
        horse_id = int(row["id"])
        conn.execute(
            """
            UPDATE horses SET
                tjk_at_id = COALESCE(tjk_at_id, ?),
                sex = COALESCE(?, sex),
                birth_year = COALESCE(?, birth_year),
                sire = COALESCE(?, sire),
                dam = COALESCE(?, dam),
                dam_sire = COALESCE(?, dam_sire),
                updated_at = ?
            WHERE id = ?
            """,
            (tjk_at_id, sex, birth_year, sire, dam, dam_sire, now, horse_id),
        )
        return horse_id

    cur = conn.execute(
        """
        INSERT INTO horses (tjk_at_id, name, breed, sex, birth_year, sire, dam, dam_sire, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (tjk_at_id, clean_name, breed_norm, sex, birth_year, sire, dam, dam_sire, now),
    )
    return int(cur.lastrowid)


def upsert_race_card(
    conn: sqlite3.Connection,
    card: dict[str, Any],
    *,
    record_agf_snapshot: bool = False,
) -> int:
    """Idempotently store a parsed race card, its entries, and any official payouts."""
    track_id = get_track_id(conn, sehir_id=card.get("sehir_id"), name=card.get("track_name"))
    if track_id is None:
        raise ValueError(f"Yurt dışı veya tanımsız hipodrom reddedildi: {card.get('track_name')} ({card.get('sehir_id')})")

    breed = "ARAP" if str(card.get("breed", "INGILIZ")).upper().startswith("ARAP") else "INGILIZ"
    status = card.get("status", "scheduled")
    entries = card.get("entries", [])
    if any(e.get("finish_position") == 1 for e in entries):
        status = "completed"

    conn.execute(
        """
        INSERT INTO races (
            race_date, track_id, race_number, post_time, breed, race_group, race_type,
            distance_m, surface, track_condition, temperature_c, humidity_pct,
            first_prize_tl, son_800_str, son_800_sec, altili_leg, altili_no,
            status, source, raw_hash
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(race_date, track_id, race_number) DO UPDATE SET
            post_time = COALESCE(excluded.post_time, races.post_time),
            breed = excluded.breed,
            race_group = COALESCE(excluded.race_group, races.race_group),
            race_type = COALESCE(excluded.race_type, races.race_type),
            distance_m = CASE WHEN excluded.distance_m > 0 THEN excluded.distance_m ELSE races.distance_m END,
            surface = COALESCE(excluded.surface, races.surface),
            track_condition = COALESCE(excluded.track_condition, races.track_condition),
            temperature_c = COALESCE(excluded.temperature_c, races.temperature_c),
            humidity_pct = COALESCE(excluded.humidity_pct, races.humidity_pct),
            first_prize_tl = COALESCE(excluded.first_prize_tl, races.first_prize_tl),
            son_800_str = COALESCE(excluded.son_800_str, races.son_800_str),
            son_800_sec = COALESCE(excluded.son_800_sec, races.son_800_sec),
            altili_leg = COALESCE(excluded.altili_leg, races.altili_leg),
            altili_no = COALESCE(excluded.altili_no, races.altili_no),
            status = CASE WHEN excluded.status = 'completed' THEN 'completed' ELSE races.status END,
            source = CASE WHEN excluded.source = 'tjk_live' THEN 'tjk_live' ELSE races.source END,
            raw_hash = COALESCE(excluded.raw_hash, races.raw_hash)
        """,
        (
            card["race_date"],
            track_id,
            int(card["race_number"]),
            card.get("post_time"),
            breed,
            card.get("race_group"),
            card.get("race_type"),
            int(card.get("distance_m") or 1400),
            card.get("surface") or "Kum",
            card.get("track_condition") or "Normal",
            card.get("temperature_c"),
            card.get("humidity_pct"),
            card.get("first_prize_tl"),
            card.get("son_800_str"),
            card.get("son_800_sec"),
            card.get("altili_leg"),
            card.get("altili_no"),
            status,
            card.get("source") or "tjk_live",
            card.get("raw_hash"),
        ),
    )
    race_row = conn.execute(
        "SELECT id FROM races WHERE race_date = ? AND track_id = ? AND race_number = ?",
        (card["race_date"], track_id, int(card["race_number"])),
    ).fetchone()
    race_id = int(race_row["id"])

    now = utcnow_iso()
    for e in entries:
        horse_id = upsert_horse(
            conn,
            name=e["horse_name"],
            breed=breed,
            tjk_at_id=e.get("tjk_at_id"),
            sex=e.get("sex"),
            birth_year=e.get("birth_year"),
            sire=e.get("sire"),
            dam=e.get("dam"),
            dam_sire=e.get("dam_sire"),
        )
        scratched = 1 if e.get("scratched") else 0
        conn.execute(
            """
            INSERT INTO race_entries (
                race_id, horse_id, program_no, start_gate, age_years, weight_kg,
                jockey_name, is_apprentice, trainer_name, owner_name, ekuri_group,
                hp, kgs, s20, eid_str, eid_sec, last_six_str, equipment,
                agf_pct_1, agf_rank_1, agf_pct_2, agf_rank_2,
                probable_odds, closing_ganyan, plase_payout_tl,
                finish_position, finish_time_str, finish_time_sec, margin_str,
                scratched, workout_score, workout_800_sec, workout_400_sec
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(race_id, program_no) DO UPDATE SET
                horse_id = excluded.horse_id,
                start_gate = COALESCE(excluded.start_gate, race_entries.start_gate),
                age_years = COALESCE(excluded.age_years, race_entries.age_years),
                weight_kg = COALESCE(excluded.weight_kg, race_entries.weight_kg),
                jockey_name = COALESCE(excluded.jockey_name, race_entries.jockey_name),
                is_apprentice = COALESCE(excluded.is_apprentice, race_entries.is_apprentice),
                trainer_name = COALESCE(excluded.trainer_name, race_entries.trainer_name),
                owner_name = COALESCE(excluded.owner_name, race_entries.owner_name),
                ekuri_group = COALESCE(excluded.ekuri_group, race_entries.ekuri_group),
                hp = COALESCE(excluded.hp, race_entries.hp),
                kgs = COALESCE(excluded.kgs, race_entries.kgs),
                s20 = COALESCE(excluded.s20, race_entries.s20),
                eid_str = COALESCE(excluded.eid_str, race_entries.eid_str),
                eid_sec = COALESCE(excluded.eid_sec, race_entries.eid_sec),
                last_six_str = COALESCE(excluded.last_six_str, race_entries.last_six_str),
                equipment = COALESCE(excluded.equipment, race_entries.equipment),
                agf_pct_1 = COALESCE(excluded.agf_pct_1, race_entries.agf_pct_1),
                agf_rank_1 = COALESCE(excluded.agf_rank_1, race_entries.agf_rank_1),
                agf_pct_2 = COALESCE(excluded.agf_pct_2, race_entries.agf_pct_2),
                agf_rank_2 = COALESCE(excluded.agf_rank_2, race_entries.agf_rank_2),
                probable_odds = COALESCE(excluded.probable_odds, race_entries.probable_odds),
                closing_ganyan = COALESCE(excluded.closing_ganyan, race_entries.closing_ganyan),
                plase_payout_tl = COALESCE(excluded.plase_payout_tl, race_entries.plase_payout_tl),
                finish_position = COALESCE(excluded.finish_position, race_entries.finish_position),
                finish_time_str = COALESCE(excluded.finish_time_str, race_entries.finish_time_str),
                finish_time_sec = COALESCE(excluded.finish_time_sec, race_entries.finish_time_sec),
                margin_str = COALESCE(excluded.margin_str, race_entries.margin_str),
                scratched = CASE WHEN excluded.scratched = 1 THEN 1 ELSE race_entries.scratched END,
                workout_score = COALESCE(excluded.workout_score, race_entries.workout_score),
                workout_800_sec = COALESCE(excluded.workout_800_sec, race_entries.workout_800_sec),
                workout_400_sec = COALESCE(excluded.workout_400_sec, race_entries.workout_400_sec)
            """,
            (
                race_id,
                horse_id,
                int(e["program_no"]),
                e.get("start_gate"),
                e.get("age_years"),
                e.get("weight_kg"),
                e.get("jockey_name"),
                1 if e.get("is_apprentice") else 0,
                e.get("trainer_name"),
                e.get("owner_name"),
                e.get("ekuri_group"),
                e.get("hp"),
                e.get("kgs"),
                e.get("s20"),
                e.get("eid_str"),
                e.get("eid_sec"),
                e.get("last_six_str"),
                e.get("equipment"),
                e.get("agf_pct_1"),
                e.get("agf_rank_1"),
                e.get("agf_pct_2"),
                e.get("agf_rank_2"),
                e.get("probable_odds"),
                e.get("closing_ganyan"),
                e.get("plase_payout_tl"),
                e.get("finish_position"),
                e.get("finish_time_str"),
                e.get("finish_time_sec"),
                e.get("margin_str"),
                scratched,
                e.get("workout_score"),
                e.get("workout_800_sec"),
                e.get("workout_400_sec"),
            ),
        )
        if record_agf_snapshot and (e.get("agf_pct_1") is not None or e.get("probable_odds") is not None):
            entry_row = conn.execute(
                "SELECT id FROM race_entries WHERE race_id = ? AND program_no = ?",
                (race_id, int(e["program_no"])),
            ).fetchone()
            if entry_row:
                conn.execute(
                    """
                    INSERT INTO agf_snapshots (race_entry_id, taken_at, agf_pct, probable_odds, jockey_name, equipment, scratched)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(entry_row["id"]),
                        now,
                        e.get("agf_pct_1"),
                        e.get("probable_odds"),
                        e.get("jockey_name"),
                        e.get("equipment"),
                        scratched,
                    ),
                )

    for p in card.get("payouts", []):
        conn.execute(
            """
            INSERT INTO race_payouts (race_date, track_id, race_number, pool_type, winning_combo, payout_tl)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(race_date, track_id, race_number, pool_type, winning_combo) DO UPDATE SET
                payout_tl = excluded.payout_tl
            """,
            (
                card["race_date"],
                track_id,
                p.get("race_number", int(card["race_number"])),
                p["pool_type"],
                str(p["winning_combo"]),
                float(p["payout_tl"]),
            ),
        )

    return race_id


def assign_altili_legs_for_day(conn: sqlite3.Connection, race_date: str, track_id: int) -> None:
    """Assign TJK 1st & 2nd Altılı Ganyan leg indices for a track's daily program."""
    rows = conn.execute(
        "SELECT id, race_number FROM races WHERE race_date = ? AND track_id = ? ORDER BY race_number ASC",
        (race_date, track_id),
    ).fetchall()
    n = len(rows)
    if n < 6:
        return
    # Standard TJK convention:
    # 6-8 races -> single Altılı covering the last 6 races (N-5..N)
    # 9+ races -> 2nd Altılı covers last 6 races (N-5..N); 1st Altılı covers races 1..6 (stored in altili_no=1 on 1..6 if not overwritten, or primary altili is the main 6-leg block).
    # We mark the primary (last 6) with altili_no = 2 if n >= 9 else 1, and races 1..6 as altili_no=1 when n >= 9 (if overlapping, coupons.py reads exact race_number slice!).
    start_idx = n - 6
    primary_no = 2 if n >= 9 else 1
    for i, r in enumerate(rows):
        if i >= start_idx:
            conn.execute(
                "UPDATE races SET altili_no = ?, altili_leg = ? WHERE id = ?",
                (primary_no, i - start_idx + 1, int(r["id"])),
            )
        elif n >= 9 and i < 6:
            conn.execute(
                "UPDATE races SET altili_no = 1, altili_leg = ? WHERE id = ?",
                (i + 1, int(r["id"])),
            )


def purge_benchmark_data(db_path: Path | str | None = None) -> dict[str, int]:
    """Delete all benchmark_seed races, linked child rows, synthetic models, and orphan horses cleanly."""
    with db_session(db_path) as conn:
        bench_race_ids = [
            int(r["id"])
            for r in conn.execute("SELECT id FROM races WHERE source = 'benchmark_seed'").fetchall()
        ]
        bench_dates = [
            (r["race_date"], r["track_id"])
            for r in conn.execute(
                "SELECT DISTINCT race_date, track_id FROM races WHERE source = 'benchmark_seed'"
            ).fetchall()
        ]
        if bench_race_ids:
            for i in range(0, len(bench_race_ids), 400):
                chunk = bench_race_ids[i : i + 400]
                ph = ",".join("?" for _ in chunk)
                eids = [
                    int(r[0])
                    for r in conn.execute(
                        f"SELECT id FROM race_entries WHERE race_id IN ({ph})", chunk
                    ).fetchall()
                ]
                for j in range(0, len(eids), 400):
                    ec = eids[j : j + 400]
                    eph = ",".join("?" for _ in ec)
                    conn.execute(f"DELETE FROM predictions WHERE race_entry_id IN ({eph})", ec)
                    conn.execute(f"DELETE FROM agf_snapshots WHERE race_entry_id IN ({eph})", ec)
                conn.execute(f"DELETE FROM exotic_predictions WHERE race_id IN ({ph})", chunk)
                conn.execute(f"DELETE FROM race_entries WHERE race_id IN ({ph})", chunk)

        deleted_races = conn.execute("DELETE FROM races WHERE source = 'benchmark_seed'").rowcount
        deleted_coupons = 0
        deleted_pms = 0
        deleted_payouts = 0
        for rd, tid in bench_dates:
            has_real = conn.execute(
                "SELECT 1 FROM races WHERE race_date = ? AND track_id = ? LIMIT 1",
                (rd, tid),
            ).fetchone()
            if not has_real:
                deleted_coupons += conn.execute(
                    "DELETE FROM coupons WHERE race_date = ? AND track_id = ?", (rd, tid)
                ).rowcount
                deleted_pms += conn.execute(
                    "DELETE FROM post_mortems WHERE race_date = ? AND track_id = ?", (rd, tid)
                ).rowcount
                deleted_payouts += conn.execute(
                    "DELETE FROM race_payouts WHERE race_date = ? AND track_id = ?", (rd, tid)
                ).rowcount
                conn.execute(
                    "DELETE FROM altili_locks WHERE race_date = ? AND track_id = ?", (rd, tid)
                )
                conn.execute(
                    "DELETE FROM agent_reports WHERE race_date = ? AND track_id = ?", (rd, tid)
                )
        if deleted_races > 0:
            conn.execute("DELETE FROM learned_rules")
            real_completed = conn.execute(
                "SELECT COUNT(*) FROM races WHERE status = 'completed' AND source != 'benchmark_seed'"
            ).fetchone()[0]
            if real_completed < 30:
                conn.execute("DELETE FROM model_registry")
            for rd in sorted({rd for rd, _ in bench_dates}):
                has_any_real = conn.execute(
                    "SELECT 1 FROM races WHERE race_date = ? LIMIT 1", (rd,)
                ).fetchone()
                if not has_any_real:
                    conn.execute("DELETE FROM run_ledger WHERE race_date = ?", (rd,))
        deleted_horses = conn.execute(
            "DELETE FROM horses WHERE id NOT IN (SELECT DISTINCT horse_id FROM race_entries)"
        ).rowcount
        return {
            "deleted_races": deleted_races,
            "deleted_coupons": deleted_coupons,
            "deleted_post_mortems": deleted_pms,
            "deleted_payouts": deleted_payouts,
            "deleted_horses": deleted_horses,
        }


def get_db_summary(db_path: Path | str | None = None) -> dict[str, Any]:
    """Return high-level health, data provenance, model registry, and scraper state."""
    with db_session(db_path) as conn:
        races_total = conn.execute("SELECT COUNT(*) FROM races").fetchone()[0]
        completed_races = conn.execute("SELECT COUNT(*) FROM races WHERE status = 'completed'").fetchone()[0]
        entries_total = conn.execute("SELECT COUNT(*) FROM race_entries").fetchone()[0]
        horses_total = conn.execute("SELECT COUNT(*) FROM horses").fetchone()[0]
        predictions_total = conn.execute("SELECT COUNT(*) FROM predictions").fetchone()[0]
        coupons_total = conn.execute("SELECT COUNT(*) FROM coupons").fetchone()[0]
        post_mortems_total = conn.execute("SELECT COUNT(*) FROM post_mortems").fetchone()[0]
        active_rules = conn.execute("SELECT COUNT(*) FROM learned_rules WHERE active = 1").fetchone()[0]

        date_bounds = conn.execute("SELECT MIN(race_date) AS min_d, MAX(race_date) AS max_d FROM races").fetchone()
        sources = {
            r["source"]: r["cnt"]
            for r in conn.execute("SELECT source, COUNT(*) AS cnt FROM races GROUP BY source").fetchall()
        }
        champions = [
            dict(r)
            for r in conn.execute("SELECT * FROM model_registry WHERE is_champion = 1 ORDER BY breed").fetchall()
        ]
        state_rows = {
            r["key"]: r["value"]
            for r in conn.execute("SELECT key, value FROM scraper_state").fetchall()
        }
        return {
            "races_total": races_total,
            "completed_races": completed_races,
            "entries_total": entries_total,
            "horses_total": horses_total,
            "predictions_total": predictions_total,
            "coupons_total": coupons_total,
            "post_mortems_total": post_mortems_total,
            "active_learned_rules": active_rules,
            "min_date": date_bounds["min_d"],
            "max_date": date_bounds["max_d"],
            "sources": sources,
            "has_benchmark_data": sources.get("benchmark_seed", 0) > 0,
            "champions": champions,
            "scraper_state": state_rows,
            "domestic_tracks_count": len(DOMESTIC_TRACKS),
        }

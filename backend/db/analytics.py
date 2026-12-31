"""In-memory DuckDB analytical engine backed by Parquet exports (zero Windows lock contention)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from backend.config import ANALYTICS_DIR, DB_PATH
from backend.db.schema import db_session

PARQUET_PATH = ANALYTICS_DIR / "entries.parquet"


def _resolve_parquet_path(
    db_path: Path | str | None = None,
    parquet_path: Path | str | None = None,
) -> Path:
    if parquet_path is not None:
        return Path(parquet_path)
    if db_path is not None and Path(db_path).resolve() != DB_PATH.resolve():
        return Path(db_path).resolve().parent / "entries.parquet"
    return PARQUET_PATH


def refresh_analytics_parquet(
    db_path: Path | str | None = None,
    parquet_path: Path | str | None = None,
) -> Path:
    """Export flattened race_entries join to Parquet for fast DuckDB OLAP queries."""
    out_path = _resolve_parquet_path(db_path=db_path, parquet_path=parquet_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    sql = """
    SELECT
        r.id AS race_id,
        r.race_date,
        t.id AS track_id,
        t.name AS track_name,
        t.sehir_id,
        r.race_number,
        r.breed,
        r.race_group,
        r.race_type,
        r.distance_m,
        CASE
            WHEN r.distance_m < 1400 THEN 'Sprint (<1400m)'
            WHEN r.distance_m <= 1800 THEN 'Orta (1400-1800m)'
            ELSE 'Uzun (1900m+)'
        END AS distance_bucket,
        r.surface,
        r.track_condition,
        r.first_prize_tl,
        r.son_800_sec,
        r.status,
        r.source,
        re.id AS entry_id,
        re.program_no,
        re.start_gate,
        h.id AS horse_id,
        h.name AS horse_name,
        h.sire,
        h.dam_sire,
        re.age_years,
        re.weight_kg,
        re.jockey_name,
        re.is_apprentice,
        re.trainer_name,
        re.owner_name,
        re.hp,
        re.kgs,
        re.s20,
        re.equipment,
        re.agf_pct_1,
        re.agf_rank_1,
        re.closing_ganyan,
        re.finish_position,
        re.finish_time_sec,
        re.scratched,
        re.workout_score,
        CASE WHEN re.finish_position = 1 THEN 1 ELSE 0 END AS is_win,
        CASE WHEN re.finish_position BETWEEN 1 AND 3 THEN 1 ELSE 0 END AS is_top3
    FROM race_entries re
    JOIN races r ON r.id = re.race_id
    JOIN tracks t ON t.id = r.track_id
    JOIN horses h ON h.id = re.horse_id
    """

    with db_session(db_path or DB_PATH) as conn:
        rows = conn.execute(sql).fetchall()

    if not rows:
        schema = pa.schema([
            ("race_id", pa.int64()),
            ("race_date", pa.string()),
            ("track_id", pa.int64()),
            ("track_name", pa.string()),
            ("sehir_id", pa.int64()),
            ("race_number", pa.int64()),
            ("breed", pa.string()),
            ("race_group", pa.string()),
            ("race_type", pa.string()),
            ("distance_m", pa.int64()),
            ("distance_bucket", pa.string()),
            ("surface", pa.string()),
            ("track_condition", pa.string()),
            ("first_prize_tl", pa.float64()),
            ("son_800_sec", pa.float64()),
            ("status", pa.string()),
            ("source", pa.string()),
            ("entry_id", pa.int64()),
            ("program_no", pa.int64()),
            ("start_gate", pa.int64()),
            ("horse_id", pa.int64()),
            ("horse_name", pa.string()),
            ("sire", pa.string()),
            ("dam_sire", pa.string()),
            ("age_years", pa.int64()),
            ("weight_kg", pa.float64()),
            ("jockey_name", pa.string()),
            ("is_apprentice", pa.int64()),
            ("trainer_name", pa.string()),
            ("owner_name", pa.string()),
            ("hp", pa.float64()),
            ("kgs", pa.int64()),
            ("s20", pa.int64()),
            ("equipment", pa.string()),
            ("agf_pct_1", pa.float64()),
            ("agf_rank_1", pa.int64()),
            ("closing_ganyan", pa.float64()),
            ("finish_position", pa.int64()),
            ("finish_time_sec", pa.float64()),
            ("scratched", pa.int64()),
            ("workout_score", pa.float64()),
            ("is_win", pa.int64()),
            ("is_top3", pa.int64()),
        ])
        table = pa.Table.from_pylist([], schema=schema)
    else:
        table = pa.Table.from_pylist([dict(r) for r in rows])

    tmp_path = out_path.with_suffix(".parquet.tmp")
    pq.write_table(table, tmp_path)
    tmp_path.replace(out_path)
    return out_path


def _ensure_parquet(db_path: Path | str | None = None, parquet_path: Path | str | None = None) -> Path:
    p = _resolve_parquet_path(db_path=db_path, parquet_path=parquet_path)
    if not p.exists():
        refresh_analytics_parquet(db_path=db_path, parquet_path=p)
    return p


def _build_where_clause(
    track_name: str | None = None,
    surface: str | None = None,
    breed: str | None = None,
    distance_min: int | None = None,
    distance_max: int | None = None,
    jockey_name: str | None = None,
    sire: str | None = None,
    completed_only: bool = True,
) -> tuple[str, list[Any]]:
    clauses = ["scratched = 0"]
    params: list[Any] = []
    if completed_only:
        clauses.append("status = 'completed'")
        clauses.append("finish_position IS NOT NULL")
    if track_name and track_name != "ALL":
        clauses.append("track_name = ?")
        params.append(track_name)
    if surface and surface != "ALL":
        clauses.append("surface = ?")
        params.append(surface)
    if breed and breed != "ALL":
        clauses.append("breed = ?")
        params.append(breed)
    if distance_min is not None:
        clauses.append("distance_m >= ?")
        params.append(int(distance_min))
    if distance_max is not None:
        clauses.append("distance_m <= ?")
        params.append(int(distance_max))
    if jockey_name:
        clauses.append("LOWER(jockey_name) LIKE LOWER(?)")
        params.append(f"%{jockey_name}%")
    if sire:
        clauses.append("LOWER(sire) LIKE LOWER(?)")
        params.append(f"%{sire}%")
    return " AND ".join(clauses), params


def query_historical_stats(
    *,
    group_by: str = "start_gate",
    track_name: str | None = None,
    surface: str | None = None,
    breed: str | None = None,
    distance_min: int | None = None,
    distance_max: int | None = None,
    jockey_name: str | None = None,
    sire: str | None = None,
    min_starts: int = 5,
    limit: int = 30,
    db_path: Path | str | None = None,
    parquet_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Run fast DuckDB OLAP aggregation over historical domestic TJK race data."""
    p = _ensure_parquet(db_path=db_path, parquet_path=parquet_path)
    group_map = {
        "start_gate": "CAST(start_gate AS VARCHAR)",
        "track": "track_name",
        "surface": "surface",
        "breed": "breed",
        "distance_bucket": "distance_bucket",
        "sire": "sire",
        "jockey": "jockey_name",
        "trainer": "trainer_name",
        "jockey_trainer": "jockey_name || ' / ' || trainer_name",
        "agf_rank": "CAST(agf_rank_1 AS VARCHAR)",
        "track_condition": "track_condition",
    }
    group_expr = group_map.get(group_by, "CAST(start_gate AS VARCHAR)")
    where_sql, params = _build_where_clause(
        track_name=track_name,
        surface=surface,
        breed=breed,
        distance_min=distance_min,
        distance_max=distance_max,
        jockey_name=jockey_name,
        sire=sire,
    )

    order_sql = (
        "TRY_CAST(bucket AS INTEGER) ASC NULLS LAST"
        if group_by in ("start_gate", "agf_rank")
        else "win_rate_pct DESC, starts DESC"
    )

    sql = f"""
    SELECT
        {group_expr} AS bucket,
        COUNT(*) AS starts,
        SUM(is_win) AS wins,
        SUM(is_top3) AS top3,
        ROUND(100.0 * SUM(is_win) / COUNT(*), 2) AS win_rate_pct,
        ROUND(100.0 * SUM(is_top3) / COUNT(*), 2) AS top3_rate_pct,
        ROUND(AVG(CASE WHEN is_win = 1 THEN closing_ganyan END), 2) AS avg_win_ganyan,
        ROUND(100.0 * (SUM(CASE WHEN is_win = 1 THEN COALESCE(closing_ganyan, 0) ELSE 0 END) - COUNT(*)) / COUNT(*), 2) AS flat_win_roi_pct
    FROM read_parquet('{p.as_posix()}')
    WHERE {where_sql} AND {group_expr} IS NOT NULL
    GROUP BY 1
    HAVING COUNT(*) >= ?
    ORDER BY {order_sql}
    LIMIT ?
    """
    con = duckdb.connect(":memory:")
    try:
        cur = con.execute(sql, [*params, int(min_starts), int(limit)])
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        con.close()


def get_analytics_overview(
    *,
    track_name: str | None = None,
    surface: str | None = None,
    breed: str | None = None,
    distance_min: int | None = None,
    distance_max: int | None = None,
    db_path: Path | str | None = None,
    parquet_path: Path | str | None = None,
) -> dict[str, Any]:
    """Return full analytics bundle for the Historical & Statistical Lab UI."""
    p = _ensure_parquet(db_path=db_path, parquet_path=parquet_path)
    where_sql, params = _build_where_clause(
        track_name=track_name,
        surface=surface,
        breed=breed,
        distance_min=distance_min,
        distance_max=distance_max,
    )

    con = duckdb.connect(":memory:")
    try:
        summary_sql = f"""
        SELECT
            COUNT(DISTINCT race_id) AS races,
            COUNT(*) AS starts,
            ROUND(100.0 * AVG(CASE WHEN agf_rank_1 = 1 THEN is_win END), 2) AS agf1_win_rate_pct,
            ROUND(100.0 * AVG(CASE WHEN agf_rank_1 >= 4 AND is_win = 1 THEN 1.0 ELSE CASE WHEN is_win = 1 THEN 0.0 END END), 2) AS surprise_winner_share_pct,
            ROUND(AVG(CASE WHEN is_win = 1 THEN closing_ganyan END), 2) AS avg_winning_ganyan
        FROM read_parquet('{p.as_posix()}')
        WHERE {where_sql}
        """
        s_cur = con.execute(summary_sql, params)
        s_cols = [d[0] for d in s_cur.description]
        summary = dict(zip(s_cols, s_cur.fetchone()))

        track_surface_sql = f"""
        SELECT
            track_name,
            surface,
            COUNT(DISTINCT race_id) AS races,
            ROUND(100.0 * SUM(CASE WHEN agf_rank_1 = 1 THEN is_win ELSE 0 END) / NULLIF(SUM(CASE WHEN agf_rank_1 = 1 THEN 1 ELSE 0 END), 0), 2) AS fav_win_pct,
            ROUND(100.0 * SUM(CASE WHEN agf_rank_1 >= 4 AND is_win = 1 THEN 1 ELSE 0 END) / NULLIF(COUNT(DISTINCT race_id), 0), 2) AS surprise_pct,
            ROUND(AVG(CASE WHEN is_win = 1 THEN closing_ganyan END), 2) AS avg_win_ganyan
        FROM read_parquet('{p.as_posix()}')
        WHERE {where_sql}
        GROUP BY 1, 2
        HAVING COUNT(DISTINCT race_id) >= 5
        ORDER BY races DESC
        LIMIT 25
        """
        ts_cur = con.execute(track_surface_sql, params)
        ts_cols = [d[0] for d in ts_cur.description]
        track_surface_stats = [dict(zip(ts_cols, r)) for r in ts_cur.fetchall()]

        recent_sql = f"""
        SELECT
            race_date,
            track_name,
            race_number,
            breed,
            distance_m,
            surface,
            track_condition,
            horse_name AS winner_name,
            program_no AS winner_no,
            start_gate AS winner_gate,
            jockey_name AS winner_jockey,
            sire AS winner_sire,
            agf_pct_1 AS winner_agf_pct,
            agf_rank_1 AS winner_agf_rank,
            closing_ganyan AS winner_ganyan,
            finish_time_sec
        FROM read_parquet('{p.as_posix()}')
        WHERE {where_sql} AND is_win = 1
        ORDER BY race_date DESC, track_name ASC, race_number ASC
        LIMIT 80
        """
        rc_cur = con.execute(recent_sql, params)
        rc_cols = [d[0] for d in rc_cur.description]
        recent_winners = [dict(zip(rc_cols, r)) for r in rc_cur.fetchall()]
    finally:
        con.close()

    common_kw = dict(
        track_name=track_name,
        surface=surface,
        breed=breed,
        distance_min=distance_min,
        distance_max=distance_max,
        db_path=db_path,
        parquet_path=p,
    )
    return {
        "summary": summary,
        "gate_bias": query_historical_stats(group_by="start_gate", min_starts=10, limit=18, **common_kw),
        "agf_rank_stats": query_historical_stats(group_by="agf_rank", min_starts=10, limit=12, **common_kw),
        "sire_leaderboard": query_historical_stats(group_by="sire", min_starts=15, limit=15, **common_kw),
        "jockey_leaderboard": query_historical_stats(group_by="jockey", min_starts=20, limit=15, **common_kw),
        "jockey_trainer_leaderboard": query_historical_stats(group_by="jockey_trainer", min_starts=10, limit=15, **common_kw),
        "track_surface_stats": track_surface_stats,
        "recent_winners": recent_winners,
    }

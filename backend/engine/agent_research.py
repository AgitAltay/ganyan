"""Multi-agent quantitative research dossier builder & expert report persistence."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from backend.config import DB_PATH
from backend.db.analytics import query_historical_stats
from backend.db.repository import utcnow_iso
from backend.db.schema import db_session, init_db
from backend.engine.coupons import compute_shannon_entropy
from backend.hybrid_sync import record_ledger


def build_track_research_dossier(
    race_date: str,
    *,
    track_id: int | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Assemble deep DuckDB + model evidence dossiers per active hippodrome for Pro-Agent research."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    with db_session(target_db) as conn:
        t_sql = """
            SELECT DISTINCT t.id AS track_id, t.name AS track_name, t.sehir_id
            FROM races r
            JOIN tracks t ON t.id = r.track_id
            WHERE r.race_date = ?
        """
        params: list[Any] = [race_date]
        if track_id is not None:
            t_sql += " AND t.id = ?"
            params.append(track_id)
        t_sql += " ORDER BY t.sehir_id ASC"
        tracks = [dict(r) for r in conn.execute(t_sql, params).fetchall()]

        dossiers: list[dict[str, Any]] = []
        for tr in tracks:
            tid = int(tr["track_id"])
            tname = tr["track_name"]
            races = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM races WHERE race_date = ? AND track_id = ? ORDER BY race_number ASC",
                    (race_date, tid),
                ).fetchall()
            ]
            # Track historical gate bias (sprint/mile <= 1500m)
            gate_stats = query_historical_stats(
                group_by="start_gate",
                track_name=tname,
                distance_max=1500,
                min_starts=5,
                limit=12,
                db_path=target_db,
            )
            sire_stats = query_historical_stats(
                group_by="sire",
                track_name=tname,
                min_starts=8,
                limit=10,
                db_path=target_db,
            )
            jt_stats = query_historical_stats(
                group_by="jockey_trainer",
                track_name=tname,
                min_starts=6,
                limit=8,
                db_path=target_db,
            )

            race_briefs: list[dict[str, Any]] = []
            for race in races:
                rid = int(race["id"])
                entries = [
                    dict(e)
                    for e in conn.execute(
                        """
                        SELECT
                            re.program_no, re.start_gate, re.weight_kg, re.hp, re.kgs,
                            re.jockey_name, re.trainer_name, re.equipment, re.scratched,
                            re.agf_pct_1, re.agf_rank_1, re.probable_odds, re.workout_score,
                            h.name AS horse_name, h.sire, h.dam_sire,
                            p.p_pure, p.p_agf, p.p_combined, p.fair_odds, p.edge_pct,
                            p.running_style, p.speed_score, p.track_dist_score,
                            p.human_score, p.pedigree_score, p.form_workout_score, p.pace_fit_score
                        FROM race_entries re
                        JOIN horses h ON h.id = re.horse_id
                        LEFT JOIN predictions p ON p.race_entry_id = re.id AND p.id = (
                            SELECT p2.id FROM predictions p2 WHERE p2.race_entry_id = re.id ORDER BY p2.id DESC LIMIT 1
                        )
                        WHERE re.race_id = ?
                        ORDER BY COALESCE(p.p_combined, 0) DESC, re.program_no ASC
                        """,
                        (rid,),
                    ).fetchall()
                ]
                active = [e for e in entries if not e["scratched"]]
                probs = [float(e["p_combined"] or 0.0) for e in active]
                ent = round(compute_shannon_entropy(probs), 3) if probs else 0.0
                max_ent = math.log(max(2, len(active)))
                diff_pct = round(min(100.0, (ent / max(0.01, max_ent)) * 100.0), 1)
                kacaks = [e["program_no"] for e in active if e.get("running_style") == "KACAK"]
                beklemes = [e["program_no"] for e in active if e.get("running_style") == "BEKLEME"]

                top_contenders = [
                    {
                        "program_no": e["program_no"],
                        "start_gate": e["start_gate"],
                        "horse_name": e["horse_name"],
                        "sire": e["sire"],
                        "jockey": e["jockey_name"],
                        "weight_kg": e["weight_kg"],
                        "hp": e["hp"],
                        "equipment": e["equipment"],
                        "style": e["running_style"],
                        "p_combined_pct": round((e["p_combined"] or 0) * 100, 1),
                        "p_pure_pct": round((e["p_pure"] or 0) * 100, 1),
                        "agf_pct": e["agf_pct_1"],
                        "edge_pct": e["edge_pct"],
                        "fair_odds": e["fair_odds"],
                    }
                    for e in active[:5]
                ]
                value_bombs = [
                    {
                        "program_no": e["program_no"],
                        "horse_name": e["horse_name"],
                        "p_pure_pct": round((e["p_pure"] or 0) * 100, 1),
                        "agf_pct": e["agf_pct_1"],
                        "edge_pct": e["edge_pct"],
                    }
                    for e in active
                    if (e.get("edge_pct") or 0) >= 25.0 and (e.get("p_combined") or 0) >= 0.06
                ][:3]
                vulnerable_favs = [
                    {
                        "program_no": e["program_no"],
                        "horse_name": e["horse_name"],
                        "agf_pct": e["agf_pct_1"],
                        "p_pure_pct": round((e["p_pure"] or 0) * 100, 1),
                        "edge_pct": e["edge_pct"],
                    }
                    for e in active
                    if (e.get("agf_rank_1") == 1) and (e.get("edge_pct") or 0) <= -18.0
                ]

                race_briefs.append(
                    {
                        "race_number": int(race["race_number"]),
                        "post_time": race["post_time"],
                        "breed": race["breed"],
                        "distance_m": int(race["distance_m"]),
                        "surface": race["surface"],
                        "track_condition": race["track_condition"],
                        "race_type": race["race_type"],
                        "source": race["source"],
                        "field_size": len(active),
                        "entropy": ent,
                        "difficulty_pct": diff_pct,
                        "kacak_nos": kacaks,
                        "bekleme_nos": beklemes,
                        "top_contenders": top_contenders,
                        "value_bombs": value_bombs,
                        "vulnerable_favs": vulnerable_favs,
                    }
                )

            dossiers.append(
                {
                    "track_id": tid,
                    "track_name": tname,
                    "races_count": len(race_briefs),
                    "historical_sprint_gate_bias": gate_stats[:8],
                    "historical_top_sires": sire_stats[:6],
                    "historical_top_jockey_trainers": jt_stats[:5],
                    "races": race_briefs,
                }
            )

    return {"race_date": race_date, "tracks": dossiers}


def save_agent_report(
    race_date: str,
    track_id: int,
    race_number: int,
    expert_md: str,
    *,
    actor: str = "LOCAL_PRO_AGENT",
    research_data: dict[str, Any] | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Persist deep multi-agent Turkish analysis report for a track (`race_number=0`) or specific race."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    init_db(target_db)
    now = utcnow_iso()

    with db_session(target_db) as conn:
        conn.execute(
            """
            INSERT INTO agent_reports (race_date, track_id, race_number, actor, research_json, expert_md, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(race_date, track_id, race_number) DO UPDATE SET
                actor = excluded.actor,
                research_json = COALESCE(excluded.research_json, agent_reports.research_json),
                expert_md = excluded.expert_md,
                created_at = excluded.created_at
            """,
            (
                race_date,
                int(track_id),
                int(race_number),
                actor,
                json.dumps(research_data, ensure_ascii=False) if research_data is not None else None,
                expert_md.strip(),
                now,
            ),
        )
    record_ledger(
        race_date,
        f"PRO_RESEARCH_T{track_id}",
        actor=actor,
        notes=f"Track {track_id} race {race_number} derin ajan raporu kaydedildi.",
        db_path=target_db,
    )
    return {"status": "ok", "race_date": race_date, "track_id": track_id, "race_number": race_number, "actor": actor}


def get_agent_reports(
    race_date: str,
    *,
    track_id: int | None = None,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    target_db = Path(db_path) if db_path is not None else DB_PATH
    sql = "SELECT * FROM agent_reports WHERE race_date = ?"
    params: list[Any] = [race_date]
    if track_id is not None:
        sql += " AND track_id = ?"
        params.append(int(track_id))
    sql += " ORDER BY track_id ASC, race_number ASC"
    with db_session(target_db) as conn:
        rows = conn.execute(sql, params).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        if item.get("research_json"):
            try:
                item["research"] = json.loads(item["research_json"])
            except Exception:
                item["research"] = None
        out.append(item)
    return out

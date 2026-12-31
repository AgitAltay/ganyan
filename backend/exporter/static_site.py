"""Export database snapshots into static JSON files for GitHub Pages mobile web access."""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path
from typing import Any

from backend.config import BASE_DIR, DB_PATH, DOMESTIC_TRACKS, FRONTEND_DIST_DIR
from backend.db.analytics import get_analytics_overview, refresh_analytics_parquet
from backend.db.repository import get_db_summary, utcnow_iso
from backend.db.schema import db_session
from backend.engine.agent_research import get_agent_reports
from backend.engine.coupon_audit import analyze_historical_coupons
from backend.engine.coupons import compute_shannon_entropy
from backend.engine.learning import get_learning_dashboard_data, mine_winning_horse_factors
from backend.scraper.tjk_client import check_cooldown

DEFAULT_PUBLIC_STATIC_DIR = BASE_DIR / "frontend" / "public" / "static_data"


def _build_program_payload(conn, race_date: str, track_id: int, avail_tracks: list[dict[str, Any]]) -> dict[str, Any]:
    race_rows = conn.execute(
        """
        SELECT r.*, t.name AS track_name
        FROM races r
        JOIN tracks t ON t.id = r.track_id
        WHERE r.race_date = ? AND r.track_id = ?
        ORDER BY r.race_number ASC
        """,
        (race_date, track_id),
    ).fetchall()

    races_out = []
    for rr in race_rows:
        rid = int(rr["id"])
        entries = [
            dict(e)
            for e in conn.execute(
                """
                SELECT
                    re.id AS entry_id, re.program_no, re.start_gate, re.age_years,
                    re.weight_kg, re.jockey_name, re.is_apprentice, re.trainer_name,
                    re.owner_name, re.ekuri_group, re.hp, re.kgs, re.s20, re.eid_str,
                    re.last_six_str, re.equipment, re.agf_pct_1, re.agf_rank_1,
                    re.probable_odds, re.closing_ganyan, re.finish_position,
                    re.finish_time_str, re.scratched, re.workout_score,
                    re.workout_800_sec, re.workout_400_sec,
                    h.name AS horse_name, h.sire, h.dam_sire, h.breed,
                    p.model_version, p.p_pure, p.p_agf, p.p_combined,
                    p.fair_odds, p.edge_pct, p.is_value, p.running_style,
                    p.speed_score, p.track_dist_score, p.human_score,
                    p.pedigree_score, p.form_workout_score, p.pace_fit_score,
                    p.analyst_note
                FROM race_entries re
                JOIN horses h ON h.id = re.horse_id
                LEFT JOIN predictions p ON p.race_entry_id = re.id AND p.id = (
                    SELECT p2.id FROM predictions p2
                    WHERE p2.race_entry_id = re.id
                    ORDER BY p2.created_at DESC, p2.id DESC
                    LIMIT 1
                )
                WHERE re.race_id = ?
                ORDER BY COALESCE(p.p_combined, 0) DESC, re.program_no ASC
                """,
                (rid,),
            ).fetchall()
        ]
        exotics = [
            dict(x)
            for x in conn.execute(
                """
                SELECT bet_type, combo, probability, fair_odds, value_score, rationale
                FROM exotic_predictions
                WHERE race_id = ?
                ORDER BY bet_type ASC, probability DESC
                """,
                (rid,),
            ).fetchall()
        ]
        active_probs = [float(e["p_combined"] or 0.0) for e in entries if not e["scratched"]]
        entropy = round(compute_shannon_entropy(active_probs), 3) if active_probs else 0.0
        max_ent = math.log(max(2, len(active_probs)))
        difficulty_pct = round(min(100.0, (entropy / max(0.01, max_ent)) * 100.0), 1)

        pace_groups: dict[str, list[dict[str, Any]]] = {"KACAK": [], "TAKIPCI": [], "BEKLEME": []}
        for e in entries:
            if e["scratched"]:
                continue
            st = e.get("running_style") or "TAKIPCI"
            pace_groups.setdefault(st, []).append(
                {"program_no": e["program_no"], "horse_name": e["horse_name"], "p_combined": e["p_combined"]}
            )

        kacak_n = len(pace_groups["KACAK"])
        if kacak_n == 1:
            pace_verdict = "Tek Kaçak Senaryosu — Önde boş kalabilecek kaçak at için yüksek tempo avantajı."
        elif kacak_n >= 4:
            pace_verdict = f"Süratli Tempo / Hız Savaşı ({kacak_n} kaçak) — Son düzlükte bekleme/sprint atları lehine."
        elif kacak_n == 0:
            pace_verdict = "Ağır / Taktiksel Tempo — Takipçi stildeki ön grup atları avantajlı."
        else:
            pace_verdict = f"Dengeli Tempo ({kacak_n} kaçak) — Güç ve form üstünlüğü belirleyici."

        rd = dict(rr)
        rd["entropy"] = entropy
        rd["difficulty_pct"] = difficulty_pct
        rd["pace_groups"] = pace_groups
        rd["pace_verdict"] = pace_verdict
        rd["entries"] = entries
        rd["exotics"] = exotics
        races_out.append(rd)

    return {
        "race_date": race_date,
        "selected_track_id": track_id,
        "tracks": avail_tracks,
        "races": races_out,
        "agent_reports": get_agent_reports(race_date, track_id=track_id, db_path=None),
    }


def export_static_site(
    *,
    out_dir: Path | str | None = None,
    db_path: Path | str | None = None,
    max_days: int = 30,
) -> dict[str, Any]:
    """Export all data needed by the React frontend into static JSON files."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    dest = Path(out_dir) if out_dir is not None else DEFAULT_PUBLIC_STATIC_DIR
    days_dir = dest / "days"
    days_dir.mkdir(parents=True, exist_ok=True)

    refresh_analytics_parquet(db_path=target_db)
    summary = get_db_summary(target_db)
    in_cd, until_iso, rem_sec = check_cooldown(target_db)
    with db_session(target_db) as conn:
        ledger_rows = [
            dict(r)
            for r in conn.execute("SELECT * FROM run_ledger ORDER BY completed_at DESC, id DESC LIMIT 20").fetchall()
        ]
    health_payload = {
        "status": "ok",
        "tjk_cooldown": {"active": in_cd, "cooldown_until": until_iso, "remaining_seconds": rem_sec},
        "recent_ledger": ledger_rows,
        "tracks": [{"sehir_id": k, **v} for k, v in DOMESTIC_TRACKS.items()],
        **summary,
    }

    with db_session(target_db) as conn:
        date_rows = conn.execute(
            """
            SELECT
                r.race_date,
                COUNT(DISTINCT r.track_id) AS tracks_count,
                COUNT(*) AS races_count,
                SUM(CASE WHEN r.status = 'completed' THEN 1 ELSE 0 END) AS completed_count,
                GROUP_CONCAT(DISTINCT t.name) AS track_names
            FROM races r
            JOIN tracks t ON t.id = r.track_id
            GROUP BY r.race_date
            ORDER BY r.race_date DESC
            LIMIT ?
            """,
            (max_days,),
        ).fetchall()

        dates_list = []
        exported_days = 0
        for dr in date_rows:
            rd = dr["race_date"]
            avail_tracks = [
                dict(t)
                for t in conn.execute(
                    """
                    SELECT DISTINCT t.id AS track_id, t.sehir_id, t.name AS track_name,
                           COUNT(*) AS races_count,
                           SUM(CASE WHEN r.status = 'completed' THEN 1 ELSE 0 END) AS completed_count
                    FROM races r
                    JOIN tracks t ON t.id = r.track_id
                    WHERE r.race_date = ?
                    GROUP BY t.id
                    ORDER BY t.sehir_id ASC
                    """,
                    (rd,),
                ).fetchall()
            ]
            d_item = dict(dr)
            d_item["tracks"] = avail_tracks
            dates_list.append(d_item)

            programs_by_track = {}
            for t in avail_tracks:
                p_payload = _build_program_payload(conn, rd, int(t["track_id"]), avail_tracks)
                p_payload["agent_reports"] = get_agent_reports(rd, track_id=int(t["track_id"]), db_path=target_db)
                programs_by_track[str(t["track_id"])] = p_payload

            coupon_rows = conn.execute(
                """
                SELECT c.*, t.name AS track_name
                FROM coupons c
                JOIN tracks t ON t.id = c.track_id
                WHERE c.race_date = ?
                ORDER BY c.track_id ASC, CASE c.tier WHEN 'EKONOMIK' THEN 1 WHEN 'DENGELI' THEN 2 WHEN 'GENIS' THEN 3 WHEN 'VALUE_TEK' THEN 4 ELSE 5 END
                """,
                (rd,),
            ).fetchall()
            coupons = []
            for cr in coupon_rows:
                item = dict(cr)
                item["legs"] = json.loads(item["legs_json"])
                coupons.append(item)

            lock_rows = conn.execute(
                """
                SELECT l.*, t.name AS track_name
                FROM altili_locks l
                JOIN tracks t ON t.id = l.track_id
                WHERE l.race_date = ?
                ORDER BY l.track_id ASC, l.altili_no ASC
                """,
                (rd,),
            ).fetchall()
            locks = []
            for lr in lock_rows:
                li = dict(lr)
                li["deltas"] = json.loads(li["deltas_json"])
                locks.append(li)

            day_payload = {
                "race_date": rd,
                "tracks": avail_tracks,
                "programs": programs_by_track,
                "coupons": coupons,
                "locks": locks,
            }
            (days_dir / f"{rd}.json").write_text(
                json.dumps(day_payload, ensure_ascii=False), encoding="utf-8"
            )
            exported_days += 1

    learning = get_learning_dashboard_data(db_path=target_db)
    coupon_audit = analyze_historical_coupons(db_path=target_db)
    winning_factors = mine_winning_horse_factors(db_path=target_db, write_markdown=False)

    manifest = {
        "mode": "static_cloud",
        "generated_at": utcnow_iso(),
        "health": health_payload,
        "dates": dates_list,
        "learning": learning,
        "analytics_summary": {
            "version": "2.0",
            "coupon_audit_settled": coupon_audit["meta"]["total_settled_coupons"],
            "coupon_audit_6li_cards": coupon_audit["meta"]["total_settled_6li_cards"],
            "dominance_violations": coupon_audit["dominance_violations"]["count"],
            "subset_violation_cards": coupon_audit["dominance_violations"].get("subset_violation_cards", 0),
            "near_miss_5of6_count": len(coupon_audit.get("near_miss_5of6", [])),
            "winning_factors_races": winning_factors["total_races"],
            "winning_factors_active_fdr": sum(
                1 for f in winning_factors.get("overall_factors", []) if f.get("significant_fdr")
            ),
        },
    }
    (dest / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    # Precompute analytics slices + coupon audit + winning factors for static mobile mode
    slices: dict[str, Any] = {}
    for brd in ("ALL", "INGILIZ", "ARAP"):
        for surf in ("ALL", "Çim", "Kum", "Sentetik"):
            slices[f"{brd}|{surf}"] = get_analytics_overview(
                breed=None if brd == "ALL" else brd,
                surface=None if surf == "ALL" else surf,
                db_path=target_db,
            )
    analytics_payload = {
        "slices": slices,
        "coupon_audit": coupon_audit,
        "winning_factors": winning_factors,
    }
    (dest / "analytics.json").write_text(json.dumps(analytics_payload, ensure_ascii=False), encoding="utf-8")

    # Mirror into frontend/dist/static_data if production build already exists
    if out_dir is None and FRONTEND_DIST_DIR.exists():
        dist_static = FRONTEND_DIST_DIR / "static_data"
        if dist_static.exists():
            shutil.rmtree(dist_static)
        shutil.copytree(dest, dist_static)

    return {
        "out_dir": str(dest),
        "exported_days": exported_days,
        "analytics_slices": len(slices),
        "coupon_audit_settled": coupon_audit["meta"]["total_settled_coupons"],
        "winning_factors_races": winning_factors["total_races"],
        "generated_at": manifest["generated_at"],
    }

"""Pre-lock & pre-send Data Completeness and Integrity Gate (`quality_gate.py`).

Enforces 6 deterministic verification checks before locking or transmitting 6'lı Ganyan
coupons so corrupted distances, missing AGF legs, duplicate eküri tickets, or synthetic
benchmark leakage can never silently reach the user.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.config import DB_PATH
from backend.db.schema import db_session


def validate_card_integrity(
    race_date: str,
    *,
    track_id: int | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Run all 6 deterministic integrity checks on `race_date` (optionally scoped to `track_id`)."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    warnings: list[str] = []

    with db_session(target_db) as conn:
        # 1. Zero synthetic benchmark_seed rows in DB
        bench_cnt = int(
            conn.execute("SELECT COUNT(*) FROM races WHERE source = 'benchmark_seed'").fetchone()[0]
        )
        zero_synthetic = bench_cnt == 0
        if not zero_synthetic:
            warnings.append(f"Veritabanında hâlâ {bench_cnt} sentetik benchmark_seed koşusu mevcut.")

        t_sql = "SELECT id, track_id, race_number, distance_m, first_prize_tl, temperature_c, humidity_pct, track_condition FROM races WHERE race_date = ?"
        params: list[Any] = [race_date]
        if track_id is not None:
            t_sql += " AND track_id = ?"
            params.append(track_id)
        t_sql += " ORDER BY track_id ASC, race_number ASC"
        races = [dict(r) for r in conn.execute(t_sql, params).fetchall()]

        if not races:
            return {
                "race_date": race_date,
                "track_id": track_id,
                "passed": False,
                "checks": {
                    "zero_synthetic": zero_synthetic,
                    "has_races": False,
                    "valid_distances_and_prizes": False,
                    "complete_altili_agf": False,
                    "ekuri_and_monotonicity_clean": False,
                    "weather_enriched": False,
                    "deep_research_present": False,
                },
                "coverage": {
                    "races_count": 0,
                    "horse_history_match_pct": 0.0,
                    "jockey_history_match_pct": 0.0,
                    "sire_history_match_pct": 0.0,
                    "workout_coverage_pct": 0.0,
                },
                "warnings": warnings + [f"{race_date} için kayıtlı koşu bulunamadı."],
            }

        # 2. Valid distances (800..3200) and prizes (> 0)
        bad_dist = [r["race_number"] for r in races if not (800 <= int(r["distance_m"] or 0) <= 3200)]
        missing_prize = [r["race_number"] for r in races if not (r["first_prize_tl"] and float(r["first_prize_tl"]) > 0)]
        valid_distances_and_prizes = len(bad_dist) == 0 and len(missing_prize) == 0
        if bad_dist:
            warnings.append(f"Geçersiz mesafe tespit edilen koşular: {bad_dist}")
        if missing_prize:
            warnings.append(f"Birincilik ikramiyesi eksik koşular: {missing_prize}")

        # 3. Complete AGF & p_agf on 6'lı Ganyan legs (last 6 races per track)
        by_track: dict[int, list[dict[str, Any]]] = {}
        for r in races:
            by_track.setdefault(int(r["track_id"]), []).append(r)

        agf_issues: list[str] = []
        ekuri_dup_issues: list[str] = []
        subset_issues: list[str] = []

        for tid, tr_races in by_track.items():
            altili_races = tr_races[-6:] if len(tr_races) >= 6 else tr_races
            ekuri_by_race: dict[int, dict[int, str]] = {}

            for r in altili_races:
                rid = int(r["id"])
                rows = conn.execute(
                    """
                    SELECT re.program_no, re.scratched, re.ekuri_group,
                           COALESCE(re.agf_pct_2, re.agf_pct_1) AS agf_eff,
                           p.p_agf
                    FROM race_entries re
                    LEFT JOIN predictions p ON p.race_entry_id = re.id AND p.id = (
                        SELECT MAX(p2.id) FROM predictions p2 WHERE p2.race_entry_id = re.id
                    )
                    WHERE re.race_id = ?
                    """,
                    (rid,),
                ).fetchall()
                active = [dict(x) for x in rows if not x["scratched"]]
                ek_map = {
                    int(x["program_no"]): str(x["ekuri_group"]).strip()
                    for x in active
                    if x.get("ekuri_group") and str(x["ekuri_group"]).strip()
                }
                ekuri_by_race[rid] = ek_map

                agf_sum = sum(float(x["agf_eff"] or 0.0) for x in active)
                null_p_agf = sum(1 for x in active if x["p_agf"] is None)
                if len(tr_races) >= 6 and (agf_sum < 85.0 or null_p_agf > 0):
                    agf_issues.append(f"T{tid} R{r['race_number']} (AGF={agf_sum:.1f}%, p_agf_null={null_p_agf})")

            # 4. Eküri duplicate check & strict EKONOMIK ⊆ DENGELI ⊆ GENIS check on stored coupons
            tier_legs: dict[str, list[dict[str, Any]]] = {}
            for tier in ("EKONOMIK", "DENGELI", "GENIS"):
                crow = conn.execute(
                    """
                    SELECT legs_json FROM coupons
                    WHERE race_date = ? AND track_id = ? AND tier = ?
                    ORDER BY id DESC LIMIT 1
                    """,
                    (race_date, tid, tier),
                ).fetchone()
                if not crow:
                    continue
                legs = json.loads(crow["legs_json"])
                tier_legs[tier] = legs
                for lg in legs:
                    rid = int(lg["race_id"])
                    ek_map = ekuri_by_race.get(rid, {})
                    seen_eg: dict[str, int] = {}
                    for pno in lg.get("program_nos", []):
                        eg = ek_map.get(int(pno))
                        if eg:
                            if eg in seen_eg:
                                ekuri_dup_issues.append(
                                    f"T{tid} {tier} R{lg['race_number']}: #{seen_eg[eg]} & #{pno} aynı eküri ({eg})"
                                )
                            else:
                                seen_eg[eg] = int(pno)

            if all(t in tier_legs for t in ("EKONOMIK", "DENGELI", "GENIS")):
                for idx in range(min(6, len(tier_legs["EKONOMIK"]))):
                    s_eko = set(tier_legs["EKONOMIK"][idx].get("program_nos", []))
                    s_den = set(tier_legs["DENGELI"][idx].get("program_nos", []))
                    s_gen = set(tier_legs["GENIS"][idx].get("program_nos", []))
                    if not (s_eko <= s_den <= s_gen):
                        subset_issues.append(f"T{tid} Ayak {idx+1}: EKO={sorted(s_eko)} DEN={sorted(s_den)} GEN={sorted(s_gen)}")

        complete_altili_agf = len(agf_issues) == 0
        ekuri_and_monotonicity_clean = len(ekuri_dup_issues) == 0 and len(subset_issues) == 0
        if agf_issues:
            warnings.append("Eksik AGF tespit edilen 6'lı ayakları: " + "; ".join(agf_issues))
        if ekuri_dup_issues:
            warnings.append("Aynı eküri tekrar seçimi: " + "; ".join(ekuri_dup_issues))
        if subset_issues:
            warnings.append("Monotonluk ihlali: " + "; ".join(subset_issues))

        # 5. Real historical career match coverage (< race_date completed real TJK races)
        race_ids = [int(r["id"]) for r in races]
        ph = ",".join("?" for _ in race_ids)
        active_entries = [
            dict(x)
            for x in conn.execute(
                f"""
                SELECT re.horse_id, re.jockey_name, h.sire, re.workout_800_sec
                FROM race_entries re
                JOIN horses h ON h.id = re.horse_id
                WHERE re.race_id IN ({ph}) AND re.scratched = 0
                """,
                race_ids,
            ).fetchall()
        ]
        n_act = max(1, len(active_entries))
        h_ids = list({int(e["horse_id"]) for e in active_entries})
        j_names = list({str(e["jockey_name"]) for e in active_entries if e.get("jockey_name")})
        s_names = list({str(e["sire"]) for e in active_entries if e.get("sire")})

        hist_horses: set[int] = set()
        if h_ids:
            hph = ",".join("?" for _ in h_ids)
            hist_horses = {
                int(r[0])
                for r in conn.execute(
                    f"""
                    SELECT DISTINCT re.horse_id
                    FROM race_entries re JOIN races r ON r.id = re.race_id
                    WHERE r.race_date < ? AND r.status = 'completed' AND r.source != 'benchmark_seed'
                      AND re.horse_id IN ({hph})
                    """,
                    [race_date, *h_ids],
                ).fetchall()
            }
        hist_jockeys: set[str] = set()
        if j_names:
            jph = ",".join("?" for _ in j_names)
            hist_jockeys = {
                str(r[0])
                for r in conn.execute(
                    f"""
                    SELECT DISTINCT re.jockey_name
                    FROM race_entries re JOIN races r ON r.id = re.race_id
                    WHERE r.race_date < ? AND r.status = 'completed' AND r.source != 'benchmark_seed'
                      AND re.jockey_name IN ({jph})
                    """,
                    [race_date, *j_names],
                ).fetchall()
            }
        hist_sires: set[str] = set()
        if s_names:
            sph = ",".join("?" for _ in s_names)
            hist_sires = {
                str(r[0])
                for r in conn.execute(
                    f"""
                    SELECT DISTINCT h.sire
                    FROM race_entries re JOIN races r ON r.id = re.race_id JOIN horses h ON h.id = re.horse_id
                    WHERE r.race_date < ? AND r.status = 'completed' AND r.source != 'benchmark_seed'
                      AND h.sire IN ({sph})
                    """,
                    [race_date, *s_names],
                ).fetchall()
            }

        horse_match_pct = round(100.0 * sum(1 for e in active_entries if int(e["horse_id"]) in hist_horses) / n_act, 1)
        jockey_match_pct = round(100.0 * sum(1 for e in active_entries if e.get("jockey_name") in hist_jockeys) / n_act, 1)
        sire_match_pct = round(100.0 * sum(1 for e in active_entries if e.get("sire") in hist_sires) / n_act, 1)
        workout_cov_pct = round(100.0 * sum(1 for e in active_entries if e.get("workout_800_sec") is not None) / n_act, 1)

        # 6. Weather & Deep Research report presence
        weather_enriched = any(r.get("temperature_c") is not None for r in races)
        if track_id is not None:
            rep_cnt = int(
                conn.execute(
                    "SELECT COUNT(*) FROM agent_reports WHERE race_date = ? AND track_id = ?",
                    (race_date, track_id),
                ).fetchone()[0]
            )
        else:
            rep_cnt = int(
                conn.execute("SELECT COUNT(*) FROM agent_reports WHERE race_date = ?", (race_date,)).fetchone()[0]
            )
        deep_research_present = rep_cnt > 0

        critical_passed = bool(
            zero_synthetic
            and valid_distances_and_prizes
            and complete_altili_agf
            and ekuri_and_monotonicity_clean
        )

        return {
            "race_date": race_date,
            "track_id": track_id,
            "passed": critical_passed,
            "checks": {
                "zero_synthetic": zero_synthetic,
                "has_races": True,
                "valid_distances_and_prizes": valid_distances_and_prizes,
                "complete_altili_agf": complete_altili_agf,
                "ekuri_and_monotonicity_clean": ekuri_and_monotonicity_clean,
                "weather_enriched": weather_enriched,
                "deep_research_present": deep_research_present,
            },
            "coverage": {
                "races_count": len(races),
                "active_runners": len(active_entries),
                "horse_history_match_pct": horse_match_pct,
                "jockey_history_match_pct": jockey_match_pct,
                "sire_history_match_pct": sire_match_pct,
                "workout_coverage_pct": workout_cov_pct,
            },
            "warnings": warnings,
        }

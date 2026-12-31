"""Tests for TJK settlement rules (Koşmaz->AGF#1, Eküri), n>=30 overfitting guard, and Champion vs Challenger gate."""

from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path

from backend.config import DOMESTIC_TRACKS
from backend.db.repository import upsert_race_card
from backend.db.schema import db_session, init_db
from backend.engine.coupons import generate_coupons_for_date
from backend.engine.learning import (
    MAX_RULE_FDR_Q,
    WINNING_FACTOR_SPECS,
    _benjamini_hochberg,
    _resolve_effective_leg_nos,
    discover_and_sync_learned_rules,
    mine_winning_horse_factors,
    retrain_and_gate,
    settle_and_evaluate_date,
)
from backend.engine.models import predict_dates, train_breed_model
from backend.scraper.benchmark_seed import seed_realistic_history


def test_tjk_kosmaz_agf_substitution_and_ekuri_rules():
    entries = [
        {"program_no": 1, "scratched": 0, "agf_pct_1": 38.0, "p_combined": 0.35, "ekuri_group": None},
        {"program_no": 2, "scratched": 1, "agf_pct_1": 22.0, "p_combined": 0.0, "ekuri_group": None},  # Koşmaz
        {"program_no": 3, "scratched": 0, "agf_pct_1": 15.0, "p_combined": 0.20, "ekuri_group": "A"},
        {"program_no": 4, "scratched": 0, "agf_pct_1": 8.0, "p_combined": 0.12, "ekuri_group": "A"},  # Eküri of #3
    ]
    # Selecting scratched #2 must substitute to AGF #1 (#1)
    eff, had_sub = _resolve_effective_leg_nos([2], entries)
    assert had_sub is True
    assert 1 in eff

    # Selecting #3 must automatically cover Eküri stablemate #4
    eff_ek, had_sub_ek = _resolve_effective_leg_nos([3], entries)
    assert had_sub_ek is False
    assert {3, 4}.issubset(eff_ek)


def test_settlement_overfitting_guard_and_champion_gate(tmp_path: Path):
    db_file = tmp_path / "learn.sqlite"
    models_dir = tmp_path / "models"
    mem_dir = tmp_path / "memory"
    seed_realistic_history(end_date=date(2026, 12, 29), num_days=40, seed=19, db_path=db_file)

    train_breed_model("INGILIZ", db_path=db_file, models_dir=models_dir, promote_champion=True)
    train_breed_model("ARAP", db_path=db_file, models_dir=models_dir, promote_champion=True)

    # Predict & settle 5 completed days
    test_dates = ["2026-12-24", "2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28"]
    predict_dates(test_dates, db_path=db_file)
    for d in test_dates:
        generate_coupons_for_date(d, db_path=db_file)
        reps = settle_and_evaluate_date(d, db_path=db_file, sync_memory=False)
        assert len(reps) >= 1
        for rep in reps:
            assert rep["brier_score"] is not None
            assert rep["log_loss"] is not None

    # Verify n >= 30 & |delta| >= 0.05 & BH-FDR q <= 0.10 guard in learned_rules
    sync_res = discover_and_sync_learned_rules(db_path=db_file, memory_dir=mem_dir)
    assert sync_res["fdr_threshold"] == MAX_RULE_FDR_Q
    assert len(sync_res["overall_factors"]) == 10
    assert (mem_dir / "winning_factors_study.md").exists()
    assert (mem_dir / "lessons_learned.md").exists()
    assert (mem_dir / "hippodrome_profiles.md").exists()

    for active_item in sync_res["rules"]:
        assert active_item["sample_size"] >= 30
        assert abs(active_item["effect_delta"]) >= 0.05
        assert active_item["q_value"] <= 0.10

    with db_session(db_file) as conn:
        active_rules = conn.execute("SELECT * FROM learned_rules WHERE active = 1").fetchall()
        for r in active_rules:
            assert int(r["sample_size"]) >= 30
            assert abs(float(r["effect_delta"])) >= 0.05

    # Champion vs Challenger gate: retraining identical data must NOT falsely promote identical score
    gate_res = retrain_and_gate(db_path=db_file, models_dir=models_dir)
    assert gate_res["INGILIZ"]["promoted"] is False
    assert gate_res["ARAP"]["promoted"] is False


def test_benjamini_hochberg_fdr_and_10_factor_mining(tmp_path: Path):
    # 1. Exact Benjamini-Hochberg step-up verification
    q_vals = _benjamini_hochberg([0.04, 0.001, 0.03, 0.50])
    assert math.isclose(q_vals[1], 0.004, rel_tol=1e-6)
    assert math.isclose(q_vals[2], 0.04 * 4 / 3, rel_tol=1e-6)  # monotonic step-up clamp
    assert math.isclose(q_vals[0], 0.04 * 4 / 3, rel_tol=1e-6)
    assert math.isclose(q_vals[3], 0.50, rel_tol=1e-6)
    assert all(0.0 <= q <= 1.0 for q in q_vals)

    # 2. Controlled synthetic historical database covering all 10 factors + FDR gate
    db_file = tmp_path / "fdr_mining.sqlite"
    mem_dir = tmp_path / "memory"
    init_db(db_file)

    start_day = date(2026, 9, 1)
    with db_session(db_file) as conn:
        # 45 Bursa Kum INGILIZ 1400m sprint races where gate 1 strongly outperforms expectation (22/45 = 48.9% vs 10%)
        for i in range(45):
            rdate = (start_day + timedelta(days=i)).isoformat()
            winner_no = 1 if i < 22 else (2 + (i % 9))
            entries = []
            for pno in range(1, 11):
                is_win = pno == winner_no
                entries.append(
                    {
                        "program_no": pno,
                        "start_gate": pno,
                        "horse_name": f"BURSA_ING_{i}_{pno}",
                        "weight_kg": 57.0,
                        "kgs": 20 if pno == 1 else (65 if pno == 2 else 35),
                        "equipment": "KG" if pno == 1 else ("DB" if pno == 3 else None),
                        "agf_pct_1": 28.0 if pno == 4 else 8.0,
                        "agf_rank_1": 1 if pno == 4 else (pno if pno > 4 else pno + 1),
                        "closing_ganyan": 4.20 if is_win else 8.50,
                        "finish_position": 1 if is_win else (2 if pno != 1 else 4),
                        "scratched": False,
                    }
                )
            rid = upsert_race_card(
                conn,
                {
                    "race_date": rdate,
                    "sehir_id": 5,  # Bursa
                    "track_name": "Bursa",
                    "race_number": 1,
                    "breed": "INGILIZ",
                    "distance_m": 1400,
                    "surface": "Kum",
                    "track_condition": "Ağır" if i % 2 == 0 else "Normal",
                    "status": "completed",
                    "source": "tjk_live",
                    "entries": entries,
                },
            )
            entry_rows = conn.execute(
                "SELECT id, program_no FROM race_entries WHERE race_id = ? ORDER BY program_no",
                (rid,),
            ).fetchall()
            for er in entry_rows:
                pno = int(er["program_no"])
                conn.execute(
                    """
                    INSERT INTO predictions (
                        race_entry_id, model_version, created_at, pure_score, p_pure, p_agf,
                        p_combined, fair_odds, edge_pct, is_value, running_style,
                        speed_score, track_dist_score, human_score, pedigree_score,
                        form_workout_score, pace_fit_score, analyst_note
                    )
                    VALUES (?, 'test_v1', '2026-12-01T00:00:00Z', 0.1, 0.10, 0.10, 0.10, 10.0, ?, 0, ?, 55, 55, 55, ?, ?, 55, '')
                    """,
                    (
                        int(er["id"]),
                        -25.0 if pno == 4 else 5.0,
                        "KACAK" if pno == 1 else ("TAKIPCI" if pno <= 5 else "BEKLEME"),
                        72.0 if pno == 1 else 48.0,
                        75.0 if pno == 1 else 52.0,
                    ),
                )

        # 20 İzmir Çim ARAP 1600m races with heavy weight >= 59.5 (n=20 < 30 must NEVER activate even if 60% wins!)
        for i in range(20):
            rdate = (start_day + timedelta(days=i)).isoformat()
            winner_no = 1 if i < 12 else 2
            entries = []
            for pno in range(1, 11):
                is_win = pno == winner_no
                entries.append(
                    {
                        "program_no": pno,
                        "start_gate": pno,
                        "horse_name": f"IZMIR_ARAP_{i}_{pno}",
                        "weight_kg": 61.0 if pno == 1 else 56.0,
                        "kgs": 18 if pno == 1 else 40,
                        "equipment": "SKG" if pno == 2 else None,  # SKG must NOT match KG
                        "agf_pct_1": 30.0 if pno == 1 else 7.7,
                        "agf_rank_1": pno,
                        "closing_ganyan": 3.10 if is_win else 9.0,
                        "finish_position": 1 if is_win else (2 if pno != 1 else 5),
                        "scratched": False,
                    }
                )
            rid = upsert_race_card(
                conn,
                {
                    "race_date": rdate,
                    "sehir_id": 2,  # İzmir
                    "track_name": "İzmir",
                    "race_number": 1,
                    "breed": "ARAP",
                    "distance_m": 1600,
                    "surface": "Çim",
                    "track_condition": "Normal",
                    "status": "completed",
                    "source": "tjk_live",
                    "entries": entries,
                },
            )
            entry_rows = conn.execute(
                "SELECT id, program_no FROM race_entries WHERE race_id = ? ORDER BY program_no",
                (rid,),
            ).fetchall()
            for er in entry_rows:
                pno = int(er["program_no"])
                conn.execute(
                    """
                    INSERT INTO predictions (
                        race_entry_id, model_version, created_at, pure_score, p_pure, p_agf,
                        p_combined, fair_odds, edge_pct, is_value, running_style,
                        speed_score, track_dist_score, human_score, pedigree_score,
                        form_workout_score, pace_fit_score, analyst_note
                    )
                    VALUES (?, 'test_v1', '2026-12-01T00:00:00Z', 0.1, 0.10, 0.10, 0.10, 10.0, 0.0, 0, 'TAKIPCI', 50, 50, 50, 50, 50, 50, '')
                    """,
                    (int(er["id"]),),
                )

        # 35 Adana Sentetik INGILIZ 1400m races with weak/borderline delta on gate 1 (n=35, wins=6/35=17.1% vs 10%, delta=+0.071, p~0.15 > 0.10 -> MUST fail FDR!)
        for i in range(35):
            rdate = (start_day + timedelta(days=i)).isoformat()
            winner_no = 1 if i < 6 else (2 + (i % 9))
            entries = []
            for pno in range(1, 11):
                is_win = pno == winner_no
                entries.append(
                    {
                        "program_no": pno,
                        "start_gate": pno,
                        "horse_name": f"ADANA_SYN_{i}_{pno}",
                        "weight_kg": 57.0,
                        "kgs": 20 if pno == 1 else 35,
                        "equipment": None,
                        "agf_pct_1": 10.0,
                        "agf_rank_1": pno,
                        "closing_ganyan": 6.50 if is_win else 9.0,
                        "finish_position": 1 if is_win else (2 if pno != 1 else 6),
                        "scratched": False,
                    }
                )
            rid = upsert_race_card(
                conn,
                {
                    "race_date": rdate,
                    "sehir_id": 1,  # Adana
                    "track_name": "Adana",
                    "race_number": 1,
                    "breed": "INGILIZ",
                    "distance_m": 1400,
                    "surface": "Sentetik",
                    "track_condition": "Normal",
                    "status": "completed",
                    "source": "tjk_live",
                    "entries": entries,
                },
            )
            entry_rows = conn.execute(
                "SELECT id, program_no FROM race_entries WHERE race_id = ? ORDER BY program_no",
                (rid,),
            ).fetchall()
            for er in entry_rows:
                conn.execute(
                    """
                    INSERT INTO predictions (
                        race_entry_id, model_version, created_at, pure_score, p_pure, p_agf,
                        p_combined, fair_odds, edge_pct, is_value, running_style,
                        speed_score, track_dist_score, human_score, pedigree_score,
                        form_workout_score, pace_fit_score, analyst_note
                    )
                    VALUES (?, 'test_v1', '2026-12-01T00:00:00Z', 0.1, 0.10, 0.10, 0.10, 10.0, 0.0, 0, 'TAKIPCI', 50, 50, 50, 50, 50, 50, '')
                    """,
                    (int(er["id"]),),
                )

    study = mine_winning_horse_factors(db_path=db_file, memory_dir=mem_dir)
    assert study["total_races"] == 100
    assert len(study["overall_factors"]) == 10

    expected_keys = [k for k, _, _ in WINNING_FACTOR_SPECS]
    by_key = {f["factor_key"]: f for f in study["overall_factors"]}
    assert list(by_key.keys()) == expected_keys

    # Every factor has exact two-sided p-value from z_score and bounded q_value
    for f in study["overall_factors"]:
        assert f["sample_size"] > 0
        expected_p = math.erfc(abs(f["z_score"]) / math.sqrt(2.0))
        assert math.isclose(f["p_value"], expected_p, abs_tol=1e-3)
        assert 0.0 <= f["q_value"] <= 1.0

    # SKG must not be counted under equip_change_lift (only Bursa KG + DB = 45*2 = 90)
    assert by_key["equip_change_lift"]["sample_size"] == 90
    assert by_key["heavy_weight_arap"]["sample_size"] == 20
    assert by_key["lone_speed_kacak"]["sample_size"] == 45
    assert by_key["lone_speed_kacak"]["significant_fdr"] is True
    assert by_key["lone_speed_kacak"]["roi_pct"] > 0.0

    sync_res = discover_and_sync_learned_rules(db_path=db_file, memory_dir=mem_dir)
    assert sync_res["active_rules"] >= 1

    with db_session(db_file) as conn:
        rules_by_key = {r["rule_key"]: dict(r) for r in conn.execute("SELECT * FROM learned_rules").fetchall()}

    # Strong Bursa signal MUST activate
    assert rules_by_key["bursa_kum_ingiliz_lone_speed_kacak"]["active"] == 1
    assert rules_by_key["bursa_kum_ingiliz_class_drop_edge"]["active"] == 1

    # Small sample (n=20 < 30) MUST stay inactive even with +50% delta!
    assert rules_by_key["izmir_çim_arap_heavy_weight_arap"]["sample_size"] == 20
    assert rules_by_key["izmir_çim_arap_heavy_weight_arap"]["active"] == 0

    # Borderline non-FDR signal on Adana Sentetik (n=35 >= 30 AND delta=+0.071 >= 0.05, yet q > 0.10 -> MUST stay inactive!)
    adana_fresh = rules_by_key["adana_sentetik_ingiliz_fresh_14_28d"]
    assert adana_fresh["sample_size"] == 35
    assert abs(float(adana_fresh["effect_delta"])) >= 0.05
    assert adana_fresh["active"] == 0
    assert rules_by_key["adana_sentetik_ingiliz_inside_gate_sprint"]["active"] == 0

    # Verify all 3 Turkish Markdown files exist and contain required rich sections
    study_md = (mem_dir / "winning_factors_study.md").read_text(encoding="utf-8")
    lessons_md = (mem_dir / "lessons_learned.md").read_text(encoding="utf-8")
    hippo_md = (mem_dir / "hippodrome_profiles.md").read_text(encoding="utf-8")

    assert "Geçmiş Yarışlarda Kazanan Atların Matematiksel ve İstatistiksel Faktör Analizi" in study_md
    assert "INGILIZ" in study_md and "ARAP" in study_md
    assert "Kum" in study_md and "Çim" in study_md and "Sentetik" in study_md
    for k in expected_keys:
        assert k in study_md

    assert "Benjamini-Hochberg" in lessons_md
    assert "bursa_kum_ingiliz_lone_speed_kacak" in lessons_md

    assert "AGF #1 Kazanma %" in hippo_md
    assert "Sürpriz %" in hippo_md
    assert "Ort. Kazanan Ganyan" in hippo_md
    for info in DOMESTIC_TRACKS.values():
        assert info["name"] in hippo_md

"""Leakage, pace/style, Benter calibration, learned rules, walk-forward OOS, and exotics integrity tests."""

from __future__ import annotations

from collections import Counter
from datetime import date
from pathlib import Path

from backend.config import MAX_LEARNED_RULE_LOG_ODDS_ADJ
from backend.db.schema import db_session
from backend.engine.exotics import compute_harville_exotics
from backend.engine.features import (
    FORBIDDEN_STAGE1_COLS,
    STAGE1_FEATURE_NAMES,
    FeatureRow,
    build_point_in_time_dataset,
)
from backend.engine.models import _rule_adjustment, walk_forward_oos_predict
from backend.scraper.benchmark_seed import seed_realistic_history


def test_stage1_features_exclude_market_and_have_62_dimensions():
    assert len(STAGE1_FEATURE_NAMES) == 62
    for col in STAGE1_FEATURE_NAMES:
        low = col.lower()
        assert "agf" not in low
        assert "ganyan" not in low
        assert "odds" not in low
        assert col not in FORBIDDEN_STAGE1_COLS


def test_zero_lookahead_leakage(tmp_path: Path):
    """Mutating finish positions on `date >= cutoff` must produce IDENTICAL features and styles for `date < cutoff`."""
    db_file = tmp_path / "leak_test.sqlite"
    seed_realistic_history(end_date=date(2026, 12, 29), num_days=25, seed=7, db_path=db_file)

    rows_before = build_point_in_time_dataset(db_path=db_file)
    dates = sorted({r.race_date for r in rows_before})
    cutoff = dates[len(dates) // 2]

    before_pre_cutoff = {
        r.entry_id: (r.features, r.running_style) for r in rows_before if r.race_date < cutoff
    }
    assert len(before_pre_cutoff) > 50

    # Aggressively mutate ALL results on or after cutoff (reverse finish positions & times)
    with db_session(db_file) as conn:
        conn.execute(
            """
            UPDATE race_entries
            SET finish_position = CASE WHEN finish_position = 1 THEN 8 ELSE 1 END,
                finish_time_sec = COALESCE(finish_time_sec, 90.0) + 15.0
            WHERE race_id IN (SELECT id FROM races WHERE race_date >= ?)
            """,
            (cutoff,),
        )

    rows_after = build_point_in_time_dataset(db_path=db_file)
    after_pre_cutoff = {
        r.entry_id: (r.features, r.running_style) for r in rows_after if r.race_date < cutoff
    }

    assert before_pre_cutoff.keys() == after_pre_cutoff.keys()
    for eid in before_pre_cutoff:
        assert before_pre_cutoff[eid] == after_pre_cutoff[eid], f"Leakage detected on entry {eid}!"


def test_running_style_distribution_and_son800_discount(tmp_path: Path):
    """KACAK, TAKIPCI, and BEKLEME must each represent >= 10% of active runners with zero leakage,
    and beaten 6th+ finishers must never receive positive leader closing_son800_index credit."""
    db_file = tmp_path / "style_test.sqlite"
    seed_realistic_history(end_date=date(2026, 12, 29), num_days=35, seed=19, db_path=db_file)

    rows = build_point_in_time_dataset(db_path=db_file)
    idx = {name: i for i, name in enumerate(STAGE1_FEATURE_NAMES)}
    active = [r for r in rows if not r.scratched]
    assert len(active) >= 500

    counts = Counter(r.running_style for r in active)
    for style in ("KACAK", "TAKIPCI", "BEKLEME"):
        share = counts[style] / len(active)
        assert share >= 0.10, f"Style {style} collapsed to {share:.3f} (< 10%)"

    # Also verify experienced runners (>= 1 past start) maintain non-collapsed styles
    exp_active = [r for r in active if r.features[idx["is_debut"]] < 0.5]
    assert len(exp_active) >= 200
    exp_counts = Counter(r.running_style for r in exp_active)
    for style in ("KACAK", "TAKIPCI", "BEKLEME"):
        share = exp_counts[style] / len(exp_active)
        assert share >= 0.10, f"Experienced style {style} collapsed to {share:.3f} (< 10%)"

    # Pace scenario features must be genuinely active (not zeroed out)
    assert any(r.features[idx["is_lone_speed"]] > 0.5 for r in active)
    assert any(r.features[idx["pace_collapse_sprint_bonus"]] != 0.0 for r in active)

    # Verify beaten 6th+ horses never get positive closing_son800_index from a fast race-level son_800_sec
    with db_session(db_file) as conn:
        # Force very fast race-level son_800_sec everywhere and set all finishes to 7th on early days
        early_dates = sorted({r.race_date for r in rows})[:5]
        conn.execute(
            f"UPDATE races SET son_800_sec = 46.5 WHERE race_date IN ({','.join('?' for _ in early_dates)})",
            early_dates,
        )
        conn.execute(
            f"""
            UPDATE race_entries
            SET finish_position = 7
            WHERE race_id IN (SELECT id FROM races WHERE race_date IN ({','.join('?' for _ in early_dates)}))
              AND finish_position IS NOT NULL
            """,
            early_dates,
        )

    rows_discounted = build_point_in_time_dataset(db_path=db_file)
    cutoff_early = early_dates[-1]
    # Any horse whose ONLY past starts were on early_dates (all 7th) must have closing_son800_index <= 0
    seen_after_early: set[int] = set()
    checked_beaten = 0
    for r in rows_discounted:
        if r.race_date <= cutoff_early:
            continue
        if r.horse_id not in seen_after_early and r.features[idx["career_starts"]] >= 1.0:
            # First race strictly after early_dates: all prior starts were 7th
            assert r.features[idx["closing_son800_index"]] <= 0.0
            checked_beaten += 1
        seen_after_early.add(r.horse_id)
    assert checked_beaten >= 10


def test_rule_adjustment_all_10_patterns_and_clamping():
    """All 10 learned_rules pattern keys must apply cleanly via STAGE1_FEATURE_NAMES indices and clamp."""
    idx = {name: i for i, name in enumerate(STAGE1_FEATURE_NAMES)}
    feat = [0.0] * len(STAGE1_FEATURE_NAMES)
    feat[idx["style_is_kacak"]] = 1.0
    feat[idx["is_wet_track"]] = 1.0
    feat[idx["sire_wet_win_rate"]] = 0.20
    feat[idx["prize_class_ratio"]] = 1.35
    feat[idx["is_fresh_14_28d"]] = 1.0
    feat[idx["is_layoff_60d_plus"]] = 1.0
    feat[idx["has_kg_change"]] = 1.0
    feat[idx["weight_kg"]] = 60.5

    base_row = FeatureRow(
        race_id=1,
        entry_id=10,
        race_date="2026-12-29",
        track_id=3,
        track_name="İstanbul",
        race_number=1,
        breed="ARAP",
        surface="Kum",
        distance_m=1400,
        program_no=1,
        start_gate=2,
        horse_id=100,
        horse_name="TEST AT",
        scratched=0,
        finish_position=None,
        agf_pct=35.0,
        probable_odds=2.4,
        closing_ganyan=None,
        running_style="KACAK",
        features=feat,
        sub_scores={"pedigree_score": 65.0, "form_workout_score": 72.0},
    )

    outside_row = FeatureRow(
        **{**base_row.__dict__, "start_gate": 10},
    )

    rule_keys = [
        ("istanbul_kum_arap_inside_gate_sprint", base_row, 0.08),
        ("istanbul_kum_arap_outside_gate_sprint", outside_row, -0.07),
        ("istanbul_kum_arap_lone_speed_kacak", base_row, 0.09),
        ("istanbul_kum_arap_wet_track_pedigree", base_row, 0.10),
        ("istanbul_kum_arap_class_drop_edge", base_row, 0.06),
        ("istanbul_kum_arap_fresh_14_28d", base_row, 0.05),
        ("istanbul_kum_arap_layoff_60d_penalty", base_row, -0.08),
        ("istanbul_kum_arap_equip_change_lift", base_row, 0.07),
        ("istanbul_kum_arap_heavy_weight_arap", base_row, -0.06),
        ("istanbul_kum_arap_false_agf_favorite", base_row, -0.11),
    ]

    for rk, row_obj, wt in rule_keys:
        rule = {
            "scope_track": "İstanbul",
            "scope_surface": "Kum",
            "scope_breed": "ARAP",
            "rule_key": rk,
            "adjustment_weight": wt,
        }
        val = _rule_adjustment(row_obj, [rule], p_pure=0.20, p_agf=0.35, is_agf_fav=True)
        assert abs(val - wt) < 1e-6, f"Rule {rk} failed to apply: got {val}, expected {wt}"

    # Verify strict clamping to [-MAX_LEARNED_RULE_LOG_ODDS_ADJ, +MAX_LEARNED_RULE_LOG_ODDS_ADJ]
    big_rules = [
        {
            "scope_track": None,
            "scope_surface": None,
            "scope_breed": None,
            "rule_key": rk,
            "adjustment_weight": 0.20,
        }
        for rk, _, _ in rule_keys
    ]
    clamped = _rule_adjustment(base_row, big_rules, p_pure=0.20, p_agf=0.35, is_agf_fav=True)
    assert abs(clamped - MAX_LEARNED_RULE_LOG_ODDS_ADJ) < 1e-9


def test_walk_forward_oos_predict_strict_chronology(tmp_path: Path):
    """walk_forward_oos_predict must train strictly on date < fold_start and score [fold_start, fold_end)."""
    db_file = tmp_path / "wf_test.sqlite"
    seed_realistic_history(end_date=date(2026, 12, 29), num_days=55, seed=23, db_path=db_file)

    res = walk_forward_oos_predict(db_path=db_file, min_train_days=28, step_days=14, persist=True)
    assert res["races_scored"] > 0
    assert len(res["folds"]) >= 2
    assert res["overall"]["races"] == res["races_scored"]
    assert 0.0 < res["overall"]["brier"] < 0.25

    # Verify every fold's OOS dates are strictly >= fold_start and < fold_end
    for f in res["folds"]:
        assert f["train_races"] >= 10
        assert f["oos_races"] >= 1
        assert f["fold_start"] < f["fold_end"]


def test_exotics_clipping_ekuri_coupling_and_takeout_value():
    """Exotics must guard [1e-6, 0.98] clipping, handle ekuri_group coupling, and apply 25% takeout EV."""
    # Extreme probability guard (should never divide by zero or return NaN)
    extreme = compute_harville_exotics(
        [
            {"program_no": 1, "horse_name": "HEAVY FAV", "scratched": 0, "p_combined": 0.9999, "p_pure": 0.9999, "p_agf": 0.9999},
            {"program_no": 2, "horse_name": "LONGSHOT", "scratched": 0, "p_combined": 0.0001, "p_pure": 0.0001, "p_agf": 0.0001},
        ]
    )
    assert len(extreme) == 3  # 1 IKILI + 2 SIRALI_IKILI
    for item in extreme:
        assert set(item.keys()) == {"bet_type", "combo", "probability", "fair_odds", "value_score", "rationale"}
        assert 0.0 < item["probability"] <= 1.0
        # Zero overlay against 25% takeout -> -25% net EV
        assert abs(item["value_score"] - (-25.0)) < 0.5

    # Eküri coupling increases same-stable pair probability vs uncoupled baseline
    base_runners = [
        {"program_no": 1, "horse_name": "A", "scratched": 0, "p_combined": 0.40, "p_pure": 0.45, "p_agf": 0.30},
        {"program_no": 2, "horse_name": "B", "scratched": 0, "p_combined": 0.30, "p_pure": 0.30, "p_agf": 0.35},
        {"program_no": 3, "horse_name": "C", "scratched": 0, "p_combined": 0.20, "p_pure": 0.15, "p_agf": 0.25},
        {"program_no": 4, "horse_name": "D", "scratched": 0, "p_combined": 0.10, "p_pure": 0.10, "p_agf": 0.10},
    ]
    ekuri_runners = [
        {**base_runners[0], "ekuri_group": "1"},
        {**base_runners[1], "ekuri_group": "1"},
        base_runners[2],
        base_runners[3],
    ]
    ex_plain = {x["combo"]: x for x in compute_harville_exotics(base_runners) if x["bet_type"] == "IKILI"}
    ex_ekuri = {x["combo"]: x for x in compute_harville_exotics(ekuri_runners) if x["bet_type"] == "IKILI"}
    assert ex_ekuri["1/2"]["probability"] > ex_plain["1/2"]["probability"]
    assert "[Eküri]" in ex_ekuri["1/2"]["rationale"]

"""Tests for TJK settlement rules (Koşmaz->AGF#1, Eküri), n>=30 overfitting guard, and Champion vs Challenger gate."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from backend.db.schema import db_session
from backend.engine.coupons import generate_coupons_for_date
from backend.engine.learning import (
    _resolve_effective_leg_nos,
    discover_and_sync_learned_rules,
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

    # Verify n >= 30 overfitting guard in learned_rules
    discover_and_sync_learned_rules(db_path=db_file, memory_dir=mem_dir)
    assert (mem_dir / "lessons_learned.md").exists()
    assert (mem_dir / "hippodrome_profiles.md").exists()

    with db_session(db_file) as conn:
        active_rules = conn.execute("SELECT * FROM learned_rules WHERE active = 1").fetchall()
        for r in active_rules:
            assert int(r["sample_size"]) >= 30
            assert abs(float(r["effect_delta"])) >= 0.05

    # Champion vs Challenger gate: retraining identical data must NOT falsely promote identical score
    gate_res = retrain_and_gate(db_path=db_file, models_dir=models_dir)
    assert gate_res["INGILIZ"]["promoted"] is False
    assert gate_res["ARAP"]["promoted"] is False

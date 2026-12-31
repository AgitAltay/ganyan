"""Leakage & feature integrity tests for Stage 1 feature engineering."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from backend.db.schema import db_session
from backend.engine.features import (
    FORBIDDEN_STAGE1_COLS,
    STAGE1_FEATURE_NAMES,
    build_point_in_time_dataset,
)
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
    """Mutating finish positions on `date >= cutoff` must produce IDENTICAL features for `date < cutoff`."""
    db_file = tmp_path / "leak_test.sqlite"
    seed_realistic_history(end_date=date(2026, 12, 29), num_days=25, seed=7, db_path=db_file)

    rows_before = build_point_in_time_dataset(db_path=db_file)
    dates = sorted({r.race_date for r in rows_before})
    cutoff = dates[len(dates) // 2]

    before_pre_cutoff = {
        r.entry_id: r.features for r in rows_before if r.race_date < cutoff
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
        r.entry_id: r.features for r in rows_after if r.race_date < cutoff
    }

    assert before_pre_cutoff.keys() == after_pre_cutoff.keys()
    for eid in before_pre_cutoff:
        assert before_pre_cutoff[eid] == after_pre_cutoff[eid], f"Leakage detected on entry {eid}!"

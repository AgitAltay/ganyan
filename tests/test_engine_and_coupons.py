"""Tests for breed-separated LightGBM + Benter engine, Stern-Harville exotics, and 3-tier coupon optimizer."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from backend.db.schema import db_session
from backend.engine.coupons import generate_coupons_for_date
from backend.engine.exotics import compute_harville_exotics
from backend.engine.models import predict_dates, train_breed_model
from backend.scraper.benchmark_seed import seed_realistic_history


def test_breed_models_probabilities_exotics_and_coupon_budgets(tmp_path: Path):
    db_file = tmp_path / "engine.sqlite"
    models_dir = tmp_path / "models"
    seed_realistic_history(end_date=date(2026, 12, 29), num_days=45, seed=11, db_path=db_file)

    r_ing = train_breed_model("INGILIZ", db_path=db_file, models_dir=models_dir, promote_champion=True)
    r_arp = train_breed_model("ARAP", db_path=db_file, models_dir=models_dir, promote_champion=True)
    assert r_ing["promoted"] is True
    assert r_arp["promoted"] is True
    assert r_ing["breed"] == "INGILIZ"
    assert r_arp["breed"] == "ARAP"
    assert r_ing["version"] != r_arp["version"]

    pred_res = predict_dates(["2026-12-29"], db_path=db_file)
    assert pred_res["races_scored"] >= 12

    # Verify probabilities per race sum strictly to ~1.0 and scratched horses have 0.0
    with db_session(db_file) as conn:
        race_ids = [
            int(r["id"])
            for r in conn.execute("SELECT id FROM races WHERE race_date = '2026-12-29'").fetchall()
        ]
        for rid in race_ids:
            rows = conn.execute(
                """
                SELECT re.scratched, p.p_pure, p.p_combined
                FROM race_entries re
                JOIN predictions p ON p.race_entry_id = re.id
                WHERE re.race_id = ?
                """,
                (rid,),
            ).fetchall()
            active_sum_comb = sum(float(r["p_combined"]) for r in rows if not r["scratched"])
            active_sum_pure = sum(float(r["p_pure"]) for r in rows if not r["scratched"])
            assert abs(active_sum_comb - 1.0) < 1e-3
            assert abs(active_sum_pure - 1.0) < 1e-3
            for r in rows:
                if r["scratched"]:
                    assert float(r["p_combined"]) == 0.0

    # Verify Stern-Harville exotics
    ex = compute_harville_exotics(
        [
            {"program_no": 1, "horse_name": "A", "scratched": 0, "p_combined": 0.45, "p_pure": 0.50, "p_agf": 0.35},
            {"program_no": 2, "horse_name": "B", "scratched": 0, "p_combined": 0.35, "p_pure": 0.30, "p_agf": 0.40},
            {"program_no": 3, "horse_name": "C", "scratched": 0, "p_combined": 0.20, "p_pure": 0.20, "p_agf": 0.25},
        ]
    )
    ikili = [x for x in ex if x["bet_type"] == "IKILI"]
    sirali = [x for x in ex if x["bet_type"] == "SIRALI_IKILI"]
    assert len(ikili) >= 3 and len(sirali) >= 3
    assert ikili[0]["combo"] == "1/2"
    assert ikili[0]["probability"] > sirali[0]["probability"]

    # Verify 3-tier coupons strictly obey budget caps
    caps = {"EKONOMIK": 120.0, "DENGELI": 400.0, "GENIS": 1200.0}
    coupons = generate_coupons_for_date("2026-12-29", budgets=caps, unit_cost_tl=1.25, db_path=db_file)
    assert len(coupons) >= 6  # 2 tracks * 3 tiers
    for c in coupons:
        assert c["total_cost_tl"] <= caps[c["tier"]] + 1e-6
        assert 0.0 < c["hit_probability"] <= 1.0

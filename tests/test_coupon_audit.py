"""Tests for strict nested 3-tier 6'lı Ganyan allocation and Historical Coupon Retro-Analyzer."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from backend.db.repository import utcnow_iso
from backend.db.schema import db_session, init_db
from backend.engine.coupon_audit import analyze_historical_coupons, write_coupon_retrospective_md
from backend.engine.coupons import (
    compute_shannon_entropy,
    generate_coupons_for_date,
    optimize_nested_three_tiers,
)
from backend.engine.models import predict_dates, train_breed_model
from backend.scraper.benchmark_seed import seed_realistic_history


def _make_adversarial_six_legs() -> tuple[list[list[dict]], list[float]]:
    """Construct 6 legs where p_pure diverges sharply from p_combined and positive-edge bombs exist."""
    legs: list[list[dict]] = []

    # Leg 1: Clear low-entropy Banko candidate
    legs.append(
        [
            {"program_no": 1, "horse_name": "BANKO_A", "scratched": 0, "p_combined": 0.52, "p_pure": 0.50, "p_agf": 0.45, "edge_pct": 15.5},
            {"program_no": 2, "horse_name": "SECOND_A", "scratched": 0, "p_combined": 0.20, "p_pure": 0.22, "p_agf": 0.24, "edge_pct": -16.7},
            {"program_no": 3, "horse_name": "THIRD_A", "scratched": 0, "p_combined": 0.14, "p_pure": 0.15, "p_agf": 0.15, "edge_pct": -6.7},
            {"program_no": 4, "horse_name": "FOURTH_A", "scratched": 0, "p_combined": 0.08, "p_pure": 0.08, "p_agf": 0.10, "edge_pct": -20.0},
            {"program_no": 5, "horse_name": "FIFTH_A", "scratched": 0, "p_combined": 0.06, "p_pure": 0.05, "p_agf": 0.06, "edge_pct": 0.0},
        ]
    )

    # Leg 2: Moderate certainty second-best Banko
    legs.append(
        [
            {"program_no": 1, "horse_name": "FAV_B", "scratched": 0, "p_combined": 0.42, "p_pure": 0.36, "p_agf": 0.44, "edge_pct": -4.5},
            {"program_no": 2, "horse_name": "PURE_STAR_B", "scratched": 0, "p_combined": 0.22, "p_pure": 0.38, "p_agf": 0.18, "edge_pct": 22.2},
            {"program_no": 3, "horse_name": "MID_B", "scratched": 0, "p_combined": 0.16, "p_pure": 0.12, "p_agf": 0.19, "edge_pct": -15.8},
            {"program_no": 4, "horse_name": "BOMB_B", "scratched": 0, "p_combined": 0.11, "p_pure": 0.09, "p_agf": 0.08, "edge_pct": 37.5},
            {"program_no": 5, "horse_name": "OUT_B", "scratched": 0, "p_combined": 0.09, "p_pure": 0.05, "p_agf": 0.11, "edge_pct": -18.2},
        ]
    )

    # Legs 3..6: High-entropy / vulnerable-favorite legs with divergent p_pure & positive-edge value bombs
    for leg_idx in range(3, 7):
        legs.append(
            [
                {"program_no": 1, "horse_name": f"VULN_FAV_{leg_idx}", "scratched": 0, "p_combined": 0.22, "p_pure": 0.14, "p_agf": 0.32, "edge_pct": -31.2},
                {"program_no": 2, "horse_name": f"CONT2_{leg_idx}", "scratched": 0, "p_combined": 0.18, "p_pure": 0.16, "p_agf": 0.21, "edge_pct": -14.3},
                {"program_no": 3, "horse_name": f"CONT3_{leg_idx}", "scratched": 0, "p_combined": 0.14, "p_pure": 0.10, "p_agf": 0.18, "edge_pct": -22.2},
                {"program_no": 4, "horse_name": f"OVERBET4_{leg_idx}", "scratched": 0, "p_combined": 0.11, "p_pure": 0.08, "p_agf": 0.14, "edge_pct": -21.4},
                {"program_no": 5, "horse_name": f"VALUE_BOMB_{leg_idx}", "scratched": 0, "p_combined": 0.095, "p_pure": 0.19, "p_agf": 0.05, "edge_pct": 90.0},
                {"program_no": 6, "horse_name": f"OVERBET6_{leg_idx}", "scratched": 0, "p_combined": 0.09, "p_pure": 0.07, "p_agf": 0.11, "edge_pct": -18.2},
                {"program_no": 7, "horse_name": f"VALUE_BOMB2_{leg_idx}", "scratched": 0, "p_combined": 0.08, "p_pure": 0.14, "p_agf": 0.04, "edge_pct": 100.0},
                {"program_no": 8, "horse_name": f"LONGSHOT_{leg_idx}", "scratched": 0, "p_combined": 0.055, "p_pure": 0.07, "p_agf": 0.05, "edge_pct": 10.0},
                {"program_no": 9, "horse_name": f"TAIL_{leg_idx}", "scratched": 0, "p_combined": 0.03, "p_pure": 0.05, "p_agf": 0.03, "edge_pct": 0.0},
            ]
        )

    entropies = [compute_shannon_entropy([r["p_combined"] for r in lr]) for lr in legs]
    return legs, entropies


def test_strict_monotonic_subset_nesting_and_value_bomb_priority():
    legs, entropies = _make_adversarial_six_legs()
    budgets = {"EKONOMIK": 150.0, "DENGELI": 500.0, "GENIS": 1500.0}
    unit_cost = 1.25

    res = optimize_nested_three_tiers(legs, entropies, budgets=budgets, unit_cost_tl=unit_cost)
    eko_sel, eko_combos, eko_cost, eko_hit = res["EKONOMIK"]
    den_sel, den_combos, den_cost, den_hit = res["DENGELI"]
    gen_sel, gen_combos, gen_cost, gen_hit = res["GENIS"]

    # Budget caps obeyed strictly
    assert eko_cost <= budgets["EKONOMIK"] + 1e-6
    assert den_cost <= budgets["DENGELI"] + 1e-6
    assert gen_cost <= budgets["GENIS"] + 1e-6

    # Monotonicity of combos and hit probabilities
    assert eko_combos <= den_combos <= gen_combos
    assert eko_hit <= den_hit <= gen_hit

    # Strict subset nesting S_r(EKONOMIK) ⊆ S_r(DENGELI) ⊆ S_r(GENIS) for EVERY leg r=1..6
    for r in range(6):
        eko_nos = {int(x["program_no"]) for x in eko_sel[r]}
        den_nos = {int(x["program_no"]) for x in den_sel[r]}
        gen_nos = {int(x["program_no"]) for x in gen_sel[r]}
        assert eko_nos <= den_nos, f"Leg {r+1}: EKONOMIK {eko_nos} not subset of DENGELI {den_nos}"
        assert den_nos <= gen_nos, f"Leg {r+1}: DENGELI {den_nos} not subset of GENIS {gen_nos}"

    # EKONOMIK keeps 1-2 TEK legs; DENGELI keeps >= 1 TEK leg
    eko_teks = sum(1 for s in eko_sel if len(s) == 1)
    den_teks = sum(1 for s in den_sel if len(s) == 1)
    assert 1 <= eko_teks <= 2
    assert den_teks >= 1

    # GENIS should pull in positive-edge value bombs (program_no 5 / 7) in high-entropy legs 3..6
    value_bombs_in_genis = sum(
        1
        for r in range(2, 6)
        for x in gen_sel[r]
        if (x.get("edge_pct") or 0.0) >= 20.0
    )
    assert value_bombs_in_genis >= 4


def test_inverted_budget_caps_still_respect_nesting_and_caps():
    legs, entropies = _make_adversarial_six_legs()
    budgets = {"EKONOMIK": 300.0, "DENGELI": 150.0, "GENIS": 200.0}
    res = optimize_nested_three_tiers(legs, entropies, budgets=budgets, unit_cost_tl=1.25)

    for tier in ("EKONOMIK", "DENGELI", "GENIS"):
        assert res[tier][2] <= budgets[tier] + 1e-6

    for r in range(6):
        eko_nos = {int(x["program_no"]) for x in res["EKONOMIK"][0][r]}
        den_nos = {int(x["program_no"]) for x in res["DENGELI"][0][r]}
        gen_nos = {int(x["program_no"]) for x in res["GENIS"][0][r]}
        assert eko_nos <= den_nos <= gen_nos


def test_generate_coupons_for_date_enforces_strict_nesting_in_db(tmp_path: Path):
    db_file = tmp_path / "nested_coupons.sqlite"
    models_dir = tmp_path / "models"
    seed_realistic_history(end_date=date(2026, 12, 29), num_days=40, seed=19, db_path=db_file)
    train_breed_model("INGILIZ", db_path=db_file, models_dir=models_dir, promote_champion=True)
    train_breed_model("ARAP", db_path=db_file, models_dir=models_dir, promote_champion=True)
    predict_dates(["2026-12-28", "2026-12-29"], db_path=db_file)

    caps = {"EKONOMIK": 150.0, "DENGELI": 500.0, "GENIS": 1500.0}
    for rd in ("2026-12-28", "2026-12-29"):
        generate_coupons_for_date(rd, budgets=caps, unit_cost_tl=1.25, db_path=db_file)

    with db_session(db_file) as conn:
        rows = conn.execute(
            """
            SELECT race_date, track_id, altili_no, tier, total_cost_tl, hit_probability, legs_json
            FROM coupons
            WHERE tier IN ('EKONOMIK', 'DENGELI', 'GENIS')
            """
        ).fetchall()

    cards: dict[tuple[str, int, int], dict[str, dict]] = {}
    for r in rows:
        key = (r["race_date"], int(r["track_id"]), int(r["altili_no"]))
        cards.setdefault(key, {})[r["tier"]] = {
            "cost": float(r["total_cost_tl"]),
            "hit_p": float(r["hit_probability"]),
            "legs": json.loads(r["legs_json"]),
        }

    assert len(cards) >= 2
    for key, tmap in cards.items():
        assert set(tmap.keys()) == {"EKONOMIK", "DENGELI", "GENIS"}
        for t in ("EKONOMIK", "DENGELI", "GENIS"):
            assert tmap[t]["cost"] <= caps[t] + 1e-6
        assert tmap["EKONOMIK"]["hit_p"] <= tmap["DENGELI"]["hit_p"] + 1e-9
        assert tmap["DENGELI"]["hit_p"] <= tmap["GENIS"]["hit_p"] + 1e-9
        for i in range(6):
            s_eko = set(tmap["EKONOMIK"]["legs"][i]["program_nos"])
            s_den = set(tmap["DENGELI"]["legs"][i]["program_nos"])
            s_gen = set(tmap["GENIS"]["legs"][i]["program_nos"])
            assert s_eko <= s_den <= s_gen, f"Card {key} leg {i+1}: {s_eko} / {s_den} / {s_gen}"


def _seed_audit_fixture_db(db_file: Path) -> None:
    """Create a deterministic SQLite fixture with dominance violation, 5/6 near misses, and all 5 tiers."""
    init_db(db_file)
    now = utcnow_iso()

    with db_session(db_file) as conn:
        track_id = int(conn.execute("SELECT id FROM tracks WHERE sehir_id = 2").fetchone()["id"])

        def create_six_races(race_date: str, winner_ranks: list[int]) -> list[int]:
            """Create 6 races with 6 runners each; winner_ranks[i] (1..6) wins race i+1."""
            race_ids: list[int] = []
            # Model probabilities strictly descending by program_no 1..6
            probs = [0.34, 0.24, 0.16, 0.12, 0.08, 0.06]
            edges = [-15.0, 5.0, 18.0, 32.0, 60.0, -5.0]
            styles = ["KACAK", "TAKIPCI", "BEKLEME", "KACAK", "BEKLEME", "TAKIPCI"]
            agf_ranks = [1, 2, 4, 3, 6, 5]
            ganyans = [2.1, 3.8, 6.5, 9.4, 18.2, 24.0]

            for leg_idx in range(6):
                cur = conn.execute(
                    """
                    INSERT INTO races (
                        race_date, track_id, race_number, breed, distance_m, surface, status, source
                    )
                    VALUES (?, ?, ?, 'INGILIZ', 1600, 'Çim', 'completed', 'tjk_live')
                    """,
                    (race_date, track_id, leg_idx + 1),
                )
                rid = int(cur.lastrowid)
                race_ids.append(rid)

                w_rank = winner_ranks[leg_idx]
                for pno in range(1, 7):
                    h_cur = conn.execute(
                        "INSERT INTO horses (name, breed, updated_at) VALUES (?, 'INGILIZ', ?)",
                        (f"HORSE_{race_date}_L{leg_idx+1}_P{pno}", now),
                    )
                    hid = int(h_cur.lastrowid)
                    fin = 1 if pno == w_rank else (2 if pno != 1 else 3)
                    e_cur = conn.execute(
                        """
                        INSERT INTO race_entries (
                            race_id, horse_id, program_no, start_gate, agf_pct_1, agf_rank_1,
                            closing_ganyan, finish_position, scratched
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                        """,
                        (rid, hid, pno, pno, round(probs[pno - 1] * 100.0, 2), agf_ranks[pno - 1], ganyans[pno - 1], fin),
                    )
                    eid = int(e_cur.lastrowid)
                    conn.execute(
                        """
                        INSERT INTO predictions (
                            race_entry_id, model_version, created_at, p_pure, p_agf, p_combined,
                            fair_odds, edge_pct, is_value, running_style
                        )
                        VALUES (?, 'ingiliz_v1', ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            eid,
                            now,
                            probs[pno - 1],
                            probs[pno - 1],
                            probs[pno - 1],
                            round(1.0 / probs[pno - 1], 2),
                            edges[pno - 1],
                            1 if edges[pno - 1] >= 15.0 else 0,
                            styles[pno - 1],
                        ),
                    )
            return race_ids

        def make_legs_json(race_ids: list[int], picks: list[list[int]], winner_ranks: list[int]) -> str:
            payload = []
            for idx, (rid, nos, w_no) in enumerate(zip(race_ids, picks, winner_ranks), start=1):
                role = "TEK (BANKO)" if len(nos) == 1 else ("DAR ÇATI" if len(nos) <= 3 else "GENİŞ / SÜRPRİZ KORUMASI")
                payload.append(
                    {
                        "leg": idx,
                        "race_id": rid,
                        "race_number": idx,
                        "breed": "INGILIZ",
                        "distance_m": 1600,
                        "surface": "Çim",
                        "entropy": 1.65,
                        "strategy": role,
                        "program_nos": nos,
                        "won": w_no in nos,
                        "winning_nos": [w_no],
                    }
                )
            return json.dumps(payload, ensure_ascii=False)

        # Day 1 (2026-12-14): Legacy tier inversion!
        # Winners are model ranks [1, 1, 3, 1, 1, 1]
        # EKONOMIK picks [1], [1,2], [1,2,3], [1,2], [1,2], [1,2] -> 24 combos * 1.25 = 30 TL -> WON 6/6!
        # DENGELI picks [1], [1,2], [1,2,4], [1,2,3], [1,2,3], [1,2] -> 108 combos * 1.25 = 135 TL -> LOST 5/6 (missed rank 3!)
        # GENIS picks [1,2], [1,2,3], [1,2,3,4], [1,2,3], [1,2,3], [1,2] -> 432 combos * 1.25 = 540 TL -> WON 6/6!
        d1_winners = [1, 1, 3, 1, 1, 1]
        d1_rids = create_six_races("2026-12-14", d1_winners)
        conn.execute(
            "INSERT INTO race_payouts (race_date, track_id, race_number, pool_type, winning_combo, payout_tl) VALUES ('2026-12-14', ?, NULL, '6li_1', '1-1-3-1-1-1', 12000.0)",
            (track_id,),
        )
        d1_eko_picks = [[1], [1, 2], [1, 2, 3], [1, 2], [1, 2], [1, 2]]
        d1_den_picks = [[1], [1, 2], [1, 2, 4], [1, 2, 3], [1, 2, 3], [1, 2]]
        d1_gen_picks = [[1, 2], [1, 2, 3], [1, 2, 3, 4], [1, 2, 3], [1, 2, 3], [1, 2]]

        for tier, picks, combos, cost, status, lwon, pay in [
            ("EKONOMIK", d1_eko_picks, 24, 30.0, "won", 6, 12000.0),
            ("DENGELI", d1_den_picks, 108, 135.0, "lost", 5, 0.0),
            ("GENIS", d1_gen_picks, 432, 540.0, "won", 6, 12000.0),
        ]:
            conn.execute(
                """
                INSERT INTO coupons (
                    race_date, track_id, altili_no, tier, model_version, unit_cost_tl, budget_cap_tl,
                    total_combinations, total_cost_tl, hit_probability, legs_json, status, legs_won,
                    actual_payout_tl, net_pnl_tl, settled_at
                )
                VALUES ('2026-12-14', ?, 1, ?, 'ingiliz_v1', 1.25, 1500.0, ?, ?, 0.10, ?, ?, ?, ?, ?, ?)
                """,
                (track_id, tier, combos, cost, make_legs_json(d1_rids, picks, d1_winners), status, lwon, pay, pay - cost, now),
            )

        # Day 2 (2026-12-15): Clean 5/6 near miss where leg 4 winner is Model Rank 4 (k_m=2 -> needs +2 horses)
        # Winners: [1, 2, 1, 4, 1, 2]
        # EKONOMIK: [1], [1,2], [1,2], [1,2], [1,2], [1,2] -> 32 combos * 1.25 = 40 TL -> 5/6 (other_prod=16, extra_horses=2 -> extra_combos=32 -> extra_cost=40.00 TL)
        # DENGELI:  [1], [1,2], [1,2,3], [1,2,3], [1,2], [1,2] -> 72 combos * 1.25 = 90 TL -> 5/6 (other_prod=24, extra_horses=1 -> extra_combos=24 -> extra_cost=30.00 TL)
        # GENIS:    [1], [1,2], [1,2,3], [1,2,3,4], [1,2,3], [1,2] -> 144 combos * 1.25 = 180 TL -> WON 6/6!
        d2_winners = [1, 2, 1, 4, 1, 2]
        d2_rids = create_six_races("2026-12-15", d2_winners)
        conn.execute(
            "INSERT INTO race_payouts (race_date, track_id, race_number, pool_type, winning_combo, payout_tl) VALUES ('2026-12-15', ?, NULL, '6li_1', '1-2-1-4-1-2', 8500.0)",
            (track_id,),
        )
        d2_eko_picks = [[1], [1, 2], [1, 2], [1, 2], [1, 2], [1, 2]]
        d2_den_picks = [[1], [1, 2], [1, 2, 3], [1, 2, 3], [1, 2], [1, 2]]
        d2_gen_picks = [[1], [1, 2], [1, 2, 3], [1, 2, 3, 4], [1, 2, 3], [1, 2]]

        for tier, picks, combos, cost, status, lwon, pay in [
            ("EKONOMIK", d2_eko_picks, 32, 40.0, "lost", 5, 0.0),
            ("DENGELI", d2_den_picks, 72, 90.0, "lost", 5, 0.0),
            ("GENIS", d2_gen_picks, 144, 180.0, "won", 6, 8500.0),
        ]:
            conn.execute(
                """
                INSERT INTO coupons (
                    race_date, track_id, altili_no, tier, model_version, unit_cost_tl, budget_cap_tl,
                    total_combinations, total_cost_tl, hit_probability, legs_json, status, legs_won,
                    actual_payout_tl, net_pnl_tl, settled_at
                )
                VALUES ('2026-12-15', ?, 1, ?, 'ingiliz_v1', 1.25, 1500.0, ?, ?, 0.12, ?, ?, ?, ?, ?, ?)
                """,
                (track_id, tier, combos, cost, make_legs_json(d2_rids, picks, d2_winners), status, lwon, pay, pay - cost, now),
            )

        # VALUE_TEK (won), VALUE_IKILI (lost), and a pending coupon (must be ignored by audit!)
        conn.execute(
            """
            INSERT INTO coupons (
                race_date, track_id, altili_no, tier, model_version, unit_cost_tl, budget_cap_tl,
                total_combinations, total_cost_tl, hit_probability, legs_json, status, legs_won,
                actual_payout_tl, net_pnl_tl, settled_at
            )
            VALUES ('2026-12-15', ?, 1, 'VALUE_TEK', 'ingiliz_v1', 50.0, 200.0, 2, 100.0, 0.35, '[]', 'won', 1, 260.0, 160.0, ?)
            """,
            (track_id, now),
        )
        conn.execute(
            """
            INSERT INTO coupons (
                race_date, track_id, altili_no, tier, model_version, unit_cost_tl, budget_cap_tl,
                total_combinations, total_cost_tl, hit_probability, legs_json, status, legs_won,
                actual_payout_tl, net_pnl_tl, settled_at
            )
            VALUES ('2026-12-15', ?, 1, 'VALUE_IKILI', 'ingiliz_v1', 50.0, 200.0, 2, 100.0, 0.20, '[]', 'lost', 0, 0.0, -100.0, ?)
            """,
            (track_id, now),
        )
        conn.execute(
            """
            INSERT INTO coupons (
                race_date, track_id, altili_no, tier, model_version, unit_cost_tl, budget_cap_tl,
                total_combinations, total_cost_tl, hit_probability, legs_json, status, legs_won,
                actual_payout_tl, net_pnl_tl
            )
            VALUES ('2026-12-16', ?, 1, 'EKONOMIK', 'ingiliz_v1', 1.25, 150.0, 40, 50.0, 0.08, '[]', 'pending', 0, 0.0, 0.0)
            """,
            (track_id,),
        )


def test_analyze_historical_coupons_and_retrospective_md(tmp_path: Path):
    db_file = tmp_path / "audit_fixture.sqlite"
    _seed_audit_fixture_db(db_file)

    audit = analyze_historical_coupons(db_path=db_file)

    # Pending coupon excluded -> 6 six-li coupons + 2 value coupons = 8 settled coupons
    assert audit["meta"]["total_settled_coupons"] == 8
    assert audit["meta"]["total_settled_6li_cards"] == 2

    # Tier summary checks
    ts = audit["tier_summary"]
    assert ts["EKONOMIK"]["count"] == 2
    assert ts["EKONOMIK"]["hits"] == 1
    assert ts["EKONOMIK"]["hit_rate_pct"] == 50.0
    assert ts["EKONOMIK"]["total_staked_tl"] == 70.0
    assert ts["EKONOMIK"]["total_payout_tl"] == 12000.0
    assert ts["EKONOMIK"]["net_pnl_tl"] == 11930.0
    assert ts["EKONOMIK"]["leg_distribution"] == {"6/6": 1, "5/6": 1, "4/6": 0, "<=3/6": 0}

    assert ts["DENGELI"]["count"] == 2
    assert ts["DENGELI"]["hits"] == 0
    assert ts["DENGELI"]["leg_distribution"] == {"6/6": 0, "5/6": 2, "4/6": 0, "<=3/6": 0}

    assert ts["GENIS"]["count"] == 2
    assert ts["GENIS"]["hits"] == 2
    assert ts["GENIS"]["leg_distribution"] == {"6/6": 2, "5/6": 0, "4/6": 0, "<=3/6": 0}

    assert ts["VALUE_TEK"]["hits"] == 1
    assert ts["VALUE_TEK"]["roi_pct"] == 160.0
    assert ts["VALUE_IKILI"]["hits"] == 0
    assert ts["VALUE_IKILI"]["roi_pct"] == -100.0

    # Dominance violation check: Day 1 EKONOMIK won while DENGELI lost
    dom = audit["dominance_violations"]
    assert dom["count"] == 1
    assert dom["subset_violation_cards"] == 1
    assert dom["items"][0]["race_date"] == "2026-12-14"
    assert dom["items"][0]["violation_type"] == "EKONOMIK_WON_DENGELI_LOST"

    # Miss diagnostics: 3 missed legs total across all 6'lı coupons:
    # - Day 1 DENGELI leg 3: winner model_rank=3, agf_rank=4, style=BEKLEME, edge=+18.0 (mild_value)
    # - Day 2 EKONOMIK leg 4: winner model_rank=4, agf_rank=3, style=KACAK, edge=+32.0 (strong_value)
    # - Day 2 DENGELI leg 4: winner model_rank=4, agf_rank=3, style=KACAK, edge=+32.0 (strong_value)
    md = audit["miss_diagnostics"]
    assert md["total_6li_legs"] == 36
    assert md["total_missed_legs"] == 3
    assert md["by_strategy"]["DAR ÇATI"]["missed_legs"] == 3
    assert md["by_strategy"]["TEK (BANKO)"]["missed_legs"] == 0
    assert md["by_model_rank"]["3"]["count"] == 1
    assert md["by_model_rank"]["4"]["count"] == 2
    assert md["by_agf_rank"]["4"]["count"] == 1
    assert md["by_agf_rank"]["3"]["count"] == 2
    assert md["by_running_style"]["KACAK"]["count"] == 2
    assert md["by_running_style"]["BEKLEME"]["count"] == 1
    assert md["by_edge_bucket"]["mild_value (+10% to +25%)"]["count"] == 1
    assert md["by_edge_bucket"]["strong_value (+25% to +50%)"]["count"] == 2

    # 5/6 Near-Miss counterfactual rescue checks
    nm = audit["near_miss_5of6"]
    assert len(nm) == 3

    by_key = {(x["race_date"], x["tier"]): x for x in nm}

    # Day 1 DENGELI: picked [1,2,4], missed model_rank=3 -> union {1,2,3,4} has size 4 -> +1 horse -> 36 * 1 * 1.25 = 45.0 TL
    d1_den = by_key[("2026-12-14", "DENGELI")]
    assert d1_den["missed_leg"] == 3
    assert d1_den["winner_program_no"] == 3
    assert d1_den["winner_model_rank"] == 3
    assert d1_den["extra_horses_needed"] == 1
    assert d1_den["counterfactual_extra_combinations"] == 36
    assert d1_den["counterfactual_extra_cost_tl"] == 45.0
    assert d1_den["official_6li_payout_tl"] == 12000.0

    # Day 2 EKONOMIK: picked [1,2], missed model_rank=4 -> +2 horses -> 16 * 2 * 1.25 = 40.0 TL
    d2_eko = by_key[("2026-12-15", "EKONOMIK")]
    assert d2_eko["missed_leg"] == 4
    assert d2_eko["winner_model_rank"] == 4
    assert d2_eko["extra_horses_needed"] == 2
    assert d2_eko["counterfactual_extra_combinations"] == 32
    assert d2_eko["counterfactual_extra_cost_tl"] == 40.0
    assert d2_eko["counterfactual_total_cost_tl"] == 80.0
    assert d2_eko["counterfactual_net_pnl_tl"] == 8420.0

    # Day 2 DENGELI: picked [1,2,3], missed model_rank=4 -> +1 horse -> 24 * 1 * 1.25 = 30.0 TL
    d2_den = by_key[("2026-12-15", "DENGELI")]
    assert d2_den["extra_horses_needed"] == 1
    assert d2_den["counterfactual_extra_cost_tl"] == 30.0

    # Recommendations & Markdown report generation
    assert len(audit["recommendations_tr"]) >= 3
    report_path = write_coupon_retrospective_md(audit, memory_dir=tmp_path)
    assert report_path == tmp_path / "coupon_retrospective.md"
    content = report_path.read_text(encoding="utf-8")
    assert "Kademe Bazlı Performans" in content
    assert "EKONOMIK_WON_DENGELI_LOST" in content
    assert "Tek Ayaktan Yatan (5/6)" in content
    assert "Veri Odaklı İyileştirme Önerileri" in content

    # Filter checks (tier_filter & date range)
    filtered = analyze_historical_coupons(
        db_path=db_file,
        tier_filter="DENGELI",
        date_from="2026-12-15",
        date_to="2026-12-15",
    )
    assert filtered["meta"]["total_settled_coupons"] == 1
    assert list(filtered["tier_summary"].keys()) == ["DENGELI"]
    assert len(filtered["near_miss_5of6"]) == 1

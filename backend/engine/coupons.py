"""Budget-constrained optimal 6'lı Ganyan (3 tiers) & Value Tek/İkili coupon builder."""

from __future__ import annotations

import itertools
import json
import math
from pathlib import Path
from typing import Any

from backend.config import DB_PATH, DEFAULT_COUPON_BUDGETS, DEFAULT_UNIT_COST_TL
from backend.db.repository import utcnow_iso
from backend.db.schema import db_session


def compute_shannon_entropy(probs: list[float]) -> float:
    h = 0.0
    for p in probs:
        if p > 1e-9:
            h -= p * math.log(p)
    return h


def _rank_runners_for_tier(runners: list[dict[str, Any]], tier: str) -> list[dict[str, Any]]:
    """Order active runners according to coupon tier philosophy."""
    active = [r for r in runners if not r["scratched"] and float(r["p_combined"]) > 0]
    if tier == "EKONOMIK":
        return sorted(active, key=lambda r: float(r["p_combined"]), reverse=True)
    if tier == "DENGELI":
        return sorted(
            active,
            key=lambda r: 0.82 * float(r["p_combined"]) + 0.18 * float(r["p_pure"]),
            reverse=True,
        )
    # GENIS (Sürpriz Avcısı): reward positive-Edge value contenders alongside top probabilities
    return sorted(
        active,
        key=lambda r: (
            0.65 * float(r["p_combined"])
            + 0.35 * float(r["p_pure"])
            + (0.045 if (r.get("edge_pct") or 0.0) >= 25.0 and float(r["p_combined"]) >= 0.06 else 0.0)
        ),
        reverse=True,
    )


def _optimize_six_leg_allocation(
    leg_runners: list[list[dict[str, Any]]],
    leg_entropies: list[float],
    *,
    tier: str,
    budget_cap_tl: float,
    unit_cost_tl: float,
) -> tuple[list[list[dict[str, Any]]], int, float, float]:
    """Exact discrete optimizer over 6 legs maximizing log hit probability subject to budget cap."""
    max_combos = max(1, int(math.floor(budget_cap_tl / max(0.05, unit_cost_tl))))
    # Precompute ordered runners & cumulative probabilities per leg
    ordered = [_rank_runners_for_tier(lr, tier) for lr in leg_runners]

    # Identify best Banko (TEK) leg(s): lowest entropy + strong top-1 probability
    banko_scores = []
    for idx, (ords, ent) in enumerate(zip(ordered, leg_entropies)):
        top_p = float(ords[0]["p_combined"]) if ords else 0.0
        top_edge = float(ords[0].get("edge_pct") or 0.0) if ords else 0.0
        # Penalize vulnerable public favorites (negative edge & high entropy)
        score = top_p * 2.2 - ent * 0.35 + (0.12 if top_edge >= 10.0 else 0.0)
        banko_scores.append((score, idx))
    banko_scores.sort(reverse=True)

    forced_teks: set[int] = set()
    if tier == "EKONOMIK":
        forced_teks.add(banko_scores[0][1])
        if len(banko_scores) > 1 and banko_scores[1][0] > 0.10:
            forced_teks.add(banko_scores[1][1])
    elif tier == "DENGELI":
        forced_teks.add(banko_scores[0][1])

    # Build candidate counts k_r for each leg
    k_ranges: list[list[int]] = []
    max_per_leg = 5 if tier == "EKONOMIK" else (6 if tier == "DENGELI" else 8)
    for idx, ords in enumerate(ordered):
        n_avail = max(1, len(ords))
        if idx in forced_teks:
            k_ranges.append([1])
        else:
            hi = min(n_avail, max_per_leg)
            k_ranges.append(list(range(1, hi + 1)))

    # Precompute cumulative probability & payout utility per leg and k
    cum_p: list[list[float]] = []
    cum_u: list[list[float]] = []
    for ords in ordered:
        cp = []
        cu = []
        acc_p = 0.0
        acc_u = 0.0
        for r in ords:
            pc = float(r["p_combined"])
            pp = float(r["p_pure"])
            acc_p += pc
            bonus = 1.0 + (0.18 if tier == "GENIS" and (r.get("edge_pct") or 0.0) >= 20.0 else 0.0)
            acc_u += (0.85 * pc + 0.15 * pp) * bonus
            cp.append(min(1.0, acc_p))
            cu.append(min(1.5, acc_u))
        cum_p.append(cp or [1.0])
        cum_u.append(cu or [1.0])

    # Fast exact search over 6 legs with branch-and-bound pruning
    best_obj = -1e18
    best_ks = [1, 1, 1, 1, 1, 1]
    best_hit_p = 0.0

    # Precompute suffix minimum possible k product (always 1) and suffix max log utility
    max_leg_u = [math.log(max(1e-9, cum_u[i][kr[-1] - 1])) for i, kr in enumerate(k_ranges)]
    suffix_max_u = [0.0] * 7
    for i in range(5, -1, -1):
        suffix_max_u[i] = suffix_max_u[i + 1] + max_leg_u[i]

    current_ks = [1] * 6

    def _dfs(leg_idx: int, prod_k: int, log_u: float, log_p: float) -> None:
        nonlocal best_obj, best_ks, best_hit_p
        if leg_idx == 6:
            if log_u > best_obj:
                best_obj = log_u
                best_ks = current_ks.copy()
                best_hit_p = math.exp(log_p)
            return
        if log_u + suffix_max_u[leg_idx] <= best_obj:
            return
        for k in k_ranges[leg_idx]:
            new_prod = prod_k * k
            if new_prod > max_combos:
                break
            current_ks[leg_idx] = k
            u_val = math.log(max(1e-9, cum_u[leg_idx][k - 1]))
            p_val = math.log(max(1e-9, cum_p[leg_idx][k - 1]))
            _dfs(leg_idx + 1, new_prod, log_u + u_val, log_p + p_val)

    _dfs(0, 1, 0.0, 0.0)

    selected_legs = [ordered[i][: best_ks[i]] for i in range(6)]
    total_combos = 1
    for k in best_ks:
        total_combos *= k
    total_cost = round(total_combos * unit_cost_tl, 2)
    return selected_legs, total_combos, total_cost, round(best_hit_p, 5)


def _fetch_latest_predictions_for_track_day(
    conn,
    race_date: str,
    track_id: int,
) -> list[dict[str, Any]]:
    races = conn.execute(
        """
        SELECT r.*, t.name AS track_name
        FROM races r
        JOIN tracks t ON t.id = r.track_id
        WHERE r.race_date = ? AND r.track_id = ?
        ORDER BY r.race_number ASC
        """,
        (race_date, track_id),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for race in races:
        # Pick latest prediction per entry (Champion model for that breed)
        entries = conn.execute(
            """
            SELECT
                re.id AS entry_id, re.program_no, re.start_gate, re.scratched,
                re.ekuri_group, re.agf_pct_1, re.agf_rank_1, re.probable_odds,
                re.closing_ganyan, re.finish_position, re.jockey_name,
                h.name AS horse_name,
                p.model_version, p.p_pure, p.p_agf, p.p_combined,
                p.fair_odds, p.edge_pct, p.is_value, p.running_style, p.analyst_note
            FROM race_entries re
            JOIN horses h ON h.id = re.horse_id
            JOIN predictions p ON p.race_entry_id = re.id
            WHERE re.race_id = ?
              AND p.id = (
                  SELECT p2.id FROM predictions p2
                  WHERE p2.race_entry_id = re.id
                  ORDER BY p2.created_at DESC, p2.id DESC
                  LIMIT 1
              )
            ORDER BY p.p_combined DESC, re.program_no ASC
            """,
            (int(race["id"]),),
        ).fetchall()
        if not entries:
            continue
        r_dict = dict(race)
        r_dict["runners"] = [dict(e) for e in entries]
        out.append(r_dict)
    return out


def generate_coupons_for_date(
    race_date: str,
    *,
    track_id: int | None = None,
    budgets: dict[str, float] | None = None,
    unit_cost_tl: float = DEFAULT_UNIT_COST_TL,
    lock_phase: str = "MORNING_DRAFT",
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Build & persist 3-tier 6'lı Ganyan + VALUE_TEK + VALUE_IKILI coupons for a race date."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    caps = {**DEFAULT_COUPON_BUDGETS, **(budgets or {})}
    created: list[dict[str, Any]] = []
    now_iso = utcnow_iso()

    with db_session(target_db) as conn:
        if track_id is not None:
            track_ids = [track_id]
        else:
            track_ids = [
                int(r["track_id"])
                for r in conn.execute(
                    "SELECT DISTINCT track_id FROM races WHERE race_date = ? ORDER BY track_id",
                    (race_date,),
                ).fetchall()
            ]

        for tid in track_ids:
            races = _fetch_latest_predictions_for_track_day(conn, race_date, tid)
            if not races:
                continue
            track_name = races[0]["track_name"]
            model_ver = races[0]["runners"][0]["model_version"]

            # 1. 6'lı Ganyan block (last 6 races when >= 6 races exist)
            if len(races) >= 6:
                altili_races = races[-6:]
                altili_no = 2 if len(races) >= 9 else 1
                leg_runners = [r["runners"] for r in altili_races]
                leg_entropies = [
                    compute_shannon_entropy([float(x["p_combined"]) for x in lr if not x["scratched"]])
                    for lr in leg_runners
                ]

                for tier in ("EKONOMIK", "DENGELI", "GENIS"):
                    cap = float(caps[tier])
                    sel_legs, combos, cost_tl, hit_p = _optimize_six_leg_allocation(
                        leg_runners,
                        leg_entropies,
                        tier=tier,
                        budget_cap_tl=cap,
                        unit_cost_tl=unit_cost_tl,
                    )
                    legs_payload = []
                    rationale_lines = [
                        f"### {track_name} — {tier} 6'lı Ganyan Kurgusu ({combos} kombinasyon · {cost_tl:.2f} TL)",
                        f"Hesaplanan 6'lı Tutma Olasılığı: **%{hit_p*100:.2f}** (Bütçe Tavanı: {cap:.0f} TL)",
                        "",
                    ]
                    for leg_idx, (race_obj, sel) in enumerate(zip(altili_races, sel_legs), start=1):
                        ent = leg_entropies[leg_idx - 1]
                        role = "TEK (BANKO)" if len(sel) == 1 else ("DAR ÇATI" if len(sel) <= 3 else "GENİŞ / SÜRPRİZ KORUMASI")
                        nos = [int(x["program_no"]) for x in sel]
                        names = [f"{x['program_no']} {x['horse_name']} (%{float(x['p_combined'])*100:.1f})" for x in sel]
                        legs_payload.append(
                            {
                                "leg": leg_idx,
                                "race_id": int(race_obj["id"]),
                                "race_number": int(race_obj["race_number"]),
                                "breed": race_obj["breed"],
                                "distance_m": int(race_obj["distance_m"]),
                                "surface": race_obj["surface"],
                                "entropy": round(ent, 3),
                                "strategy": role,
                                "program_nos": nos,
                                "horses": [
                                    {
                                        "program_no": int(x["program_no"]),
                                        "horse_name": x["horse_name"],
                                        "p_combined": round(float(x["p_combined"]), 4),
                                        "edge_pct": x.get("edge_pct"),
                                    }
                                    for x in sel
                                ],
                            }
                        )
                        rationale_lines.append(
                            f"- **{leg_idx}. Ayak ({race_obj['race_number']}. Koşu · {race_obj['distance_m']}m {race_obj['surface']} · {role})**: "
                            + ", ".join(names)
                        )

                    rationale_md = "\n".join(rationale_lines)
                    # Estimate expected value score (hit_p weighted against crowd concentration)
                    avg_agf_sel = 1.0
                    for sel in sel_legs:
                        agf_sum = sum(float(x.get("p_agf") or x["p_combined"]) for x in sel)
                        avg_agf_sel *= max(0.05, agf_sum)
                    ev_score = round((hit_p / max(1e-5, avg_agf_sel) - 1.0) * 100.0, 2)

                    conn.execute(
                        """
                        INSERT INTO coupons (
                            race_date, track_id, altili_no, tier, model_version,
                            unit_cost_tl, budget_cap_tl, total_combinations, total_cost_tl,
                            hit_probability, expected_value_score, legs_json, rationale_md,
                            lock_phase, updated_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(race_date, track_id, altili_no, tier, model_version) DO UPDATE SET
                            unit_cost_tl = excluded.unit_cost_tl,
                            budget_cap_tl = excluded.budget_cap_tl,
                            total_combinations = excluded.total_combinations,
                            total_cost_tl = excluded.total_cost_tl,
                            hit_probability = excluded.hit_probability,
                            expected_value_score = excluded.expected_value_score,
                            legs_json = excluded.legs_json,
                            rationale_md = excluded.rationale_md,
                            lock_phase = excluded.lock_phase,
                            updated_at = excluded.updated_at
                        """,
                        (
                            race_date,
                            tid,
                            altili_no,
                            tier,
                            model_ver,
                            unit_cost_tl,
                            cap,
                            combos,
                            cost_tl,
                            hit_p,
                            ev_score,
                            json.dumps(legs_payload, ensure_ascii=False),
                            rationale_md,
                            lock_phase,
                            now_iso,
                        ),
                    )
                    created.append(
                        {
                            "race_date": race_date,
                            "track_id": tid,
                            "track_name": track_name,
                            "tier": tier,
                            "total_combinations": combos,
                            "total_cost_tl": cost_tl,
                            "hit_probability": hit_p,
                            "expected_value_score": ev_score,
                        }
                    )

            # 2. Günün VALUE_TEK (Best Banko & Positive-Edge Single Picks)
            tek_candidates: list[dict[str, Any]] = []
            for race_obj in races:
                for x in race_obj["runners"]:
                    if x["scratched"]:
                        continue
                    pc = float(x["p_combined"])
                    edge = float(x.get("edge_pct") or 0.0)
                    if (pc >= 0.24 and edge >= 8.0) or pc >= 0.34:
                        tek_candidates.append(
                            {
                                "race_id": int(race_obj["id"]),
                                "race_number": int(race_obj["race_number"]),
                                "distance_m": int(race_obj["distance_m"]),
                                "surface": race_obj["surface"],
                                "program_no": int(x["program_no"]),
                                "horse_name": x["horse_name"],
                                "p_combined": round(pc, 4),
                                "p_pure": round(float(x["p_pure"]), 4),
                                "p_agf": round(float(x["p_agf"]), 4) if x.get("p_agf") else None,
                                "fair_odds": x["fair_odds"],
                                "edge_pct": round(edge, 1),
                                "stake_tl": 50.0,
                            }
                        )
            tek_candidates.sort(key=lambda t: t["p_combined"] * (1.0 + max(0.0, t["edge_pct"]) / 100.0), reverse=True)
            top_teks = tek_candidates[:3]
            if top_teks:
                stake_total = round(sum(t["stake_tl"] for t in top_teks), 2)
                avg_hit = round(sum(t["p_combined"] for t in top_teks) / len(top_teks), 4)
                md = "\n".join(
                    [f"### {track_name} — Günün Value Tekli (Ganyan) Tercihleri"]
                    + [
                        f"- **{t['race_number']}. Koşu — {t['program_no']} {t['horse_name']}**: "
                        f"Model %{t['p_combined']*100:.1f}, Adil Oran {t['fair_odds']:.2f}, Edge {t['edge_pct']:+.1f}%"
                        for t in top_teks
                    ]
                )
                conn.execute(
                    """
                    INSERT INTO coupons (
                        race_date, track_id, altili_no, tier, model_version,
                        unit_cost_tl, budget_cap_tl, total_combinations, total_cost_tl,
                        hit_probability, expected_value_score, legs_json, rationale_md,
                        lock_phase, updated_at
                    )
                    VALUES (?, ?, 1, 'VALUE_TEK', ?, 50.0, 200.0, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(race_date, track_id, altili_no, tier, model_version) DO UPDATE SET
                        total_combinations = excluded.total_combinations,
                        total_cost_tl = excluded.total_cost_tl,
                        hit_probability = excluded.hit_probability,
                        expected_value_score = excluded.expected_value_score,
                        legs_json = excluded.legs_json,
                        rationale_md = excluded.rationale_md,
                        lock_phase = excluded.lock_phase,
                        updated_at = excluded.updated_at
                    """,
                    (
                        race_date,
                        tid,
                        model_ver,
                        len(top_teks),
                        stake_total,
                        avg_hit,
                        round(sum(t["edge_pct"] for t in top_teks) / len(top_teks), 2),
                        json.dumps(top_teks, ensure_ascii=False),
                        md,
                        lock_phase,
                        now_iso,
                    ),
                )

            # 3. Günün VALUE_IKILI (Top Stern-Harville positive-value Quinella pairs)
            ex_rows = conn.execute(
                """
                SELECT e.*, r.race_number, r.distance_m, r.surface
                FROM exotic_predictions e
                JOIN races r ON r.id = e.race_id
                WHERE r.race_date = ? AND r.track_id = ? AND e.bet_type = 'IKILI'
                  AND e.probability >= 0.08
                ORDER BY (e.probability * (1.0 + MAX(0.0, COALESCE(e.value_score, 0)) / 100.0)) DESC
                LIMIT 3
                """,
                (race_date, tid),
            ).fetchall()
            if ex_rows:
                ikili_picks = [
                    {
                        "race_id": int(r["race_id"]),
                        "race_number": int(r["race_number"]),
                        "combo": r["combo"],
                        "bet_type": r["bet_type"],
                        "probability": round(float(r["probability"]), 4),
                        "fair_odds": float(r["fair_odds"]),
                        "value_score": float(r["value_score"] or 0.0),
                        "rationale": r["rationale"],
                        "stake_tl": 50.0,
                    }
                    for r in ex_rows
                ]
                stake_total = round(sum(p["stake_tl"] for p in ikili_picks), 2)
                avg_p = round(sum(p["probability"] for p in ikili_picks) / len(ikili_picks), 4)
                md = "\n".join(
                    [f"### {track_name} — Günün Value İkili Tercihleri (Stern-Harville)"]
                    + [f"- **{p['race_number']}. Koşu ({p['combo']})**: {p['rationale']}" for p in ikili_picks]
                )
                conn.execute(
                    """
                    INSERT INTO coupons (
                        race_date, track_id, altili_no, tier, model_version,
                        unit_cost_tl, budget_cap_tl, total_combinations, total_cost_tl,
                        hit_probability, expected_value_score, legs_json, rationale_md,
                        lock_phase, updated_at
                    )
                    VALUES (?, ?, 1, 'VALUE_IKILI', ?, 50.0, 200.0, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(race_date, track_id, altili_no, tier, model_version) DO UPDATE SET
                        total_combinations = excluded.total_combinations,
                        total_cost_tl = excluded.total_cost_tl,
                        hit_probability = excluded.hit_probability,
                        expected_value_score = excluded.expected_value_score,
                        legs_json = excluded.legs_json,
                        rationale_md = excluded.rationale_md,
                        lock_phase = excluded.lock_phase,
                        updated_at = excluded.updated_at
                    """,
                    (
                        race_date,
                        tid,
                        model_ver,
                        len(ikili_picks),
                        stake_total,
                        avg_p,
                        round(sum(p["value_score"] for p in ikili_picks) / len(ikili_picks), 2),
                        json.dumps(ikili_picks, ensure_ascii=False),
                        md,
                        lock_phase,
                        now_iso,
                    ),
                )

    return created

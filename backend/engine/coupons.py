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


def _active_runners(runners: list[dict[str, Any]]) -> list[dict[str, Any]]:
    active = [r for r in runners if not r.get("scratched") and float(r.get("p_combined") or 0.0) > 0.0]
    if active:
        return active
    non_scratched = [r for r in runners if not r.get("scratched")]
    return non_scratched if non_scratched else list(runners)


def _collapse_ekuri_runners(runners: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse active runners sharing the same TJK ekuri_group into one ticket entry with summed win prob."""
    active = _active_runners(runners)
    groups: dict[str, list[dict[str, Any]]] = {}
    singles: list[dict[str, Any]] = []
    for r in active:
        eg = str(r.get("ekuri_group") or "").strip()
        if eg:
            groups.setdefault(eg, []).append(r)
        else:
            singles.append(r)

    collapsed: list[dict[str, Any]] = list(singles)
    for eg, members in groups.items():
        if len(members) == 1:
            collapsed.append(members[0])
            continue
        members_sorted = sorted(
            members,
            key=lambda m: (
                float(m.get("p_combined") or 0.0),
                float(m.get("p_pure") if m.get("p_pure") is not None else (m.get("p_combined") or 0.0)),
                -int(m["program_no"]),
            ),
            reverse=True,
        )
        rep = dict(members_sorted[0])
        sum_comb = min(0.99, sum(float(m.get("p_combined") or 0.0) for m in members_sorted))
        sum_pure = min(
            0.99,
            sum(
                float(m.get("p_pure") if m.get("p_pure") is not None else (m.get("p_combined") or 0.0))
                for m in members_sorted
            ),
        )
        rep["p_combined"] = sum_comb
        rep["p_pure"] = sum_pure
        if any(m.get("p_agf") is not None for m in members_sorted):
            sum_agf = min(0.99, sum(float(m.get("p_agf") or 0.0) for m in members_sorted))
            rep["p_agf"] = sum_agf
            rep["edge_pct"] = round(((sum_pure / max(1e-4, sum_agf)) - 1.0) * 100.0, 2)
        rep["ekuri_mates"] = [int(m["program_no"]) for m in members_sorted[1:]]
        collapsed.append(rep)
    return collapsed


def _dengeli_utility(runner: dict[str, Any]) -> float:
    pc = float(runner.get("p_combined") or 0.0)
    pp = float(runner.get("p_pure") if runner.get("p_pure") is not None else pc)
    return 0.85 * pc + 0.15 * pp


def _is_chaos_or_vulnerable_leg(active_by_prob: list[dict[str, Any]], entropy: float) -> bool:
    if entropy >= 1.75:
        return True
    if not active_by_prob:
        return False
    top = active_by_prob[0]
    top_p = float(top.get("p_combined") or 0.0)
    top_edge = float(top.get("edge_pct") or 0.0)
    return top_p < 0.28 or top_edge <= -10.0


def _genis_utility(runner: dict[str, Any], is_chaos_or_vuln: bool) -> float:
    pc = float(runner.get("p_combined") or 0.0)
    pp = float(runner.get("p_pure") if runner.get("p_pure") is not None else pc)
    edge = float(runner.get("edge_pct") or 0.0)
    base = 0.75 * pc + 0.25 * pp
    if edge >= 20.0 and pc >= 0.03:
        mult = 1.45 if is_chaos_or_vuln else 1.20
        return base * mult
    return base


def _rank_runners_for_tier(
    runners: list[dict[str, Any]],
    tier: str,
    *,
    base_selected: list[dict[str, Any]] | None = None,
    entropy: float = 0.0,
) -> list[dict[str, Any]]:
    """Order active runners according to coupon tier philosophy while preserving any base subset first."""
    active = _active_runners(runners)
    by_prob = sorted(
        active,
        key=lambda r: (
            float(r.get("p_combined") or 0.0),
            float(r.get("p_pure") if r.get("p_pure") is not None else (r.get("p_combined") or 0.0)),
            -int(r["program_no"]),
        ),
        reverse=True,
    )
    base_list = list(base_selected or [])
    base_nos = {int(r["program_no"]) for r in base_list}
    remaining = [r for r in by_prob if int(r["program_no"]) not in base_nos]

    if tier == "EKONOMIK":
        ordered_rem = remaining
    elif tier == "DENGELI":
        ordered_rem = sorted(
            remaining,
            key=lambda r: (
                _dengeli_utility(r),
                float(r.get("p_combined") or 0.0),
                -int(r["program_no"]),
            ),
            reverse=True,
        )
    else:
        chaos_or_vuln = _is_chaos_or_vulnerable_leg(by_prob, entropy)
        ordered_rem = sorted(
            remaining,
            key=lambda r: (
                _genis_utility(r, chaos_or_vuln),
                float(r.get("p_combined") or 0.0),
                -int(r["program_no"]),
            ),
            reverse=True,
        )
    return base_list + ordered_rem


def _compute_banko_scores(
    leg_runners: list[list[dict[str, Any]]],
    leg_entropies: list[float],
) -> list[tuple[float, float, int]]:
    """Rank legs by Banko (TEK) suitability: high top-1 probability + low entropy + non-negative edge."""
    scores: list[tuple[float, float, int]] = []
    for idx, (lr, ent) in enumerate(zip(leg_runners, leg_entropies)):
        ords = _rank_runners_for_tier(lr, "EKONOMIK")
        top_p = float(ords[0]["p_combined"]) if ords else 0.0
        top_edge = float(ords[0].get("edge_pct") or 0.0) if ords else 0.0
        score = top_p * 2.2 - float(ent) * 0.35 + (0.12 if top_edge >= 10.0 else 0.0)
        scores.append((score, top_p, idx))
    scores.sort(key=lambda t: (t[0], t[1], -t[2]), reverse=True)
    return scores


def _optimize_six_leg_allocation(
    leg_runners: list[list[dict[str, Any]]],
    leg_entropies: list[float],
    *,
    tier: str,
    budget_cap_tl: float,
    unit_cost_tl: float,
    base_selected: list[list[dict[str, Any]]] | None = None,
    banko_scores: list[tuple[float, float, int]] | None = None,
    max_combos_override: int | None = None,
) -> tuple[list[list[dict[str, Any]]], int, float, float]:
    """Exact discrete optimizer over 6 legs enforcing nested subset expansion when base_selected is provided."""
    max_combos = (
        max(1, int(max_combos_override))
        if max_combos_override is not None
        else max(1, int(math.floor(budget_cap_tl / max(0.05, unit_cost_tl))))
    )
    scores = banko_scores if banko_scores is not None else _compute_banko_scores(leg_runners, leg_entropies)

    ordered: list[list[dict[str, Any]]] = []
    chaos_flags: list[bool] = []
    for idx, (lr, ent) in enumerate(zip(leg_runners, leg_entropies)):
        base_r = base_selected[idx] if base_selected is not None else None
        by_prob = _rank_runners_for_tier(lr, "EKONOMIK")
        chaos_flags.append(_is_chaos_or_vulnerable_leg(by_prob, ent))
        ordered.append(_rank_runners_for_tier(lr, tier, base_selected=base_r, entropy=ent))

    # Minimum count per leg: 1 for EKONOMIK, len(base_selected[r]) for DENGELI / GENIS
    k_mins = [
        max(1, len(base_selected[i])) if base_selected is not None else 1
        for i in range(6)
    ]

    forced_teks: set[int] = set()
    primary_tek = scores[0][2]
    if tier == "EKONOMIK":
        forced_teks.add(primary_tek)
        if len(scores) > 1 and scores[1][0] > 0.10:
            forced_teks.add(scores[1][2])
    elif tier == "DENGELI":
        # Keep >= 1 TEK leg in DENGELI (primary TEK is guaranteed size 1 in EKONOMIK)
        if k_mins[primary_tek] == 1:
            forced_teks.add(primary_tek)
        else:
            for _, _, idx in scores:
                if k_mins[idx] == 1:
                    forced_teks.add(idx)
                    break

    max_per_leg = 5 if tier == "EKONOMIK" else (6 if tier == "DENGELI" else 9)
    k_ranges: list[list[int]] = []
    for idx, ords in enumerate(ordered):
        n_avail = max(1, len(ords))
        lo = min(k_mins[idx], n_avail)
        if idx in forced_teks:
            k_ranges.append([lo])
        else:
            hi = min(n_avail, max(max_per_leg, lo))
            k_ranges.append(list(range(lo, hi + 1)))

    # Precompute cumulative probability & tier-specific utility per leg and k
    cum_p: list[list[float]] = []
    cum_u: list[list[float]] = []
    for idx, ords in enumerate(ordered):
        cp: list[float] = []
        cu: list[float] = []
        acc_p = 0.0
        acc_u = 0.0
        is_chaos = chaos_flags[idx]
        for r in ords:
            pc = float(r.get("p_combined") or 0.0)
            acc_p += pc
            if tier == "EKONOMIK":
                u_val = max(1e-9, pc)
            elif tier == "DENGELI":
                u_val = max(1e-9, _dengeli_utility(r))
            else:
                u_val = max(1e-9, _genis_utility(r, is_chaos))
            acc_u += u_val
            cp.append(min(1.0, acc_p))
            cu.append(acc_u)
        cum_p.append(cp or [1.0])
        cum_u.append(cu or [1.0])

    # Suffix minimum combination product (critical when k_min > 1) and suffix max log objective
    suffix_min_k = [1] * 7
    suffix_max_obj = [0.0] * 7
    for i in range(5, -1, -1):
        suffix_min_k[i] = suffix_min_k[i + 1] * k_ranges[i][0]
        max_k = k_ranges[i][-1]
        if tier == "EKONOMIK":
            best_leg_obj = math.log(max(1e-9, cum_p[i][max_k - 1])) + 1e-4 * math.log(max(1e-9, cum_u[i][max_k - 1]))
        else:
            best_leg_obj = math.log(max(1e-9, cum_u[i][max_k - 1]))
        suffix_max_obj[i] = suffix_max_obj[i + 1] + best_leg_obj

    # Fallback baseline is always the minimum feasible selection (which equals base_selected when nested)
    best_ks = [kr[0] for kr in k_ranges]
    best_obj = -1e18
    best_prod = suffix_min_k[0]
    best_hit_p = 1.0
    for i in range(6):
        best_hit_p *= cum_p[i][best_ks[i] - 1]

    # Explore k in descending order so high-objective feasible solutions tighten pruning early
    k_ranges_desc = [list(reversed(kr)) for kr in k_ranges]
    current_ks = best_ks.copy()

    def _dfs(leg_idx: int, prod_k: int, obj_acc: float, log_p: float) -> None:
        nonlocal best_obj, best_ks, best_hit_p, best_prod
        if leg_idx == 6:
            if obj_acc > best_obj + 1e-12 or (abs(obj_acc - best_obj) <= 1e-12 and prod_k < best_prod):
                best_obj = obj_acc
                best_prod = prod_k
                best_ks = current_ks.copy()
                best_hit_p = math.exp(log_p)
            return
        if obj_acc + suffix_max_obj[leg_idx] < best_obj - 1e-12:
            return
        min_rest = suffix_min_k[leg_idx + 1]
        for k in k_ranges_desc[leg_idx]:
            new_prod = prod_k * k
            if new_prod * min_rest > max_combos:
                continue
            current_ks[leg_idx] = k
            p_log = math.log(max(1e-9, cum_p[leg_idx][k - 1]))
            u_log = math.log(max(1e-9, cum_u[leg_idx][k - 1]))
            leg_obj = (p_log + 1e-4 * u_log) if tier == "EKONOMIK" else u_log
            _dfs(leg_idx + 1, new_prod, obj_acc + leg_obj, log_p + p_log)

    if suffix_min_k[0] <= max_combos:
        _dfs(0, 1, 0.0, 0.0)

    selected_legs = [ordered[i][: best_ks[i]] for i in range(6)]
    total_combos = 1
    for k in best_ks:
        total_combos *= k
    total_cost = round(total_combos * unit_cost_tl, 2)
    return selected_legs, total_combos, total_cost, round(min(1.0, best_hit_p), 5)


def optimize_nested_three_tiers(
    leg_runners: list[list[dict[str, Any]]],
    leg_entropies: list[float],
    *,
    budgets: dict[str, float],
    unit_cost_tl: float,
) -> dict[str, tuple[list[list[dict[str, Any]]], int, float, float]]:
    """Build strictly nested 3-tier 6'lı allocations: S_r(EKONOMIK) ⊆ S_r(DENGELI) ⊆ S_r(GENIS) for r=1..6."""
    collapsed_legs = [_collapse_ekuri_runners(lr) for lr in leg_runners]
    unit = max(0.05, float(unit_cost_tl))
    cap_eko = float(budgets["EKONOMIK"])
    cap_den = float(budgets["DENGELI"])
    cap_gen = float(budgets["GENIS"])

    # Enforce monotonic combination caps so both budget caps and strict subset nesting hold even for inverted inputs
    max_combos_gen = max(1, int(math.floor(cap_gen / unit)))
    max_combos_den = min(max_combos_gen, max(1, int(math.floor(cap_den / unit))))
    max_combos_eko = min(max_combos_den, max(1, int(math.floor(cap_eko / unit))))

    scores = _compute_banko_scores(collapsed_legs, leg_entropies)

    eko_res = _optimize_six_leg_allocation(
        collapsed_legs,
        leg_entropies,
        tier="EKONOMIK",
        budget_cap_tl=cap_eko,
        unit_cost_tl=unit_cost_tl,
        base_selected=None,
        banko_scores=scores,
        max_combos_override=max_combos_eko,
    )
    den_res = _optimize_six_leg_allocation(
        collapsed_legs,
        leg_entropies,
        tier="DENGELI",
        budget_cap_tl=cap_den,
        unit_cost_tl=unit_cost_tl,
        base_selected=eko_res[0],
        banko_scores=scores,
        max_combos_override=max_combos_den,
    )
    gen_res = _optimize_six_leg_allocation(
        collapsed_legs,
        leg_entropies,
        tier="GENIS",
        budget_cap_tl=cap_gen,
        unit_cost_tl=unit_cost_tl,
        base_selected=den_res[0],
        banko_scores=scores,
        max_combos_override=max_combos_gen,
    )
    return {
        "EKONOMIK": eko_res,
        "DENGELI": den_res,
        "GENIS": gen_res,
    }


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
                leg_runners = [_collapse_ekuri_runners(r["runners"]) for r in altili_races]
                leg_entropies = [
                    compute_shannon_entropy([float(x["p_combined"]) for x in lr if not x.get("scratched")])
                    for lr in leg_runners
                ]

                nested_tiers = optimize_nested_three_tiers(
                    leg_runners,
                    leg_entropies,
                    budgets=caps,
                    unit_cost_tl=unit_cost_tl,
                )

                for tier in ("EKONOMIK", "DENGELI", "GENIS"):
                    cap = float(caps[tier])
                    sel_legs, combos, cost_tl, hit_p = nested_tiers[tier]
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
                        names = [
                            (
                                f"{x['program_no']} {x['horse_name']} [Eküri #{','.join(str(m) for m in x['ekuri_mates'])}] (%{float(x['p_combined'])*100:.1f})"
                                if x.get("ekuri_mates")
                                else f"{x['program_no']} {x['horse_name']} (%{float(x['p_combined'])*100:.1f})"
                            )
                            for x in sel
                        ]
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

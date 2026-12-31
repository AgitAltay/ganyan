"""Stern-adjusted Harville exotic probability calculator (İkili & Sıralı İkili)."""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

from backend.config import DEFAULT_STERN_GAMMA

DEFAULT_EXOTIC_TAKEOUT = 0.25
PROB_MIN = 1e-6
PROB_MAX = 0.98
EKURI_COUPLING_MULTIPLIER = 1.08


def _normalize_clipped(raw_vals: list[float]) -> list[float]:
    """Normalize probabilities to sum to 1.0 while strictly guarding [1e-6, 0.98] bounds."""
    n = len(raw_vals)
    if n == 0:
        return []
    cleaned = [
        min(PROB_MAX, max(PROB_MIN, float(v))) if math.isfinite(float(v)) else PROB_MIN
        for v in raw_vals
    ]
    total = sum(cleaned)
    if total <= 0.0:
        return [1.0 / n] * n
    probs = [v / total for v in cleaned]

    # Enforce strict [PROB_MIN, PROB_MAX] bounds while preserving sum == 1.0
    for _ in range(4):
        changed = False
        fixed = [False] * n
        fixed_sum = 0.0
        for idx, p in enumerate(probs):
            if p > PROB_MAX:
                probs[idx] = PROB_MAX
                fixed[idx] = True
                fixed_sum += PROB_MAX
                changed = True
            elif p < PROB_MIN:
                probs[idx] = PROB_MIN
                fixed[idx] = True
                fixed_sum += PROB_MIN
                changed = True
        if not changed:
            break
        free_indices = [idx for idx, is_f in enumerate(fixed) if not is_f]
        rem = max(0.0, 1.0 - fixed_sum)
        if not free_indices:
            s = sum(probs)
            probs = [p / s for p in probs]
            break
        free_sum = sum(probs[idx] for idx in free_indices)
        if free_sum > 0.0:
            for idx in free_indices:
                probs[idx] = rem * (probs[idx] / free_sum)
        else:
            for idx in free_indices:
                probs[idx] = rem / len(free_indices)
    return probs


def _de_couple_shared_ekuri_agf(
    raw_agf: list[float],
    pure_probs: list[float],
    ekuris: list[str | None],
) -> list[float]:
    """If TJK displays identical coupled group AGF on eküri stablemates, split mass by p_pure."""
    adjusted = list(raw_agf)
    groups: dict[str, list[int]] = defaultdict(list)
    for idx, eg in enumerate(ekuris):
        if eg:
            groups[eg].append(idx)

    for idxs in groups.values():
        if len(idxs) < 2:
            continue
        vals = [adjusted[i] for i in idxs]
        if max(vals) - min(vals) <= 1e-4 and vals[0] > PROB_MIN:
            group_mass = vals[0]
            pure_sum = sum(max(PROB_MIN, pure_probs[i]) for i in idxs)
            for i in idxs:
                adjusted[i] = max(PROB_MIN, group_mass * (max(PROB_MIN, pure_probs[i]) / pure_sum))
    return adjusted


def compute_harville_exotics(
    runners: list[dict[str, Any]],
    *,
    gamma: float = DEFAULT_STERN_GAMMA,
    top_n: int = 5,
    takeout: float = DEFAULT_EXOTIC_TAKEOUT,
) -> list[dict[str, Any]]:
    """Compute top Sıralı İkili (Exacta) and İkili (Quinella) pairs using Stern-Harville.

    Formula:
        P(1st = i, 2nd = j) = P_i * w_{i,j} / sum_{k != i} w_{i,k}
        where w_{i,j} = (P_j ** gamma) * c_{i,j}, with c_{i,j} accounting for eküri stable coupling.

    Value scoring evaluates expected net return after TJK exotic takeout (~25%):
        EV% = ((1 - takeout) * P_model / P_market - 1) * 100
    """
    active = [r for r in runners if not r.get("scratched") and float(r.get("p_combined") or 0.0) > 0.0]
    if len(active) < 2:
        return []

    eff_takeout = min(0.50, max(0.0, float(takeout)))
    payout_factor = 1.0 - eff_takeout
    ekuris = [str(r.get("ekuri_group")).strip() if r.get("ekuri_group") else None for r in active]

    probs = _normalize_clipped([float(r["p_combined"]) for r in active])
    pure_probs = _normalize_clipped(
        [float(r["p_pure"]) if (r.get("p_pure") is not None and float(r["p_pure"]) > 0.0) else float(r["p_combined"]) for r in active]
    )
    raw_agf = [
        float(r["p_agf"]) if (r.get("p_agf") is not None and float(r["p_agf"]) > 0.0) else float(r["p_combined"])
        for r in active
    ]
    agf_probs = _normalize_clipped(_de_couple_shared_ekuri_agf(raw_agf, pure_probs, ekuris))

    def _ordered_matrix(p_vec: list[float], apply_ekuri_coupling: bool = True) -> dict[tuple[int, int], float]:
        powered = [max(PROB_MIN, min(PROB_MAX, p)) ** gamma for p in p_vec]
        mat: dict[tuple[int, int], float] = {}
        n_r = len(p_vec)
        for i in range(n_r):
            weights: list[float] = []
            for j in range(n_r):
                if i == j:
                    weights.append(0.0)
                    continue
                couple = (
                    EKURI_COUPLING_MULTIPLIER
                    if (apply_ekuri_coupling and ekuris[i] is not None and ekuris[i] == ekuris[j])
                    else 1.0
                )
                weights.append(powered[j] * couple)
            denom = max(1e-12, sum(weights))
            for j in range(n_r):
                if i == j:
                    continue
                mat[(i, j)] = p_vec[i] * (weights[j] / denom)
        return mat

    comb_mat = _ordered_matrix(probs, apply_ekuri_coupling=True)
    agf_mat = _ordered_matrix(agf_probs, apply_ekuri_coupling=False)

    sirali_items: list[dict[str, Any]] = []
    for (i, j), p_ij in comb_mat.items():
        pi_no = int(active[i]["program_no"])
        pj_no = int(active[j]["program_no"])
        p_mkt = max(PROB_MIN, agf_mat[(i, j)])
        net_ev_pct = ((payout_factor * (p_ij / p_mkt)) - 1.0) * 100.0
        ekuri_tag = " [Eküri]" if (ekuris[i] is not None and ekuris[i] == ekuris[j]) else ""
        sirali_items.append(
            {
                "bet_type": "SIRALI_IKILI",
                "combo": f"{pi_no}/{pj_no}",
                "probability": round(p_ij, 5),
                "fair_odds": round(1.0 / max(1e-5, p_ij), 2),
                "value_score": round(net_ev_pct, 2),
                "rationale": (
                    f"{pi_no} ({active[i]['horse_name']}) 1. → {pj_no} ({active[j]['horse_name']}) 2.{ekuri_tag} "
                    f"| Stern-Harville %{p_ij*100:.1f} | Net EV {net_ev_pct:+.1f}% (%{int(round(eff_takeout*100))} kesinti)"
                ),
            }
        )

    ikili_items: list[dict[str, Any]] = []
    n = len(active)
    for i in range(n):
        for j in range(i + 1, n):
            p_unord = comb_mat[(i, j)] + comb_mat[(j, i)]
            p_agf_u = max(PROB_MIN, agf_mat[(i, j)] + agf_mat[(j, i)])
            net_ev_pct = ((payout_factor * (p_unord / p_agf_u)) - 1.0) * 100.0
            no_a, no_b = sorted((int(active[i]["program_no"]), int(active[j]["program_no"])))
            ekuri_tag = " [Eküri]" if (ekuris[i] is not None and ekuris[i] == ekuris[j]) else ""
            ikili_items.append(
                {
                    "bet_type": "IKILI",
                    "combo": f"{no_a}/{no_b}",
                    "probability": round(p_unord, 5),
                    "fair_odds": round(1.0 / max(1e-5, p_unord), 2),
                    "value_score": round(net_ev_pct, 2),
                    "rationale": (
                        f"{active[i]['program_no']} {active[i]['horse_name']} & "
                        f"{active[j]['program_no']} {active[j]['horse_name']} ilk 2'de{ekuri_tag} "
                        f"| Olasılık %{p_unord*100:.1f} | Net EV {net_ev_pct:+.1f}%"
                    ),
                }
            )

    sirali_items.sort(key=lambda x: x["probability"], reverse=True)
    ikili_items.sort(key=lambda x: x["probability"], reverse=True)
    return ikili_items[:top_n] + sirali_items[:top_n]

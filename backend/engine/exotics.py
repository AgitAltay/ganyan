"""Stern-adjusted Harville exotic probability calculator (İkili & Sıralı İkili)."""

from __future__ import annotations

from typing import Any

from backend.config import DEFAULT_STERN_GAMMA


def compute_harville_exotics(
    runners: list[dict[str, Any]],
    *,
    gamma: float = DEFAULT_STERN_GAMMA,
    top_n: int = 5,
) -> list[dict[str, Any]]:
    """Compute top Sıralı İkili (Exacta) and İkili (Quinella) pairs using Stern-Harville.

    Formula:
        P(1st = i, 2nd = j) = P_i * (P_j ** gamma) / sum_{k != i} (P_k ** gamma)
    """
    active = [r for r in runners if not r.get("scratched") and float(r.get("p_combined", 0.0)) > 0]
    if len(active) < 2:
        return []

    probs = [float(r["p_combined"]) for r in active]
    total_p = sum(probs)
    probs = [p / total_p for p in probs]

    agf_raw = [max(0.005, float(r.get("p_agf") or r["p_combined"])) for r in active]
    agf_sum = sum(agf_raw)
    agf_probs = [p / agf_sum for p in agf_raw]

    pure_raw = [max(0.005, float(r.get("p_pure") or r["p_combined"])) for r in active]
    pure_sum = sum(pure_raw)
    pure_probs = [p / pure_sum for p in pure_raw]

    def _ordered_matrix(p_vec: list[float]) -> dict[tuple[int, int], float]:
        powered = [p ** gamma for p in p_vec]
        total_pow = sum(powered)
        mat: dict[tuple[int, int], float] = {}
        for i in range(len(p_vec)):
            denom = max(1e-12, total_pow - powered[i])
            for j in range(len(p_vec)):
                if i == j:
                    continue
                mat[(i, j)] = p_vec[i] * (powered[j] / denom)
        return mat

    comb_mat = _ordered_matrix(probs)
    pure_mat = _ordered_matrix(pure_probs)
    agf_mat = _ordered_matrix(agf_probs)

    sirali_items: list[dict[str, Any]] = []
    for (i, j), p_ij in comb_mat.items():
        pi_no = int(active[i]["program_no"])
        pj_no = int(active[j]["program_no"])
        edge_ratio = pure_mat[(i, j)] / max(1e-6, agf_mat[(i, j)])
        sirali_items.append(
            {
                "bet_type": "SIRALI_IKILI",
                "combo": f"{pi_no}/{pj_no}",
                "probability": round(p_ij, 5),
                "fair_odds": round(1.0 / max(1e-5, p_ij), 2),
                "value_score": round((edge_ratio - 1.0) * 100.0, 2),
                "rationale": (
                    f"{pi_no} ({active[i]['horse_name']}) 1. → {pj_no} ({active[j]['horse_name']}) 2. "
                    f"| Stern-Harville %{p_ij*100:.1f} | Edge {(edge_ratio-1)*100:+.0f}%"
                ),
            }
        )

    ikili_items: list[dict[str, Any]] = []
    n = len(active)
    for i in range(n):
        for j in range(i + 1, n):
            p_unord = comb_mat[(i, j)] + comb_mat[(j, i)]
            p_pure_u = pure_mat[(i, j)] + pure_mat[(j, i)]
            p_agf_u = agf_mat[(i, j)] + agf_mat[(j, i)]
            edge_ratio = p_pure_u / max(1e-6, p_agf_u)
            no_a, no_b = sorted((int(active[i]["program_no"]), int(active[j]["program_no"])))
            ikili_items.append(
                {
                    "bet_type": "IKILI",
                    "combo": f"{no_a}/{no_b}",
                    "probability": round(p_unord, 5),
                    "fair_odds": round(1.0 / max(1e-5, p_unord), 2),
                    "value_score": round((edge_ratio - 1.0) * 100.0, 2),
                    "rationale": (
                        f"{active[i]['program_no']} {active[i]['horse_name']} & "
                        f"{active[j]['program_no']} {active[j]['horse_name']} ilk 2'de "
                        f"| Olasılık %{p_unord*100:.1f} | Değer {(edge_ratio-1)*100:+.0f}%"
                    ),
                }
            )

    sirali_items.sort(key=lambda x: x["probability"], reverse=True)
    ikili_items.sort(key=lambda x: x["probability"], reverse=True)
    return ikili_items[:top_n] + sirali_items[:top_n]

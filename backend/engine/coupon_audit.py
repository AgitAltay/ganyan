"""Historical Coupon Retro-Analyzer & Dominance/Near-Miss Diagnostics."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from backend.config import DB_PATH, MEMORY_DIR
from backend.db.schema import get_connection

SIX_LI_TIERS = ("EKONOMIK", "DENGELI", "GENIS")
ALL_TIERS = ("EKONOMIK", "DENGELI", "GENIS", "VALUE_TEK", "VALUE_IKILI")
RANK_BUCKETS = ("1", "2", "3", "4", "5", "6+")
EDGE_BUCKETS = (
    "negative (<-10%)",
    "neutral (-10% to +10%)",
    "mild_value (+10% to +25%)",
    "strong_value (+25% to +50%)",
    "extreme_value (>=+50%)",
)


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _normalize_tier_filter(tier_filter: str | Iterable[str] | None) -> set[str] | None:
    if tier_filter is None:
        return None
    if isinstance(tier_filter, str):
        return {tier_filter.strip().upper()}
    out = {str(t).strip().upper() for t in tier_filter if str(t).strip()}
    return out or None


def _normalize_strategy(leg: dict[str, Any]) -> str:
    sel_nos = leg.get("program_nos") or []
    raw = str(leg.get("strategy") or "").upper()
    if len(sel_nos) == 1 or "TEK" in raw or "BANKO" in raw:
        return "TEK (BANKO)"
    if len(sel_nos) <= 3 or "DAR" in raw:
        return "DAR ÇATI"
    return "GENİŞ"


def _bucket_rank(rank: int | None) -> str:
    if rank is None or rank <= 0:
        return "unknown"
    if rank >= 6:
        return "6+"
    return str(rank)


def _bucket_edge(edge_pct: float | None) -> str:
    if edge_pct is None:
        return "unknown"
    e = float(edge_pct)
    if e < -10.0:
        return "negative (<-10%)"
    if e < 10.0:
        return "neutral (-10% to +10%)"
    if e < 25.0:
        return "mild_value (+10% to +25%)"
    if e < 50.0:
        return "strong_value (+25% to +50%)"
    return "extreme_value (>=+50%)"


def _effective_leg_nos(
    selected_nos: list[int],
    race_entries: list[dict[str, Any]],
) -> set[int]:
    """Apply official TJK Koşmaz -> AGF#1 substitution and Eküri stablemate rules."""
    by_no = {int(e["program_no"]): e for e in race_entries}
    active = [e for e in race_entries if not e.get("scratched")]
    if not active:
        return {int(x) for x in selected_nos}

    agf_sorted = sorted(
        active,
        key=lambda e: (
            -(float(e["agf_pct_1"]) if e.get("agf_pct_1") is not None else -1.0),
            -(float(e.get("p_combined") or 0.0)),
            int(e["program_no"]),
        ),
    )
    agf_fav_no = int(agf_sorted[0]["program_no"])

    effective: set[int] = set()
    for pno in selected_nos:
        entry = by_no.get(int(pno))
        if entry is None or entry.get("scratched"):
            effective.add(agf_fav_no)
        else:
            effective.add(int(pno))

    ekuri_groups = {
        str(by_no[p]["ekuri_group"])
        for p in list(effective)
        if p in by_no and by_no[p].get("ekuri_group")
    }
    if ekuri_groups:
        for e in active:
            if e.get("ekuri_group") and str(e["ekuri_group"]) in ekuri_groups:
                effective.add(int(e["program_no"]))

    return effective


def _load_race_context(conn, race_id: int) -> dict[str, Any]:
    """Load race metadata, active entries with latest predictions, model ranks, and AGF ranks."""
    race_row = conn.execute(
        """
        SELECT r.*, t.name AS track_name
        FROM races r
        JOIN tracks t ON t.id = r.track_id
        WHERE r.id = ?
        """,
        (race_id,),
    ).fetchone()
    entries = [
        dict(r)
        for r in conn.execute(
            """
            SELECT
                re.id AS entry_id, re.race_id, re.program_no, re.start_gate,
                re.scratched, re.ekuri_group, re.agf_pct_1, re.agf_rank_1,
                re.closing_ganyan, re.finish_position,
                h.name AS horse_name,
                p.model_version, p.p_pure, p.p_agf, p.p_combined,
                p.edge_pct, p.running_style
            FROM race_entries re
            JOIN horses h ON h.id = re.horse_id
            LEFT JOIN predictions p ON p.race_entry_id = re.id AND p.id = (
                SELECT p2.id FROM predictions p2
                WHERE p2.race_entry_id = re.id
                ORDER BY p2.created_at DESC, p2.id DESC
                LIMIT 1
            )
            WHERE re.race_id = ?
            ORDER BY re.program_no ASC
            """,
            (race_id,),
        ).fetchall()
    ]

    active = [e for e in entries if not e.get("scratched")]
    # Rank active runners with predictions by p_combined DESC, program_no ASC
    scored = [e for e in active if e.get("p_combined") is not None]
    scored_sorted = sorted(
        scored,
        key=lambda e: (-float(e["p_combined"]), int(e["program_no"])),
    )
    model_rank_by_no: dict[int, int] = {
        int(e["program_no"]): idx for idx, e in enumerate(scored_sorted, start=1)
    }
    ordered_model_nos: list[int] = [int(e["program_no"]) for e in scored_sorted]

    # AGF rank lookup (prefer stored agf_rank_1, fallback to agf_pct_1 ordering)
    agf_rank_by_no: dict[int, int] = {}
    agf_with_pct = [e for e in active if e.get("agf_pct_1") is not None]
    agf_sorted = sorted(
        agf_with_pct,
        key=lambda e: (-float(e["agf_pct_1"]), int(e["program_no"])),
    )
    fallback_agf_rank = {int(e["program_no"]): idx for idx, e in enumerate(agf_sorted, start=1)}
    for e in active:
        pno = int(e["program_no"])
        if e.get("agf_rank_1") is not None and int(e["agf_rank_1"]) > 0:
            agf_rank_by_no[pno] = int(e["agf_rank_1"])
        elif pno in fallback_agf_rank:
            agf_rank_by_no[pno] = fallback_agf_rank[pno]

    winners = [e for e in active if e.get("finish_position") == 1]
    by_no = {int(e["program_no"]): e for e in entries}

    return {
        "race": dict(race_row) if race_row else None,
        "entries": entries,
        "by_no": by_no,
        "winners": winners,
        "model_rank_by_no": model_rank_by_no,
        "ordered_model_nos": ordered_model_nos,
        "agf_rank_by_no": agf_rank_by_no,
    }


def _format_bucket_counts(
    counts: dict[str, int],
    total: int,
    ordered_keys: Iterable[str] | None = None,
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    keys = list(ordered_keys) if ordered_keys is not None else sorted(counts.keys(), key=lambda k: (-counts[k], k))
    for k in keys:
        c = int(counts.get(k, 0))
        out[k] = {
            "count": c,
            "pct": round((c / total) * 100.0, 2) if total > 0 else 0.0,
        }
    # Include any extra keys (e.g. "unknown") if non-zero
    for k, c in counts.items():
        if k not in out and c > 0:
            out[k] = {
                "count": int(c),
                "pct": round((c / total) * 100.0, 2) if total > 0 else 0.0,
            }
    return out


def _build_recommendations_tr(
    tier_summary: dict[str, Any],
    dominance_violations: dict[str, Any],
    miss_diagnostics: dict[str, Any],
    near_miss_5of6: list[dict[str, Any]],
) -> list[str]:
    recs: list[str] = []

    dom_cnt = dominance_violations["count"]
    sub_cnt = dominance_violations.get("subset_violation_cards", 0)
    if dom_cnt > 0 or sub_cnt > 0:
        recs.append(
            f"Kademe İnversiyonu / Alt-Küme İhlali: {dom_cnt} kartta üst kademe (DENGELİ/GENİŞ) alt kademeyi "
            f"kapsayamadığı için daha düşük bütçeli kupon kazanırken yüksek bütçeli kupon kaybetti "
            f"({sub_cnt} kartta alt-küme ihlali). S_r(EKONOMIK) ⊆ S_r(DENGELI) ⊆ S_r(GENIS) katı iç-içe "
            f"kurgu zorunlu tutulmalıdır."
        )
    else:
        recs.append(
            "Kademe Monotonluğu Doğrulandı: İncelenen dönem boyunca EKONOMIK ⊆ DENGELI ⊆ GENIS kademe "
            "inversiyonu tespit edilmedi."
        )

    strat = miss_diagnostics.get("by_strategy", {})
    tek_stats = strat.get("TEK (BANKO)", {})
    dar_stats = strat.get("DAR ÇATI", {})
    if tek_stats.get("total_legs", 0) > 0 and tek_stats.get("miss_rate_pct", 0.0) >= 45.0:
        recs.append(
            f"Banko (TEK) İsabet Baskısı: TEK geçilen {tek_stats['total_legs']} ayağın "
            f"{tek_stats['missed_legs']} tanesi (%{tek_stats['miss_rate_pct']:.1f}) yattı. "
            f"Entropisi yüksek veya AGF edge'i negatif (<-10%) ayaklarda ikinci TEK zorlaması yerine "
            f"en yüksek olasılıklı tek ayağa odaklanılmalıdır."
        )
    elif dar_stats.get("missed_legs", 0) > 0:
        recs.append(
            f"Dar Çatı Ayak Dağılımı: Kaçan ayakların %{dar_stats.get('share_of_misses_pct', 0.0):.1f} "
            f"kısmı DAR ÇATI (2-3 at) ayaklarda gerçekleşti ({dar_stats['missed_legs']}/{dar_stats['total_legs']})."
        )

    rank_dist = miss_diagnostics.get("by_model_rank", {})
    total_missed = miss_diagnostics.get("total_missed_legs", 0)
    if total_missed > 0:
        r2_r4 = sum(rank_dist.get(k, {}).get("count", 0) for k in ("2", "3", "4"))
        r6p = rank_dist.get("6+", {}).get("count", 0)
        r2_r4_pct = round((r2_r4 / total_missed) * 100.0, 1)
        r6p_pct = round((r6p / total_missed) * 100.0, 1)
        recs.append(
            f"Model Sırası Analizi: Kaçan {total_missed} ayağın %{r2_r4_pct:.1f}'inde kazanan at "
            f"modelin 2.-4. sırasındaydı (6+ sıra sürpriz oranı %{r6p_pct:.1f}). DENGELİ kademede "
            f"2.-4. model sıralarını sistematik kapsamak ROI verimliliğini doğrudan artırır."
        )

    edge_dist = miss_diagnostics.get("by_edge_bucket", {})
    if total_missed > 0:
        val_missed = sum(
            edge_dist.get(k, {}).get("count", 0)
            for k in ("strong_value (+25% to +50%)", "extreme_value (>=+50%)")
        )
        val_pct = round((val_missed / total_missed) * 100.0, 1)
        if val_pct >= 20.0:
            recs.append(
                f"Pozitif Edge Sürpriz Kaçışı: Kaçan ayakların %{val_pct:.1f}'ini >=+%25 Edge'li değer atları "
                f"kazandı. GENİŞ kademede yüksek entropili ve kırılgan favorili ayaklara >=+%20 Edge "
                f"değer bombalarının öncelikli eklenmesi gereklidir."
            )

    if near_miss_5of6:
        with_cost = [x for x in near_miss_5of6 if x.get("counterfactual_extra_cost_tl") is not None]
        avg_extra = (
            round(sum(x["counterfactual_extra_cost_tl"] for x in with_cost) / len(with_cost), 2)
            if with_cost
            else 0.0
        )
        cheap_rescues = [x for x in with_cost if x["counterfactual_extra_cost_tl"] <= 250.0]
        rank_3_4_rescues = [
            x for x in near_miss_5of6 if x.get("winner_model_rank") is not None and x["winner_model_rank"] <= 4
        ]
        recs.append(
            f"Tek Ayaktan Yatan (5/6) Kurtarma Potansiyeli: Toplam {len(near_miss_5of6)} adet 5/6 kupon "
            f"bulundu; bunların {len(rank_3_4_rescues)} tanesinde yatan ayağın kazananı modelin ilk 4 "
            f"sırasındaydı. Ortalama karşı-olgusal ek maliyet {avg_extra:.2f} TL olup "
            f"{len(cheap_rescues)} kupon <=250 TL ek bütçe ile 6/6'ya dönebilirdi."
        )

    # Best performing tier note
    active_tiers = [(t, s) for t, s in tier_summary.items() if s.get("count", 0) > 0]
    if active_tiers:
        best_tier, best_stats = max(active_tiers, key=lambda kv: kv[1]["roi_pct"])
        recs.append(
            f"Kademe ROI Özeti: En yüksek getiri {best_tier} kademesinde gerçekleşti "
            f"(ROI %{best_stats['roi_pct']:+.1f}, Net {best_stats['net_pnl_tl']:+.2f} TL, "
            f"İsabet {best_stats['hits']}/{best_stats['count']})."
        )

    return recs


def analyze_historical_coupons(
    *,
    db_path: Path | str | None = None,
    tier_filter: str | Iterable[str] | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    """Run a comprehensive retrospective audit over all settled historical coupons."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    allowed_tiers = _normalize_tier_filter(tier_filter)

    conn = get_connection(target_db)
    try:
        where_clauses = ["c.status != 'pending'"]
        params: list[Any] = []
        if date_from:
            where_clauses.append("c.race_date >= ?")
            params.append(str(date_from))
        if date_to:
            where_clauses.append("c.race_date <= ?")
            params.append(str(date_to))
        if allowed_tiers:
            placeholders = ",".join("?" for _ in sorted(allowed_tiers))
            where_clauses.append(f"c.tier IN ({placeholders})")
            params.extend(sorted(allowed_tiers))

        sql = f"""
            SELECT
                c.*,
                t.name AS track_name
            FROM coupons c
            JOIN tracks t ON t.id = c.track_id
            WHERE {' AND '.join(where_clauses)}
            ORDER BY c.race_date ASC, c.track_id ASC, c.altili_no ASC, c.tier ASC
        """
        coupon_rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

        # Preload official 6'lı payouts indexed by (race_date, track_id, pool_type)
        payout_rows = conn.execute(
            "SELECT race_date, track_id, pool_type, payout_tl FROM race_payouts WHERE pool_type LIKE '6li%'"
        ).fetchall()
        six_payouts: dict[tuple[str, int, str], float] = {}
        six_payouts_any: dict[tuple[str, int], float] = {}
        for pr in payout_rows:
            rd = str(pr["race_date"])
            tid = int(pr["track_id"])
            val = float(pr["payout_tl"])
            six_payouts[(rd, tid, str(pr["pool_type"]))] = val
            six_payouts_any.setdefault((rd, tid), val)

        # Initialize tier_summary
        tiers_to_init = [t for t in ALL_TIERS if allowed_tiers is None or t in allowed_tiers]
        tier_acc: dict[str, dict[str, Any]] = {
            t: {
                "count": 0,
                "hits": 0,
                "partial_hits": 0,
                "total_staked_tl": 0.0,
                "total_payout_tl": 0.0,
                "leg_distribution": {"6/6": 0, "5/6": 0, "4/6": 0, "<=3/6": 0},
            }
            for t in tiers_to_init
        }

        race_cache: dict[int, dict[str, Any]] = {}

        def get_race_ctx(race_id: int) -> dict[str, Any]:
            if race_id not in race_cache:
                race_cache[race_id] = _load_race_context(conn, race_id)
            return race_cache[race_id]

        # Track 6'lı cards for dominance & subset checks
        # Key: (race_date, track_id, altili_no, model_version)
        six_cards: dict[tuple[str, int, int, str], dict[str, Any]] = {}

        # Miss diagnostic accumulators
        total_6li_legs = 0
        total_missed_legs = 0
        strat_total: dict[str, int] = defaultdict(int)
        strat_missed: dict[str, int] = defaultdict(int)
        model_rank_missed: dict[str, int] = defaultdict(int)
        agf_rank_missed: dict[str, int] = defaultdict(int)
        style_missed: dict[str, int] = defaultdict(int)
        edge_missed: dict[str, int] = defaultdict(int)

        near_miss_5of6: list[dict[str, Any]] = []

        for c in coupon_rows:
            tier = str(c["tier"])
            if tier not in tier_acc:
                tier_acc[tier] = {
                    "count": 0,
                    "hits": 0,
                    "partial_hits": 0,
                    "total_staked_tl": 0.0,
                    "total_payout_tl": 0.0,
                    "leg_distribution": {"6/6": 0, "5/6": 0, "4/6": 0, "<=3/6": 0},
                }

            acc = tier_acc[tier]
            staked = float(c["total_cost_tl"] or 0.0)
            payout = float(c["actual_payout_tl"] or 0.0)
            status = str(c["status"] or "")
            acc["count"] += 1
            if status == "won":
                acc["hits"] += 1
            elif status == "partial":
                acc["partial_hits"] += 1
            acc["total_staked_tl"] += staked
            acc["total_payout_tl"] += payout

            if tier not in SIX_LI_TIERS:
                continue

            legs = json.loads(c["legs_json"] or "[]")
            # Evaluate each leg (respecting stored `won`, with TJK rule fallback)
            leg_evals: list[dict[str, Any]] = []
            computed_legs_won = 0
            for idx, leg in enumerate(legs, start=1):
                rid = int(leg["race_id"])
                ctx = get_race_ctx(rid)
                sel_nos = [int(x) for x in (leg.get("program_nos") or [])]
                strategy = _normalize_strategy(leg)
                if isinstance(leg.get("won"), bool):
                    hit = bool(leg["won"])
                else:
                    eff = _effective_leg_nos(sel_nos, ctx["entries"])
                    win_set = {int(w["program_no"]) for w in ctx["winners"]}
                    if not win_set and leg.get("winning_nos"):
                        win_set = {int(x) for x in leg["winning_nos"]}
                    hit = bool(eff & win_set)

                if hit:
                    computed_legs_won += 1
                leg_evals.append(
                    {
                        "leg_no": int(leg.get("leg") or idx),
                        "race_id": rid,
                        "leg": leg,
                        "ctx": ctx,
                        "sel_nos": sel_nos,
                        "strategy": strategy,
                        "hit": hit,
                    }
                )

            legs_won = int(c["legs_won"]) if c.get("legs_won") is not None else computed_legs_won
            # If legs_json explicitly evaluated legs, stay consistent when legs_won matches count
            if len(leg_evals) == 6 and computed_legs_won != legs_won and all(
                isinstance(le["leg"].get("won"), bool) for le in leg_evals
            ):
                legs_won = computed_legs_won

            if legs_won >= 6:
                acc["leg_distribution"]["6/6"] += 1
            elif legs_won == 5:
                acc["leg_distribution"]["5/6"] += 1
            elif legs_won == 4:
                acc["leg_distribution"]["4/6"] += 1
            else:
                acc["leg_distribution"]["<=3/6"] += 1

            card_key = (str(c["race_date"]), int(c["track_id"]), int(c["altili_no"]), str(c["model_version"]))
            card_entry = six_cards.setdefault(
                card_key,
                {
                    "race_date": str(c["race_date"]),
                    "track_id": int(c["track_id"]),
                    "track_name": str(c["track_name"]),
                    "altili_no": int(c["altili_no"]),
                    "model_version": str(c["model_version"]),
                    "tiers": {},
                },
            )
            card_entry["tiers"][tier] = {
                "status": status,
                "legs_won": legs_won,
                "leg_sets": [set(le["sel_nos"]) for le in leg_evals],
            }

            # Leg-level miss diagnostics
            missed_evals: list[dict[str, Any]] = []
            for le in leg_evals:
                total_6li_legs += 1
                strat_total[le["strategy"]] += 1
                if not le["hit"]:
                    total_missed_legs += 1
                    strat_missed[le["strategy"]] += 1
                    missed_evals.append(le)

                    ctx = le["ctx"]
                    winner = _pick_primary_winner(ctx, le["leg"])
                    if winner is not None:
                        w_no = int(winner["program_no"])
                        w_mrank = ctx["model_rank_by_no"].get(w_no)
                        w_arank = ctx["agf_rank_by_no"].get(w_no)
                        w_style = str(winner.get("running_style") or "BILINMIYOR")
                        w_edge = winner.get("edge_pct")
                    else:
                        w_mrank = None
                        w_arank = None
                        w_style = "BILINMIYOR"
                        w_edge = None

                    model_rank_missed[_bucket_rank(w_mrank)] += 1
                    agf_rank_missed[_bucket_rank(w_arank)] += 1
                    style_missed[w_style] += 1
                    edge_missed[_bucket_edge(w_edge)] += 1

            # 5/6 ("Tek Ayaktan Yatan") counterfactual rescue analysis
            if legs_won == 5 and len(leg_evals) == 6 and len(missed_evals) == 1:
                me = missed_evals[0]
                ctx = me["ctx"]
                leg_dict = me["leg"]
                winner = _pick_primary_winner(ctx, leg_dict)
                w_no = int(winner["program_no"]) if winner is not None else None
                w_name = str(winner["horse_name"]) if winner is not None else None
                w_mrank = ctx["model_rank_by_no"].get(w_no) if w_no is not None else None
                w_arank = ctx["agf_rank_by_no"].get(w_no) if w_no is not None else None
                w_pcomb = round(float(winner["p_combined"]), 4) if (winner and winner.get("p_combined") is not None) else None
                w_edge = round(float(winner["edge_pct"]), 2) if (winner and winner.get("edge_pct") is not None) else None
                w_style = str(winner.get("running_style") or "BILINMIYOR") if winner else None
                w_ganyan = (
                    round(float(winner["closing_ganyan"]), 2)
                    if (winner and winner.get("closing_ganyan") is not None)
                    else None
                )

                sel_set = set(me["sel_nos"])
                k_m = max(1, len(sel_set))
                other_prod = 1
                for other_le in leg_evals:
                    if other_le is not me:
                        other_prod *= max(1, len(other_le["sel_nos"]))

                unit_cost = float(c["unit_cost_tl"] or 1.25)
                cur_combos = int(c["total_combinations"] or (other_prod * k_m))

                if w_mrank is not None:
                    top_r_nos = set(ctx["ordered_model_nos"][:w_mrank])
                    union_count = len(sel_set | top_r_nos)
                    extra_horses = max(1, union_count - k_m)
                    extra_combos = other_prod * extra_horses
                    extra_cost_tl = round(extra_combos * unit_cost, 2)
                    cf_total_cost_tl = round((cur_combos + extra_combos) * unit_cost, 2)
                else:
                    extra_horses = None
                    extra_combos = None
                    extra_cost_tl = None
                    cf_total_cost_tl = None

                rd = str(c["race_date"])
                tid = int(c["track_id"])
                altili_no = int(c["altili_no"])
                official_payout = six_payouts.get((rd, tid, f"6li_{altili_no}")) or six_payouts_any.get((rd, tid))
                cf_net_pnl = (
                    round(official_payout - cf_total_cost_tl, 2)
                    if (official_payout is not None and cf_total_cost_tl is not None)
                    else None
                )

                race_meta = ctx.get("race") or {}
                near_miss_5of6.append(
                    {
                        "coupon_id": int(c["id"]),
                        "race_date": rd,
                        "track_id": tid,
                        "track_name": str(c["track_name"]),
                        "altili_no": altili_no,
                        "tier": tier,
                        "model_version": str(c["model_version"]),
                        "total_combinations": cur_combos,
                        "unit_cost_tl": unit_cost,
                        "total_cost_tl": round(staked, 2),
                        "missed_leg": me["leg_no"],
                        "race_id": me["race_id"],
                        "race_number": int(leg_dict.get("race_number") or race_meta.get("race_number") or 0),
                        "breed": str(leg_dict.get("breed") or race_meta.get("breed") or ""),
                        "distance_m": int(leg_dict.get("distance_m") or race_meta.get("distance_m") or 0),
                        "surface": str(leg_dict.get("surface") or race_meta.get("surface") or ""),
                        "leg_strategy": me["strategy"],
                        "selected_count": k_m,
                        "selected_program_nos": me["sel_nos"],
                        "winner_program_no": w_no,
                        "winner_horse_name": w_name,
                        "winner_model_rank": w_mrank,
                        "winner_agf_rank": w_arank,
                        "winner_p_combined": w_pcomb,
                        "winner_edge_pct": w_edge,
                        "winner_running_style": w_style,
                        "winner_closing_ganyan": w_ganyan,
                        "extra_horses_needed": extra_horses,
                        "counterfactual_extra_combinations": extra_combos,
                        "counterfactual_extra_cost_tl": extra_cost_tl,
                        "counterfactual_total_cost_tl": cf_total_cost_tl,
                        "official_6li_payout_tl": round(official_payout, 2) if official_payout is not None else None,
                        "counterfactual_net_pnl_tl": cf_net_pnl,
                    }
                )

        # Finalize tier_summary metrics
        tier_summary: dict[str, dict[str, Any]] = {}
        for t, acc in tier_acc.items():
            cnt = acc["count"]
            staked = round(acc["total_staked_tl"], 2)
            payout = round(acc["total_payout_tl"], 2)
            net_pnl = round(payout - staked, 2)
            roi = round((net_pnl / staked) * 100.0, 2) if staked > 0 else 0.0
            tier_summary[t] = {
                "count": cnt,
                "hits": acc["hits"],
                "partial_hits": acc["partial_hits"],
                "hit_rate_pct": round((acc["hits"] / cnt) * 100.0, 2) if cnt > 0 else 0.0,
                "total_staked_tl": staked,
                "total_payout_tl": payout,
                "net_pnl_tl": net_pnl,
                "roi_pct": roi,
                "leg_distribution": acc["leg_distribution"],
            }

        # Evaluate dominance violations & subset violations across 6'lı cards
        dom_items: list[dict[str, Any]] = []
        subset_violation_cards = 0
        for card in sorted(six_cards.values(), key=lambda x: (x["race_date"], x["track_id"], x["altili_no"])):
            tmap = card["tiers"]
            eko = tmap.get("EKONOMIK")
            den = tmap.get("DENGELI")
            gen = tmap.get("GENIS")

            # Check strict subset nesting S_r(EKO) <= S_r(DEN) <= S_r(GEN)
            has_subset_violation = False
            if eko and den and len(eko["leg_sets"]) == len(den["leg_sets"]):
                if any(not (es <= ds) for es, ds in zip(eko["leg_sets"], den["leg_sets"])):
                    has_subset_violation = True
            if den and gen and len(den["leg_sets"]) == len(gen["leg_sets"]):
                if any(not (ds <= gs) for ds, gs in zip(den["leg_sets"], gen["leg_sets"])):
                    has_subset_violation = True
            if eko and gen and len(eko["leg_sets"]) == len(gen["leg_sets"]):
                if any(not (es <= gs) for es, gs in zip(eko["leg_sets"], gen["leg_sets"])):
                    has_subset_violation = True
            if has_subset_violation:
                subset_violation_cards += 1

            eko_won = bool(eko and eko["status"] == "won")
            den_won = bool(den and den["status"] == "won")
            gen_won = bool(gen and gen["status"] == "won")

            v_types: list[str] = []
            if eko_won and den is not None and not den_won:
                v_types.append("EKONOMIK_WON_DENGELI_LOST")
            if eko_won and gen is not None and not gen_won:
                v_types.append("EKONOMIK_WON_GENIS_LOST")
            if den_won and gen is not None and not gen_won:
                v_types.append("DENGELI_WON_GENIS_LOST")

            if v_types:
                dom_items.append(
                    {
                        "race_date": card["race_date"],
                        "track_id": card["track_id"],
                        "track_name": card["track_name"],
                        "altili_no": card["altili_no"],
                        "model_version": card["model_version"],
                        "violation_types": v_types,
                        "violation_type": "+".join(v_types),
                        "ekonomik_status": eko["status"] if eko else None,
                        "dengeli_status": den["status"] if den else None,
                        "genis_status": gen["status"] if gen else None,
                        "ekonomik_legs_won": eko["legs_won"] if eko else None,
                        "dengeli_legs_won": den["legs_won"] if den else None,
                        "genis_legs_won": gen["legs_won"] if gen else None,
                        "details_tr": (
                            f"{card['race_date']} {card['track_name']} ({card['altili_no']}. 6'lı): "
                            f"EKONOMIK={eko['legs_won'] if eko else '-'}/6 ({eko['status'] if eko else '-'}), "
                            f"DENGELI={den['legs_won'] if den else '-'}/6 ({den['status'] if den else '-'}), "
                            f"GENIS={gen['legs_won'] if gen else '-'}/6 ({gen['status'] if gen else '-'})"
                        ),
                    }
                )

        dominance_violations = {
            "count": len(dom_items),
            "subset_violation_cards": subset_violation_cards,
            "items": dom_items,
        }

        by_strategy: dict[str, dict[str, Any]] = {}
        for sk in ("TEK (BANKO)", "DAR ÇATI", "GENİŞ"):
            tot_s = int(strat_total.get(sk, 0))
            mis_s = int(strat_missed.get(sk, 0))
            by_strategy[sk] = {
                "total_legs": tot_s,
                "missed_legs": mis_s,
                "miss_rate_pct": round((mis_s / tot_s) * 100.0, 2) if tot_s > 0 else 0.0,
                "share_of_misses_pct": round((mis_s / total_missed_legs) * 100.0, 2) if total_missed_legs > 0 else 0.0,
            }

        miss_diagnostics = {
            "total_6li_legs": total_6li_legs,
            "total_missed_legs": total_missed_legs,
            "by_strategy": by_strategy,
            "by_model_rank": _format_bucket_counts(model_rank_missed, total_missed_legs, RANK_BUCKETS),
            "by_agf_rank": _format_bucket_counts(agf_rank_missed, total_missed_legs, RANK_BUCKETS),
            "by_running_style": _format_bucket_counts(style_missed, total_missed_legs),
            "by_edge_bucket": _format_bucket_counts(edge_missed, total_missed_legs, EDGE_BUCKETS),
        }

        near_miss_5of6.sort(key=lambda x: (x["race_date"], x["track_name"], x["tier"], x["altili_no"]))

        recommendations_tr = _build_recommendations_tr(
            tier_summary,
            dominance_violations,
            miss_diagnostics,
            near_miss_5of6,
        )

        return {
            "meta": {
                "generated_at": _utcnow_iso(),
                "db_path": str(target_db),
                "date_from": date_from,
                "date_to": date_to,
                "tier_filter": sorted(allowed_tiers) if allowed_tiers else None,
                "total_settled_coupons": len(coupon_rows),
                "total_settled_6li_cards": len(six_cards),
            },
            "tier_summary": tier_summary,
            "dominance_violations": dominance_violations,
            "miss_diagnostics": miss_diagnostics,
            "near_miss_5of6": near_miss_5of6,
            "recommendations_tr": recommendations_tr,
        }
    finally:
        conn.close()


def _pick_primary_winner(ctx: dict[str, Any], leg: dict[str, Any]) -> dict[str, Any] | None:
    """Resolve the winning runner entry for a race leg (preferring best model-ranked winner on dead heats)."""
    winners = list(ctx.get("winners") or [])
    if not winners and leg.get("winning_nos"):
        by_no = ctx.get("by_no") or {}
        winners = [by_no[int(no)] for no in leg["winning_nos"] if int(no) in by_no]
    if not winners:
        return None
    rank_map = ctx.get("model_rank_by_no") or {}
    winners.sort(key=lambda w: (rank_map.get(int(w["program_no"]), 999), int(w["program_no"])))
    return winners[0]


def write_coupon_retrospective_md(
    audit: dict[str, Any],
    memory_dir: Path | str | None = None,
) -> Path:
    """Write a comprehensive Turkish Markdown retrospective report to `memory/coupon_retrospective.md`."""
    target_dir = Path(memory_dir) if memory_dir is not None else MEMORY_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = target_dir / "coupon_retrospective.md"

    meta = audit.get("meta", {})
    tier_summary = audit.get("tier_summary", {})
    dom = audit.get("dominance_violations", {})
    miss = audit.get("miss_diagnostics", {})
    near_misses = audit.get("near_miss_5of6", [])
    recs = audit.get("recommendations_tr", [])

    lines: list[str] = [
        "# Geçmiş Kupon Retrospektif Denetim Raporu (`coupon_retrospective.md`)",
        "",
        f"> Üretim Zamanı: `{meta.get('generated_at', _utcnow_iso())}` | "
        f"Sonuçlanmış Kupon: **{meta.get('total_settled_coupons', 0)}** | "
        f"6'lı Ganyan Kartı: **{meta.get('total_settled_6li_cards', 0)}**",
        "",
        "## 1. Kademe Bazlı Performans ve Bacak Dağılımı",
        "",
        "| Kademe | Adet | İsabet | İsabet % | Toplam Yatırım (TL) | Toplam Kazanç (TL) | Net K/Z (TL) | ROI % | 6/6 | 5/6 | 4/6 | <=3/6 |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    for tier_name, stats in tier_summary.items():
        ld = stats.get("leg_distribution") or {}
        is_six = tier_name in SIX_LI_TIERS
        lines.append(
            f"| **{tier_name}** | {stats['count']} | {stats['hits']} | %{stats['hit_rate_pct']:.1f} | "
            f"{stats['total_staked_tl']:,.2f} | {stats['total_payout_tl']:,.2f} | "
            f"{stats['net_pnl_tl']:+,.2f} | %{stats['roi_pct']:+.1f} | "
            f"{ld.get('6/6', 0) if is_six else '-'} | {ld.get('5/6', 0) if is_six else '-'} | "
            f"{ld.get('4/6', 0) if is_six else '-'} | {ld.get('<=3/6', 0) if is_six else '-'} |"
        )

    lines.extend(
        [
            "",
            "## 2. Kademe Monotonluğu ve İnversiyon Denetimi (`EKONOMIK ⊆ DENGELI ⊆ GENIS`)",
            "",
            f"- **Kazanma İnversiyonu Sayısı**: `{dom.get('count', 0)}`",
            f"- **Alt-Küme Kuralı İhlal Edilen Kart Sayısı**: `{dom.get('subset_violation_cards', 0)}`",
            "",
        ]
    )
    if dom.get("items"):
        lines.extend(
            [
                "| Tarih | Hipodrom | 6'lı | İhlal Tipi | EKONOMIK | DENGELI | GENIS |",
                "| :--- | :--- | ---: | :--- | :--- | :--- | :--- |",
            ]
        )
        for item in dom["items"]:
            lines.append(
                f"| {item['race_date']} | {item['track_name']} | {item['altili_no']} | `{item['violation_type']}` | "
                f"{item['ekonomik_legs_won']}/6 ({item['ekonomik_status']}) | "
                f"{item['dengeli_legs_won']}/6 ({item['dengeli_status']}) | "
                f"{item['genis_legs_won']}/6 ({item['genis_status']}) |"
            )
    else:
        lines.append("_Hiçbir kartta kazanma kademesi inversiyonu tespit edilmedi._")

    lines.extend(
        [
            "",
            "## 3. Kaçan 6'lı Ayakların Kantitatif Kırılımı",
            "",
            f"Toplam incelenen 6'lı ayağı: **{miss.get('total_6li_legs', 0)}** | "
            f"Kaçan ayak: **{miss.get('total_missed_legs', 0)}**",
            "",
            "### 3.1 Ayak Stratejisine Göre Kayıp Oranı",
            "",
            "| Strateji | Toplam Ayak | Kaçan Ayak | Yatış Oranı % | Tüm Kayıplardaki Payı % |",
            "| :--- | ---: | ---: | ---: | ---: |",
        ]
    )
    for sk, sv in (miss.get("by_strategy") or {}).items():
        lines.append(
            f"| {sk} | {sv['total_legs']} | {sv['missed_legs']} | %{sv['miss_rate_pct']:.1f} | %{sv['share_of_misses_pct']:.1f} |"
        )

    lines.extend(
        [
            "",
            "### 3.2 Kaçan Ayaklarda Kazanan Atın Model Sırası ve AGF Sırası",
            "",
            "| Sıra | Model Sırası (Adet / %) | AGF Sırası (Adet / %) |",
            "| :--- | ---: | ---: |",
        ]
    )
    m_ranks = miss.get("by_model_rank") or {}
    a_ranks = miss.get("by_agf_rank") or {}
    all_rank_keys = list(RANK_BUCKETS)
    if "unknown" in m_ranks or "unknown" in a_ranks:
        all_rank_keys.append("unknown")
    for rk in all_rank_keys:
        mv = m_ranks.get(rk, {"count": 0, "pct": 0.0})
        av = a_ranks.get(rk, {"count": 0, "pct": 0.0})
        lines.append(f"| **{rk}** | {mv['count']} (%{mv['pct']:.1f}) | {av['count']} (%{av['pct']:.1f}) |")

    lines.extend(
        [
            "",
            "### 3.3 Kaçan Ayaklarda Kazanan Atın Tempo Stili ve Edge Dağılımı",
            "",
            "| Tempo Stili | Adet | Pay % |",
            "| :--- | ---: | ---: |",
        ]
    )
    for st, sv in (miss.get("by_running_style") or {}).items():
        lines.append(f"| {st} | {sv['count']} | %{sv['pct']:.1f} |")

    lines.extend(
        [
            "",
            "| Edge Aralığı | Adet | Pay % |",
            "| :--- | ---: | ---: |",
        ]
    )
    for eb, ev in (miss.get("by_edge_bucket") or {}).items():
        lines.append(f"| {eb} | {ev['count']} | %{ev['pct']:.1f} |")

    lines.extend(
        [
            "",
            f"## 4. Tek Ayaktan Yatan (5/6) Kuponlar ve Karşı-Olgusal Kurtarma Analizi ({len(near_misses)} Kupon)",
            "",
        ]
    )
    if near_misses:
        lines.extend(
            [
                "| Tarih | Hipodrom | Kademe | Yatan Ayak | Strateji | Kazanan At | Model Sırası | Ek At | Ek Maliyet (TL) | Resmi 6'lı İkramiye (TL) |",
                "| :--- | :--- | :--- | ---: | :--- | :--- | ---: | ---: | ---: | ---: |",
            ]
        )
        for nm in near_misses:
            winner_lbl = (
                f"#{nm['winner_program_no']} {nm['winner_horse_name']}"
                if nm.get("winner_program_no") is not None
                else "-"
            )
            mrank_str = str(nm["winner_model_rank"]) if nm.get("winner_model_rank") is not None else "-"
            ex_h = str(nm["extra_horses_needed"]) if nm.get("extra_horses_needed") is not None else "-"
            ex_c = (
                f"{nm['counterfactual_extra_cost_tl']:,.2f}"
                if nm.get("counterfactual_extra_cost_tl") is not None
                else "-"
            )
            pay_s = (
                f"{nm['official_6li_payout_tl']:,.2f}"
                if nm.get("official_6li_payout_tl") is not None
                else "-"
            )
            lines.append(
                f"| {nm['race_date']} | {nm['track_name']} | {nm['tier']} | {nm['missed_leg']}. Ayak ({nm['race_number']}. Koşu) | "
                f"{nm['leg_strategy']} | {winner_lbl} | {mrank_str} | {ex_h} | {ex_c} | {pay_s} |"
            )
    else:
        lines.append("_İncelenen dönemde 5/6 (tek ayaktan yatan) kupon bulunmamaktadır._")

    lines.extend(["", "## 5. Veri Odaklı İyileştirme Önerileri", ""])
    for rec in recs:
        lines.append(f"- {rec}")

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path

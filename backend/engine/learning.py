"""Post-mortem settlement (with official TJK Koşmaz & Eküri rules), error attribution, and n>=30 self-learning."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from backend.config import (
    DB_PATH,
    MAX_LEARNED_RULE_LOG_ODDS_ADJ,
    MEMORY_DIR,
    MIN_RULE_EFFECT_DELTA,
    MIN_RULE_SAMPLE_SIZE,
)
from backend.db.repository import utcnow_iso
from backend.db.schema import db_session
from backend.engine.coupons import compute_shannon_entropy
from backend.engine.models import train_breed_model


def _resolve_effective_leg_nos(
    selected_nos: list[int],
    race_entries: list[dict[str, Any]],
) -> tuple[set[int], bool]:
    """Apply official TJK rules for a 6'lı Ganyan leg:
    1) Scratched (Koşmaz) horse substitutes to the highest-AGF active runner.
    2) Eküri stablemates share winning status.
    Returns (effective_program_nos_set, had_substitution).
    """
    by_no = {int(e["program_no"]): e for e in race_entries}
    active = [e for e in race_entries if not e["scratched"]]
    if not active:
        return set(selected_nos), False

    # Find official TJK AGF #1 favorite among active runners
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
    had_sub = False
    for pno in selected_nos:
        entry = by_no.get(int(pno))
        if entry is None or entry["scratched"]:
            effective.add(agf_fav_no)
            had_sub = True
        else:
            effective.add(int(pno))

    # Expand eküri stablemates
    ekuri_groups = {
        str(by_no[p]["ekuri_group"])
        for p in list(effective)
        if p in by_no and by_no[p].get("ekuri_group")
    }
    if ekuri_groups:
        for e in active:
            if e.get("ekuri_group") and str(e["ekuri_group"]) in ekuri_groups:
                effective.add(int(e["program_no"]))

    return effective, had_sub


def _classify_miss_reason(
    race: dict[str, Any],
    entries: list[dict[str, Any]],
    winner: dict[str, Any],
    top_pick: dict[str, Any],
) -> tuple[str, str]:
    """Diagnose root cause when the model's top pick failed to win."""
    probs = [float(e.get("p_combined") or 0.0) for e in entries if not e["scratched"]]
    entropy = compute_shannon_entropy(probs)
    cond = (race.get("track_condition") or "Normal").casefold()
    is_wet = any(k in cond for k in ("ağır", "yumuşak", "ıslak", "sulu", "nemli"))

    kacak_cnt = sum(1 for e in entries if not e["scratched"] and e.get("running_style") == "KACAK")
    w_style = winner.get("running_style") or "TAKIPCI"

    if is_wet and float(winner.get("pedigree_score") or 50.0) >= 60.0:
        return (
            "PIST_NEM_SAPMASI",
            f"{race['track_condition']} pistte pedigri avantajlı #{winner['program_no']} {winner['horse_name']} öne çıktı.",
        )
    if (w_style == "KACAK" and kacak_cnt == 1) or (w_style == "BEKLEME" and kacak_cnt >= 4):
        return (
            "TEMPO_YANILGISI",
            f"Yarış içi tempo ({kacak_cnt} kaçak) {w_style} stilindeki #{winner['program_no']} {winner['horse_name']} lehine gelişti.",
        )
    if (
        int(race["distance_m"]) <= 1500
        and int(winner.get("start_gate") or 5) <= 3
        and int(top_pick.get("start_gate") or 5) >= 8
    ):
        return (
            "KULVAR_DEZAVANTAJI",
            f"{race['distance_m']}m kısa mesafede {winner.get('start_gate')}. kulvardan çıkan kazanan, dış kulvar ({top_pick.get('start_gate')}) favorisini avladı.",
        )
    if (top_pick.get("agf_rank_1") == 1) and float(top_pick.get("edge_pct") or 0.0) < -10.0:
        return (
            "SAHTE_AGF_FAVORISI",
            f"Halkın yüklendiği AGF #1 #{top_pick['program_no']} {top_pick['horse_name']} (Edge %{top_pick.get('edge_pct'):.0f}) kırıldı.",
        )
    if float(winner.get("workout_score") or 65.0) >= 78.0 or int(winner.get("kgs") or 20) >= 55:
        return (
            "SINIF_IDMAN_SURPRIZI",
            f"İdman skoru ({winner.get('workout_score')}) / dinçlik sinyali yüksek #{winner['program_no']} {winner['horse_name']} sürpriz yaptı.",
        )
    if entropy >= 1.95:
        return (
            "YUKSEK_ENTROPI_NORMAL_SURPRIZ",
            f"Yüksek belirsizlikli (Entropi {entropy:.2f}) denk grupta #{winner['program_no']} {winner['horse_name']} kazandı.",
        )
    return (
        "TEMPO_YANILGISI",
        f"Favori #{top_pick['program_no']} yerine #{winner['program_no']} {winner['horse_name']} (Ganyan {winner.get('closing_ganyan')}) bitirdi.",
    )


def settle_and_evaluate_date(
    race_date: str,
    *,
    db_path: Path | str | None = None,
    sync_memory: bool = True,
) -> list[dict[str, Any]]:
    """Settle all coupons & predictions on `race_date`, compute Brier/Log-Loss/ROI, and write Post-Mortem reports."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    now = utcnow_iso()
    reports: list[dict[str, Any]] = []

    with db_session(target_db) as conn:
        track_rows = conn.execute(
            """
            SELECT DISTINCT r.track_id, t.name AS track_name
            FROM races r
            JOIN tracks t ON t.id = r.track_id
            WHERE r.race_date = ? AND r.status = 'completed'
            ORDER BY r.track_id
            """,
            (race_date,),
        ).fetchall()

        for tr in track_rows:
            tid = int(tr["track_id"])
            track_name = tr["track_name"]

            races = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM races WHERE race_date = ? AND track_id = ? AND status = 'completed' ORDER BY race_number",
                    (race_date, tid),
                ).fetchall()
            ]
            if not races:
                continue

            # Load entries + latest prediction per race
            race_entries_map: dict[int, list[dict[str, Any]]] = {}
            race_winners_map: dict[int, list[int]] = {}
            brier_vals: list[float] = []
            ll_vals: list[float] = []
            top1_hits = 0
            top3_hits = 0
            races_eval = 0
            error_counts: dict[str, int] = defaultdict(int)
            miss_notes: list[str] = []
            model_ver = "unknown"

            for race in races:
                rid = int(race["id"])
                rows = [
                    dict(e)
                    for e in conn.execute(
                        """
                        SELECT
                            re.*, h.name AS horse_name,
                            p.model_version, p.p_pure, p.p_agf, p.p_combined,
                            p.edge_pct, p.running_style, p.pedigree_score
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
                        (rid,),
                    ).fetchall()
                ]
                race_entries_map[rid] = rows
                active = [e for e in rows if not e["scratched"]]
                winners = [e for e in active if e.get("finish_position") == 1]
                race_winners_map[rid] = [int(w["program_no"]) for w in winners]

                scored = [e for e in active if e.get("p_combined") is not None]
                if len(scored) >= 2 and winners:
                    model_ver = scored[0]["model_version"] or model_ver
                    races_eval += 1
                    w = winners[0]
                    w_no = int(w["program_no"])
                    scored_sorted = sorted(scored, key=lambda x: float(x["p_combined"]), reverse=True)
                    top_pick = scored_sorted[0]

                    p_w = max(1e-6, float(w["p_combined"]))
                    ll_vals.append(-math.log(p_w))
                    probs_arr = np.asarray([float(e["p_combined"]) for e in scored], dtype=np.float64)
                    y_arr = np.asarray([1.0 if int(e["program_no"]) == w_no else 0.0 for e in scored], dtype=np.float64)
                    brier_vals.append(float(np.mean((probs_arr - y_arr) ** 2)))

                    if int(top_pick["program_no"]) == w_no:
                        top1_hits += 1
                    else:
                        code, note = _classify_miss_reason(race, scored, w, top_pick)
                        error_counts[code] += 1
                        miss_notes.append(f"- **{race['race_number']}. Koşu ({code})**: {note}")
                    if w_no in [int(x["program_no"]) for x in scored_sorted[:3]]:
                        top3_hits += 1

            # Load official payouts for this track/date
            payout_rows = conn.execute(
                "SELECT * FROM race_payouts WHERE race_date = ? AND track_id = ?",
                (race_date, tid),
            ).fetchall()
            six_payout_map = {r["pool_type"]: float(r["payout_tl"]) for r in payout_rows if r["pool_type"].startswith("6li")}
            ikili_payout_map = {
                (int(r["race_number"]), r["winning_combo"]): float(r["payout_tl"])
                for r in payout_rows
                if r["pool_type"] == "ikili" and r["race_number"] is not None
            }

            # Settle coupons for this track/date
            coupons = [
                dict(c)
                for c in conn.execute(
                    "SELECT * FROM coupons WHERE race_date = ? AND track_id = ?",
                    (race_date, tid),
                ).fetchall()
            ]
            total_staked = 0.0
            total_return = 0.0
            banko_total = 0
            banko_hits = 0
            coupon_summary_lines: list[str] = []

            for c in coupons:
                cid = int(c["id"])
                tier = c["tier"]
                legs = json.loads(c["legs_json"])
                cost_tl = float(c["total_cost_tl"])
                payout_tl = 0.0
                legs_won = 0
                status = "lost"

                if tier in ("EKONOMIK", "DENGELI", "GENIS"):
                    for leg in legs:
                        rid = int(leg["race_id"])
                        sel_nos = [int(x) for x in leg["program_nos"]]
                        entries = race_entries_map.get(rid, [])
                        eff_nos, had_sub = _resolve_effective_leg_nos(sel_nos, entries)
                        winners = set(race_winners_map.get(rid, []))
                        hit = bool(eff_nos & winners)
                        leg["won"] = hit
                        leg["winning_nos"] = sorted(winners)
                        leg["agf_substituted"] = had_sub
                        if hit:
                            legs_won += 1
                        if len(sel_nos) == 1:
                            banko_total += 1
                            if hit:
                                banko_hits += 1

                    if legs_won == 6 and len(legs) == 6:
                        status = "won"
                        pool_key = f"6li_{c['altili_no']}"
                        payout_tl = six_payout_map.get(pool_key) or next(iter(six_payout_map.values()), 0.0)
                    else:
                        status = "lost"

                elif tier == "VALUE_TEK":
                    for pick in legs:
                        rid = int(pick["race_id"])
                        pno = int(pick["program_no"])
                        entries = race_entries_map.get(rid, [])
                        entry = next((e for e in entries if int(e["program_no"]) == pno), None)
                        stake = float(pick.get("stake_tl") or 50.0)
                        if entry and entry["scratched"]:
                            pick["won"] = None
                            payout_tl += stake  # refund on scratch
                        else:
                            eff_nos, _ = _resolve_effective_leg_nos([pno], entries)
                            winners = set(race_winners_map.get(rid, []))
                            hit = bool(eff_nos & winners)
                            pick["won"] = hit
                            if hit:
                                legs_won += 1
                                gny = float((entry or {}).get("closing_ganyan") or pick.get("fair_odds") or 2.0)
                                payout_tl += round(stake * gny, 2)
                    status = "won" if payout_tl > cost_tl else ("partial" if legs_won > 0 else "lost")

                elif tier == "VALUE_IKILI":
                    for pick in legs:
                        rid = int(pick["race_id"])
                        rno = int(pick["race_number"])
                        combo = str(pick["combo"])
                        stake = float(pick.get("stake_tl") or 50.0)
                        entries = race_entries_map.get(rid, [])
                        top2 = sorted(
                            [int(e["program_no"]) for e in entries if not e["scratched"] and e.get("finish_position") in (1, 2)]
                        )
                        win_combo = f"{top2[0]}/{top2[1]}" if len(top2) == 2 else ""
                        hit = bool(win_combo and win_combo == combo)
                        pick["won"] = hit
                        if hit:
                            legs_won += 1
                            pay_mult = ikili_payout_map.get((rno, combo), float(pick.get("fair_odds") or 4.0))
                            payout_tl += round(stake * pay_mult, 2)
                    status = "won" if payout_tl > cost_tl else ("partial" if legs_won > 0 else "lost")

                net_pnl = round(payout_tl - cost_tl, 2)
                total_staked += cost_tl
                total_return += payout_tl

                conn.execute(
                    """
                    UPDATE coupons SET
                        legs_json = ?,
                        status = ?,
                        legs_won = ?,
                        actual_payout_tl = ?,
                        net_pnl_tl = ?,
                        settled_at = ?
                    WHERE id = ?
                    """,
                    (json.dumps(legs, ensure_ascii=False), status, legs_won, round(payout_tl, 2), net_pnl, now, cid),
                )
                coupon_summary_lines.append(
                    f"- **{tier}**: {legs_won}/{len(legs)} isabet · Maliyet {cost_tl:.2f} TL · Kazanç {payout_tl:.2f} TL · Net {net_pnl:+.2f} TL ({status.upper()})"
                )

            brier = round(float(np.mean(brier_vals)), 5) if brier_vals else None
            logloss = round(float(np.mean(ll_vals)), 5) if ll_vals else None
            top1_rate = round(top1_hits / max(1, races_eval), 4) if races_eval else None
            top3_rate = round(top3_hits / max(1, races_eval), 4) if races_eval else None
            roi_pct = round(((total_return - total_staked) / total_staked) * 100.0, 2) if total_staked > 0 else 0.0

            summary_parts = [
                f"## {race_date} · {track_name} Post-Mortem Raporu",
                f"- **Değerlendirilen Koşu**: {races_eval} | **Top-1 İsabet**: %{(top1_rate or 0)*100:.1f} | **Top-3 İsabet**: %{(top3_rate or 0)*100:.1f}",
                f"- **Brier Skoru**: {brier} | **Log-Loss**: {logloss} | **Banko İsabet**: {banko_hits}/{banko_total}",
                f"- **Kupon Performansı**: Toplam {total_staked:.2f} TL maliyet → {total_return:.2f} TL dönüş (**ROI: {roi_pct:+.1f}%**)",
                "",
                "### Kupon Sonuçları",
                *(coupon_summary_lines or ["- Bu gün için kayıtlı kupon bulunmuyor."]),
                "",
                "### Nerede Yanıldık? (Kök Neden Teşhisi)",
                *(miss_notes or ["- Tüm koşularda modelin 1. tercihi kazandı!"]),
            ]
            summary_md = "\n".join(summary_parts)

            conn.execute(
                """
                INSERT INTO post_mortems (
                    race_date, track_id, model_version, races_evaluated,
                    brier_score, log_loss, top1_hit_rate, top3_hit_rate,
                    banko_total, banko_hits, total_staked_tl, total_return_tl,
                    roi_pct, error_breakdown_json, summary_md, lessons_candidates_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(race_date, track_id, model_version) DO UPDATE SET
                    races_evaluated = excluded.races_evaluated,
                    brier_score = excluded.brier_score,
                    log_loss = excluded.log_loss,
                    top1_hit_rate = excluded.top1_hit_rate,
                    top3_hit_rate = excluded.top3_hit_rate,
                    banko_total = excluded.banko_total,
                    banko_hits = excluded.banko_hits,
                    total_staked_tl = excluded.total_staked_tl,
                    total_return_tl = excluded.total_return_tl,
                    roi_pct = excluded.roi_pct,
                    error_breakdown_json = excluded.error_breakdown_json,
                    summary_md = excluded.summary_md,
                    created_at = excluded.created_at
                """,
                (
                    race_date,
                    tid,
                    model_ver,
                    races_eval,
                    brier,
                    logloss,
                    top1_rate,
                    top3_rate,
                    banko_total,
                    banko_hits,
                    round(total_staked, 2),
                    round(total_return, 2),
                    roi_pct,
                    json.dumps(dict(error_counts), ensure_ascii=False),
                    summary_md,
                    json.dumps(miss_notes, ensure_ascii=False),
                    now,
                ),
            )
            reports.append(
                {
                    "race_date": race_date,
                    "track_id": tid,
                    "track_name": track_name,
                    "races_evaluated": races_eval,
                    "brier_score": brier,
                    "log_loss": logloss,
                    "top1_hit_rate": top1_rate,
                    "roi_pct": roi_pct,
                    "error_breakdown": dict(error_counts),
                }
            )

    if sync_memory and reports:
        discover_and_sync_learned_rules(db_path=target_db)

    return reports


def discover_and_sync_learned_rules(
    *,
    db_path: Path | str | None = None,
    memory_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Scan full settled prediction history for statistically valid patterns (n >= 30) and sync Markdown memory."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    mem_dir = Path(memory_dir) if memory_dir is not None else MEMORY_DIR
    mem_dir.mkdir(parents=True, exist_ok=True)
    now = utcnow_iso()

    sql = """
    SELECT
        t.name AS track_name,
        r.surface,
        r.breed,
        r.distance_m,
        re.start_gate,
        re.finish_position,
        p.p_combined,
        p.running_style
    FROM predictions p
    JOIN race_entries re ON re.id = p.race_entry_id
    JOIN races r ON r.id = re.race_id
    JOIN tracks t ON t.id = r.track_id
    WHERE r.status = 'completed'
      AND re.scratched = 0
      AND re.finish_position IS NOT NULL
      AND p.p_combined > 0
    """
    with db_session(target_db) as conn:
        rows = [dict(r) for r in conn.execute(sql).fetchall()]

        # Group residual buckets (track, surface, breed, pattern_tag)
        buckets: dict[tuple[str, str, str, str], list[tuple[float, float]]] = defaultdict(list)
        track_profiles: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"starts": 0, "wins": 0, "inside_starts": 0, "inside_wins": 0, "outside_starts": 0, "outside_wins": 0}
        )

        for r in rows:
            win = 1.0 if int(r["finish_position"]) == 1 else 0.0
            p = float(r["p_combined"])
            trk = r["track_name"]
            surf = r["surface"]
            brd = r["breed"]
            dist = int(r["distance_m"])
            gate = int(r["start_gate"] or 5)

            tp = track_profiles[trk]
            tp["starts"] += 1
            tp["wins"] += int(win)
            if dist <= 1500 and gate <= 3:
                tp["inside_starts"] += 1
                tp["inside_wins"] += int(win)
                buckets[(trk, surf, brd, "inside_gate_sprint")].append((win, p))
            if dist <= 1500 and gate >= 9:
                tp["outside_starts"] += 1
                tp["outside_wins"] += int(win)
                buckets[(trk, surf, brd, "outside_gate_sprint")].append((win, p))
            if r.get("running_style") == "KACAK":
                buckets[(trk, surf, brd, "lone_speed_kacak")].append((win, p))

        active_rules_count = 0
        evaluated_rules: list[dict[str, Any]] = []

        for (trk, surf, brd, tag), pairs in buckets.items():
            n = len(pairs)
            obs = sum(x[0] for x in pairs) / max(1, n)
            exp = sum(x[1] for x in pairs) / max(1, n)
            delta = obs - exp
            # Strict n >= 30 & |delta| >= 0.05 guard against single-race overfitting!
            is_valid = (n >= MIN_RULE_SAMPLE_SIZE) and (abs(delta) >= MIN_RULE_EFFECT_DELTA)
            adj = float(np.clip(delta * 1.4, -MAX_LEARNED_RULE_LOG_ODDS_ADJ, MAX_LEARNED_RULE_LOG_ODDS_ADJ)) if is_valid else 0.0

            label_map = {
                "inside_gate_sprint": "1500m ve altı koşularda iç kulvar (1-3) avantajı/sapması",
                "outside_gate_sprint": "1500m ve altı koşularda dış kulvar (9+) dezavantajı/sapması",
                "lone_speed_kacak": "Kaçak (önde giden) stilin gerçekleşen vs beklenen kazanma farkı",
            }
            desc = (
                f"{trk} {surf} ({brd}): {label_map[tag]} — Örneklem n={n}, "
                f"Beklenen %{exp*100:.1f} vs Gerçekleşen %{obs*100:.1f} (Fark {delta*100:+.1f} puan)."
            )
            rule_key = f"{trk.lower()}_{surf.lower()}_{brd.lower()}_{tag}"

            conn.execute(
                """
                INSERT INTO learned_rules (
                    scope_track, scope_surface, scope_breed, rule_key,
                    sample_size, observed_rate, expected_rate, effect_delta,
                    adjustment_weight, description_tr, active, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rule_key) DO UPDATE SET
                    sample_size = excluded.sample_size,
                    observed_rate = excluded.observed_rate,
                    expected_rate = excluded.expected_rate,
                    effect_delta = excluded.effect_delta,
                    adjustment_weight = excluded.adjustment_weight,
                    description_tr = excluded.description_tr,
                    active = excluded.active,
                    updated_at = excluded.updated_at
                """,
                (
                    trk,
                    surf,
                    brd,
                    rule_key,
                    n,
                    round(obs, 4),
                    round(exp, 4),
                    round(delta, 4),
                    round(adj, 4),
                    desc,
                    1 if is_valid else 0,
                    now,
                ),
            )
            if is_valid:
                active_rules_count += 1
                evaluated_rules.append(
                    {
                        "rule_key": rule_key,
                        "sample_size": n,
                        "observed_rate": obs,
                        "expected_rate": exp,
                        "effect_delta": delta,
                        "adjustment_weight": adj,
                        "description_tr": desc,
                    }
                )

    # Sync Markdown memory files for AGENTS.md & skills consumption
    lessons_lines = [
        "# Öğrenilmiş İstatistiksel Dersler (`lessons_learned.md`)",
        "",
        f"> Son Güncelleme: `{now}` | Aşırı Uyum (Overfitting) Koruması: Yalnızca **`n >= {MIN_RULE_SAMPLE_SIZE}`** ve **`|fark| >= %{MIN_RULE_EFFECT_DELTA*100:.0f}`** eşiğini geçen kalıplar aktif kural olarak uygulanır.",
        "",
        "## Aktif Doğrulanmış Kurallar",
        "",
    ]
    if evaluated_rules:
        for r in sorted(evaluated_rules, key=lambda x: abs(x["effect_delta"]), reverse=True):
            lessons_lines.append(
                f"- **`{r['rule_key']}`** (log-odds düzeltme: `{r['adjustment_weight']:+.3f}`): {r['description_tr']}"
            )
    else:
        lessons_lines.append("- Şu an örneklem eşiğini (`n >= 30`) ve sapma eşiğini aşan aktif düzeltme kuralı bulunmuyor; mevcut model kalibrasyonu dengeli.")

    (mem_dir / "lessons_learned.md").write_text("\n".join(lessons_lines) + "\n", encoding="utf-8")

    prof_lines = [
        "# Hipodrom İstatistiksel Profilleri (`hippodrome_profiles.md`)",
        "",
        f"> Son Güncelleme: `{now}` | Sadece TJK Yurt İçi Hipodromları",
        "",
        "| Hipodrom | Analiz Edilen Start | İç Kulvar (<=1500m, 1-3) Kazanma % | Dış Kulvar (<=1500m, 9+) Kazanma % |",
        "| :--- | ---: | ---: | ---: |",
    ]
    for trk, tp in sorted(track_profiles.items()):
        in_pct = (100.0 * tp["inside_wins"] / tp["inside_starts"]) if tp["inside_starts"] else 0.0
        out_pct = (100.0 * tp["outside_wins"] / tp["outside_starts"]) if tp["outside_starts"] else 0.0
        prof_lines.append(
            f"| {trk} | {tp['starts']} | %{in_pct:.1f} (n={tp['inside_starts']}) | %{out_pct:.1f} (n={tp['outside_starts']}) |"
        )
    (mem_dir / "hippodrome_profiles.md").write_text("\n".join(prof_lines) + "\n", encoding="utf-8")

    return {"active_rules": active_rules_count, "evaluated_buckets": len(buckets)}


def retrain_and_gate(
    *,
    db_path: Path | str | None = None,
    models_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Run Champion vs Challenger Walk-Forward retraining for both INGILIZ and ARAP."""
    res_ing = train_breed_model("INGILIZ", db_path=db_path, models_dir=models_dir, promote_champion=True)
    res_arp = train_breed_model("ARAP", db_path=db_path, models_dir=models_dir, promote_champion=True)
    return {"INGILIZ": res_ing, "ARAP": res_arp}


def get_learning_dashboard_data(db_path: Path | str | None = None) -> dict[str, Any]:
    """Return cumulative ROI curve, calibration curve, error attribution, active rules, and post-mortems."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    with db_session(target_db) as conn:
        pms = [
            dict(r)
            for r in conn.execute(
                """
                SELECT pm.*, t.name AS track_name
                FROM post_mortems pm
                JOIN tracks t ON t.id = pm.track_id
                ORDER BY pm.race_date ASC, pm.track_id ASC
                """
            ).fetchall()
        ]
        rules = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM learned_rules ORDER BY active DESC, sample_size DESC LIMIT 30"
            ).fetchall()
        ]
        models = [
            dict(r)
            for r in conn.execute("SELECT * FROM model_registry ORDER BY trained_at DESC LIMIT 12").fetchall()
        ]

        # 10-bin calibration curve across settled predictions
        cal_rows = conn.execute(
            """
            SELECT p.p_combined, CASE WHEN re.finish_position = 1 THEN 1.0 ELSE 0.0 END AS y
            FROM predictions p
            JOIN race_entries re ON re.id = p.race_entry_id
            JOIN races r ON r.id = re.race_id
            WHERE r.status = 'completed' AND re.scratched = 0 AND re.finish_position IS NOT NULL AND p.p_combined > 0
            """
        ).fetchall()

    # Cumulative ROI series by date
    by_date: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])  # [staked, returned]
    err_totals: dict[str, int] = defaultdict(int)
    for pm in pms:
        by_date[pm["race_date"]][0] += float(pm["total_staked_tl"] or 0.0)
        by_date[pm["race_date"]][1] += float(pm["total_return_tl"] or 0.0)
        if pm.get("error_breakdown_json"):
            for k, v in json.loads(pm["error_breakdown_json"]).items():
                err_totals[k] += int(v)

    roi_series = []
    cum_staked = 0.0
    cum_return = 0.0
    for d in sorted(by_date.keys()):
        cum_staked += by_date[d][0]
        cum_return += by_date[d][1]
        net = round(cum_return - cum_staked, 2)
        roi = round(((cum_return - cum_staked) / cum_staked) * 100.0, 2) if cum_staked > 0 else 0.0
        roi_series.append(
            {
                "date": d,
                "cum_staked_tl": round(cum_staked, 2),
                "cum_return_tl": round(cum_return, 2),
                "cum_net_pnl_tl": net,
                "cum_roi_pct": roi,
            }
        )

    # Calibration 8 bins
    bins = [(0.0, 0.05), (0.05, 0.10), (0.10, 0.15), (0.15, 0.20), (0.20, 0.28), (0.28, 0.38), (0.38, 0.55), (0.55, 1.01)]
    calibration_curve = []
    for lo, hi in bins:
        pts = [r for r in cal_rows if lo <= float(r["p_combined"]) < hi]
        if pts:
            calibration_curve.append(
                {
                    "bucket": f"%{int(lo*100)}-{int(min(100, hi*100))}",
                    "count": len(pts),
                    "predicted_pct": round(100.0 * sum(float(r["p_combined"]) for r in pts) / len(pts), 2),
                    "actual_pct": round(100.0 * sum(float(r["y"]) for r in pts) / len(pts), 2),
                }
            )

    err_labels_tr = {
        "TEMPO_YANILGISI": "Tempo Yanılgısı",
        "PIST_NEM_SAPMASI": "Pist / Nem Sapması",
        "SINIF_IDMAN_SURPRIZI": "Sınıf / İdman Sürprizi",
        "SAHTE_AGF_FAVORISI": "Sahte AGF Favorisi",
        "KULVAR_DEZAVANTAJI": "Kulvar Dezavantajı",
        "YUKSEK_ENTROPI_NORMAL_SURPRIZ": "Yüksek Entropi Sürprizi",
    }
    error_breakdown = [
        {"code": k, "label": err_labels_tr.get(k, k), "count": v}
        for k, v in sorted(err_totals.items(), key=lambda x: x[1], reverse=True)
    ]

    avg_brier = round(float(np.mean([pm["brier_score"] for pm in pms if pm["brier_score"] is not None])), 5) if pms else None
    avg_ll = round(float(np.mean([pm["log_loss"] for pm in pms if pm["log_loss"] is not None])), 5) if pms else None
    avg_top1 = round(100.0 * float(np.mean([pm["top1_hit_rate"] for pm in pms if pm["top1_hit_rate"] is not None])), 2) if pms else None
    total_banko = sum(int(pm["banko_total"] or 0) for pm in pms)
    total_banko_hits = sum(int(pm["banko_hits"] or 0) for pm in pms)

    return {
        "kpis": {
            "days_evaluated": len({pm["race_date"] for pm in pms}),
            "avg_brier": avg_brier,
            "avg_log_loss": avg_ll,
            "avg_top1_pct": avg_top1,
            "banko_hits": total_banko_hits,
            "banko_total": total_banko,
            "banko_hit_pct": round(100.0 * total_banko_hits / max(1, total_banko), 1) if total_banko else 0.0,
            "cum_staked_tl": round(cum_staked, 2),
            "cum_return_tl": round(cum_return, 2),
            "cum_net_pnl_tl": round(cum_return - cum_staked, 2),
            "cum_roi_pct": round(((cum_return - cum_staked) / cum_staked) * 100.0, 2) if cum_staked > 0 else 0.0,
        },
        "roi_series": roi_series,
        "calibration_curve": calibration_curve,
        "error_breakdown": error_breakdown,
        "learned_rules": rules,
        "model_registry": models,
        "post_mortems": list(reversed(pms))[:25],
    }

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
    DOMESTIC_TRACKS,
    MAX_LEARNED_RULE_LOG_ODDS_ADJ,
    MEMORY_DIR,
    MIN_RULE_EFFECT_DELTA,
    MIN_RULE_SAMPLE_SIZE,
)
from backend.db.repository import utcnow_iso
from backend.db.schema import db_session
from backend.engine.coupons import compute_shannon_entropy
from backend.engine.models import train_breed_model

MAX_RULE_FDR_Q = 0.10
_WET_TRACK_KEYWORDS = ("ağır", "agir", "yumuşak", "yumusak", "ıslak", "islak", "sulu", "nemli")


def _slug_key(text: str) -> str:
    """Lowercase Turkish/ASCII identifier without leaving combining dot U+0307 from 'İ'."""
    return text.lower().replace("\u0307", "")


def _is_wet_track(track_condition: str | None) -> bool:
    cond = (track_condition or "Normal").casefold()
    return any(k in cond for k in _WET_TRACK_KEYWORDS)


def _has_kg_or_db(equipment: str | None) -> bool:
    if not equipment:
        return False
    tokens = set(str(equipment).upper().split())
    return bool(tokens & {"KG", "DB"})


WINNING_FACTOR_SPECS: list[tuple[str, str, Any]] = [
    (
        "inside_gate_sprint",
        "1500m ve altı koşularda iç kulvar (1-3) avantajı/sapması",
        lambda r: int(r["distance_m"]) <= 1500 and r.get("start_gate") is not None and 1 <= int(r["start_gate"]) <= 3,
    ),
    (
        "outside_gate_sprint",
        "1500m ve altı koşularda dış kulvar (9+) dezavantajı/sapması",
        lambda r: int(r["distance_m"]) <= 1500 and r.get("start_gate") is not None and int(r["start_gate"]) >= 9,
    ),
    (
        "lone_speed_kacak",
        "Kaçak (önde giden) koşu stilinin gerçekleşen vs beklenen kazanma farkı",
        lambda r: r.get("running_style") == "KACAK",
    ),
    (
        "wet_track_pedigree",
        "Ağır/ıslak/nemli pistte güçlü pedigri (pedigree_score >= 60) avantajı",
        lambda r: _is_wet_track(r.get("track_condition"))
        and r.get("pedigree_score") is not None
        and float(r["pedigree_score"]) >= 60.0,
    ),
    (
        "class_drop_edge",
        "Yüksek form ve idman ivmesi (form_workout_score >= 68) etkisi",
        lambda r: r.get("form_workout_score") is not None and float(r["form_workout_score"]) >= 68.0,
    ),
    (
        "fresh_14_28d",
        "İdeal dinlenme aralığı (14-28 gün KGS) tazelik avantajı",
        lambda r: r.get("kgs") is not None and 14 <= int(r["kgs"]) <= 28,
    ),
    (
        "layoff_60d_penalty",
        "Uzun ara (KGS >= 60 gün) sonrası kondisyon sapması",
        lambda r: r.get("kgs") is not None and int(r["kgs"]) >= 60,
    ),
    (
        "equip_change_lift",
        "Kapalı gözlük (KG) veya dil bağı (DB) donanım etkisi",
        lambda r: _has_kg_or_db(r.get("equipment")),
    ),
    (
        "heavy_weight_arap",
        "Arap atlarında yüksek sıklet (>= 59.5 kg) etkisi",
        lambda r: r.get("breed") == "ARAP" and r.get("weight_kg") is not None and float(r["weight_kg"]) >= 59.5,
    ),
    (
        "false_agf_favorite",
        "Sahte AGF #1 favorisi (edge_pct <= -18%) kırılma sinyali",
        lambda r: r.get("agf_rank_1") == 1
        and r.get("edge_pct") is not None
        and float(r["edge_pct"]) <= -18.0,
    ),
]

FACTOR_LABEL_MAP: dict[str, str] = {key: label for key, label, _ in WINNING_FACTOR_SPECS}


def _benjamini_hochberg(p_values: list[float]) -> list[float]:
    """Compute Benjamini-Hochberg FDR-adjusted q-values (step-up monotonic)."""
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda x: x[1])
    q_sorted = [0.0] * m
    running_min = 1.0
    for rev_idx in range(m - 1, -1, -1):
        rank = rev_idx + 1
        _, p_val = indexed[rev_idx]
        raw_q = (float(p_val) * m) / rank
        running_min = min(running_min, raw_q)
        q_sorted[rev_idx] = min(1.0, max(0.0, running_min))
    q_out = [1.0] * m
    for pos, (orig_idx, _) in enumerate(indexed):
        q_out[orig_idx] = q_sorted[pos]
    return q_out


def _compute_bucket_stats(records: list[tuple[float, float, float | None]]) -> dict[str, Any]:
    """Compute exact n, observed/expected rates, Poisson-binomial z-score, two-sided p-value, and flat-bet ROI%."""
    n = len(records)
    if n == 0:
        return {
            "sample_size": 0,
            "wins": 0,
            "observed_rate": 0.0,
            "expected_rate": 0.0,
            "effect_delta": 0.0,
            "z_score": 0.0,
            "p_value": 1.0,
            "q_value": 1.0,
            "roi_pct": None,
            "significant_fdr": False,
        }

    wins = sum(r[0] for r in records)
    exp_sum = sum(r[1] for r in records)
    obs = wins / n
    exp = exp_sum / n
    delta = obs - exp
    var_sum = 0.0
    for _, p_exp, _ in records:
        p_clamped = max(1e-6, min(1.0 - 1e-6, float(p_exp)))
        var_sum += p_clamped * (1.0 - p_clamped)
    z = (wins - exp_sum) / math.sqrt(var_sum) if var_sum > 1e-12 else 0.0
    p_val = float(math.erfc(abs(z) / math.sqrt(2.0)))

    roi_staked = 0.0
    roi_return = 0.0
    for w, _, odds in records:
        if w >= 0.5:
            if odds is not None and odds > 0:
                roi_staked += 1.0
                roi_return += float(odds)
        else:
            roi_staked += 1.0
    roi_pct = round(((roi_return - roi_staked) / roi_staked) * 100.0, 2) if roi_staked > 0 else None

    return {
        "sample_size": n,
        "wins": int(round(wins)),
        "observed_rate": round(obs, 6),
        "expected_rate": round(exp, 6),
        "effect_delta": round(delta, 6),
        "z_score": round(z, 4),
        "p_value": p_val,
        "q_value": 1.0,
        "roi_pct": roi_pct,
        "significant_fdr": False,
    }


def _attach_fdr_q_values(
    items: list[dict[str, Any]],
    *,
    min_sample_size: int = 1,
) -> list[dict[str, Any]]:
    """Apply Benjamini-Hochberg FDR across all items meeting `min_sample_size`."""
    elig_indices = [i for i, item in enumerate(items) if int(item["sample_size"]) >= min_sample_size]
    if elig_indices:
        p_vals = [float(items[i]["p_value"]) for i in elig_indices]
        q_vals = _benjamini_hochberg(p_vals)
        for idx, qv in zip(elig_indices, q_vals):
            items[idx]["q_value"] = qv
    for item in items:
        if int(item["sample_size"]) < min_sample_size:
            item["q_value"] = 1.0
        item["significant_fdr"] = bool(
            int(item["sample_size"]) >= MIN_RULE_SAMPLE_SIZE
            and abs(float(item["effect_delta"])) >= MIN_RULE_EFFECT_DELTA
            and float(item["q_value"]) <= MAX_RULE_FDR_Q
        )
    return items


def _load_completed_starters(conn: Any) -> list[dict[str, Any]]:
    """Load all active completed historical starters with latest prediction and race-normalized expected win prob."""
    sql = """
    SELECT
        r.id AS race_id,
        r.race_date,
        t.name AS track_name,
        r.surface,
        r.breed,
        r.distance_m,
        r.track_condition,
        re.id AS entry_id,
        re.program_no,
        re.start_gate,
        re.weight_kg,
        re.kgs,
        re.equipment,
        re.agf_pct_1,
        re.agf_rank_1,
        re.closing_ganyan,
        re.probable_odds,
        re.finish_position,
        p.p_pure,
        p.p_agf,
        p.p_combined,
        p.edge_pct,
        p.running_style,
        p.pedigree_score,
        p.form_workout_score
    FROM race_entries re
    JOIN races r ON r.id = re.race_id
    JOIN tracks t ON t.id = r.track_id
    LEFT JOIN predictions p ON p.race_entry_id = re.id AND p.id = (
        SELECT p2.id FROM predictions p2
        WHERE p2.race_entry_id = re.id
        ORDER BY p2.created_at DESC, p2.id DESC
        LIMIT 1
    )
    WHERE r.status = 'completed'
      AND re.scratched = 0
      AND re.finish_position IS NOT NULL
    ORDER BY r.race_date ASC, r.id ASC, re.program_no ASC
    """
    raw_rows = [dict(r) for r in conn.execute(sql).fetchall()]
    if not raw_rows:
        return []

    by_race: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in raw_rows:
        by_race[int(row["race_id"])].append(row)

    enriched: list[dict[str, Any]] = []
    for race_rows in by_race.values():
        field_size = len(race_rows)
        if field_size < 2:
            continue
        p_comb_vals = [float(r["p_combined"]) for r in race_rows if r.get("p_combined") is not None and float(r["p_combined"]) > 0]
        agf_vals = [float(r["agf_pct_1"]) for r in race_rows if r.get("agf_pct_1") is not None and float(r["agf_pct_1"]) > 0]
        use_model = len(p_comb_vals) == field_size and sum(p_comb_vals) > 0
        use_agf = (not use_model) and len(agf_vals) == field_size and sum(agf_vals) > 0
        p_comb_sum = sum(p_comb_vals) if use_model else 0.0
        agf_sum = sum(agf_vals) if use_agf else 0.0

        for r in race_rows:
            if use_model:
                p_exp = float(r["p_combined"]) / p_comb_sum
            elif use_agf:
                p_exp = float(r["agf_pct_1"]) / agf_sum
            else:
                p_exp = 1.0 / field_size
            odds = None
            if r.get("closing_ganyan") is not None and float(r["closing_ganyan"]) > 0:
                odds = float(r["closing_ganyan"])
            elif r.get("probable_odds") is not None and float(r["probable_odds"]) > 0:
                odds = float(r["probable_odds"])
            r["expected_prob"] = p_exp
            r["win_odds"] = odds
            r["is_win"] = 1.0 if int(r["finish_position"]) == 1 else 0.0
            r["has_prediction"] = bool(r.get("p_combined") is not None and float(r["p_combined"]) > 0)
            enriched.append(r)

    return enriched


def _summarize_group_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute race/starter summary stats: AGF#1 win%, surprise%, inside/outside gate win%, avg win ganyan."""
    race_ids: set[int] = set()
    agf1_races: set[int] = set()
    agf1_wins = 0
    surprise_wins = 0
    win_ganyans: list[float] = []
    inside_starts = 0
    inside_wins = 0
    outside_starts = 0
    outside_wins = 0

    for r in rows:
        rid = int(r["race_id"])
        race_ids.add(rid)
        win = int(r["is_win"] >= 0.5)
        dist = int(r["distance_m"])
        gate = int(r["start_gate"]) if r.get("start_gate") is not None else None

        if r.get("agf_rank_1") == 1:
            agf1_races.add(rid)
            if win:
                agf1_wins += 1
        if win:
            if r.get("agf_rank_1") is not None:
                if int(r["agf_rank_1"]) >= 4:
                    surprise_wins += 1
            elif r.get("win_odds") is not None and float(r["win_odds"]) >= 10.0:
                surprise_wins += 1
            if r.get("win_odds") is not None:
                win_ganyans.append(float(r["win_odds"]))
        if dist <= 1500 and gate is not None:
            if 1 <= gate <= 3:
                inside_starts += 1
                inside_wins += win
            elif gate >= 9:
                outside_starts += 1
                outside_wins += win

    n_races = len(race_ids)
    n_agf1 = len(agf1_races)
    return {
        "races": n_races,
        "starts": len(rows),
        "agf1_starts": n_agf1,
        "agf1_wins": agf1_wins,
        "agf1_win_pct": round(100.0 * agf1_wins / n_agf1, 2) if n_agf1 else 0.0,
        "surprise_wins": surprise_wins,
        "surprise_pct": round(100.0 * surprise_wins / n_races, 2) if n_races else 0.0,
        "inside_starts": inside_starts,
        "inside_wins": inside_wins,
        "inside_win_pct": round(100.0 * inside_wins / inside_starts, 2) if inside_starts else 0.0,
        "outside_starts": outside_starts,
        "outside_wins": outside_wins,
        "outside_win_pct": round(100.0 * outside_wins / outside_starts, 2) if outside_starts else 0.0,
        "avg_win_ganyan": round(float(np.mean(win_ganyans)), 2) if win_ganyans else None,
    }


def _fmt_pct(rate: float) -> str:
    return f"%{rate * 100.0:.1f}"


def _fmt_q(q_val: float) -> str:
    if q_val < 0.0001:
        return f"{q_val:.2e}"
    return f"{q_val:.4f}"


def _fmt_roi(roi_pct: float | None) -> str:
    if roi_pct is None:
        return "-"
    return f"{roi_pct:+.1f}%"


def _write_winning_factors_study_md(study: dict[str, Any], out_path: Path) -> Path:
    """Render `winning_factors_study.md` with breed comparison, surface breakdown, and 10-factor FDR table."""
    now = study["generated_at"]
    lines = [
        "# Geçmiş Yarışlarda Kazanan Atların Matematiksel ve İstatistiksel Faktör Analizi",
        "",
        (
            f"> Son Güncelleme: `{now}` | Tamamlanan Koşu: **{study['total_races']}** | "
            f"Aktif Start: **{study['total_starters']}** | Modellenmiş Start: **{study['predicted_starters']}**"
        ),
        (
            f"> Çoklu Test ve Aşırı Uyum Koruması: Poisson-Binomial z-testi + **Benjamini-Hochberg FDR** "
            f"(Aktif kural eşiği: `n >= {MIN_RULE_SAMPLE_SIZE}`, `|Δ| >= %{MIN_RULE_EFFECT_DELTA*100:.0f}`, `q <= {MAX_RULE_FDR_Q:.2f}`)."
        ),
        "",
        "## 1. Irk Karşılaştırması (`INGILIZ` vs `ARAP`)",
        "",
        "| Irk | Koşu | Start | AGF #1 Kazanma % | Sürpriz % (AGF 4+) | İç Kulvar (<=1500m) % | Dış Kulvar (<=1500m) % | Ort. Kazanan Ganyan |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for breed in ("INGILIZ", "ARAP"):
        bm = study["breed_comparison"].get(breed, {})
        gny_str = f"{bm['avg_win_ganyan']:.2f}" if bm.get("avg_win_ganyan") is not None else "-"
        lines.append(
            f"| {breed} | {bm.get('races', 0)} | {bm.get('starts', 0)} | "
            f"%{bm.get('agf1_win_pct', 0.0):.1f} | %{bm.get('surprise_pct', 0.0):.1f} | "
            f"%{bm.get('inside_win_pct', 0.0):.1f} (n={bm.get('inside_starts', 0)}) | "
            f"%{bm.get('outside_win_pct', 0.0):.1f} (n={bm.get('outside_starts', 0)}) | {gny_str} |"
        )

    lines.extend(
        [
            "",
            "## 2. Pist Bazlı Dağılım (`Kum` / `Çim` / `Sentetik`)",
            "",
            "| Pist | Koşu | Start | AGF #1 Kazanma % | Sürpriz % (AGF 4+) | İç Kulvar (<=1500m) % | Dış Kulvar (<=1500m) % | Ort. Kazanan Ganyan |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    surface_order = ["Kum", "Çim", "Sentetik"] + [
        s for s in sorted(study["surface_breakdown"].keys()) if s not in ("Kum", "Çim", "Sentetik")
    ]
    for surf in surface_order:
        if surf not in study["surface_breakdown"]:
            continue
        sm = study["surface_breakdown"][surf]
        gny_str = f"{sm['avg_win_ganyan']:.2f}" if sm.get("avg_win_ganyan") is not None else "-"
        lines.append(
            f"| {surf} | {sm.get('races', 0)} | {sm.get('starts', 0)} | "
            f"%{sm.get('agf1_win_pct', 0.0):.1f} | %{sm.get('surprise_pct', 0.0):.1f} | "
            f"%{sm.get('inside_win_pct', 0.0):.1f} (n={sm.get('inside_starts', 0)}) | "
            f"%{sm.get('outside_win_pct', 0.0):.1f} (n={sm.get('outside_starts', 0)}) | {gny_str} |"
        )

    lines.extend(
        [
            "",
            "## 3. 10 Kantitatif Faktör İstatistiksel Analiz Tablosu (Genel + BH FDR)",
            "",
            "| Faktör | Açıklama | n | Gerçekleşen % | Beklenen % | Fark (Δ) | z-Skoru | p-Değeri | FDR q-Değeri | Düz Bahis ROI % | Durum |",
            "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |",
        ]
    )
    for f in study["overall_factors"]:
        status = "FDR ONAYLI" if f["significant_fdr"] else ("Yetersiz n" if f["sample_size"] < MIN_RULE_SAMPLE_SIZE else "Eşik Altı")
        lines.append(
            f"| `{f['factor_key']}` | {f['label_tr']} | {f['sample_size']} | "
            f"{_fmt_pct(f['observed_rate'])} | {_fmt_pct(f['expected_rate'])} | "
            f"{f['effect_delta']*100.0:+.1f}p | {f['z_score']:+.2f} | "
            f"{_fmt_q(f['p_value'])} | {_fmt_q(f['q_value'])} | {_fmt_roi(f['roi_pct'])} | {status} |"
        )

    # Highlight strongest breed x surface and track x surface findings
    sig_bs = [x for x in study["breed_surface_factors"] if x["significant_fdr"]]
    sig_ts = [x for x in study["track_surface_factors"] if x["significant_fdr"]]
    lines.extend(["", "## 4. Irk × Pist ve Hipodrom × Pist Bazlı Öne Çıkan FDR Bulguları", ""])
    if sig_bs or sig_ts:
        for item in sorted(sig_bs + sig_ts, key=lambda x: (x["q_value"], -abs(x["effect_delta"])))[:20]:
            scope = (
                f"{item['scope_track']} {item['scope_surface']} ({item['scope_breed']})"
                if item.get("scope_track")
                else f"GENEL {item['scope_surface']} ({item['scope_breed']})"
            )
            lines.append(
                f"- **`{item['factor_key']}` · {scope}**: n={item['sample_size']}, "
                f"Gerçekleşen {_fmt_pct(item['observed_rate'])} vs Beklenen {_fmt_pct(item['expected_rate'])} "
                f"(Δ={item['effect_delta']*100.0:+.1f}p, z={item['z_score']:+.2f}, q={_fmt_q(item['q_value'])}, "
                f"ROI={_fmt_roi(item['roi_pct'])})."
            )
    else:
        lines.append(
            f"- Mevcut veri setinde `n >= {MIN_RULE_SAMPLE_SIZE}`, `|Δ| >= %{MIN_RULE_EFFECT_DELTA*100:.0f}` ve "
            f"`FDR q <= {MAX_RULE_FDR_Q:.2f}` üçlü eşiğini aşan alt-kırılım sapması bulunmamaktadır."
        )

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


def _write_hippodrome_profiles_md(
    profiles: dict[str, dict[str, Any]],
    now: str,
    out_path: Path,
) -> Path:
    """Render expanded 10-track `hippodrome_profiles.md`."""
    prof_lines = [
        "# Hipodrom İstatistiksel Profilleri (`hippodrome_profiles.md`)",
        "",
        f"> Son Güncelleme: `{now}` | Sadece 10 TJK Yurt İçi Hipodromu",
        "",
        "| Hipodrom | Koşu | Start | AGF #1 Kazanma % | Sürpriz % (AGF 4+) | İç Kulvar (<=1500m, 1-3) Kazanma % | Dış Kulvar (<=1500m, 9+) Kazanma % | Ort. Kazanan Ganyan |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for trk in sorted(profiles.keys()):
        tp = profiles[trk]
        gny_str = f"{tp['avg_win_ganyan']:.2f}" if tp.get("avg_win_ganyan") is not None else "-"
        prof_lines.append(
            f"| {trk} | {tp['races']} | {tp['starts']} | "
            f"%{tp['agf1_win_pct']:.1f} (n={tp['agf1_starts']}) | %{tp['surprise_pct']:.1f} | "
            f"%{tp['inside_win_pct']:.1f} (n={tp['inside_starts']}) | "
            f"%{tp['outside_win_pct']:.1f} (n={tp['outside_starts']}) | {gny_str} |"
        )
    out_path.write_text("\n".join(prof_lines) + "\n", encoding="utf-8")
    return out_path


def mine_winning_horse_factors(
    *,
    db_path: Path | str | None = None,
    memory_dir: Path | str | None = None,
    write_markdown: bool = True,
) -> dict[str, Any]:
    """Analyze WHY winning horses won across all completed historical races across 10 quantitative dimensions.

    Computes exact n, observed_rate, expected_rate, effect_delta, z_score, two-sided p_value,
    Benjamini-Hochberg FDR q_value, and flat-bet win ROI% overall, by (breed, surface), and by (track, surface, breed).
    """
    target_db = Path(db_path) if db_path is not None else DB_PATH
    mem_dir = Path(memory_dir) if memory_dir is not None else MEMORY_DIR
    mem_dir.mkdir(parents=True, exist_ok=True)
    now = utcnow_iso()

    with db_session(target_db) as conn:
        rows = _load_completed_starters(conn)

    total_races = len({int(r["race_id"]) for r in rows})
    total_starters = len(rows)
    predicted_starters = sum(1 for r in rows if r["has_prediction"])

    # 1. Overall 10 factors + Breed×Surface + Track×Surface×Breed buckets
    overall_buckets: dict[str, list[tuple[float, float, float | None]]] = {k: [] for k, _, _ in WINNING_FACTOR_SPECS}
    bs_buckets: dict[tuple[str, str, str], list[tuple[float, float, float | None]]] = defaultdict(list)
    tsb_buckets: dict[tuple[str, str, str, str], list[tuple[float, float, float | None]]] = defaultdict(list)

    by_breed: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_surface: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_track: dict[str, list[dict[str, Any]]] = {info["name"]: [] for info in DOMESTIC_TRACKS.values()}

    for r in rows:
        trk = str(r["track_name"])
        surf = str(r["surface"])
        brd = str(r["breed"])
        rec = (float(r["is_win"]), float(r["expected_prob"]), r["win_odds"])

        by_breed[brd].append(r)
        by_surface[surf].append(r)
        by_track.setdefault(trk, []).append(r)

        for factor_key, _, predicate in WINNING_FACTOR_SPECS:
            if predicate(r):
                overall_buckets[factor_key].append(rec)
                bs_buckets[(brd, surf, factor_key)].append(rec)
                tsb_buckets[(trk, surf, brd, factor_key)].append(rec)

    overall_factors: list[dict[str, Any]] = []
    for factor_key, label_tr, _ in WINNING_FACTOR_SPECS:
        st = _compute_bucket_stats(overall_buckets[factor_key])
        st["factor_key"] = factor_key
        st["label_tr"] = label_tr
        overall_factors.append(st)
    _attach_fdr_q_values(overall_factors, min_sample_size=1)

    breed_surface_factors: list[dict[str, Any]] = []
    for (brd, surf, factor_key), recs in sorted(bs_buckets.items()):
        st = _compute_bucket_stats(recs)
        st.update(
            {
                "scope_track": None,
                "scope_surface": surf,
                "scope_breed": brd,
                "factor_key": factor_key,
                "label_tr": FACTOR_LABEL_MAP[factor_key],
                "rule_key": f"all_{_slug_key(surf)}_{_slug_key(brd)}_{factor_key}",
            }
        )
        breed_surface_factors.append(st)
    _attach_fdr_q_values(breed_surface_factors, min_sample_size=MIN_RULE_SAMPLE_SIZE)

    track_surface_factors: list[dict[str, Any]] = []
    for (trk, surf, brd, factor_key), recs in sorted(tsb_buckets.items()):
        st = _compute_bucket_stats(recs)
        st.update(
            {
                "scope_track": trk,
                "scope_surface": surf,
                "scope_breed": brd,
                "factor_key": factor_key,
                "label_tr": FACTOR_LABEL_MAP[factor_key],
                "rule_key": f"{_slug_key(trk)}_{_slug_key(surf)}_{_slug_key(brd)}_{factor_key}",
            }
        )
        track_surface_factors.append(st)
    _attach_fdr_q_values(track_surface_factors, min_sample_size=MIN_RULE_SAMPLE_SIZE)

    breed_comparison = {
        breed: _summarize_group_metrics(by_breed.get(breed, []))
        for breed in ("INGILIZ", "ARAP")
    }
    surface_breakdown = {
        surf: _summarize_group_metrics(s_rows)
        for surf, s_rows in sorted(by_surface.items())
    }
    hippodrome_profiles = {
        trk: _summarize_group_metrics(t_rows)
        for trk, t_rows in sorted(by_track.items())
    }

    study: dict[str, Any] = {
        "generated_at": now,
        "total_races": total_races,
        "total_starters": total_starters,
        "predicted_starters": predicted_starters,
        "fdr_threshold": MAX_RULE_FDR_Q,
        "overall_factors": overall_factors,
        "breed_comparison": breed_comparison,
        "surface_breakdown": surface_breakdown,
        "breed_surface_factors": breed_surface_factors,
        "track_surface_factors": track_surface_factors,
        "hippodrome_profiles": hippodrome_profiles,
    }

    study_md_path = mem_dir / "winning_factors_study.md"
    if write_markdown:
        _write_winning_factors_study_md(study, study_md_path)
    study["study_md_path"] = str(study_md_path)
    return study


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
    """Scan completed race history across 10 quantitative factors with BH-FDR control and sync 3 Markdown memory files."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    mem_dir = Path(memory_dir) if memory_dir is not None else MEMORY_DIR
    mem_dir.mkdir(parents=True, exist_ok=True)

    study = mine_winning_horse_factors(db_path=target_db, memory_dir=mem_dir, write_markdown=True)
    now = study["generated_at"]

    # Joint Benjamini-Hochberg FDR across all candidate rule buckets (both overall breed×surface and track×surface×breed)
    candidates: list[dict[str, Any]] = [dict(x) for x in study["breed_surface_factors"]] + [
        dict(x) for x in study["track_surface_factors"]
    ]
    _attach_fdr_q_values(candidates, min_sample_size=MIN_RULE_SAMPLE_SIZE)

    active_rules_count = 0
    evaluated_rules: list[dict[str, Any]] = []

    with db_session(target_db) as conn:
        for item in candidates:
            n = int(item["sample_size"])
            obs = float(item["observed_rate"])
            exp = float(item["expected_rate"])
            delta = float(item["effect_delta"])
            z = float(item["z_score"])
            p_val = float(item["p_value"])
            q_val = float(item["q_value"])
            roi_pct = item.get("roi_pct")
            trk = item["scope_track"]
            surf = item["scope_surface"]
            brd = item["scope_breed"]
            tag = item["factor_key"]
            rule_key = item["rule_key"]

            # Strict triple guard: n >= 30 AND |effect_delta| >= 0.05 AND BH FDR q_value <= 0.10
            is_valid = bool(
                n >= MIN_RULE_SAMPLE_SIZE
                and abs(delta) >= MIN_RULE_EFFECT_DELTA
                and q_val <= MAX_RULE_FDR_Q
            )
            adj = (
                float(np.clip(delta * 1.4, -MAX_LEARNED_RULE_LOG_ODDS_ADJ, MAX_LEARNED_RULE_LOG_ODDS_ADJ))
                if is_valid
                else 0.0
            )
            scope_lbl = f"{trk} {surf} ({brd})" if trk else f"GENEL {surf} ({brd})"
            desc = (
                f"{scope_lbl}: {FACTOR_LABEL_MAP[tag]} — Örneklem n={n}, "
                f"Beklenen %{exp*100:.1f} vs Gerçekleşen %{obs*100:.1f} "
                f"(Fark {delta*100:+.1f} puan, z={z:+.2f}, p={_fmt_q(p_val)}, FDR q={_fmt_q(q_val)}, "
                f"ROI={_fmt_roi(roi_pct)})."
            )

            conn.execute(
                """
                INSERT INTO learned_rules (
                    scope_track, scope_surface, scope_breed, rule_key,
                    sample_size, observed_rate, expected_rate, effect_delta,
                    adjustment_weight, description_tr, active, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rule_key) DO UPDATE SET
                    scope_track = excluded.scope_track,
                    scope_surface = excluded.scope_surface,
                    scope_breed = excluded.scope_breed,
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
                        "scope_track": trk,
                        "scope_surface": surf,
                        "scope_breed": brd,
                        "factor_key": tag,
                        "sample_size": n,
                        "observed_rate": obs,
                        "expected_rate": exp,
                        "effect_delta": delta,
                        "z_score": z,
                        "p_value": p_val,
                        "q_value": q_val,
                        "roi_pct": roi_pct,
                        "adjustment_weight": round(adj, 4),
                        "description_tr": desc,
                    }
                )

    # Sync Markdown memory files for AGENTS.md & skills consumption
    lessons_lines = [
        "# Öğrenilmiş İstatistiksel Dersler (`lessons_learned.md`)",
        "",
        (
            f"> Son Güncelleme: `{now}` | Aşırı Uyum ve Çoklu Test (FDR) Koruması: "
            f"Yalnızca **`n >= {MIN_RULE_SAMPLE_SIZE}`**, **`|fark| >= %{MIN_RULE_EFFECT_DELTA*100:.0f}`** ve "
            f"**Benjamini-Hochberg `q <= {MAX_RULE_FDR_Q:.2f}`** üçlü eşiğini geçen kalıplar aktif kural olarak uygulanır."
        ),
        "",
        "## Aktif FDR Doğrulanmış Kurallar",
        "",
    ]
    if evaluated_rules:
        lessons_lines.extend(
            [
                "| Kural Anahtarı | n | Gerçekleşen % | Beklenen % | Fark (Δ) | z | FDR q | ROI % | Log-Odds Düzeltme |",
                "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for r in sorted(evaluated_rules, key=lambda x: (x["q_value"], -abs(x["effect_delta"]))):
            lessons_lines.append(
                f"| `{r['rule_key']}` | {r['sample_size']} | {_fmt_pct(r['observed_rate'])} | "
                f"{_fmt_pct(r['expected_rate'])} | {r['effect_delta']*100:+.1f}p | "
                f"{r['z_score']:+.2f} | {_fmt_q(r['q_value'])} | {_fmt_roi(r['roi_pct'])} | "
                f"`{r['adjustment_weight']:+.3f}` |"
            )
        lessons_lines.append("")
        for r in sorted(evaluated_rules, key=lambda x: (x["q_value"], -abs(x["effect_delta"]))):
            lessons_lines.append(
                f"- **`{r['rule_key']}`** (log-odds: `{r['adjustment_weight']:+.3f}`, FDR `q={_fmt_q(r['q_value'])}`): {r['description_tr']}"
            )
    else:
        lessons_lines.append(
            f"- Şu an `n >= {MIN_RULE_SAMPLE_SIZE}`, `|Δ| >= %{MIN_RULE_EFFECT_DELTA*100:.0f}` ve "
            f"`FDR q <= {MAX_RULE_FDR_Q:.2f}` üçlü eşiğini aşan aktif düzeltme kuralı bulunmuyor; mevcut model kalibrasyonu dengeli."
        )

    lessons_path = mem_dir / "lessons_learned.md"
    lessons_path.write_text("\n".join(lessons_lines) + "\n", encoding="utf-8")

    hippo_path = _write_hippodrome_profiles_md(
        study["hippodrome_profiles"],
        now,
        mem_dir / "hippodrome_profiles.md",
    )

    return {
        "active_rules": active_rules_count,
        "evaluated_buckets": len(candidates),
        "fdr_threshold": MAX_RULE_FDR_Q,
        "rules": evaluated_rules,
        "overall_factors": study["overall_factors"],
        "study_md_path": study["study_md_path"],
        "lessons_md_path": str(lessons_path),
        "hippodrome_md_path": str(hippo_path),
    }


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

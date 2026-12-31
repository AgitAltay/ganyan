"""Strict point-in-time (zero look-ahead leakage) 62-feature builder for TJK horse racing.

CRITICAL DESIGN RULES:
1. For any race on `race_date = D`, ALL historical horse, jockey, trainer, owner,
   sire, dam-sire, speed, pace, and start-gate statistics MUST be aggregated
   strictly from completed races with `race_date < D`.
2. Market columns (`agf_pct_1`, `probable_odds`, `closing_ganyan`) are NEVER
   included in `STAGE1_FEATURE_NAMES`. They are passed separately for Stage 2
   Benter calibration only.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

from backend.config import DB_PATH
from backend.db.schema import db_session

STAGE1_FEATURE_NAMES: list[str] = [
    # 1. Speed & Time (10)
    "speed_last1",
    "speed_mean3",
    "speed_max5",
    "speed_trend3",
    "eid_vs_par",
    "closing_son800_index",
    "best_dist_speed",
    "speed_consistency_std",
    "career_starts",
    "is_debut",
    # 2. Track, Surface & Distance Affinity (10)
    "horse_win_rate_eb",
    "horse_top3_rate_eb",
    "horse_track_win_rate_eb",
    "horse_surface_win_rate_eb",
    "horse_surface_top3_rate_eb",
    "horse_dist_win_rate_eb",
    "horse_wet_win_rate_eb",
    "is_wet_track",
    "surface_switch_flag",
    "dist_delta_from_last",
    # 3. Weight, Handicap & Class (8)
    "weight_kg",
    "weight_vs_field_mean",
    "weight_delta_last",
    "hp",
    "hp_vs_field_mean",
    "hp_rank_pct",
    "prize_class_ratio",
    "age_vs_field_mean",
    # 4. Pace Scenario & Running Style (8)
    "style_is_kacak",
    "style_is_takipci",
    "style_is_bekleme",
    "race_kacak_count",
    "is_lone_speed",
    "pace_collapse_sprint_bonus",
    "field_size",
    "relative_stall_pct",
    # 5. Human & Stable Synergy (10)
    "jockey_win_rate_90d",
    "jockey_track_win_rate",
    "trainer_win_rate_90d",
    "jockey_horse_past_wins",
    "jockey_horse_starts",
    "jockey_trainer_synergy",
    "jockey_upgrade_delta",
    "is_apprentice",
    "ekuri_has_mate",
    "owner_win_rate",
    # 6. Pedigree / Bloodline (6)
    "sire_surface_win_rate",
    "sire_dist_win_rate",
    "sire_overall_win_rate",
    "dam_sire_surface_win_rate",
    "sire_wet_win_rate",
    "maiden_pedigree_boost",
    # 7. Fitness, Rest, Equipment & Gate Bias (10)
    "days_since_last_race",
    "is_fresh_14_28d",
    "is_layoff_60d_plus",
    "races_last_30d",
    "s20_score",
    "workout_score",
    "has_kg_change",
    "has_db_change",
    "has_any_equip_change",
    "track_dist_gate_bias",
]

FORBIDDEN_STAGE1_COLS = frozenset(
    {"agf_pct_1", "agf_pct_2", "agf_rank_1", "agf_rank_2", "probable_odds", "closing_ganyan", "finish_position"}
)


def _eb_rate(wins: float, starts: float, prior: float = 0.11, m: float = 12.0) -> float:
    return (wins + m * prior) / (starts + m)


def _dist_bucket(d: int) -> str:
    if d < 1400:
        return "Sprint"
    if d <= 1800:
        return "Orta"
    return "Uzun"


def _is_wet_cond(cond: str | None) -> bool:
    if not cond:
        return False
    c = cond.casefold()
    return any(k in c for k in ("ağır", "yumuşak", "ıslak", "sulu", "nemli"))


def _par_speed_sec(breed: str, surface: str, distance_m: int) -> float:
    base_per_km = 61.8 if breed == "INGILIZ" else 67.0
    surf_add = 1.5 if surface == "Kum" else (0.5 if surface == "Sentetik" else 0.0)
    return (distance_m / 1000.0) * base_per_km + surf_add


@dataclass
class FeatureRow:
    race_id: int
    entry_id: int
    race_date: str
    track_id: int
    track_name: str
    race_number: int
    breed: str
    surface: str
    distance_m: int
    program_no: int
    start_gate: int
    horse_id: int
    horse_name: str
    scratched: int
    finish_position: int | None
    agf_pct: float | None
    probable_odds: float | None
    closing_ganyan: float | None
    running_style: str
    features: list[float]
    sub_scores: dict[str, float]


def build_point_in_time_dataset(
    *,
    db_path: Path | str | None = None,
    breed_filter: str | None = None,
    min_date: str | None = None,
    max_date: str | None = None,
    include_scheduled: bool = True,
) -> list[FeatureRow]:
    """Chronologically walk races day-by-day and build leakage-free feature rows.

    History state is strictly updated AFTER an entire calendar day `D` has been
    transformed, guaranteeing zero intra-day or future look-ahead leakage.
    """
    sql = """
    SELECT
        r.id AS race_id,
        r.race_date,
        r.track_id,
        t.name AS track_name,
        r.race_number,
        r.breed,
        r.race_type,
        r.distance_m,
        r.surface,
        r.track_condition,
        r.first_prize_tl,
        r.son_800_sec,
        r.status,
        re.id AS entry_id,
        re.horse_id,
        h.name AS horse_name,
        h.sire,
        h.dam_sire,
        re.program_no,
        re.start_gate,
        re.age_years,
        re.weight_kg,
        re.jockey_name,
        re.is_apprentice,
        re.trainer_name,
        re.owner_name,
        re.ekuri_group,
        re.hp,
        re.kgs,
        re.s20,
        re.eid_sec,
        re.last_six_str,
        re.equipment,
        re.agf_pct_1,
        re.probable_odds,
        re.closing_ganyan,
        re.finish_position,
        re.finish_time_sec,
        re.scratched,
        re.workout_score,
        re.workout_800_sec
    FROM race_entries re
    JOIN races r ON r.id = re.race_id
    JOIN tracks t ON t.id = r.track_id
    JOIN horses h ON h.id = re.horse_id
    WHERE 1=1
    """
    params: list[Any] = []
    if breed_filter:
        sql += " AND r.breed = ?"
        params.append(breed_filter)
    if max_date:
        sql += " AND r.race_date <= ?"
        params.append(max_date)
    if not include_scheduled:
        sql += " AND r.status = 'completed'"
    sql += " ORDER BY r.race_date ASC, r.track_id ASC, r.race_number ASC, re.program_no ASC"

    with db_session(db_path or DB_PATH) as conn:
        raw_rows = [dict(r) for r in conn.execute(sql, params).fetchall()]

    # Group strictly by calendar date -> race_id
    days_map: dict[str, dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for row in raw_rows:
        days_map[row["race_date"]][int(row["race_id"])].append(row)

    # Point-in-time accumulators (strictly updated AFTER day D is processed)
    horse_hist: dict[int, list[dict[str, Any]]] = defaultdict(list)
    jockey_hist: dict[str, list[tuple[date, int, int]]] = defaultdict(list)  # (date, track_id, win)
    trainer_hist: dict[str, list[tuple[date, int]]] = defaultdict(list)
    owner_stats: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # [wins, starts]
    jh_stats: dict[tuple[str, int], list[int]] = defaultdict(lambda: [0, 0])
    jt_stats: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    sire_overall: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    sire_surface: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    sire_dist: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    sire_wet: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    dam_sire_surface: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    gate_bucket_stats: dict[tuple[int, str, str, int], list[int]] = defaultdict(lambda: [0, 0])

    out_rows: list[FeatureRow] = []

    for rdate_str in sorted(days_map.keys()):
        rdate = date.fromisoformat(rdate_str)
        emit_day = (min_date is None) or (rdate_str >= min_date)

        # Pass 1: Build features for every race on day `rdate_str` using ONLY history < rdate_str
        if emit_day:
            for race_id, runners in days_map[rdate_str].items():
                active_runners = [r for r in runners if not r["scratched"]]
                field_size = max(1, len(active_runners))
                first = runners[0]
                breed = first["breed"]
                surface = first["surface"]
                distance_m = int(first["distance_m"])
                d_bucket = _dist_bucket(distance_m)
                track_id = int(first["track_id"])
                is_wet = 1.0 if _is_wet_cond(first["track_condition"]) else 0.0
                race_prize = float(first["first_prize_tl"] or 300000.0)
                par_sec = _par_speed_sec(breed, surface, distance_m)

                # Field means for relative features
                weights = [float(r["weight_kg"] or 56.5) for r in active_runners]
                mean_wt = float(np.mean(weights)) if weights else 56.5
                hps = [float(r["hp"] or 45.0) for r in active_runners]
                mean_hp = float(np.mean(hps)) if hps else 45.0
                ages = [float(r["age_years"] or 4.0) for r in active_runners]
                mean_age = float(np.mean(ages)) if ages else 4.0

                ekuri_counts: dict[str, int] = defaultdict(int)
                for r in active_runners:
                    if r["ekuri_group"]:
                        ekuri_counts[str(r["ekuri_group"])] += 1

                # Infer each runner's running style from strictly past history & gate/sire cues
                inferred_styles: dict[int, str] = {}
                for r in runners:
                    hid = int(r["horse_id"])
                    hh = horse_hist.get(hid, [])
                    if hh:
                        # Horses with strong sprint wins / fast early speed tend to be KACAK
                        sprint_wins = sum(1 for x in hh if x["dist"] <= 1400 and x["pos"] <= 2)
                        long_closes = sum(1 for x in hh if x["dist"] >= 1800 and x["pos"] <= 3)
                        avg_speed = float(np.mean([x["speed"] for x in hh[-4:]]))
                        if sprint_wins >= 1 and avg_speed > 0.35:
                            st = "KACAK"
                        elif long_closes >= 1 or (hh[-1]["son800_idx"] > 0.35):
                            st = "BEKLEME"
                        else:
                            st = "TAKIPCI"
                    else:
                        # Debut style prior from distance/sire
                        st = "KACAK" if distance_m <= 1300 else ("BEKLEME" if distance_m >= 1900 else "TAKIPCI")
                    inferred_styles[int(r["entry_id"])] = st

                race_kacak_count = sum(
                    1 for r in active_runners if inferred_styles[int(r["entry_id"])] == "KACAK"
                )

                # Pre-rank HP inside the field
                hp_sorted = sorted(hps)

                for r in runners:
                    hid = int(r["horse_id"])
                    eid = int(r["entry_id"])
                    hh = horse_hist.get(hid, [])
                    starts = len(hh)
                    is_debut = 1.0 if starts == 0 else 0.0

                    # 1. Speed & Time
                    speeds = [x["speed"] for x in hh]
                    speed_last1 = speeds[-1] if speeds else 0.0
                    speed_mean3 = float(np.mean(speeds[-3:])) if speeds else 0.0
                    speed_max5 = float(np.max(speeds[-5:])) if speeds else 0.0
                    speed_trend3 = (speeds[-1] - speeds[-3]) if len(speeds) >= 3 else (speeds[-1] - speeds[0] if len(speeds) == 2 else 0.0)
                    speed_std = float(np.std(speeds[-5:])) if len(speeds) >= 2 else 0.5

                    eid_vs_par = (par_sec - float(r["eid_sec"])) if r["eid_sec"] else 0.0
                    son800_list = [x["son800_idx"] for x in hh[-4:] if x["son800_idx"] is not None]
                    closing_son800_idx = float(np.mean(son800_list)) if son800_list else 0.0
                    dist_speeds = [x["speed"] for x in hh if x["dist_bucket"] == d_bucket]
                    best_dist_speed = float(np.max(dist_speeds)) if dist_speeds else speed_mean3

                    # 2. Track, Surface & Distance Affinity
                    h_wins = sum(1 for x in hh if x["pos"] == 1)
                    h_top3 = sum(1 for x in hh if x["pos"] <= 3)
                    t_runs = [x for x in hh if x["track_id"] == track_id]
                    s_runs = [x for x in hh if x["surface"] == surface]
                    d_runs = [x for x in hh if x["dist_bucket"] == d_bucket]
                    w_runs = [x for x in hh if x["is_wet"]]

                    horse_win_eb = _eb_rate(h_wins, starts, 0.11, 8.0)
                    horse_top3_eb = _eb_rate(h_top3, starts, 0.31, 8.0)
                    horse_track_eb = _eb_rate(sum(1 for x in t_runs if x["pos"] == 1), len(t_runs), horse_win_eb, 6.0)
                    horse_surf_eb = _eb_rate(sum(1 for x in s_runs if x["pos"] == 1), len(s_runs), horse_win_eb, 6.0)
                    horse_surf_t3_eb = _eb_rate(sum(1 for x in s_runs if x["pos"] <= 3), len(s_runs), horse_top3_eb, 6.0)
                    horse_dist_eb = _eb_rate(sum(1 for x in d_runs if x["pos"] == 1), len(d_runs), horse_win_eb, 6.0)
                    horse_wet_eb = _eb_rate(sum(1 for x in w_runs if x["pos"] == 1), len(w_runs), horse_win_eb, 5.0)
                    surface_switch = 1.0 if (hh and hh[-1]["surface"] != surface) else 0.0
                    dist_delta = float(distance_m - hh[-1]["dist"]) if hh else 0.0

                    # 3. Weight, Handicap & Class
                    wt = float(r["weight_kg"] or mean_wt)
                    wt_vs_field = wt - mean_wt
                    wt_delta_last = (wt - hh[-1]["weight"]) if hh else 0.0
                    hp_val = float(r["hp"] or mean_hp)
                    hp_vs_field = hp_val - mean_hp
                    hp_rank_pct = float(sum(1 for x in hp_sorted if x <= hp_val)) / max(1, len(hp_sorted))
                    last3_prizes = [x["prize"] for x in hh[-3:] if x["prize"] > 0]
                    prize_class_ratio = (float(np.mean(last3_prizes)) / max(1.0, race_prize)) if last3_prizes else 1.0
                    age_vs_field = float(r["age_years"] or mean_age) - mean_age

                    # 4. Pace Scenario
                    style = inferred_styles[eid]
                    style_k = 1.0 if style == "KACAK" else 0.0
                    style_t = 1.0 if style == "TAKIPCI" else 0.0
                    style_b = 1.0 if style == "BEKLEME" else 0.0
                    is_lone_speed = 1.0 if (style == "KACAK" and race_kacak_count == 1) else 0.0
                    pace_collapse_bonus = 1.0 if (style == "BEKLEME" and race_kacak_count >= 4) else (
                        -0.6 if (style == "KACAK" and race_kacak_count >= 4) else 0.0
                    )
                    gate = int(r["start_gate"] or r["program_no"])
                    rel_stall = float(gate - 1) / max(1, field_size - 1)

                    # 5. Human & Stable Synergy
                    jname = r["jockey_name"] or ""
                    tname = r["trainer_name"] or ""
                    oname = r["owner_name"] or ""

                    j_rec = [x for x in jockey_hist.get(jname, []) if (rdate - x[0]).days <= 90]
                    j_win_90d = _eb_rate(sum(x[2] for x in j_rec), len(j_rec), 0.11, 20.0)
                    j_trk = [x for x in jockey_hist.get(jname, []) if x[1] == track_id]
                    j_track_win = _eb_rate(sum(x[2] for x in j_trk), len(j_trk), j_win_90d, 15.0)

                    tr_rec = [x for x in trainer_hist.get(tname, []) if (rdate - x[0]).days <= 90]
                    tr_win_90d = _eb_rate(sum(x[1] for x in tr_rec), len(tr_rec), 0.11, 20.0)

                    jh_w, jh_s = jh_stats.get((jname, hid), [0, 0])
                    jt_w, jt_s = jt_stats.get((jname, tname), [0, 0])
                    jt_synergy = _eb_rate(jt_w, jt_s, (j_win_90d + tr_win_90d) / 2.0, 12.0)

                    prev_j_rate = hh[-1]["jockey_rate"] if hh else j_win_90d
                    jockey_upgrade = j_win_90d - prev_j_rate
                    is_ap = 1.0 if r["is_apprentice"] else 0.0
                    ekuri_has_mate = 1.0 if (r["ekuri_group"] and ekuri_counts[str(r["ekuri_group"])] >= 2) else 0.0
                    ow_w, ow_s = owner_stats.get(oname, [0, 0])
                    owner_win_rate = _eb_rate(ow_w, ow_s, 0.11, 20.0)

                    # 6. Pedigree / Bloodline
                    sire = r["sire"] or ""
                    dam_sire = r["dam_sire"] or ""
                    so_w, so_s = sire_overall.get(sire, [0, 0])
                    sire_overall_wr = _eb_rate(so_w, so_s, 0.11, 25.0)
                    ss_w, ss_s = sire_surface.get((sire, surface), [0, 0])
                    sire_surf_wr = _eb_rate(ss_w, ss_s, sire_overall_wr, 15.0)
                    sd_w, sd_s = sire_dist.get((sire, d_bucket), [0, 0])
                    sire_dist_wr = _eb_rate(sd_w, sd_s, sire_overall_wr, 15.0)
                    ds_w, ds_s = dam_sire_surface.get((dam_sire, surface), [0, 0])
                    dam_sire_surf_wr = _eb_rate(ds_w, ds_s, 0.11, 20.0)
                    sw_w, sw_s = sire_wet.get(sire, [0, 0])
                    sire_wet_wr = _eb_rate(sw_w, sw_s, sire_overall_wr, 12.0)
                    maiden_pedigree_boost = (sire_surf_wr - 0.11) * (1.0 if starts <= 3 else 0.25)

                    # 7. Fitness, Rest, Workouts, Equipment & Gate Bias
                    if hh:
                        days_rest = float(max(1, (rdate - hh[-1]["date"]).days))
                    elif r["kgs"] is not None:
                        days_rest = float(r["kgs"])
                    else:
                        days_rest = 25.0
                    is_fresh = 1.0 if 14.0 <= days_rest <= 28.0 else 0.0
                    is_layoff = 1.0 if days_rest >= 60.0 else 0.0
                    races_30d = float(sum(1 for x in hh if (rdate - x["date"]).days <= 30))
                    s20_score = float(r["s20"] if r["s20"] is not None else 12.0)
                    workout_sc = float(r["workout_score"] if r["workout_score"] is not None else 65.0)

                    curr_eq = set((r["equipment"] or "").split())
                    prev_eq = set((hh[-1]["equipment"] or "").split()) if hh else curr_eq
                    has_kg_chg = 1.0 if ("KG" in (curr_eq ^ prev_eq)) else 0.0
                    has_db_chg = 1.0 if ("DB" in (curr_eq ^ prev_eq)) else 0.0
                    has_any_eq_chg = 1.0 if (curr_eq != prev_eq) else 0.0

                    gate_grp = 0 if gate <= 3 else (1 if gate <= 7 else 2)
                    gb_w, gb_s = gate_bucket_stats.get((track_id, surface, d_bucket, gate_grp), [0, 0])
                    gate_bias = _eb_rate(gb_w, gb_s, 0.11, 25.0) - 0.11

                    feat_vec = [
                        speed_last1, speed_mean3, speed_max5, speed_trend3, eid_vs_par,
                        closing_son800_idx, best_dist_speed, speed_std, float(starts), is_debut,
                        horse_win_eb, horse_top3_eb, horse_track_eb, horse_surf_eb, horse_surf_t3_eb,
                        horse_dist_eb, horse_wet_eb, is_wet, surface_switch, dist_delta,
                        wt, wt_vs_field, wt_delta_last, hp_val, hp_vs_field,
                        hp_rank_pct, prize_class_ratio, age_vs_field,
                        style_k, style_t, style_b, float(race_kacak_count), is_lone_speed,
                        pace_collapse_bonus, float(field_size), rel_stall,
                        j_win_90d, j_track_win, tr_win_90d, float(jh_w), float(jh_s),
                        jt_synergy, jockey_upgrade, is_ap, ekuri_has_mate, owner_win_rate,
                        sire_surf_wr, sire_dist_wr, sire_overall_wr, dam_sire_surf_wr, sire_wet_wr,
                        maiden_pedigree_boost,
                        days_rest, is_fresh, is_layoff, races_30d, s20_score,
                        workout_sc, has_kg_chg, has_db_chg, has_any_eq_chg, gate_bias,
                    ]

                    # Explainable 0..100 sub-scores for Web UI radar & analyst commentary
                    sub_scores = {
                        "speed_score": round(float(np.clip(55.0 + speed_mean3 * 16.0 + eid_vs_par * 4.5, 10, 99)), 1),
                        "track_dist_score": round(float(np.clip(45.0 + (horse_surf_eb - 0.11) * 180.0 + (horse_dist_eb - 0.11) * 140.0 + gate_bias * 250.0, 10, 99)), 1),
                        "human_score": round(float(np.clip(45.0 + (j_win_90d - 0.11) * 240.0 + (tr_win_90d - 0.11) * 140.0 + jockey_upgrade * 120.0, 10, 99)), 1),
                        "pedigree_score": round(float(np.clip(50.0 + (sire_surf_wr - 0.11) * 260.0 + (sire_wet_wr - 0.11) * (200.0 if is_wet else 40.0), 10, 99)), 1),
                        "form_workout_score": round(float(np.clip(0.55 * workout_sc + (10.0 if is_fresh else (-12.0 if is_layoff else 0.0)) + (hp_rank_pct * 25.0) + (6.0 if prize_class_ratio > 1.2 else 0.0), 10, 99)), 1),
                        "pace_fit_score": round(float(np.clip(55.0 + (28.0 if is_lone_speed else 0.0) + pace_collapse_bonus * 24.0 + gate_bias * 180.0, 10, 99)), 1),
                    }

                    out_rows.append(
                        FeatureRow(
                            race_id=race_id,
                            entry_id=eid,
                            race_date=rdate_str,
                            track_id=track_id,
                            track_name=first["track_name"],
                            race_number=int(first["race_number"]),
                            breed=breed,
                            surface=surface,
                            distance_m=distance_m,
                            program_no=int(r["program_no"]),
                            start_gate=gate,
                            horse_id=hid,
                            horse_name=r["horse_name"],
                            scratched=int(r["scratched"]),
                            finish_position=r["finish_position"],
                            agf_pct=r["agf_pct_1"],
                            probable_odds=r["probable_odds"],
                            closing_ganyan=r["closing_ganyan"],
                            running_style=style,
                            features=feat_vec,
                            sub_scores=sub_scores,
                        )
                    )

        # Pass 2: Commit completed results of day `rdate_str` into history AFTER all day features are built
        for race_id, runners in days_map[rdate_str].items():
            first = runners[0]
            if first["status"] != "completed":
                continue
            breed = first["breed"]
            surface = first["surface"]
            distance_m = int(first["distance_m"])
            d_bucket = _dist_bucket(distance_m)
            track_id = int(first["track_id"])
            is_wet = _is_wet_cond(first["track_condition"])
            prize = float(first["first_prize_tl"] or 300000.0)
            par_sec = _par_speed_sec(breed, surface, distance_m)
            son800_par = 50.0 if breed == "INGILIZ" else 54.0
            son800_idx = (son800_par - float(first["son_800_sec"])) if first["son_800_sec"] else 0.0

            for r in runners:
                if r["scratched"] or r["finish_position"] is None:
                    continue
                pos = int(r["finish_position"])
                win = 1 if pos == 1 else 0
                hid = int(r["horse_id"])
                jname = r["jockey_name"] or ""
                tname = r["trainer_name"] or ""
                oname = r["owner_name"] or ""
                sire = r["sire"] or ""
                dam_sire = r["dam_sire"] or ""
                gate = int(r["start_gate"] or r["program_no"])
                gate_grp = 0 if gate <= 3 else (1 if gate <= 7 else 2)

                # Speed rating: positive = faster than par
                if r["finish_time_sec"]:
                    speed_val = (par_sec - float(r["finish_time_sec"])) / max(1.0, distance_m / 1000.0)
                else:
                    speed_val = (3.5 - min(8, pos)) * 0.35

                j_rec_now = [x for x in jockey_hist.get(jname, []) if (rdate - x[0]).days <= 90]
                cur_j_rate = _eb_rate(sum(x[2] for x in j_rec_now), len(j_rec_now), 0.11, 20.0)

                horse_hist[hid].append(
                    {
                        "date": rdate,
                        "track_id": track_id,
                        "surface": surface,
                        "dist": distance_m,
                        "dist_bucket": d_bucket,
                        "is_wet": is_wet,
                        "pos": pos,
                        "speed": speed_val,
                        "son800_idx": son800_idx,
                        "weight": float(r["weight_kg"] or 56.5),
                        "prize": prize,
                        "equipment": r["equipment"],
                        "jockey_rate": cur_j_rate,
                    }
                )
                if jname:
                    jockey_hist[jname].append((rdate, track_id, win))
                    jh_stats[(jname, hid)][0] += win
                    jh_stats[(jname, hid)][1] += 1
                    if tname:
                        jt_stats[(jname, tname)][0] += win
                        jt_stats[(jname, tname)][1] += 1
                if tname:
                    trainer_hist[tname].append((rdate, win))
                if oname:
                    owner_stats[oname][0] += win
                    owner_stats[oname][1] += 1
                if sire:
                    sire_overall[sire][0] += win
                    sire_overall[sire][1] += 1
                    sire_surface[(sire, surface)][0] += win
                    sire_surface[(sire, surface)][1] += 1
                    sire_dist[(sire, d_bucket)][0] += win
                    sire_dist[(sire, d_bucket)][1] += 1
                    if is_wet:
                        sire_wet[sire][0] += win
                        sire_wet[sire][1] += 1
                if dam_sire:
                    dam_sire_surface[(dam_sire, surface)][0] += win
                    dam_sire_surface[(dam_sire, surface)][1] += 1
                gate_bucket_stats[(track_id, surface, d_bucket, gate_grp)][0] += win
                gate_bucket_stats[(track_id, surface, d_bucket, gate_grp)][1] += 1

    return out_rows

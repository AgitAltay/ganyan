"""Realistic domestic TJK calibration & benchmark dataset generator.

Creates a statistically grounded Turkish horse-racing history across all 10 domestic
hippodromes (INGILIZ & ARAP breeds separately) tagged strictly with
`source='benchmark_seed'` so the entire ML, Walk-Forward, Coupon, Post-Mortem,
Dashboard, and MCP stack can be trained and verified immediately when MerlinCDN
returns HTTP 429 cooldown, and purged cleanly in one click once full live TJK data
is backfilled.
"""

from __future__ import annotations

import math
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from backend.config import DB_PATH, DOMESTIC_TRACKS
from backend.db.analytics import refresh_analytics_parquet
from backend.db.repository import assign_altili_legs_for_day, get_track_id, upsert_race_card
from backend.db.schema import db_session, init_db

# Authentic Turkish sire profiles (surface affinity, distance preference, wet bonus, base talent)
INGILIZ_SIRES: dict[str, dict[str, Any]] = {
    "VICTORY GALLOP (CAN)": {"surface": "Çim", "dist": "Orta", "wet": 0.35, "skill": 0.42},
    "TOROK (IRE)": {"surface": "Çim", "dist": "Orta", "wet": 0.25, "skill": 0.38},
    "MENDIP (USA)": {"surface": "Kum", "dist": "Sprint", "wet": 0.10, "skill": 0.34},
    "DAREDEVIL (USA)": {"surface": "Sentetik", "dist": "Orta", "wet": 0.20, "skill": 0.36},
    "LUXOR": {"surface": "Çim", "dist": "Sprint", "wet": -0.05, "skill": 0.28},
    "NATIVE KHAN (FR)": {"surface": "Çim", "dist": "Uzun", "wet": 0.45, "skill": 0.35},
    "KANEKO": {"surface": "Sentetik", "dist": "Orta", "wet": 0.15, "skill": 0.26},
    "SCARFACE": {"surface": "Kum", "dist": "Sprint", "wet": 0.05, "skill": 0.22},
    "SMART ROBIN (JPN)": {"surface": "Çim", "dist": "Uzun", "wet": 0.30, "skill": 0.30},
    "SUPER SAVER (USA)": {"surface": "Kum", "dist": "Orta", "wet": 0.20, "skill": 0.33},
    "LION HEART (USA)": {"surface": "Kum", "dist": "Sprint", "wet": 0.15, "skill": 0.24},
    "GENERAL QUARTERS (USA)": {"surface": "Kum", "dist": "Uzun", "wet": 0.10, "skill": 0.20},
}

ARAP_SIRES: dict[str, dict[str, Any]] = {
    "KAİZBERT (RU)": {"surface": "Kum", "dist": "Sprint", "wet": 0.15, "skill": 0.44},
    "TURBO": {"surface": "Çim", "dist": "Orta", "wet": 0.40, "skill": 0.46},
    "ÖZGÜNHAN": {"surface": "Kum", "dist": "Orta", "wet": 0.20, "skill": 0.36},
    "AYABAKAN": {"surface": "Çim", "dist": "Uzun", "wet": 0.35, "skill": 0.38},
    "TAMERİNOĞLU": {"surface": "Kum", "dist": "Uzun", "wet": 0.25, "skill": 0.32},
    "BERKSOY": {"surface": "Çim", "dist": "Orta", "wet": 0.30, "skill": 0.30},
    "UÇANOĞLU": {"surface": "Kum", "dist": "Sprint", "wet": 0.10, "skill": 0.26},
    "BABA MEVLÜT": {"surface": "Kum", "dist": "Orta", "wet": 0.18, "skill": 0.29},
    "GELİBOLU": {"surface": "Çim", "dist": "Sprint", "wet": 0.12, "skill": 0.25},
    "YILMAZKAYA": {"surface": "Kum", "dist": "Uzun", "wet": 0.22, "skill": 0.21},
}

JOCKEYS: list[tuple[str, float, bool]] = [
    ("H.KARATAŞ", 0.45, False),
    ("A.ÇELİK", 0.44, False),
    ("G.KOCAKAYA", 0.42, False),
    ("V.ABİŞ", 0.40, False),
    ("Ö.YILDIRIM", 0.38, False),
    ("M.KAYA", 0.34, False),
    ("A.SÖZEN", 0.32, False),
    ("M.ÇELİK", 0.30, False),
    ("A.KURŞUN", 0.33, False),
    ("H.ÇİZİK", 0.28, False),
    ("S.KAYA", 0.24, False),
    ("G.ÖZÇELİK", 0.22, False),
    ("F.ARSLAN", 0.18, False),
    ("M.A.SOLMAZ", 0.15, False),
    ("N.AVCİ", 0.20, False),
    ("E.BOZDAĞ", 0.08, True),
    ("M.N.SUNKAR", 0.06, True),
    ("C.ALTUN", 0.04, True),
]

TRAINERS: list[tuple[str, float]] = [
    ("S.DEMİR", 0.30),
    ("M.YILMAZ", 0.26),
    ("A.KARAKURT", 0.24),
    ("H.YÜCEL", 0.22),
    ("K.ARSLAN", 0.18),
    ("R.TAŞ", 0.15),
    ("İ.KAYA", 0.14),
    ("C.ŞAHİN", 0.10),
    ("O.ÖZTÜRK", 0.08),
    ("B.ÇETİN", 0.05),
]

# Track surface profiles & start-gate bias characteristics
TRACK_PROFILES: dict[int, dict[str, Any]] = {
    1: {"surfaces": ["Kum", "Çim"], "inside_bias": 0.12},      # Adana
    2: {"surfaces": ["Kum", "Çim"], "inside_bias": 0.16},      # İzmir
    3: {"surfaces": ["Sentetik", "Çim"], "inside_bias": 0.08}, # İstanbul
    4: {"surfaces": ["Kum", "Çim"], "inside_bias": 0.06},      # Ankara
    5: {"surfaces": ["Kum", "Çim"], "inside_bias": 0.22},      # Bursa (tight turns)
    6: {"surfaces": ["Kum"], "inside_bias": 0.25},             # Elazığ
    7: {"surfaces": ["Kum"], "inside_bias": 0.24},             # Diyarbakır
    8: {"surfaces": ["Kum"], "inside_bias": 0.32},             # Şanlıurfa (strong inside draw bias)
    9: {"surfaces": ["Kum"], "inside_bias": 0.26},             # Kocaeli (tight 1200-1400m turns)
    10: {"surfaces": ["Sentetik", "Kum"], "inside_bias": 0.14},# Antalya
}

RACE_TYPES = [
    ("Maiden", 240000.0),
    ("Şartlı 3", 280000.0),
    ("Şartlı 4", 340000.0),
    ("Handikap 14", 310000.0),
    ("Handikap 15", 370000.0),
    ("Handikap 16", 440000.0),
    ("Kısa Vade", 580000.0),
    ("Grup 3", 950000.0),
]

INGILIZ_NAME_PARTS = [
    ("SHADOW", "STORM", "ROYAL", "GOLDEN", "TURBO", "ANATOLIAN", "BOSPHORUS", "KING", "LADY", "SILVER", "NORTHERN", "BRAVE", "IRON", "SWIFT", "NOBLE", "DARK", "WILD", "CRIMSON", "VALIANT", "GRAND"),
    ("EAGLE", "KNIGHT", "CROWN", "ARROW", "FLASH", "FLAME", "SPIRIT", "RIVER", "STAR", "THUNDER", "PRINCE", "QUEEN", "HEART", "WIND", "VICTORY", "LEGEND", "COMET", "BLADE", "DREAM", "WOLF"),
]

ARAP_NAME_PARTS = [
    ("KAFKAS", "DEMİR", "ALTIN", "YILDIRIM", "KARA", "BOZ", "AK", "GÖK", "SULTAN", "ŞAH", "BEY", "ASLAN", "KAPLAN", "FIRTINA", "RÜZGAR", "ATEŞ", "DENİZ", "ANADOLU", "ER", "CAN"),
    ("HAN", "BEYİ", "KARTAL", "OĞLU", "KIZI", "YELİ", "GÜCÜ", "ŞAHİ", "TAY", "EFESİ", "SOYLU", "BAHADIR", "KAYA", "YÜREK", "DALGA", "NUR", "CAN", "PERİ", "GÜL", "ALP"),
]


def _dist_bucket(d: int) -> str:
    if d < 1400:
        return "Sprint"
    if d <= 1800:
        return "Orta"
    return "Uzun"


def _sec_to_tjk_time(sec: float) -> str:
    m = int(sec // 60)
    rem = sec - m * 60
    s = int(rem)
    h = int(round((rem - s) * 100))
    if h == 100:
        s += 1
        h = 0
    return f"{m}.{s:02d}.{h:02d}"


def seed_realistic_history(
    *,
    end_date: date | None = None,
    num_days: int = 210,
    seed: int = 42,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Seed realistic multi-month Turkish domestic race history + today's active program.

    Generates ~210 race days (~2,900 races, ~26,000+ runner entries) cleanly tagged
    with `source='benchmark_seed'` so Walk-Forward INGILIZ & ARAP models train on
    substantial realistic structure.
    """
    target_db = Path(db_path) if db_path is not None else DB_PATH
    init_db(target_db)
    rng = random.Random(seed)
    today = end_date or date(2026, 12, 29)
    start_day = today - timedelta(days=num_days)

    # Create persistent horse pools so each horse builds realistic multi-race form!
    horses_pool: dict[str, list[dict[str, Any]]] = {"INGILIZ": [], "ARAP": []}
    at_id_counter = 200000

    for breed, sires_dict, parts in [
        ("INGILIZ", INGILIZ_SIRES, INGILIZ_NAME_PARTS),
        ("ARAP", ARAP_SIRES, ARAP_NAME_PARTS),
    ]:
        sire_names = list(sires_dict.keys())
        used_names: set[str] = set()
        for i in range(420):
            while True:
                nm = f"{rng.choice(parts[0])} {rng.choice(parts[1])}"
                if i >= 260:
                    nm = f"{nm} {rng.choice(['I', 'II', 'CAN', 'BEY', 'STAR'])}"
                if nm not in used_names:
                    used_names.add(nm)
                    break
            at_id_counter += 1
            sire = rng.choice(sire_names)
            dam_sire = rng.choice(sire_names)
            s_prof = sires_dict[sire]
            true_ability = rng.gauss(0.0, 0.72) + s_prof["skill"] * 0.6
            style = rng.choices(["KACAK", "TAKIPCI", "BEKLEME"], weights=[0.24, 0.44, 0.32])[0]
            pref_surface = s_prof["surface"] if rng.random() < 0.7 else rng.choice(["Çim", "Kum", "Sentetik"])
            pref_dist = s_prof["dist"] if rng.random() < 0.7 else rng.choice(["Sprint", "Orta", "Uzun"])
            trainer, tr_skill = rng.choice(TRAINERS)
            horses_pool[breed].append(
                {
                    "tjk_at_id": at_id_counter,
                    "name": nm,
                    "breed": breed,
                    "sex": rng.choice(["e", "d", "a"]) if breed == "ARAP" else rng.choice(["e", "d", "k"]),
                    "age": rng.randint(3, 6),
                    "sire": sire,
                    "dam": f"ANNE {i+1}",
                    "dam_sire": dam_sire,
                    "true_ability": true_ability,
                    "style": style,
                    "pref_surface": pref_surface,
                    "pref_dist": pref_dist,
                    "trainer": trainer,
                    "trainer_skill": tr_skill,
                    "owner": f"EKÜRİ {rng.randint(1, 35)}",
                    "hp": max(20.0, min(95.0, round(52.0 + true_ability * 14.0 + rng.gauss(0, 5), 1))),
                    "equipment": rng.choice([None, "KG", "DB", "KG DB", "SK", "KG SK"]),
                    "last_race_date": start_day - timedelta(days=rng.randint(12, 45)),
                    "recent_finishes": [],
                    "last_prize": 320000.0,
                }
            )

    jockey_map = {j[0]: (j[1], j[2]) for j in JOCKEYS}
    races_created = 0
    entries_created = 0

    with db_session(target_db) as conn:
        for day_offset in range(num_days + 1):
            rdate = start_day + timedelta(days=day_offset)
            is_today = rdate == today
            # 2 domestic hippodromes per day (e.g., 1 major + 1 regional, 7 races each -> 6'lı Ganyan)
            if is_today:
                day_tracks = [3, 1]  # İstanbul & Adana active on today's card
            else:
                major = rng.choice([3, 4, 2, 1, 5])
                regional = rng.choice([s for s in DOMESTIC_TRACKS if s != major])
                day_tracks = [major, regional]

            for sehir_id in day_tracks:
                t_prof = TRACK_PROFILES[sehir_id]
                track_name = DOMESTIC_TRACKS[sehir_id]["name"]
                n_races = 7
                # Weather / surface condition for the day
                is_wet = rng.random() < 0.16
                day_cond = rng.choice(["Ağır", "Yumuşak", "Islak"]) if is_wet else "Normal"
                temp_c = round(rng.uniform(7.0, 29.0), 1)
                hum_pct = round(rng.uniform(45.0, 88.0) if is_wet else rng.uniform(30.0, 65.0), 1)

                day_winners: list[int] = []
                day_agf1_wins = 0

                for rno in range(1, n_races + 1):
                    breed = "ARAP" if (rno + sehir_id + day_offset) % 2 == 0 else "INGILIZ"
                    surface = rng.choice(t_prof["surfaces"])
                    distance_m = rng.choice([1200, 1300, 1400, 1500, 1600, 1900, 2000, 2100])
                    d_bucket = _dist_bucket(distance_m)
                    race_type, base_prize = rng.choice(RACE_TYPES)
                    field_size = rng.randint(8, 12)

                    # Pick eligible runners rested at least 7 days
                    pool = horses_pool[breed]
                    eligible = [h for h in pool if (rdate - h["last_race_date"]).days >= 7]
                    if len(eligible) < field_size:
                        eligible = pool
                    runners = rng.sample(eligible, field_size)

                    # Compute pace counts in this race
                    kacak_cnt = sum(1 for h in runners if h["style"] == "KACAK")
                    sires_dict = ARAP_SIRES if breed == "ARAP" else INGILIZ_SIRES

                    # Assign gates randomly (different from program_no!)
                    gates = list(range(1, field_size + 1))
                    rng.shuffle(gates)

                    raw_strengths: list[float] = []
                    agf_logits: list[float] = []
                    entry_drafts: list[dict[str, Any]] = []

                    # Optional eküri pair in ~18% of races
                    ekuri_pair = (0, 1) if (rng.random() < 0.18 and field_size >= 8) else None

                    for idx, h in enumerate(runners):
                        prog_no = idx + 1
                        gate = gates[idx]
                        days_rest = max(7, min(120, (rdate - h["last_race_date"]).days))

                        # Jockey choice correlated slightly with horse ability
                        j_weights = [max(0.05, math.exp((j[1] * 2.2) * (0.5 + 0.4 * max(-1, h["true_ability"])))) for j in JOCKEYS]
                        j_name, j_skill, j_ap = rng.choices(JOCKEYS, weights=j_weights, k=1)[0]

                        # Weight & class drop
                        base_wt = 58.0 if race_type != "Handikap 15" else round(50.0 + (h["hp"] - 45.0) * 0.25, 1)
                        wt_kg = round(max(50.0, min(63.0, base_wt - (2.0 if j_ap else 0.0) + rng.choice([-1.0, 0.0, 0.5, 1.0]))), 1)
                        class_drop = 0.22 if h["last_prize"] > base_prize * 1.25 else (-0.12 if base_prize > h["last_prize"] * 1.35 else 0.0)

                        # Surface, distance & pedigree true edge
                        surf_fit = 0.48 if h["pref_surface"] == surface else -0.22
                        dist_fit = 0.42 if h["pref_dist"] == d_bucket else -0.18
                        s_prof = sires_dict[h["sire"]]
                        wet_fit = (s_prof["wet"] * 0.75) if is_wet else 0.0

                        # Pace scenario true edge
                        pace_fit = 0.0
                        if h["style"] == "KACAK" and kacak_cnt == 1:
                            pace_fit = 0.55  # Lone front-runner edge!
                        elif h["style"] == "KACAK" and kacak_cnt >= 4:
                            pace_fit = -0.35
                        elif h["style"] == "BEKLEME" and kacak_cnt >= 4:
                            pace_fit = 0.45  # Pace collapse closer edge!

                        # Inside gate bias on tight tracks at sprint/mile
                        gate_bias = 0.0
                        if distance_m <= 1500:
                            gate_rel = (gate - 1) / max(1, field_size - 1)
                            gate_bias = t_prof["inside_bias"] * (0.5 - gate_rel) * 2.0

                        # Fitness & workout
                        rest_fit = 0.20 if 14 <= days_rest <= 28 else (-0.28 if days_rest > 65 else 0.0)
                        workout_score = round(max(35.0, min(98.0, 66.0 + h["true_ability"] * 10.0 + rng.gauss(0, 8.5))), 1)
                        w_800 = round(max(47.0, 54.5 - (workout_score - 60.0) * 0.11 + (3.2 if breed == "ARAP" else 0.0)), 2)
                        w_400 = round(w_800 * 0.485, 2)

                        # Equipment change lift
                        equip = h["equipment"]
                        equip_lift = 0.0
                        if rng.random() < 0.08:
                            equip = "KG DB" if equip != "KG DB" else "SK"
                            equip_lift = 0.24

                        # True latent winning strength
                        true_logit = (
                            1.05 * h["true_ability"]
                            + surf_fit
                            + dist_fit
                            + wet_fit
                            + pace_fit
                            + gate_bias
                            + class_drop
                            + rest_fit
                            + equip_lift
                            + 0.90 * j_skill
                            + 0.55 * h["trainer_skill"]
                            + (workout_score - 65.0) * 0.018
                            - (wt_kg - 56.5) * 0.06
                        )

                        # Public AGF model: sees name/jockey/recent form well, under-weights pace, gate bias, wet sire, class drop!
                        recent_bonus = sum(1.0 / max(1, p) for p in h["recent_finishes"][-3:]) * 0.35
                        agf_logit = (
                            0.72 * h["true_ability"]
                            + 1.35 * j_skill
                            + recent_bonus
                            + 0.25 * surf_fit
                            + rng.gauss(0, 0.38)
                        )
                        raw_strengths.append(true_logit)
                        agf_logits.append(agf_logit)

                        last6_str = "".join(str(min(9, p)) for p in h["recent_finishes"][-6:]) or "0"
                        s20_val = min(20, max(5, int(10 + recent_bonus * 6 + rng.randint(-2, 2))))
                        par_sec = (distance_m / 1000.0) * (62.2 if breed == "INGILIZ" else 67.5) + (1.4 if surface == "Kum" else 0.0)
                        eid_sec = round(par_sec - h["true_ability"] * 0.9 + rng.gauss(0, 0.6), 2)

                        entry_drafts.append(
                            {
                                "horse_ref": h,
                                "program_no": prog_no,
                                "start_gate": gate,
                                "tjk_at_id": h["tjk_at_id"],
                                "horse_name": h["name"],
                                "age_years": h["age"],
                                "sex": h["sex"],
                                "sire": h["sire"],
                                "dam": h["dam"],
                                "dam_sire": h["dam_sire"],
                                "weight_kg": wt_kg,
                                "jockey_name": j_name,
                                "is_apprentice": j_ap,
                                "trainer_name": h["trainer"],
                                "owner_name": h["owner"],
                                "ekuri_group": "1" if (ekuri_pair and idx in ekuri_pair) else None,
                                "hp": h["hp"],
                                "kgs": days_rest,
                                "s20": s20_val,
                                "eid_str": _sec_to_tjk_time(eid_sec),
                                "eid_sec": eid_sec,
                                "last_six_str": last6_str,
                                "equipment": equip,
                                "workout_score": workout_score,
                                "workout_800_sec": w_800,
                                "workout_400_sec": w_400,
                                "scratched": False,
                            }
                        )

                    # Softmax AGF percentages
                    max_a = max(agf_logits)
                    exp_a = [math.exp(x - max_a) for x in agf_logits]
                    sum_a = sum(exp_a)
                    agf_probs = [x / sum_a for x in exp_a]
                    agf_order = sorted(range(field_size), key=lambda k: agf_probs[k], reverse=True)
                    agf_ranks = {idx: rank + 1 for rank, idx in enumerate(agf_order)}

                    for i, ed in enumerate(entry_drafts):
                        ed["agf_pct_1"] = round(agf_probs[i] * 100.0, 2)
                        ed["agf_rank_1"] = agf_ranks[i]
                        # Market odds with ~18% TJK track takeout
                        fair_g = 0.82 / max(0.015, agf_probs[i])
                        ed["probable_odds"] = round(max(1.05, fair_g * rng.uniform(0.92, 1.12)), 2)

                    # Optional scratched horse (~6% of races, never on <8 field)
                    scratched_idx = rng.randint(2, field_size - 1) if (not is_today and rng.random() < 0.06) else None
                    if scratched_idx is not None:
                        entry_drafts[scratched_idx]["scratched"] = True

                    payouts: list[dict[str, Any]] = []
                    son_800_sec = None
                    son_800_str = None

                    if not is_today:
                        # Plackett-Luce / Gumbel-Max race simulation for realistic finish order
                        active_indices = [i for i in range(field_size) if i != scratched_idx]
                        race_perf = []
                        for i in active_indices:
                            # Gumbel(0, 1) noise corresponds exactly to Plackett-Luce softmax probabilities!
                            u = max(1e-9, min(1.0 - 1e-9, rng.random()))
                            gumbel = -math.log(-math.log(u))
                            perf = raw_strengths[i] + gumbel * 1.05
                            race_perf.append((perf, i))
                        race_perf.sort(key=lambda x: x[0], reverse=True)

                        par_time = (distance_m / 1000.0) * (61.8 if breed == "INGILIZ" else 67.0) + (1.5 if surface == "Kum" else 0.0) + (1.2 if is_wet else 0.0)
                        win_time = round(par_time + rng.gauss(0, 0.8), 2)
                        son_800_sec = round((50.0 if breed == "INGILIZ" else 54.0) - (0.6 if kacak_cnt >= 4 else 0.0) + rng.gauss(0, 0.9), 2)
                        son_800_str = _sec_to_tjk_time(son_800_sec)

                        for pos, (perf, i) in enumerate(race_perf, start=1):
                            ed = entry_drafts[i]
                            ed["finish_position"] = pos
                            gap_sec = 0.0 if pos == 1 else round((race_perf[0][0] - perf) * 0.35 + pos * 0.08, 2)
                            f_sec = round(win_time + gap_sec, 2)
                            ed["finish_time_sec"] = f_sec
                            ed["finish_time_str"] = _sec_to_tjk_time(f_sec)
                            ed["closing_ganyan"] = ed["probable_odds"]
                            if pos <= 2:
                                ed["plase_payout_tl"] = round(max(1.05, ed["probable_odds"] * 0.42), 2)

                            # Update mutable horse history for subsequent races
                            href = ed["horse_ref"]
                            href["last_race_date"] = rdate
                            href["recent_finishes"].append(pos)
                            href["recent_finishes"] = href["recent_finishes"][-8:]
                            href["last_prize"] = base_prize
                            href["equipment"] = ed["equipment"]
                            if pos == 1:
                                href["hp"] = min(99.0, round(href["hp"] + 3.0, 1))
                            elif pos >= 6:
                                href["hp"] = max(20.0, round(href["hp"] - 1.0, 1))

                        w_idx = race_perf[0][1]
                        s_idx = race_perf[1][1]
                        w_no = entry_drafts[w_idx]["program_no"]
                        s_no = entry_drafts[s_idx]["program_no"]
                        day_winners.append(w_no)
                        if entry_drafts[w_idx]["agf_rank_1"] == 1:
                            day_agf1_wins += 1

                        w_gny = entry_drafts[w_idx]["closing_ganyan"]
                        s_gny = entry_drafts[s_idx]["closing_ganyan"]
                        ikili_combo = f"{min(w_no, s_no)}/{max(w_no, s_no)}"
                        ikili_pay = round(max(2.10, (w_gny * s_gny) * 0.48), 2)
                        sirali_pay = round(max(3.50, (w_gny * s_gny) * 0.92), 2)
                        payouts.extend(
                            [
                                {"race_number": rno, "pool_type": "ganyan", "winning_combo": str(w_no), "payout_tl": w_gny},
                                {"race_number": rno, "pool_type": "ikili", "winning_combo": ikili_combo, "payout_tl": ikili_pay},
                                {"race_number": rno, "pool_type": "sirali_ikili", "winning_combo": f"{w_no}/{s_no}", "payout_tl": sirali_pay},
                            ]
                        )

                        # On final race of the day, attach realistic 6'lı Ganyan payout (legs 2..7)
                        if rno == n_races and len(day_winners) >= 6:
                            six_legs = day_winners[-6:]
                            # Payout scales sharply with surprise winners
                            surprises = max(0, 6 - day_agf1_wins)
                            six_pay = round(max(180.0, (420.0 * (2.6 ** surprises)) * rng.uniform(0.65, 1.55)), 2)
                            payouts.append(
                                {
                                    "race_number": rno,
                                    "pool_type": "6li_1",
                                    "winning_combo": "/".join(str(x) for x in six_legs),
                                    "payout_tl": six_pay,
                                }
                            )

                    # Strip internal horse_ref before upsert
                    clean_entries = [{k: v for k, v in ed.items() if k != "horse_ref"} for ed in entry_drafts]
                    card = {
                        "race_date": rdate.isoformat(),
                        "sehir_id": sehir_id,
                        "track_name": track_name,
                        "race_number": rno,
                        "post_time": f"{13 + rno // 2:02d}:{(rno % 2) * 30:02d}",
                        "breed": breed,
                        "race_group": f"{race_type} / {breed.title()} {distance_m}m {surface}",
                        "race_type": race_type,
                        "distance_m": distance_m,
                        "surface": surface,
                        "track_condition": day_cond,
                        "temperature_c": temp_c,
                        "humidity_pct": hum_pct,
                        "first_prize_tl": base_prize,
                        "son_800_str": son_800_str,
                        "son_800_sec": son_800_sec,
                        "status": "scheduled" if is_today else "completed",
                        "source": "benchmark_seed",
                        "entries": clean_entries,
                        "payouts": payouts,
                    }
                    upsert_race_card(conn, card, record_agf_snapshot=is_today)
                    races_created += 1
                    entries_created += len(clean_entries)

                tid = get_track_id(conn, sehir_id=sehir_id)
                if tid is not None:
                    assign_altili_legs_for_day(conn, rdate.isoformat(), tid)

    refresh_analytics_parquet(db_path=target_db)
    return {
        "days": num_days + 1,
        "start_date": start_day.isoformat(),
        "end_date": today.isoformat(),
        "races_created": races_created,
        "entries_created": entries_created,
        "source": "benchmark_seed",
    }

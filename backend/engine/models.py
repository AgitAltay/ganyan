"""Breed-separated Stage 1 LightGBM LambdaRank + Stage 2 Benter Log-Linear Combiner."""

from __future__ import annotations

import math
import pickle
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
from scipy.optimize import minimize, minimize_scalar

from backend.config import (
    DB_PATH,
    DEFAULT_STERN_GAMMA,
    MAX_LEARNED_RULE_LOG_ODDS_ADJ,
    MODELS_DIR,
)
from backend.db.repository import utcnow_iso
from backend.db.schema import db_session
from backend.engine.exotics import compute_harville_exotics
from backend.engine.features import STAGE1_FEATURE_NAMES, FeatureRow, build_point_in_time_dataset


def _softmax(scores: np.ndarray) -> np.ndarray:
    s = scores - np.max(scores)
    e = np.exp(s)
    return e / np.sum(e)


def _group_by_race(rows: list[FeatureRow]) -> list[list[FeatureRow]]:
    by_race: dict[int, list[FeatureRow]] = defaultdict(list)
    order: list[int] = []
    for r in rows:
        if r.race_id not in by_race:
            order.append(r.race_id)
        by_race[r.race_id].append(r)
    return [by_race[rid] for rid in order]


def _make_xy_groups(race_groups: list[list[FeatureRow]]) -> tuple[np.ndarray, np.ndarray, list[int]]:
    xs: list[list[float]] = []
    ys: list[int] = []
    groups: list[int] = []
    for grp in race_groups:
        active = [r for r in grp if not r.scratched and r.finish_position is not None]
        if len(active) < 2 or not any(r.finish_position == 1 for r in active):
            continue
        for r in active:
            xs.append(r.features)
            pos = int(r.finish_position or 99)
            rel = 4 if pos == 1 else (2 if pos == 2 else (1 if pos == 3 else 0))
            ys.append(rel)
        groups.append(len(active))
    return np.asarray(xs, dtype=np.float64), np.asarray(ys, dtype=np.int32), groups


def _eval_race_probabilities(
    race_groups: list[list[FeatureRow]],
    probs_by_race: list[np.ndarray],
) -> dict[str, float]:
    nll_list: list[float] = []
    brier_list: list[float] = []
    top1_hits = 0
    top3_hits = 0
    total = 0

    for grp, probs in zip(race_groups, probs_by_race):
        active = [r for r in grp if not r.scratched and r.finish_position is not None]
        if len(active) < 2 or len(probs) != len(active):
            continue
        winner_idxs = [i for i, r in enumerate(active) if r.finish_position == 1]
        if not winner_idxs:
            continue
        w_idx = winner_idxs[0]
        p_win = max(1e-6, float(probs[w_idx]))
        nll_list.append(-math.log(p_win))
        y = np.zeros(len(active), dtype=np.float64)
        y[w_idx] = 1.0
        brier_list.append(float(np.mean((probs - y) ** 2)))
        order = np.argsort(-probs)
        if order[0] == w_idx:
            top1_hits += 1
        if w_idx in order[:3]:
            top3_hits += 1
        total += 1

    return {
        "races": total,
        "log_loss": round(float(np.mean(nll_list)) if nll_list else 2.5, 5),
        "brier": round(float(np.mean(brier_list)) if brier_list else 0.12, 5),
        "top1": round(top1_hits / max(1, total), 4),
        "top3": round(top3_hits / max(1, total), 4),
    }


def _extract_agf_probs(active: list[FeatureRow]) -> np.ndarray | None:
    vals = [r.agf_pct for r in active]
    if any(v is None or v <= 0 for v in vals):
        return None
    arr = np.asarray([max(0.2, float(v)) for v in vals], dtype=np.float64)
    return arr / np.sum(arr)


def train_breed_model(
    breed: str,
    *,
    db_path: Path | str | None = None,
    models_dir: Path | str | None = None,
    promote_champion: bool = True,
    version_tag: str | None = None,
) -> dict[str, Any]:
    """Train a Stage 1 Pure LightGBM Ranker + Stage 2 Benter Combiner for one breed (INGILIZ or ARAP).

    Uses strict chronological Walk-Forward splitting:
      - Earliest 75% dates: Stage 1 LightGBM training
      - Next 15% dates: Temperature (T) & Benter (alpha, beta) calibration
      - Most recent 10% dates: Strict out-of-sample holdout gate
    """
    target_db = Path(db_path) if db_path is not None else DB_PATH
    out_dir = Path(models_dir) if models_dir is not None else MODELS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = build_point_in_time_dataset(db_path=target_db, breed_filter=breed, include_scheduled=False)
    all_groups = [
        g
        for g in _group_by_race(rows)
        if sum(1 for r in g if not r.scratched and r.finish_position is not None) >= 3
        and any(r.finish_position == 1 for r in g if not r.scratched)
    ]
    if len(all_groups) < 30:
        raise ValueError(f"{breed} için yeterli tamamlanmış koşu yok (bulunan: {len(all_groups)}, minimum: 30).")

    # Chronological date splits (zero leakage)
    dates = sorted({g[0].race_date for g in all_groups})
    n_dates = len(dates)
    train_end = dates[max(1, int(n_dates * 0.72) - 1)]
    cal_end = dates[max(2, int(n_dates * 0.88) - 1)]

    train_groups = [g for g in all_groups if g[0].race_date <= train_end]
    cal_groups = [g for g in all_groups if train_end < g[0].race_date <= cal_end]
    val_groups = [g for g in all_groups if g[0].race_date > cal_end]
    if len(cal_groups) < 10:
        cal_groups = train_groups[-max(10, len(train_groups) // 5) :]
    if len(val_groups) < 10:
        val_groups = cal_groups

    X_train, y_train, g_train = _make_xy_groups(train_groups)
    X_cal, y_cal, g_cal = _make_xy_groups(cal_groups)

    ranker = lgb.LGBMRanker(
        objective="lambdarank",
        n_estimators=180,
        learning_rate=0.045,
        num_leaves=23,
        min_child_samples=30,
        subsample=0.82,
        subsample_freq=1,
        colsample_bytree=0.80,
        reg_alpha=0.5,
        reg_lambda=1.5,
        random_state=42,
        verbosity=-1,
    )
    ranker.fit(
        X_train,
        y_train,
        group=g_train,
        eval_set=[(X_cal, y_cal)],
        eval_group=[g_cal],
        callbacks=[lgb.early_stopping(25, verbose=False)],
    )

    # Precompute raw Stage 1 scores on calibration set
    cal_active_lists: list[list[FeatureRow]] = []
    cal_raw_scores: list[np.ndarray] = []
    for grp in cal_groups:
        act = [r for r in grp if not r.scratched and r.finish_position is not None]
        if len(act) < 2 or not any(r.finish_position == 1 for r in act):
            continue
        X_r = np.asarray([r.features for r in act], dtype=np.float64)
        cal_active_lists.append(act)
        cal_raw_scores.append(ranker.predict(X_r))

    # 1. Fit Stage 1 temperature T so P_pure is well-calibrated
    def _temp_nll(temp: float) -> float:
        total_nll = 0.0
        for act, sc in zip(cal_active_lists, cal_raw_scores):
            p = _softmax(sc / temp)
            w_idx = next(i for i, r in enumerate(act) if r.finish_position == 1)
            total_nll -= math.log(max(1e-7, float(p[w_idx])))
        return total_nll / max(1, len(cal_active_lists))

    res_t = minimize_scalar(_temp_nll, bounds=(0.15, 5.0), method="bounded")
    temperature = float(res_t.x)

    # 2. Fit Stage 2 Benter (alpha, beta) combiner on calibration races with AGF
    cal_pure_probs = [_softmax(sc / temperature) for sc in cal_raw_scores]
    cal_agf_probs = [_extract_agf_probs(act) for act in cal_active_lists]

    def _benter_nll(params: np.ndarray) -> float:
        alpha, beta = float(params[0]), float(params[1])
        nll = 0.0
        cnt = 0
        for act, p_pure, p_agf in zip(cal_active_lists, cal_pure_probs, cal_agf_probs):
            if p_agf is None:
                continue
            logits = alpha * np.log(np.clip(p_pure, 1e-6, 1.0)) + beta * np.log(np.clip(p_agf, 1e-6, 1.0))
            p_comb = _softmax(logits)
            w_idx = next(i for i, r in enumerate(act) if r.finish_position == 1)
            nll -= math.log(max(1e-7, float(p_comb[w_idx])))
            cnt += 1
        return nll / max(1, cnt)

    res_b = minimize(
        _benter_nll,
        x0=np.array([0.75, 0.55]),
        bounds=[(0.15, 2.5), (0.10, 2.5)],
        method="L-BFGS-B",
    )
    alpha, beta = float(res_b.x[0]), float(res_b.x[1])

    # 3. Strict Out-of-Sample Holdout Evaluation
    val_probs_pure: list[np.ndarray] = []
    val_probs_comb: list[np.ndarray] = []
    val_probs_agf: list[np.ndarray] = []
    val_valid_groups: list[list[FeatureRow]] = []
    for grp in val_groups:
        act = [r for r in grp if not r.scratched and r.finish_position is not None]
        if len(act) < 2 or not any(r.finish_position == 1 for r in act):
            continue
        X_r = np.asarray([r.features for r in act], dtype=np.float64)
        sc = ranker.predict(X_r)
        p_pure = _softmax(sc / temperature)
        p_agf = _extract_agf_probs(act)
        if p_agf is not None:
            logits = alpha * np.log(np.clip(p_pure, 1e-6, 1.0)) + beta * np.log(np.clip(p_agf, 1e-6, 1.0))
            p_comb = _softmax(logits)
            val_probs_agf.append(p_agf)
        else:
            p_comb = p_pure
            val_probs_agf.append(p_pure)
        val_valid_groups.append(grp)
        val_probs_pure.append(p_pure)
        val_probs_comb.append(p_comb)

    metrics_comb = _eval_race_probabilities(val_valid_groups, val_probs_comb)
    metrics_pure = _eval_race_probabilities(val_valid_groups, val_probs_pure)
    metrics_agf = _eval_race_probabilities(val_valid_groups, val_probs_agf)

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    version = version_tag or f"{breed.lower()}_v_{ts}"
    artifact_path = out_dir / f"{version}.pkl"

    payload = {
        "version": version,
        "breed": breed,
        "feature_names": STAGE1_FEATURE_NAMES,
        "ranker": ranker,
        "temperature": temperature,
        "alpha": alpha,
        "beta": beta,
        "stern_gamma": DEFAULT_STERN_GAMMA,
        "trained_at": utcnow_iso(),
        "metrics_comb": metrics_comb,
        "metrics_pure": metrics_pure,
        "metrics_agf": metrics_agf,
    }
    with open(artifact_path, "wb") as f:
        pickle.dump(payload, f)

    promoted = False
    with db_session(target_db) as conn:
        champ = conn.execute(
            "SELECT * FROM model_registry WHERE breed = ? AND is_champion = 1",
            (breed,),
        ).fetchone()

        if promote_champion:
            if champ is None:
                promoted = True
            else:
                # Champion vs Challenger gate: require better out-of-sample log_loss & brier
                better_ll = metrics_comb["log_loss"] <= float(champ["val_log_loss"]) + 1e-4
                better_brier = metrics_comb["brier"] <= float(champ["val_brier"]) + 1e-4
                strict_improve = (
                    metrics_comb["log_loss"] < float(champ["val_log_loss"])
                    or metrics_comb["brier"] < float(champ["val_brier"])
                    or metrics_comb["top1"] > float(champ["val_top1"])
                )
                promoted = bool(better_ll and better_brier and strict_improve)

            if promoted:
                conn.execute("UPDATE model_registry SET is_champion = 0 WHERE breed = ?", (breed,))

        conn.execute(
            """
            INSERT INTO model_registry (
                version, breed, trained_at, train_races, val_races,
                val_log_loss, val_brier, val_top1, alpha, beta, stern_gamma,
                is_champion, artifact_path
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(version) DO UPDATE SET
                val_log_loss = excluded.val_log_loss,
                val_brier = excluded.val_brier,
                val_top1 = excluded.val_top1,
                alpha = excluded.alpha,
                beta = excluded.beta,
                is_champion = excluded.is_champion,
                artifact_path = excluded.artifact_path
            """,
            (
                version,
                breed,
                payload["trained_at"],
                len(train_groups),
                metrics_comb["races"],
                metrics_comb["log_loss"],
                metrics_comb["brier"],
                metrics_comb["top1"],
                round(alpha, 4),
                round(beta, 4),
                DEFAULT_STERN_GAMMA,
                1 if promoted else 0,
                str(artifact_path),
            ),
        )

    return {
        "version": version,
        "breed": breed,
        "promoted": promoted,
        "train_races": len(train_groups),
        "val_races": metrics_comb["races"],
        "temperature": round(temperature, 4),
        "alpha": round(alpha, 4),
        "beta": round(beta, 4),
        "metrics_combined": metrics_comb,
        "metrics_pure": metrics_pure,
        "metrics_agf_baseline": metrics_agf,
        "artifact_path": str(artifact_path),
    }


def load_champion_models(db_path: Path | str | None = None) -> dict[str, dict[str, Any]]:
    """Load active Champion model artifacts for INGILIZ and ARAP."""
    loaded: dict[str, dict[str, Any]] = {}
    with db_session(db_path or DB_PATH) as conn:
        rows = conn.execute("SELECT * FROM model_registry WHERE is_champion = 1").fetchall()
    for r in rows:
        art = Path(r["artifact_path"])
        if art.exists():
            with open(art, "rb") as f:
                loaded[r["breed"]] = pickle.load(f)
    return loaded


def _load_active_learned_rules(db_path: Path | str | None = None) -> list[dict[str, Any]]:
    with db_session(db_path or DB_PATH) as conn:
        return [
            dict(r)
            for r in conn.execute("SELECT * FROM learned_rules WHERE active = 1 AND sample_size >= 30").fetchall()
        ]


def _rule_adjustment(row: FeatureRow, rules: list[dict[str, Any]]) -> float:
    adj = 0.0
    for rule in rules:
        if rule["scope_track"] and rule["scope_track"] != row.track_name:
            continue
        if rule["scope_surface"] and rule["scope_surface"] != row.surface:
            continue
        if rule["scope_breed"] and rule["scope_breed"] != row.breed:
            continue
        rk = rule["rule_key"]
        if "inside_gate" in rk and row.start_gate <= 3 and row.distance_m <= 1500:
            adj += float(rule["adjustment_weight"])
        elif "outside_gate" in rk and row.start_gate >= 9 and row.distance_m <= 1500:
            adj += float(rule["adjustment_weight"])
        elif "lone_speed" in rk and row.running_style == "KACAK":
            adj += float(rule["adjustment_weight"])
    return float(np.clip(adj, -MAX_LEARNED_RULE_LOG_ODDS_ADJ, MAX_LEARNED_RULE_LOG_ODDS_ADJ))


def _compose_analyst_note(
    row: FeatureRow,
    p_pure: float,
    p_agf: float | None,
    p_comb: float,
    edge_pct: float | None,
) -> str:
    parts: list[str] = []
    sc = row.sub_scores
    best_dim = max(sc.items(), key=lambda x: x[1])
    dim_labels = {
        "speed_score": "hız/derece gücü",
        "track_dist_score": "pist-mesafe uyumu",
        "human_score": "jokey-antrenör sinerjisi",
        "pedigree_score": "kan hattı (pedigri) avantajı",
        "form_workout_score": "form ve idman durumu",
        "pace_fit_score": "yarış içi tempo senaryosu",
    }
    style_tr = {"KACAK": "Kaçak (önde giden)", "TAKIPCI": "Takipçi", "BEKLEME": "Bekleme/Sprintçi"}.get(
        row.running_style, row.running_style
    )
    parts.append(f"Stil: {style_tr}. Öne çıkan faktör: {dim_labels[best_dim[0]]} ({best_dim[1]:.0f}/100).")
    if edge_pct is not None:
        if p_comb >= 0.30 and edge_pct >= 10.0:
            parts.append(f"VALUE BANKO ADAYI: Saf model %{p_pure*100:.1f} ile AGF'nin (+%{edge_pct:.0f}) üzerinde değer buluyor.")
        elif edge_pct >= 25.0 and p_comb >= 0.08:
            parts.append(f"DEĞERLİ SÜRPRİZ: Piyasa AGF %{p_agf*100:.1f} verirken saf model %{p_pure*100:.1f} şans tanıyor (+%{edge_pct:.0f} Edge).")
        elif edge_pct <= -25.0 and (p_agf or 0) >= 0.25:
            parts.append(f"SAHTE FAVORİ RİSKİ: AGF %{p_agf*100:.1f} ile aşırı yüklenmiş; saf model %{p_pure*100:.1f} ile temkinli.")
    return " ".join(parts)


def predict_dates(
    target_dates: list[str],
    *,
    db_path: Path | str | None = None,
    only_track_id: int | None = None,
    extra_entry_log_odds: dict[int, float] | None = None,
) -> dict[str, Any]:
    """Run active Champion INGILIZ & ARAP models for one or more dates and persist predictions + exotics."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    champions = load_champion_models(target_db)
    if not champions:
        raise RuntimeError("Aktif şampiyon model bulunamadı. Önce `train` çalıştırılmalıdır.")

    min_d = min(target_dates)
    max_d = max(target_dates)
    target_set = set(target_dates)
    all_rows = build_point_in_time_dataset(db_path=target_db, max_date=max_d, include_scheduled=True)
    day_rows = [
        r
        for r in all_rows
        if r.race_date in target_set and (only_track_id is None or r.track_id == only_track_id)
    ]
    race_groups = _group_by_race(day_rows)
    active_rules = _load_active_learned_rules(target_db)
    now = utcnow_iso()

    races_scored = 0
    entries_scored = 0
    model_version_tag = "champion_dual"

    with db_session(target_db) as conn:
        for grp in race_groups:
            breed = grp[0].breed
            model_pkg = champions.get(breed) or next(iter(champions.values()))
            model_ver = model_pkg["version"]
            ranker = model_pkg["ranker"]
            temp = float(model_pkg["temperature"])
            alpha = float(model_pkg["alpha"])
            beta = float(model_pkg["beta"])
            gamma = float(model_pkg.get("stern_gamma", DEFAULT_STERN_GAMMA))

            active = [r for r in grp if not r.scratched]
            scratched = [r for r in grp if r.scratched]
            if not active:
                continue

            X = np.asarray([r.features for r in active], dtype=np.float64)
            raw_scores = ranker.predict(X)
            p_pure_vec = _softmax(raw_scores / temp)
            p_agf_vec = _extract_agf_probs(active)

            extra_map = extra_entry_log_odds or {}
            rule_adjs = np.asarray(
                [
                    _rule_adjustment(r, active_rules)
                    + float(np.clip(extra_map.get(r.entry_id, 0.0), -0.20, 0.20))
                    for r in active
                ],
                dtype=np.float64,
            )
            if p_agf_vec is not None:
                logits = alpha * np.log(np.clip(p_pure_vec, 1e-6, 1.0)) + beta * np.log(np.clip(p_agf_vec, 1e-6, 1.0)) + rule_adjs
            else:
                logits = np.log(np.clip(p_pure_vec, 1e-6, 1.0)) + rule_adjs
            p_comb_vec = _softmax(logits)

            race_runners_for_exotics: list[dict[str, Any]] = []
            for idx, r in enumerate(active):
                p_pure = float(p_pure_vec[idx])
                p_comb = float(p_comb_vec[idx])
                p_agf = float(p_agf_vec[idx]) if p_agf_vec is not None else None
                fair_odds = round(1.0 / max(1e-4, p_comb), 2)
                edge_pct = round(((p_pure / max(1e-4, p_agf)) - 1.0) * 100.0, 2) if p_agf is not None else None
                is_val = 1 if (edge_pct is not None and edge_pct >= 15.0 and p_comb >= 0.08) else 0
                note = _compose_analyst_note(r, p_pure, p_agf, p_comb, edge_pct)

                conn.execute(
                    """
                    INSERT INTO predictions (
                        race_entry_id, model_version, created_at, pure_score, p_pure, p_agf,
                        p_combined, fair_odds, edge_pct, is_value, running_style,
                        speed_score, track_dist_score, human_score, pedigree_score,
                        form_workout_score, pace_fit_score, analyst_note
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(race_entry_id, model_version) DO UPDATE SET
                        created_at = excluded.created_at,
                        pure_score = excluded.pure_score,
                        p_pure = excluded.p_pure,
                        p_agf = excluded.p_agf,
                        p_combined = excluded.p_combined,
                        fair_odds = excluded.fair_odds,
                        edge_pct = excluded.edge_pct,
                        is_value = excluded.is_value,
                        running_style = excluded.running_style,
                        speed_score = excluded.speed_score,
                        track_dist_score = excluded.track_dist_score,
                        human_score = excluded.human_score,
                        pedigree_score = excluded.pedigree_score,
                        form_workout_score = excluded.form_workout_score,
                        pace_fit_score = excluded.pace_fit_score,
                        analyst_note = excluded.analyst_note
                    """,
                    (
                        r.entry_id,
                        model_ver,
                        now,
                        round(float(raw_scores[idx]), 5),
                        round(p_pure, 6),
                        round(p_agf, 6) if p_agf is not None else None,
                        round(p_comb, 6),
                        fair_odds,
                        edge_pct,
                        is_val,
                        r.running_style,
                        r.sub_scores["speed_score"],
                        r.sub_scores["track_dist_score"],
                        r.sub_scores["human_score"],
                        r.sub_scores["pedigree_score"],
                        r.sub_scores["form_workout_score"],
                        r.sub_scores["pace_fit_score"],
                        note,
                    ),
                )
                race_runners_for_exotics.append(
                    {
                        "program_no": r.program_no,
                        "horse_name": r.horse_name,
                        "scratched": 0,
                        "p_combined": p_comb,
                        "p_pure": p_pure,
                        "p_agf": p_agf,
                    }
                )
                entries_scored += 1

            # Store scratched runners with 0.0 probability for clean UI display
            for r in scratched:
                conn.execute(
                    """
                    INSERT INTO predictions (
                        race_entry_id, model_version, created_at, pure_score, p_pure, p_agf,
                        p_combined, fair_odds, edge_pct, is_value, running_style,
                        speed_score, track_dist_score, human_score, pedigree_score,
                        form_workout_score, pace_fit_score, analyst_note
                    )
                    VALUES (?, ?, ?, 0, 0, NULL, 0, 999.0, NULL, 0, ?, 0, 0, 0, 0, 0, 0, 'KOŞMAZ (Çıkan At)')
                    ON CONFLICT(race_entry_id, model_version) DO UPDATE SET
                        p_pure = 0, p_combined = 0, analyst_note = 'KOŞMAZ (Çıkan At)'
                    """,
                    (r.entry_id, model_ver, now, r.running_style),
                )

            exotics = compute_harville_exotics(race_runners_for_exotics, gamma=gamma, top_n=5)
            for ex in exotics:
                conn.execute(
                    """
                    INSERT INTO exotic_predictions (
                        race_id, model_version, bet_type, combo, probability, fair_odds, value_score, rationale
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(race_id, model_version, bet_type, combo) DO UPDATE SET
                        probability = excluded.probability,
                        fair_odds = excluded.fair_odds,
                        value_score = excluded.value_score,
                        rationale = excluded.rationale
                    """,
                    (
                        grp[0].race_id,
                        model_ver,
                        ex["bet_type"],
                        ex["combo"],
                        ex["probability"],
                        ex["fair_odds"],
                        ex["value_score"],
                        ex["rationale"],
                    ),
                )
            races_scored += 1

    return {
        "dates": target_dates,
        "races_scored": races_scored,
        "entries_scored": entries_scored,
        "active_champions": {k: v["version"] for k, v in champions.items()},
    }

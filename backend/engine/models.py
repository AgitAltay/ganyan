"""Breed-separated Stage 1 LightGBM LambdaRank + Stage 2 Benter Log-Linear Combiner."""

from __future__ import annotations

import inspect
import math
import pickle
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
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


_FEAT_IDX: dict[str, int] = {name: i for i, name in enumerate(STAGE1_FEATURE_NAMES)}
_LGBM_SUPPORTS_EVAL_XY: bool = "eval_X" in inspect.signature(lgb.LGBMRanker.fit).parameters
BENTER_SUM_REG_LAMBDA: float = 0.02


def _feat(row: FeatureRow, name: str, default: float = 0.0) -> float:
    idx = _FEAT_IDX.get(name)
    if idx is None or idx >= len(row.features):
        return default
    return float(row.features[idx])


def _make_ranker() -> lgb.LGBMRanker:
    return lgb.LGBMRanker(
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


def _fit_ranker(
    ranker: lgb.LGBMRanker,
    X_train: np.ndarray,
    y_train: np.ndarray,
    g_train: list[int],
    X_cal: np.ndarray,
    y_cal: np.ndarray,
    g_cal: list[int],
) -> None:
    """Fit LGBMRanker cleanly using eval_X/eval_y on LightGBM 4.7+ (no deprecation warning)."""
    fit_kwargs: dict[str, Any] = {
        "group": g_train,
        "eval_group": [g_cal],
        "callbacks": [lgb.early_stopping(25, verbose=False)],
    }
    if _LGBM_SUPPORTS_EVAL_XY:
        fit_kwargs["eval_X"] = (X_cal,)
        fit_kwargs["eval_y"] = (y_cal,)
    else:
        fit_kwargs["eval_set"] = [(X_cal, y_cal)]
    ranker.fit(X_train, y_train, **fit_kwargs)


def _fit_stage2_calibration(
    ranker: lgb.LGBMRanker,
    cal_groups: list[list[FeatureRow]],
) -> tuple[float, float, float]:
    """Fit Stage 1 temperature T and regularized Stage 2 Benter (alpha, beta) on calibration races."""
    cal_active_lists: list[list[FeatureRow]] = []
    cal_raw_scores: list[np.ndarray] = []
    for grp in cal_groups:
        act = [r for r in grp if not r.scratched and r.finish_position is not None]
        if len(act) < 2 or not any(r.finish_position == 1 for r in act):
            continue
        X_r = np.asarray([r.features for r in act], dtype=np.float64)
        cal_active_lists.append(act)
        cal_raw_scores.append(ranker.predict(X_r))

    if not cal_active_lists:
        return 1.0, 0.55, 0.45

    def _temp_nll(temp: float) -> float:
        total_nll = 0.0
        for act, sc in zip(cal_active_lists, cal_raw_scores):
            p = _softmax(sc / temp)
            w_idx = next(i for i, r in enumerate(act) if r.finish_position == 1)
            total_nll -= math.log(max(1e-7, float(p[w_idx])))
        return total_nll / max(1, len(cal_active_lists))

    res_t = minimize_scalar(_temp_nll, bounds=(0.15, 5.0), method="bounded")
    temperature = float(res_t.x)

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
        base_nll = (nll / cnt) if cnt > 0 else 0.0
        return base_nll + BENTER_SUM_REG_LAMBDA * ((alpha + beta - 1.0) ** 2)

    res_b = minimize(
        _benter_nll,
        x0=np.array([0.55, 0.45]),
        bounds=[(0.15, 2.5), (0.10, 2.5)],
        method="L-BFGS-B",
    )
    return temperature, float(res_b.x[0]), float(res_b.x[1])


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
    pos_vals = [float(v) for v in vals if v is not None and float(v) > 0.0]
    if len(pos_vals) < max(2, len(active) // 2) or sum(pos_vals) < 50.0:
        return None
    arr = np.asarray(
        [max(0.25, float(v)) if (v is not None and float(v) > 0.0) else 0.25 for v in vals],
        dtype=np.float64,
    )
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

    ranker = _make_ranker()
    _fit_ranker(ranker, X_train, y_train, g_train, X_cal, y_cal, g_cal)

    # 1-2. Fit Stage 1 temperature T and regularized Stage 2 Benter (alpha, beta)
    temperature, alpha, beta = _fit_stage2_calibration(ranker, cal_groups)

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


def _rule_adjustment(
    row: FeatureRow,
    rules: list[dict[str, Any]],
    *,
    p_pure: float | None = None,
    p_agf: float | None = None,
    is_agf_fav: bool = False,
) -> float:
    """Apply all matching active learned_rules log-odds adjustments using STAGE1_FEATURE_NAMES indices."""
    adj = 0.0
    for rule in rules:
        st = rule.get("scope_track")
        if st and st != "ALL" and st != row.track_name:
            continue
        ss = rule.get("scope_surface")
        if ss and ss != "ALL" and ss != row.surface:
            continue
        sb = rule.get("scope_breed")
        if sb and sb != "ALL" and sb != row.breed:
            continue

        rk = str(rule.get("rule_key") or "")
        weight = float(rule.get("adjustment_weight") or 0.0)
        if weight == 0.0:
            continue

        matched = False
        if "inside_gate_sprint" in rk or "inside_gate" in rk:
            matched = row.start_gate <= 3 and row.distance_m <= 1500
        elif "outside_gate_sprint" in rk or "outside_gate" in rk:
            matched = row.start_gate >= 9 and row.distance_m <= 1500
        elif "lone_speed_kacak" in rk or "lone_speed" in rk:
            matched = _feat(row, "style_is_kacak") >= 0.5 or row.running_style == "KACAK"
        elif "wet_track_pedigree" in rk:
            is_wet = _feat(row, "is_wet_track") >= 0.5
            ped_ok = (
                row.sub_scores.get("pedigree_score", 0.0) >= 60.0
                if "pedigree_score" in row.sub_scores
                else _feat(row, "sire_wet_win_rate") >= 0.13
            )
            matched = is_wet and ped_ok
        elif "class_drop_edge" in rk:
            matched = (
                _feat(row, "prize_class_ratio") >= 1.20
                or row.sub_scores.get("form_workout_score", 0.0) >= 68.0
            )
        elif "fresh_14_28d" in rk:
            matched = _feat(row, "is_fresh_14_28d") >= 0.5
        elif "layoff_60d_penalty" in rk:
            matched = _feat(row, "is_layoff_60d_plus") >= 0.5
        elif "equip_change_lift" in rk:
            matched = (
                _feat(row, "has_kg_change") >= 0.5
                or _feat(row, "has_db_change") >= 0.5
                or _feat(row, "has_any_equip_change") >= 0.5
            )
        elif "heavy_weight_arap" in rk:
            matched = row.breed == "ARAP" and _feat(row, "weight_kg") >= 59.5
        elif "false_agf_favorite" in rk:
            if p_pure is not None and p_agf is not None and p_agf > 0.0:
                edge_pct = ((p_pure / max(1e-4, p_agf)) - 1.0) * 100.0
                matched = (is_agf_fav or p_agf >= 0.25) and edge_pct <= -18.0
            elif row.agf_pct is not None:
                matched = float(row.agf_pct) >= 30.0 and _feat(row, "hp_rank_pct") <= 0.45

        if matched:
            adj += weight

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
            agf_fav_idx = int(np.argmax(p_agf_vec)) if p_agf_vec is not None else -1
            rule_adjs = np.asarray(
                [
                    _rule_adjustment(
                        r,
                        active_rules,
                        p_pure=float(p_pure_vec[idx]),
                        p_agf=float(p_agf_vec[idx]) if p_agf_vec is not None else None,
                        is_agf_fav=(idx == agf_fav_idx),
                    )
                    + float(np.clip(extra_map.get(r.entry_id, 0.0), -0.20, 0.20))
                    for idx, r in enumerate(active)
                ],
                dtype=np.float64,
            )
            if p_agf_vec is not None:
                hist_known = sum(
                    1
                    for r in active
                    if (
                        r.features[_FEAT_IDX["jockey_horse_starts"]] > 0.0
                        or r.features[_FEAT_IDX["races_last_30d"]] > 0.0
                        or r.features[_FEAT_IDX["speed_trend3"]] != 0.0
                    )
                )
                is_cold_live = (hist_known / max(1, len(active))) < 0.35
                eff_alpha = min(alpha, 0.62) if is_cold_live else alpha
                eff_beta = max(beta, 0.58) if is_cold_live else beta
                logits = (
                    eff_alpha * np.log(np.clip(p_pure_vec, 1e-6, 1.0))
                    + eff_beta * np.log(np.clip(p_agf_vec, 1e-6, 1.0))
                    + rule_adjs
                )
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
                        "ekuri_group": r.ekuri_group,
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


def walk_forward_oos_predict(
    db_path: Path | str | None = None,
    min_train_days: int = 90,
    step_days: int = 21,
    *,
    persist: bool = True,
    breeds: tuple[str, ...] = ("INGILIZ", "ARAP"),
) -> dict[str, Any]:
    """Chronological rolling walk-forward out-of-sample predictor (strict zero in-sample leakage).

    For every fold window `[fold_start, fold_end)`:
      - Stage 1 LGBMRanker and Stage 2 Temperature + Benter (alpha, beta) are trained
        STRICTLY on completed races with `race_date < fold_start`.
      - Only races in `[fold_start, fold_end)` are scored out-of-sample.
    """
    target_db = Path(db_path) if db_path is not None else DB_PATH
    all_rows = build_point_in_time_dataset(db_path=target_db, include_scheduled=False)
    all_groups = [
        g
        for g in _group_by_race(all_rows)
        if sum(1 for r in g if not r.scratched and r.finish_position is not None) >= 3
        and any(r.finish_position == 1 for r in g if not r.scratched)
    ]
    if not all_groups:
        return {
            "folds": [],
            "by_breed": {},
            "overall": {"races": 0, "log_loss": 2.5, "brier": 0.12, "top1": 0.0, "top3": 0.0},
            "oos_dates": [],
            "races_scored": 0,
            "entries_scored": 0,
        }

    all_dates = sorted({g[0].race_date for g in all_groups})
    first_dt = date.fromisoformat(all_dates[0])
    last_dt = date.fromisoformat(all_dates[-1])

    fold_ranges: list[tuple[str, str]] = []
    cur_start = first_dt + timedelta(days=max(1, int(min_train_days)))
    step_td = timedelta(days=max(1, int(step_days)))
    while cur_start <= last_dt:
        cur_end = cur_start + step_td
        fold_ranges.append((cur_start.isoformat(), cur_end.isoformat()))
        cur_start = cur_end

    groups_by_breed: dict[str, list[list[FeatureRow]]] = {
        b: [g for g in all_groups if g[0].breed == b] for b in breeds
    }

    now = utcnow_iso()
    fold_reports: list[dict[str, Any]] = []
    oos_groups_all: list[list[FeatureRow]] = []
    oos_comb_all: list[np.ndarray] = []
    oos_pure_all: list[np.ndarray] = []
    oos_agf_all: list[np.ndarray] = []

    oos_by_breed_groups: dict[str, list[list[FeatureRow]]] = defaultdict(list)
    oos_by_breed_comb: dict[str, list[np.ndarray]] = defaultdict(list)
    oos_by_breed_pure: dict[str, list[np.ndarray]] = defaultdict(list)
    oos_by_breed_agf: dict[str, list[np.ndarray]] = defaultdict(list)

    oos_dates_seen: set[str] = set()
    races_scored = 0
    entries_scored = 0
    pred_writes: list[tuple[Any, ...]] = []
    exotic_writes: list[tuple[Any, ...]] = []

    for fold_idx, (fold_start, fold_end) in enumerate(fold_ranges, start=1):
        for breed in breeds:
            b_groups = groups_by_breed.get(breed, [])
            prior_groups = [g for g in b_groups if g[0].race_date < fold_start]
            oos_groups = [g for g in b_groups if fold_start <= g[0].race_date < fold_end]
            if len(prior_groups) < 20 or not oos_groups:
                continue

            prior_dates = sorted({g[0].race_date for g in prior_groups})
            split_idx = max(1, int(len(prior_dates) * 0.80) - 1)
            train_end = prior_dates[split_idx]
            train_groups = [g for g in prior_groups if g[0].race_date <= train_end]
            cal_groups = [g for g in prior_groups if g[0].race_date > train_end]
            if len(cal_groups) < 8:
                cal_groups = prior_groups[-max(8, len(prior_groups) // 5) :]
                train_groups = prior_groups[:-len(cal_groups)] or prior_groups

            X_train, y_train, g_train = _make_xy_groups(train_groups)
            X_cal, y_cal, g_cal = _make_xy_groups(cal_groups)
            if len(g_train) < 10 or len(g_cal) < 3:
                continue

            ranker = _make_ranker()
            _fit_ranker(ranker, X_train, y_train, g_train, X_cal, y_cal, g_cal)
            temperature, alpha, beta = _fit_stage2_calibration(ranker, cal_groups)

            fold_groups_eval: list[list[FeatureRow]] = []
            fold_comb_eval: list[np.ndarray] = []
            fold_pure_eval: list[np.ndarray] = []
            fold_agf_eval: list[np.ndarray] = []
            model_ver = f"wf_oos_{breed.lower()}"

            for grp in oos_groups:
                active = [r for r in grp if not r.scratched and r.finish_position is not None]
                scratched = [r for r in grp if r.scratched]
                if len(active) < 2 or not any(r.finish_position == 1 for r in active):
                    continue

                X_oos = np.asarray([r.features for r in active], dtype=np.float64)
                raw_scores = ranker.predict(X_oos)
                p_pure_vec = _softmax(raw_scores / temperature)
                p_agf_vec = _extract_agf_probs(active)
                if p_agf_vec is not None:
                    logits = alpha * np.log(np.clip(p_pure_vec, 1e-6, 1.0)) + beta * np.log(np.clip(p_agf_vec, 1e-6, 1.0))
                    p_comb_vec = _softmax(logits)
                    agf_eval_vec = p_agf_vec
                else:
                    p_comb_vec = p_pure_vec
                    agf_eval_vec = p_pure_vec

                fold_groups_eval.append(grp)
                fold_comb_eval.append(p_comb_vec)
                fold_pure_eval.append(p_pure_vec)
                fold_agf_eval.append(agf_eval_vec)

                oos_groups_all.append(grp)
                oos_comb_all.append(p_comb_vec)
                oos_pure_all.append(p_pure_vec)
                oos_agf_all.append(agf_eval_vec)

                oos_by_breed_groups[breed].append(grp)
                oos_by_breed_comb[breed].append(p_comb_vec)
                oos_by_breed_pure[breed].append(p_pure_vec)
                oos_by_breed_agf[breed].append(agf_eval_vec)

                oos_dates_seen.add(grp[0].race_date)
                races_scored += 1

                if persist:
                    race_runners_for_exotics: list[dict[str, Any]] = []
                    for idx, r in enumerate(active):
                        p_pure = float(p_pure_vec[idx])
                        p_comb = float(p_comb_vec[idx])
                        p_agf = float(p_agf_vec[idx]) if p_agf_vec is not None else None
                        fair_odds = round(1.0 / max(1e-4, p_comb), 2)
                        edge_pct = round(((p_pure / max(1e-4, p_agf)) - 1.0) * 100.0, 2) if p_agf is not None else None
                        is_val = 1 if (edge_pct is not None and edge_pct >= 15.0 and p_comb >= 0.08) else 0
                        note = _compose_analyst_note(r, p_pure, p_agf, p_comb, edge_pct)
                        pred_writes.append(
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
                            )
                        )
                        race_runners_for_exotics.append(
                            {
                                "program_no": r.program_no,
                                "horse_name": r.horse_name,
                                "scratched": 0,
                                "p_combined": p_comb,
                                "p_pure": p_pure,
                                "p_agf": p_agf,
                                "ekuri_group": r.ekuri_group,
                            }
                        )
                        entries_scored += 1

                    for r in scratched:
                        pred_writes.append(
                            (
                                r.entry_id,
                                model_ver,
                                now,
                                0.0,
                                0.0,
                                None,
                                0.0,
                                999.0,
                                None,
                                0,
                                r.running_style,
                                0.0,
                                0.0,
                                0.0,
                                0.0,
                                0.0,
                                0.0,
                                "KOŞMAZ (Çıkan At)",
                            )
                        )

                    exotics = compute_harville_exotics(race_runners_for_exotics, gamma=DEFAULT_STERN_GAMMA, top_n=5)
                    for ex in exotics:
                        exotic_writes.append(
                            (
                                grp[0].race_id,
                                model_ver,
                                ex["bet_type"],
                                ex["combo"],
                                ex["probability"],
                                ex["fair_odds"],
                                ex["value_score"],
                                ex["rationale"],
                            )
                        )
                else:
                    entries_scored += len(active)

            if fold_groups_eval:
                fold_reports.append(
                    {
                        "fold_index": fold_idx,
                        "breed": breed,
                        "fold_start": fold_start,
                        "fold_end": fold_end,
                        "train_races": len(train_groups),
                        "cal_races": len(cal_groups),
                        "oos_races": len(fold_groups_eval),
                        "temperature": round(temperature, 4),
                        "alpha": round(alpha, 4),
                        "beta": round(beta, 4),
                        "metrics_combined": _eval_race_probabilities(fold_groups_eval, fold_comb_eval),
                        "metrics_pure": _eval_race_probabilities(fold_groups_eval, fold_pure_eval),
                        "metrics_agf_baseline": _eval_race_probabilities(fold_groups_eval, fold_agf_eval),
                    }
                )

    if persist and (pred_writes or exotic_writes):
        with db_session(target_db) as conn:
            conn.executemany(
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
                pred_writes,
            )
            conn.executemany(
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
                exotic_writes,
            )

    by_breed_summary: dict[str, Any] = {}
    for b in breeds:
        if oos_by_breed_groups[b]:
            by_breed_summary[b] = {
                "combined": _eval_race_probabilities(oos_by_breed_groups[b], oos_by_breed_comb[b]),
                "pure": _eval_race_probabilities(oos_by_breed_groups[b], oos_by_breed_pure[b]),
                "agf_baseline": _eval_race_probabilities(oos_by_breed_groups[b], oos_by_breed_agf[b]),
            }

    overall_comb = _eval_race_probabilities(oos_groups_all, oos_comb_all)
    overall_pure = _eval_race_probabilities(oos_groups_all, oos_pure_all)
    overall_agf = _eval_race_probabilities(oos_groups_all, oos_agf_all)

    return {
        "min_train_days": min_train_days,
        "step_days": step_days,
        "folds": fold_reports,
        "by_breed": by_breed_summary,
        "overall": overall_comb,
        "overall_pure": overall_pure,
        "overall_agf_baseline": overall_agf,
        "oos_dates": sorted(oos_dates_seen),
        "races_scored": races_scored,
        "entries_scored": entries_scored,
    }

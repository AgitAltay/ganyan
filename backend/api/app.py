"""FastAPI REST API + Static SPA server for the Ganyan Intelligence Platform."""

from __future__ import annotations

import json
import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.config import (
    DB_PATH,
    DEFAULT_COUPON_BUDGETS,
    DEFAULT_UNIT_COST_TL,
    DOMESTIC_TRACKS,
    FRONTEND_DIST_DIR,
)
from backend.db.analytics import (
    get_analytics_overview,
    query_historical_stats,
    refresh_analytics_parquet,
)
from backend.db.repository import get_db_summary, purge_benchmark_data
from backend.db.schema import db_session, init_db
from backend.engine.agent_research import get_agent_reports
from backend.engine.coupon_audit import analyze_historical_coupons
from backend.engine.coupons import compute_shannon_entropy, generate_coupons_for_date
from backend.engine.quality_gate import validate_card_integrity
from backend.engine.learning import (
    get_learning_dashboard_data,
    mine_winning_horse_factors,
    retrain_and_gate,
    settle_and_evaluate_date,
)
from backend.engine.models import predict_dates
from backend.engine.prelock import run_prelock_refresh
from backend.exporter.static_site import export_static_site
from backend.hybrid_sync import (
    has_git_remote,
    hybrid_cloud_pull,
    hybrid_cloud_push,
    list_recent_ledger,
)
from backend.notifier.telegram import is_telegram_configured, send_telegram_message
from backend.scraper.backfill import run_resumable_backfill, sync_single_day
from backend.scraper.benchmark_seed import seed_realistic_history
from backend.scraper.importer import import_race_csv, import_tjk_html
from backend.scraper.tjk_client import TjkRateLimitCooldownError, check_cooldown


class RecalcRequest(BaseModel):
    race_date: str
    track_id: int | None = None
    ekonomik_tl: float = DEFAULT_COUPON_BUDGETS["EKONOMIK"]
    dengeli_tl: float = DEFAULT_COUPON_BUDGETS["DENGELI"]
    genis_tl: float = DEFAULT_COUPON_BUDGETS["GENIS"]
    unit_cost_tl: float = DEFAULT_UNIT_COST_TL


class DateActionRequest(BaseModel):
    race_date: str | None = None
    is_results: bool = False
    track_id: int | None = None


class BackfillRequest(BaseModel):
    years: int = 2
    max_days: int = 14


def create_app(db_path: Path | str | None = None) -> FastAPI:
    active_db = Path(db_path) if db_path is not None else DB_PATH
    init_db(active_db)

    app = FastAPI(
        title="Ganyan Intelligence Engine",
        description="TJK Yurt İçi At Yarışı Kantitatif Analiz, Kupon Optimizasyon ve Öz-Öğrenme Platformu",
        version="1.0.0",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health")
    def api_health() -> dict[str, Any]:
        summary = get_db_summary(active_db)
        in_cd, until_iso, rem_sec = check_cooldown(active_db)
        git_ok, git_url = has_git_remote()
        return {
            "status": "ok",
            "tjk_cooldown": {
                "active": in_cd,
                "cooldown_until": until_iso,
                "remaining_seconds": rem_sec,
            },
            "telegram_configured": is_telegram_configured(),
            "git_remote_configured": git_ok,
            "git_remote_url": git_url,
            "recent_ledger": list_recent_ledger(limit=20, db_path=active_db),
            "tracks": [{"sehir_id": k, **v} for k, v in DOMESTIC_TRACKS.items()],
            **summary,
        }

    @app.get("/api/dates")
    def api_dates(limit: int = Query(default=45, ge=1, le=200)) -> dict[str, Any]:
        with db_session(active_db) as conn:
            rows = conn.execute(
                """
                SELECT
                    r.race_date,
                    COUNT(DISTINCT r.track_id) AS tracks_count,
                    COUNT(*) AS races_count,
                    SUM(CASE WHEN r.status = 'completed' THEN 1 ELSE 0 END) AS completed_count,
                    GROUP_CONCAT(DISTINCT t.name) AS track_names
                FROM races r
                JOIN tracks t ON t.id = r.track_id
                GROUP BY r.race_date
                ORDER BY r.race_date DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

            tracks_by_date: dict[str, list[dict[str, Any]]] = {}
            tr_rows = conn.execute(
                """
                SELECT
                    r.race_date, t.id AS track_id, t.sehir_id, t.name AS track_name,
                    COUNT(*) AS races_count,
                    SUM(CASE WHEN r.status = 'completed' THEN 1 ELSE 0 END) AS completed_count
                FROM races r
                JOIN tracks t ON t.id = r.track_id
                WHERE r.race_date IN (SELECT DISTINCT race_date FROM races ORDER BY race_date DESC LIMIT ?)
                GROUP BY r.race_date, t.id
                ORDER BY r.race_date DESC, t.sehir_id ASC
                """,
                (limit,),
            ).fetchall()
            for tr in tr_rows:
                tracks_by_date.setdefault(tr["race_date"], []).append(dict(tr))

        dates = []
        for r in rows:
            d = dict(r)
            d["tracks"] = tracks_by_date.get(r["race_date"], [])
            dates.append(d)
        return {"dates": dates}

    @app.get("/api/program")
    def api_program(
        race_date: str | None = Query(default=None, alias="date"),
        track_id: int | None = Query(default=None),
    ) -> dict[str, Any]:
        with db_session(active_db) as conn:
            if not race_date:
                row = conn.execute("SELECT MAX(race_date) AS d FROM races").fetchone()
                race_date = row["d"] if row else None
            if not race_date:
                return {"race_date": None, "tracks": [], "races": []}

            avail_tracks = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT DISTINCT t.id AS track_id, t.sehir_id, t.name AS track_name
                    FROM races r
                    JOIN tracks t ON t.id = r.track_id
                    WHERE r.race_date = ?
                    ORDER BY t.sehir_id ASC
                    """,
                    (race_date,),
                ).fetchall()
            ]
            if not avail_tracks:
                return {"race_date": race_date, "tracks": [], "races": []}

            chosen_tid = track_id or avail_tracks[0]["track_id"]
            race_rows = conn.execute(
                """
                SELECT r.*, t.name AS track_name
                FROM races r
                JOIN tracks t ON t.id = r.track_id
                WHERE r.race_date = ? AND r.track_id = ?
                ORDER BY r.race_number ASC
                """,
                (race_date, chosen_tid),
            ).fetchall()

            races_out = []
            for rr in race_rows:
                rid = int(rr["id"])
                entries = [
                    dict(e)
                    for e in conn.execute(
                        """
                        SELECT
                            re.id AS entry_id, re.program_no, re.start_gate, re.age_years,
                            re.weight_kg, re.jockey_name, re.is_apprentice, re.trainer_name,
                            re.owner_name, re.ekuri_group, re.hp, re.kgs, re.s20, re.eid_str,
                            re.last_six_str, re.equipment, re.agf_pct_1, re.agf_rank_1,
                            re.probable_odds, re.closing_ganyan, re.finish_position,
                            re.finish_time_str, re.scratched, re.workout_score,
                            re.workout_800_sec, re.workout_400_sec,
                            h.name AS horse_name, h.sire, h.dam_sire, h.breed,
                            p.model_version, p.p_pure, p.p_agf, p.p_combined,
                            p.fair_odds, p.edge_pct, p.is_value, p.running_style,
                            p.speed_score, p.track_dist_score, p.human_score,
                            p.pedigree_score, p.form_workout_score, p.pace_fit_score,
                            p.analyst_note
                        FROM race_entries re
                        JOIN horses h ON h.id = re.horse_id
                        LEFT JOIN predictions p ON p.race_entry_id = re.id AND p.id = (
                            SELECT p2.id FROM predictions p2
                            WHERE p2.race_entry_id = re.id
                            ORDER BY p2.created_at DESC, p2.id DESC
                            LIMIT 1
                        )
                        WHERE re.race_id = ?
                        ORDER BY COALESCE(p.p_combined, 0) DESC, re.program_no ASC
                        """,
                        (rid,),
                    ).fetchall()
                ]
                exotics = [
                    dict(x)
                    for x in conn.execute(
                        """
                        SELECT bet_type, combo, probability, fair_odds, value_score, rationale
                        FROM exotic_predictions
                        WHERE race_id = ?
                        ORDER BY bet_type ASC, probability DESC
                        """,
                        (rid,),
                    ).fetchall()
                ]
                active_probs = [float(e["p_combined"] or 0.0) for e in entries if not e["scratched"]]
                entropy = round(compute_shannon_entropy(active_probs), 3) if active_probs else 0.0
                max_ent = math.log(max(2, len(active_probs)))
                difficulty_pct = round(min(100.0, (entropy / max(0.01, max_ent)) * 100.0), 1)

                pace_groups = {"KACAK": [], "TAKIPCI": [], "BEKLEME": []}
                for e in entries:
                    if e["scratched"]:
                        continue
                    st = e.get("running_style") or "TAKIPCI"
                    pace_groups.setdefault(st, []).append(
                        {"program_no": e["program_no"], "horse_name": e["horse_name"], "p_combined": e["p_combined"]}
                    )

                kacak_n = len(pace_groups["KACAK"])
                if kacak_n == 1:
                    pace_verdict = "Tek Kaçak Senaryosu — Önde boş kalabilecek kaçak at için yüksek tempo avantajı."
                elif kacak_n >= 4:
                    pace_verdict = f"Süratli Tempo / Hız Savaşı ({kacak_n} kaçak) — Son düzlükte bekleme/sprint atları lehine."
                elif kacak_n == 0:
                    pace_verdict = "Ağır / Taktiksel Tempo — Takipçi stildeki ön grup atları avantajlı."
                else:
                    pace_verdict = f"Dengeli Tempo ({kacak_n} kaçak) — Güç ve form üstünlüğü belirleyici."

                race_dict = dict(rr)
                race_dict["entropy"] = entropy
                race_dict["difficulty_pct"] = difficulty_pct
                race_dict["pace_groups"] = pace_groups
                race_dict["pace_verdict"] = pace_verdict
                race_dict["entries"] = entries
                race_dict["exotics"] = exotics
                races_out.append(race_dict)

        return {
            "race_date": race_date,
            "selected_track_id": chosen_tid,
            "tracks": avail_tracks,
            "races": races_out,
            "agent_reports": get_agent_reports(race_date, track_id=chosen_tid, db_path=active_db),
        }

    @app.get("/api/program/quality")
    def api_program_quality(
        race_date: str | None = Query(default=None, alias="date"),
        track_id: int | None = Query(default=None),
    ) -> dict[str, Any]:
        with db_session(active_db) as conn:
            if not race_date:
                row = conn.execute("SELECT MAX(race_date) AS d FROM races").fetchone()
                race_date = row["d"] if row else None
        if not race_date:
            return {"passed": False, "warnings": ["Veritabanında kayıtlı yarış tarihi yok."]}
        return validate_card_integrity(race_date, track_id=track_id, db_path=active_db)

    @app.get("/api/coupons")
    def api_coupons(
        race_date: str | None = Query(default=None, alias="date"),
        track_id: int | None = Query(default=None),
    ) -> dict[str, Any]:
        with db_session(active_db) as conn:
            if not race_date:
                row = conn.execute("SELECT MAX(race_date) AS d FROM coupons").fetchone()
                race_date = row["d"] if row else None
            if not race_date:
                return {"race_date": None, "coupons": []}

            sql = """
                SELECT c.*, t.name AS track_name
                FROM coupons c
                JOIN tracks t ON t.id = c.track_id
                WHERE c.race_date = ?
            """
            params: list[Any] = [race_date]
            if track_id is not None:
                sql += " AND c.track_id = ?"
                params.append(track_id)
            sql += " ORDER BY c.track_id ASC, CASE c.tier WHEN 'EKONOMIK' THEN 1 WHEN 'DENGELI' THEN 2 WHEN 'GENIS' THEN 3 WHEN 'VALUE_TEK' THEN 4 ELSE 5 END"

            rows = conn.execute(sql, params).fetchall()
            coupons = []
            for r in rows:
                item = dict(r)
                item["legs"] = json.loads(item["legs_json"])
                coupons.append(item)
        return {"race_date": race_date, "coupons": coupons}

    @app.post("/api/coupons/recalculate")
    def api_recalculate_coupons(req: RecalcRequest) -> dict[str, Any]:
        res = generate_coupons_for_date(
            req.race_date,
            track_id=req.track_id,
            budgets={"EKONOMIK": req.ekonomik_tl, "DENGELI": req.dengeli_tl, "GENIS": req.genis_tl},
            unit_cost_tl=req.unit_cost_tl,
            db_path=active_db,
        )
        return {"status": "ok", "coupons": res}

    @app.get("/api/coupons/audit")
    def api_coupons_audit(
        tier: str | None = Query(default=None),
        date_from: str | None = Query(default=None),
        date_to: str | None = Query(default=None),
    ) -> dict[str, Any]:
        tier_filter: list[str] | str | None = None
        if tier:
            parts = [t.strip() for t in tier.split(",") if t.strip()]
            tier_filter = parts if len(parts) > 1 else (parts[0] if parts else None)
        return analyze_historical_coupons(
            db_path=active_db,
            tier_filter=tier_filter,
            date_from=date_from,
            date_to=date_to,
        )

    @app.get("/api/analytics/overview")
    def api_analytics_overview(
        track_name: str | None = Query(default=None),
        surface: str | None = Query(default=None),
        breed: str | None = Query(default=None),
        distance_min: int | None = Query(default=None),
        distance_max: int | None = Query(default=None),
    ) -> dict[str, Any]:
        return get_analytics_overview(
            track_name=track_name,
            surface=surface,
            breed=breed,
            distance_min=distance_min,
            distance_max=distance_max,
            db_path=active_db,
        )

    @app.get("/api/analytics/explore")
    def api_analytics_explore(
        group_by: str = Query(default="start_gate"),
        track_name: str | None = Query(default=None),
        surface: str | None = Query(default=None),
        breed: str | None = Query(default=None),
        distance_min: int | None = Query(default=None),
        distance_max: int | None = Query(default=None),
        jockey_name: str | None = Query(default=None),
        sire: str | None = Query(default=None),
        min_starts: int = Query(default=5, ge=1),
        limit: int = Query(default=25, ge=1, le=100),
    ) -> dict[str, Any]:
        rows = query_historical_stats(
            group_by=group_by,
            track_name=track_name,
            surface=surface,
            breed=breed,
            distance_min=distance_min,
            distance_max=distance_max,
            jockey_name=jockey_name,
            sire=sire,
            min_starts=min_starts,
            limit=limit,
            db_path=active_db,
        )
        return {"group_by": group_by, "rows": rows}

    @app.get("/api/learning/dashboard")
    def api_learning_dashboard() -> dict[str, Any]:
        return get_learning_dashboard_data(db_path=active_db)

    @app.get("/api/learning/winning-factors")
    def api_learning_winning_factors() -> dict[str, Any]:
        return mine_winning_horse_factors(db_path=active_db, write_markdown=False)

    @app.post("/api/actions/sync-day")
    async def api_action_sync_day(req: DateActionRequest) -> dict[str, Any]:
        d = date.fromisoformat(req.race_date) if req.race_date else date.today()
        try:
            res = await sync_single_day(d, is_results=req.is_results, db_path=active_db)
            return {"status": "ok", **res}
        except TjkRateLimitCooldownError as exc:
            return {"status": "cooldown", "message": str(exc), "cooldown_until": exc.cooldown_until}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"TJK veri çekme hatası: {exc}")

    @app.post("/api/actions/predict-day")
    def api_action_predict_day(req: DateActionRequest) -> dict[str, Any]:
        with db_session(active_db) as conn:
            d = req.race_date or (conn.execute("SELECT MAX(race_date) AS d FROM races").fetchone()["d"])
        if not d:
            raise HTTPException(status_code=400, detail="Tahmin üretmek için veritabanında yarış bulunamadı.")
        pred = predict_dates([d], db_path=active_db, only_track_id=req.track_id)
        coupons = generate_coupons_for_date(d, track_id=req.track_id, db_path=active_db)
        return {"status": "ok", "race_date": d, "predictions": pred, "coupons": coupons}

    @app.post("/api/actions/settle-day")
    def api_action_settle_day(req: DateActionRequest) -> dict[str, Any]:
        with db_session(active_db) as conn:
            d = req.race_date or (
                conn.execute("SELECT MAX(race_date) AS d FROM races WHERE status = 'completed'").fetchone()["d"]
            )
        if not d:
            raise HTTPException(status_code=400, detail="Değerlendirilecek tamamlanmış yarış günü bulunamadı.")
        reports = settle_and_evaluate_date(d, db_path=active_db, sync_memory=True)
        return {"status": "ok", "race_date": d, "reports": reports}

    @app.post("/api/actions/retrain")
    def api_action_retrain() -> dict[str, Any]:
        try:
            res = retrain_and_gate(db_path=active_db)
            return {"status": "ok", "result": res}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/actions/backfill")
    async def api_action_backfill(req: BackfillRequest) -> dict[str, Any]:
        to_d = date.today() - timedelta(days=1)
        from_d = to_d - timedelta(days=365 * req.years)
        res = await run_resumable_backfill(
            from_date=from_d,
            to_date=to_d,
            max_days_per_run=req.max_days,
            db_path=active_db,
        )
        return {"status": "ok", **res}

    @app.post("/api/actions/import-file")
    async def api_action_import_file(
        file: UploadFile = File(...),
        race_date: str | None = Form(default=None),
        track_name: str | None = Form(default=None),
        is_results: bool = Form(default=False),
    ) -> dict[str, Any]:
        raw = (await file.read()).decode("utf-8", errors="replace")
        fname = (file.filename or "").lower()
        try:
            if fname.endswith(".html") or fname.endswith(".htm") or "<table" in raw.lower():
                if not race_date or not track_name:
                    raise HTTPException(status_code=400, detail="HTML yüklemesi için tarih ve hipodrom seçilmelidir.")
                res = import_tjk_html(
                    raw,
                    race_date=race_date,
                    track_name=track_name,
                    is_results=is_results,
                    db_path=active_db,
                )
            else:
                res = import_race_csv(
                    raw,
                    default_date=race_date,
                    default_track=track_name,
                    db_path=active_db,
                )
            return {"status": "ok", **res}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/api/locks")
    def api_locks(race_date: str | None = Query(default=None, alias="date")) -> dict[str, Any]:
        with db_session(active_db) as conn:
            d = race_date or (conn.execute("SELECT MAX(race_date) AS d FROM races").fetchone()["d"])
            if not d:
                return {"race_date": None, "locks": []}
            rows = conn.execute(
                """
                SELECT l.*, t.name AS track_name
                FROM altili_locks l
                JOIN tracks t ON t.id = l.track_id
                WHERE l.race_date = ?
                ORDER BY l.track_id ASC, l.altili_no ASC
                """,
                (d,),
            ).fetchall()
            locks = []
            for r in rows:
                item = dict(r)
                item["deltas"] = json.loads(item["deltas_json"])
                locks.append(item)
        return {"race_date": d, "locks": locks}

    @app.post("/api/actions/prelock")
    def api_action_prelock(req: DateActionRequest) -> dict[str, Any]:
        with db_session(active_db) as conn:
            d = req.race_date or (conn.execute("SELECT MAX(race_date) AS d FROM races").fetchone()["d"])
        if not d:
            raise HTTPException(status_code=400, detail="Kilitlenecek tarih bulunamadı.")
        res = run_prelock_refresh(d, force_all=True, send_telegram=True, db_path=active_db)
        return {"status": "ok", **res}

    @app.post("/api/actions/test-telegram")
    def api_action_test_telegram() -> dict[str, Any]:
        res = send_telegram_message(
            "✅ <b>Ganyan Intelligence</b> test bildirimi başarılı! T-30 dk kilitli kuponlarınız buraya düşecektir."
        )
        return {"status": "ok" if res.get("sent") else "not_configured", **res}

    @app.post("/api/actions/export-static")
    def api_action_export_static() -> dict[str, Any]:
        res = export_static_site(db_path=active_db)
        return {"status": "ok", **res}

    @app.post("/api/actions/hybrid-pull")
    def api_action_hybrid_pull() -> dict[str, Any]:
        return {"status": "ok", **hybrid_cloud_pull(db_path=active_db)}

    @app.post("/api/actions/hybrid-push")
    def api_action_hybrid_push() -> dict[str, Any]:
        return {"status": "ok", **hybrid_cloud_push(db_path=active_db)}

    @app.post("/api/actions/purge-benchmark")
    def api_action_purge_benchmark() -> dict[str, Any]:
        res = purge_benchmark_data(active_db)
        refresh_analytics_parquet(db_path=active_db)
        return {"status": "ok", **res}

    @app.post("/api/actions/seed-benchmark")
    def api_action_seed_benchmark() -> dict[str, Any]:
        res = seed_realistic_history(db_path=active_db)
        return {"status": "ok", **res}

    # Mount built Vite React SPA if available
    if FRONTEND_DIST_DIR.exists():
        assets_dir = FRONTEND_DIST_DIR / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str):
            if full_path.startswith("api/"):
                return JSONResponse(status_code=404, content={"detail": "Not found"})
            candidate = FRONTEND_DIST_DIR / full_path
            if full_path and candidate.exists() and candidate.is_file():
                return FileResponse(str(candidate))
            index_file = FRONTEND_DIST_DIR / "index.html"
            if index_file.exists():
                return FileResponse(str(index_file))
            return JSONResponse(status_code=404, content={"detail": "Frontend build not found"})

    return app


app = create_app()

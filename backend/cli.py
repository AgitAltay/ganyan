"""Unified CLI for Ganyan Intelligence Platform (`python -m backend.cli <command>`)."""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from backend.cloud_state import pack_cloud_state, unpack_cloud_state
from backend.config import DB_PATH, DEFAULT_COUPON_BUDGETS, DEFAULT_UNIT_COST_TL, normalize_track_sehir_id
from backend.db.analytics import query_historical_stats, refresh_analytics_parquet
from backend.db.repository import get_db_summary, purge_benchmark_data
from backend.db.schema import db_session, init_db
from backend.engine.agent_research import build_track_research_dossier, save_agent_report
from backend.engine.coupon_audit import analyze_historical_coupons, write_coupon_retrospective_md
from backend.engine.coupons import generate_coupons_for_date
from backend.engine.deep_research import run_deep_web_research
from backend.engine.learning import (
    discover_and_sync_learned_rules,
    mine_winning_horse_factors,
    retrain_and_gate,
    settle_and_evaluate_date,
)
from backend.engine.models import load_champion_models, predict_dates, walk_forward_oos_predict
from backend.engine.prelock import (
    istanbul_now,
    record_morning_draft_locks,
    run_prelock_refresh,
)
from backend.engine.quality_gate import validate_card_integrity
from backend.exporter.static_site import export_static_site
from backend.hybrid_sync import (
    hybrid_cloud_pull,
    hybrid_cloud_push,
    is_protected_by_local_agent,
    record_ledger,
)
from backend.notifier.telegram import (
    format_evening_digest,
    format_morning_digest,
    is_telegram_configured,
    send_telegram_message,
)
from backend.scraper.backfill import run_resumable_backfill, sync_single_day
from backend.scraper.benchmark_seed import seed_realistic_history
from backend.scraper.tjk_client import TjkRateLimitCooldownError


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _latest_date_in_db(db_path: Path = DB_PATH, status: str | None = None) -> str:
    with db_session(db_path) as conn:
        if status:
            row = conn.execute("SELECT MAX(race_date) AS d FROM races WHERE status = ?", (status,)).fetchone()
        else:
            row = conn.execute("SELECT MAX(race_date) AS d FROM races").fetchone()
    return row["d"] if (row and row["d"]) else istanbul_now().date().isoformat()


def _ensure_models_ready() -> None:
    init_db()
    if not load_champion_models():
        summary = get_db_summary()
        if summary["completed_races"] < 80:
            to_d = istanbul_now().date() - timedelta(days=1)
            from_d = to_d - timedelta(days=120)
            asyncio.run(run_resumable_backfill(from_date=from_d, to_date=to_d, max_days_per_run=120, ignore_cursor=True))
        retrain_and_gate()


def _run_daily_pipeline(target_d: str, *, send_telegram: bool = False, actor: str = "LOCAL_ENGINE") -> dict[str, Any]:
    _ensure_models_ready()
    if is_protected_by_local_agent(target_d, "MORNING_DRAFT", incoming_actor=actor):
        return {
            "skipped": True,
            "reason": "MORNING_DRAFT zaten LOCAL_PRO_AGENT tarafından tamamlanmış; bulut üzerine yazmadı.",
            "effective_date": target_d,
        }
    sync_info: dict[str, Any]
    try:
        sync_info = asyncio.run(sync_single_day(date.fromisoformat(target_d), is_results=False))
        sync_info["status"] = "ok"
    except TjkRateLimitCooldownError as exc:
        sync_info = {"status": "cooldown", "message": str(exc), "cooldown_until": exc.cooldown_until}
    except Exception as exc:
        sync_info = {"status": "error", "message": str(exc)}

    with db_session() as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM races WHERE race_date = ?", (target_d,)).fetchone()[0]
    if cnt == 0:
        return {
            "status": "no_races_for_target_date",
            "sync": sync_info,
            "requested_date": target_d,
            "effective_date": target_d,
            "actor": actor,
            "races_found": 0,
            "predictions": {"races_scored": 0, "entries_scored": 0},
            "coupons": [],
            "telegram": {"sent": False, "reason": f"{target_d} bülteni henüz çekilemedi ({sync_info.get('status')})."},
        }
    effective_date = target_d
    # Run initial pure+AGF prediction so Deep Research dossier has model baseline, then merge web consensus
    predict_dates([effective_date])
    try:
        dr_info = run_deep_web_research(effective_date, persist_reports=True, actor=actor)
        web_adjs = dr_info.get("entry_log_odds") or {}
    except Exception as exc:
        dr_info = {"error": str(exc), "sources_count": 0}
        web_adjs = {}
    pred = predict_dates([effective_date], extra_entry_log_odds=web_adjs) if web_adjs else predict_dates([effective_date])
    coupons = generate_coupons_for_date(effective_date, lock_phase="MORNING_DRAFT")
    quality = validate_card_integrity(effective_date)
    record_morning_draft_locks(effective_date)
    record_ledger(
        effective_date,
        "MORNING_DRAFT",
        actor=actor,
        notes=(
            f"{pred['races_scored']} koşu analiz edildi, {len(coupons)} kupon üretildi "
            f"(sync: {sync_info.get('status')}, web_sources: {dr_info.get('sources_count', 0)}, quality_pass: {quality['passed']})."
        ),
    )

    tg = {"sent": False}
    if send_telegram and is_telegram_configured():
        tg = send_telegram_message(format_morning_digest(effective_date))

    return {
        "sync": sync_info,
        "effective_date": effective_date,
        "actor": actor,
        "predictions": pred,
        "deep_research": {k: v for k, v in dr_info.items() if k != "entry_log_odds"},
        "quality_gate": quality,
        "coupons": coupons,
        "telegram": tg,
    }


def _run_evening_pipeline(target_d: str, *, send_telegram: bool = False, actor: str = "LOCAL_ENGINE") -> dict[str, Any]:
    _ensure_models_ready()
    if is_protected_by_local_agent(target_d, "EVENING_POSTMORTEM", incoming_actor=actor):
        return {
            "skipped": True,
            "reason": "EVENING_POSTMORTEM zaten LOCAL_PRO_AGENT tarafından tamamlanmış; bulut üzerine yazmadı.",
            "effective_date": target_d,
        }
    sync_info: dict[str, Any]
    try:
        sync_info = asyncio.run(sync_single_day(date.fromisoformat(target_d), is_results=True))
        sync_info["status"] = "ok"
    except TjkRateLimitCooldownError as exc:
        sync_info = {"status": "cooldown", "message": str(exc), "cooldown_until": exc.cooldown_until}
    except Exception as exc:
        sync_info = {"status": "error", "message": str(exc)}

    with db_session() as conn:
        cnt = conn.execute(
            "SELECT COUNT(*) FROM races WHERE race_date = ? AND status = 'completed'", (target_d,)
        ).fetchone()[0]
    if cnt == 0:
        return {
            "status": "no_completed_races_for_target_date",
            "sync": sync_info,
            "requested_date": target_d,
            "effective_date": target_d,
            "actor": actor,
            "reports": [],
            "telegram": {"sent": False, "reason": f"{target_d} tamamlanmış sonuç henüz yok ({sync_info.get('status')})."},
        }
    effective_date = target_d
    reports = settle_and_evaluate_date(effective_date, sync_memory=True)
    rules_info = discover_and_sync_learned_rules()
    record_ledger(
        effective_date,
        "EVENING_POSTMORTEM",
        actor=actor,
        notes=f"{len(reports)} hipodrom değerlendirildi, aktif kural: {rules_info['active_rules']}.",
    )

    tg = {"sent": False}
    if send_telegram and is_telegram_configured():
        tg = send_telegram_message(format_evening_digest(effective_date))

    return {
        "sync": sync_info,
        "effective_date": effective_date,
        "actor": actor,
        "reports": reports,
        "learning": rules_info,
        "telegram": tg,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ganyan", description="TJK Yurt İçi Ganyan Analiz CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init-db", help="Veritabanını oluştur ve 10 yurt içi hipodromu tanımla")

    p_seed = sub.add_parser("seed-benchmark", help="Kalibrasyon/benchmark geçmiş veri seti oluştur")
    p_seed.add_argument("--days", type=int, default=210)
    p_seed.add_argument("--end-date", type=str, default=istanbul_now().date().isoformat())

    p_sync = sub.add_parser("sync-day", help="TJK'dan tek günün programını veya sonuçlarını çek")
    p_sync.add_argument("--date", type=str, default=istanbul_now().date().isoformat())
    p_sync.add_argument("--results", action="store_true")
    p_sync.add_argument("--track", type=str, default=None)
    p_sync.add_argument("--force", action="store_true")

    p_bf = sub.add_parser("backfill", help="Geçmiş TJK sonuçlarını kaldığı yerden çek")
    p_bf.add_argument("--years", type=int, default=2)
    p_bf.add_argument("--max-days", type=int, default=30)

    sub.add_parser("train", help="İngiliz ve Arap modellerini Walk-Forward ile eğit ve Champion kapısından geçir")

    p_pred = sub.add_parser("predict-day", help="Bir günün koşularını tahmin et ve 3'lü 6'lı + Value kupon üret")
    p_pred.add_argument("--date", type=str, default=None)
    p_pred.add_argument("--ekonomik", type=float, default=DEFAULT_COUPON_BUDGETS["EKONOMIK"])
    p_pred.add_argument("--dengeli", type=float, default=DEFAULT_COUPON_BUDGETS["DENGELI"])
    p_pred.add_argument("--genis", type=float, default=DEFAULT_COUPON_BUDGETS["GENIS"])
    p_pred.add_argument("--unit-cost", type=float, default=DEFAULT_UNIT_COST_TL)

    p_settle = sub.add_parser("settle-day", help="Tamamlanan günün kuponlarını değerlendir ve Post-Mortem üret")
    p_settle.add_argument("--date", type=str, default=None)

    p_daily = sub.add_parser("daily-run", help="Sabah otomasyon akışı: TJK bülten çek -> tahmin -> kupon üret")
    p_daily.add_argument("--date", type=str, default=istanbul_now().date().isoformat())
    p_daily.add_argument("--telegram", action="store_true")
    p_daily.add_argument("--actor", choices=["LOCAL_PRO_AGENT", "LOCAL_ENGINE", "CLOUD_ENGINE"], default="LOCAL_ENGINE")

    p_prelock = sub.add_parser("prelock-check", help="Dinamik T-30 dk son dakika değişim analizi ve kupon kilitleme")
    p_prelock.add_argument("--date", type=str, default=None)
    p_prelock.add_argument("--force", action="store_true")
    p_prelock.add_argument("--no-telegram", action="store_true")
    p_prelock.add_argument("--no-live-sync", action="store_true")
    p_prelock.add_argument("--actor", choices=["LOCAL_PRO_AGENT", "LOCAL_ENGINE", "CLOUD_ENGINE"], default="LOCAL_ENGINE")

    p_eve = sub.add_parser("evening-settle", help="Gece otomasyon akışı: TJK sonuç çek -> kupon değerlendir -> öz-öğrenme")
    p_eve.add_argument("--date", type=str, default=istanbul_now().date().isoformat())
    p_eve.add_argument("--telegram", action="store_true")
    p_eve.add_argument("--actor", choices=["LOCAL_PRO_AGENT", "LOCAL_ENGINE", "CLOUD_ENGINE"], default="LOCAL_ENGINE")

    sub.add_parser("hybrid-pull", help="GitHub buluttan (ganyan-state) yeni verileri güvenli birleştir")
    sub.add_parser("hybrid-push", help="Yerel Pro Ajan analizini statik mobil siteye ve buluta (ganyan-state) it")

    p_dos = sub.add_parser("dossier", help="Çoklu-ajan derin araştırma dosyası (DuckDB + Tempo + Edge) üret")
    p_dos.add_argument("--date", type=str, default=None)
    p_dos.add_argument("--track-id", type=int, default=None)

    p_dr = sub.add_parser("deep-research", help="Çoklu kaynak internet Deep Research + meteoroloji + DuckDB raporu çalıştır")
    p_dr.add_argument("--date", type=str, default=None)
    p_dr.add_argument("--track-id", type=int, default=None)

    p_qg = sub.add_parser("quality-check", help="Kupon ve kart veri bütünlüğü kapısını (6 kontrol) denetle")
    p_qg.add_argument("--date", type=str, default=None)
    p_qg.add_argument("--track-id", type=int, default=None)

    p_srep = sub.add_parser("save-report", help="Derin ajan analiz raporunu veritabanına kaydet")
    p_srep.add_argument("--date", type=str, required=True)
    p_srep.add_argument("--track-id", type=int, required=True)
    p_srep.add_argument("--race-no", type=int, default=0)
    p_srep.add_argument("--file", type=str, required=True)
    p_srep.add_argument("--actor", choices=["LOCAL_PRO_AGENT", "LOCAL_ENGINE", "CLOUD_ENGINE"], default="LOCAL_PRO_AGENT")

    p_exp = sub.add_parser("export-static", help="GitHub Pages mobil site için statik JSON paketini dışa aktar")
    p_exp.add_argument("--out-dir", type=str, default=None)
    p_exp.add_argument("--max-days", type=int, default=30)

    p_tg = sub.add_parser("test-telegram", help="Telegram bot bağlantısını test mesajıyla doğrula")
    p_tg.add_argument("--message", type=str, default="✅ <b>Ganyan Intelligence</b> Telegram bağlantısı aktif! T-30 dk kilitli kuponlar buraya düşecektir.")

    p_pack = sub.add_parser("pack-state", help="Veritabanı, modeller ve hafızayı bulut paketi olarak sıkıştır")
    p_pack.add_argument("--file", type=str, default="cloud_state/ganyan_state_bundle.tar.gz")

    p_unpack = sub.add_parser("unpack-state", help="Bulut durum paketini yerel data/ ve memory/ dizinine aç")
    p_unpack.add_argument("--file", type=str, default="cloud_state/ganyan_state_bundle.tar.gz")

    p_cloud = sub.add_parser("cloud-tick", help="GitHub Actions 7/24 birleşik çalıştırıcısı")
    p_cloud.add_argument(
        "--mode",
        choices=["auto", "morning", "prelock", "prelock_force", "evening"],
        default="auto",
    )

    p_stats = sub.add_parser("stats", help="Veritabanı özeti veya DuckDB geçmiş istatistik sorgusu")
    p_stats.add_argument("--group-by", type=str, default=None)
    p_stats.add_argument("--track", type=str, default=None)
    p_stats.add_argument("--surface", type=str, default=None)
    p_stats.add_argument("--breed", type=str, default=None)

    p_caudit = sub.add_parser("coupon-audit", help="Geçmiş kuponları denetle ve retrospektif rapor üret")
    p_caudit.add_argument("--tier", type=str, default=None)
    p_caudit.add_argument("--date-from", type=str, default=None)
    p_caudit.add_argument("--date-to", type=str, default=None)
    p_caudit.add_argument("--no-markdown", action="store_true")

    p_mf = sub.add_parser("mine-factors", help="10 faktörlü BH-FDR kazanan at istatistik madenciliği çalıştır")
    p_mf.add_argument("--no-markdown", action="store_true")

    p_wf = sub.add_parser("walk-forward-oos", help="Kronolojik sıfır-sızıntılı Walk-Forward OOS tahmini çalıştır")
    p_wf.add_argument("--min-train-days", type=int, default=90)
    p_wf.add_argument("--step-days", type=int, default=21)
    p_wf.add_argument("--no-persist", action="store_true")
    p_wf.add_argument("--regenerate-coupons", action="store_true")
    p_wf.add_argument("--max-coupon-days", type=int, default=60)

    sub.add_parser("purge-benchmark", help="Simülasyon/kalibrasyon (benchmark_seed) verilerini temizle")

    p_srv = sub.add_parser("serve", help="FastAPI + Web Arayüz sunucusunu başlat")
    p_srv.add_argument("--host", type=str, default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)

    if args.cmd == "init-db":
        path = init_db()
        _print_json({"status": "ok", "db_path": str(path)})
        return 0

    if args.cmd == "seed-benchmark":
        res = seed_realistic_history(end_date=date.fromisoformat(args.end_date), num_days=args.days)
        _print_json(res)
        return 0

    if args.cmd == "sync-day":
        sid = normalize_track_sehir_id(args.track) if args.track else None
        try:
            res = asyncio.run(
                sync_single_day(
                    date.fromisoformat(args.date),
                    is_results=args.results,
                    only_sehir_id=sid,
                    force_refresh=args.force,
                )
            )
            _print_json({"status": "ok", **res})
        except TjkRateLimitCooldownError as exc:
            _print_json({"status": "cooldown", "message": str(exc), "cooldown_until": exc.cooldown_until})
        return 0

    if args.cmd == "backfill":
        to_d = istanbul_now().date() - timedelta(days=1)
        from_d = to_d - timedelta(days=365 * args.years)
        res = asyncio.run(run_resumable_backfill(from_date=from_d, to_date=to_d, max_days_per_run=args.max_days))
        _print_json(res)
        return 0

    if args.cmd == "train":
        res = retrain_and_gate()
        _print_json(res)
        return 0

    if args.cmd == "predict-day":
        d = args.date or _latest_date_in_db()
        pred = predict_dates([d])
        coupons = generate_coupons_for_date(
            d,
            budgets={"EKONOMIK": args.ekonomik, "DENGELI": args.dengeli, "GENIS": args.genis},
            unit_cost_tl=args.unit_cost,
        )
        _print_json({"predictions": pred, "coupons": coupons})
        return 0

    if args.cmd == "settle-day":
        d = args.date or _latest_date_in_db(status="completed")
        reports = settle_and_evaluate_date(d)
        _print_json({"race_date": d, "reports": reports})
        return 0

    if args.cmd == "daily-run":
        _print_json(_run_daily_pipeline(args.date, send_telegram=args.telegram, actor=args.actor))
        return 0

    if args.cmd == "prelock-check":
        d = args.date or _latest_date_in_db()
        res = run_prelock_refresh(
            d,
            force_all=args.force,
            sync_live=not args.no_live_sync,
            send_telegram=not args.no_telegram,
            actor=args.actor,
        )
        _print_json(res)
        return 0

    if args.cmd == "evening-settle":
        _print_json(_run_evening_pipeline(args.date, send_telegram=args.telegram, actor=args.actor))
        return 0

    if args.cmd == "hybrid-pull":
        _print_json(hybrid_cloud_pull())
        return 0

    if args.cmd == "hybrid-push":
        _print_json(hybrid_cloud_push())
        return 0

    if args.cmd == "dossier":
        d = args.date or _latest_date_in_db()
        _print_json(build_track_research_dossier(d, track_id=args.track_id))
        return 0

    if args.cmd == "deep-research":
        d = args.date or _latest_date_in_db()
        res = run_deep_web_research(d, track_id=args.track_id, persist_reports=True)
        _print_json({k: v for k, v in res.items() if k != "entry_log_odds"} | {"adjusted_entries": len(res.get("entry_log_odds", {}))})
        return 0

    if args.cmd == "quality-check":
        d = args.date or _latest_date_in_db()
        _print_json(validate_card_integrity(d, track_id=args.track_id))
        return 0

    if args.cmd == "save-report":
        md = Path(args.file).read_text(encoding="utf-8")
        _print_json(save_agent_report(args.date, args.track_id, args.race_no, md, actor=args.actor))
        return 0

    if args.cmd == "export-static":
        _print_json(export_static_site(out_dir=args.out_dir, max_days=args.max_days))
        return 0

    if args.cmd == "test-telegram":
        _print_json(send_telegram_message(args.message))
        return 0

    if args.cmd == "pack-state":
        _print_json(pack_cloud_state(args.file))
        return 0

    if args.cmd == "unpack-state":
        _print_json(unpack_cloud_state(args.file))
        return 0

    if args.cmd == "cloud-tick":
        _ensure_models_ready()
        now_ist = istanbul_now()
        today_str = now_ist.date().isoformat()
        mode = args.mode
        if mode == "auto":
            hr = now_ist.hour + now_ist.minute / 60.0
            if hr < 11.75:
                mode = "morning"
            elif hr < 21.25:
                mode = "prelock"
            else:
                mode = "evening"

        out: dict[str, Any] = {"istanbul_time": now_ist.isoformat(), "resolved_mode": mode}
        if mode == "morning":
            out["result"] = _run_daily_pipeline(today_str, send_telegram=True, actor="CLOUD_ENGINE")
        elif mode in ("prelock", "prelock_force"):
            # Ensure morning draft exists if prelock runs first
            with db_session() as conn:
                has_today = conn.execute("SELECT COUNT(*) FROM races WHERE race_date = ?", (today_str,)).fetchone()[0]
            if has_today == 0:
                out["morning_catchup"] = _run_daily_pipeline(today_str, send_telegram=True, actor="CLOUD_ENGINE")
                with db_session() as conn:
                    has_today = conn.execute(
                        "SELECT COUNT(*) FROM races WHERE race_date = ?", (today_str,)
                    ).fetchone()[0]
            if has_today == 0:
                out["result"] = {
                    "race_date": today_str,
                    "triggered": False,
                    "reason": "no_races_for_today",
                    "locks": [],
                }
            else:
                out["result"] = run_prelock_refresh(
                    today_str,
                    force_all=(mode == "prelock_force"),
                    send_telegram=True,
                    actor="CLOUD_ENGINE",
                )
        elif mode == "evening":
            out["result"] = _run_evening_pipeline(today_str, send_telegram=True, actor="CLOUD_ENGINE")

        out["static_export"] = export_static_site()
        _print_json(out)
        return 0

    if args.cmd == "stats":
        if args.group_by:
            rows = query_historical_stats(
                group_by=args.group_by,
                track_name=args.track,
                surface=args.surface,
                breed=args.breed,
            )
            _print_json(rows)
        else:
            _print_json(get_db_summary())
        return 0

    if args.cmd == "coupon-audit":
        tier_filter = [t.strip() for t in args.tier.split(",") if t.strip()] if args.tier else None
        audit = analyze_historical_coupons(
            tier_filter=tier_filter,
            date_from=args.date_from,
            date_to=args.date_to,
        )
        out = dict(audit)
        if not args.no_markdown:
            md_path = write_coupon_retrospective_md(audit)
            out["retrospective_md_path"] = str(md_path)
        _print_json(out)
        return 0

    if args.cmd == "mine-factors":
        study = mine_winning_horse_factors(write_markdown=not args.no_markdown)
        _print_json(study)
        return 0

    if args.cmd == "walk-forward-oos":
        persist = not args.no_persist
        wf_res = walk_forward_oos_predict(
            min_train_days=args.min_train_days,
            step_days=args.step_days,
            persist=persist,
        )
        out: dict[str, Any] = {"walk_forward": wf_res}
        if args.regenerate_coupons and persist:
            oos_dates = wf_res.get("oos_dates") or []
            target_dates = oos_dates[-args.max_coupon_days :] if args.max_coupon_days > 0 else oos_dates
            gen_count = 0
            settled_days = 0
            for rd in target_dates:
                coups = generate_coupons_for_date(rd, lock_phase="WF_OOS_RETRO")
                gen_count += len(coups)
                settle_and_evaluate_date(rd, sync_memory=False)
                settled_days += 1
            if settled_days > 0:
                discover_and_sync_learned_rules()
            out["oos_coupons"] = {
                "target_dates_count": len(target_dates),
                "first_date": target_dates[0] if target_dates else None,
                "last_date": target_dates[-1] if target_dates else None,
                "coupons_generated": gen_count,
                "days_settled": settled_days,
            }
        _print_json(out)
        return 0

    if args.cmd == "purge-benchmark":
        res = purge_benchmark_data()
        refresh_analytics_parquet()
        _print_json(res)
        return 0

    if args.cmd == "serve":
        import uvicorn

        uvicorn.run("backend.api.app:app", host=args.host, port=args.port, reload=False)
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())

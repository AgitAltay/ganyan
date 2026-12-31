"""FastAPI REST endpoint integration tests."""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.engine.coupons import generate_coupons_for_date
from backend.engine.learning import settle_and_evaluate_date
from backend.engine.models import predict_dates, train_breed_model
from backend.exporter.static_site import export_static_site
from backend.scraper.benchmark_seed import seed_realistic_history


def test_fastapi_core_endpoints(tmp_path: Path):
    db_file = tmp_path / "api_test.sqlite"
    models_dir = tmp_path / "models"
    seed_realistic_history(end_date=date(2026, 12, 29), num_days=35, seed=5, db_path=db_file)
    train_breed_model("INGILIZ", db_path=db_file, models_dir=models_dir, promote_champion=True)
    train_breed_model("ARAP", db_path=db_file, models_dir=models_dir, promote_champion=True)
    predict_dates(["2026-12-28", "2026-12-29"], db_path=db_file)
    generate_coupons_for_date("2026-12-28", db_path=db_file)
    generate_coupons_for_date("2026-12-29", db_path=db_file)
    settle_and_evaluate_date("2026-12-28", db_path=db_file, sync_memory=False)

    app = create_app(db_path=db_file)
    client = TestClient(app)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"
    assert r_health.json()["domestic_tracks_count"] == 10

    r_dates = client.get("/api/dates")
    assert r_dates.status_code == 200
    assert len(r_dates.json()["dates"]) >= 10

    r_prog = client.get("/api/program?date=2026-12-29")
    assert r_prog.status_code == 200
    prog = r_prog.json()
    assert len(prog["races"]) >= 6
    assert len(prog["races"][0]["entries"]) >= 6

    r_coup = client.get("/api/coupons?date=2026-12-29")
    assert r_coup.status_code == 200
    assert len(r_coup.json()["coupons"]) >= 6

    r_recalc = client.post(
        "/api/coupons/recalculate",
        json={"race_date": "2026-12-29", "ekonomik_tl": 100.0, "dengeli_tl": 350.0, "genis_tl": 900.0},
    )
    assert r_recalc.status_code == 200

    r_an = client.get("/api/analytics/overview")
    assert r_an.status_code == 200
    assert r_an.json()["summary"]["races"] > 100

    r_lrn = client.get("/api/learning/dashboard")
    assert r_lrn.status_code == 200
    assert len(r_lrn.json()["post_mortems"]) >= 1

    r_audit = client.get("/api/coupons/audit")
    assert r_audit.status_code == 200
    audit_body = r_audit.json()
    assert audit_body["meta"]["total_settled_coupons"] >= 1
    assert "tier_summary" in audit_body
    assert "dominance_violations" in audit_body
    assert audit_body["dominance_violations"]["count"] == 0
    assert audit_body["dominance_violations"]["subset_violation_cards"] == 0
    assert "miss_diagnostics" in audit_body
    assert "near_miss_5of6" in audit_body
    assert "recommendations_tr" in audit_body

    r_audit_f = client.get("/api/coupons/audit?tier=DENGELI&date_from=2026-12-28&date_to=2026-12-28")
    assert r_audit_f.status_code == 200
    assert r_audit_f.json()["meta"]["tier_filter"] == ["DENGELI"]

    r_wf = client.get("/api/learning/winning-factors")
    assert r_wf.status_code == 200
    wf_body = r_wf.json()
    assert wf_body["total_races"] > 100
    assert len(wf_body["overall_factors"]) == 10
    assert "INGILIZ" in wf_body["breed_comparison"]
    assert "ARAP" in wf_body["breed_comparison"]
    assert "surface_breakdown" in wf_body

    static_out = tmp_path / "static_export"
    exp_res = export_static_site(out_dir=static_out, db_path=db_file, max_days=5)
    assert exp_res["exported_days"] >= 1
    manifest_json = json.loads((static_out / "manifest.json").read_text(encoding="utf-8"))
    analytics_json = json.loads((static_out / "analytics.json").read_text(encoding="utf-8"))
    assert "analytics_summary" in manifest_json
    assert manifest_json["analytics_summary"]["coupon_audit_settled"] >= 1
    assert "slices" in analytics_json
    assert "coupon_audit" in analytics_json
    assert "winning_factors" in analytics_json
    assert len(analytics_json["winning_factors"]["overall_factors"]) == 10


def test_daily_pipeline_never_falls_back_to_stale_date(tmp_path: Path, monkeypatch):
    from contextlib import contextmanager
    import backend.cli as cli_mod
    from backend.db.schema import db_session as real_db_session
    from backend.scraper.tjk_client import TjkRateLimitCooldownError

    db_file = tmp_path / "stale_fallback.sqlite"
    seed_realistic_history(end_date=date(2026, 12, 29), num_days=3, seed=7, db_path=db_file)

    @contextmanager
    def _tmp_session(path=None):
        with real_db_session(db_file) as conn:
            yield conn

    async def _raise_cooldown(*args, **kwargs):
        raise TjkRateLimitCooldownError("2026-12-31T15:06:58Z", 1800)

    sent_msgs: list[str] = []

    monkeypatch.setattr(cli_mod, "_ensure_models_ready", lambda: None)
    monkeypatch.setattr(cli_mod, "is_protected_by_local_agent", lambda *a, **kw: False)
    monkeypatch.setattr(cli_mod, "sync_single_day", _raise_cooldown)
    monkeypatch.setattr(cli_mod, "db_session", _tmp_session)
    monkeypatch.setattr(cli_mod, "is_telegram_configured", lambda: True)
    monkeypatch.setattr(cli_mod, "send_telegram_message", lambda msg, **kw: sent_msgs.append(msg) or {"sent": True})

    res = cli_mod._run_daily_pipeline("2026-12-31", send_telegram=True, actor="LOCAL_PRO_AGENT")
    assert res["status"] == "no_races_for_target_date"
    assert res["effective_date"] == "2026-12-31"
    assert res["telegram"]["sent"] is False
    assert sent_msgs == []

    with real_db_session(db_file) as conn:
        ledger_cnt = conn.execute("SELECT COUNT(*) FROM run_ledger WHERE race_date = '2026-12-29'").fetchone()[0]
    assert ledger_cnt == 0


def test_local_gate_closed_during_tjk_cooldown(tmp_path: Path):
    from datetime import datetime
    from backend.db.schema import init_db
    from backend.engine.prelock import ISTANBUL_TZ
    from backend.local_gate import evaluate_gate
    from backend.scraper.tjk_client import record_cooldown

    db_file = tmp_path / "gate_cooldown.sqlite"
    init_db(db_file)
    record_cooldown(1800, status_code=429, db_path=db_file)

    decision = evaluate_gate(
        now_ist=datetime(2026, 12, 31, 14, 0, tzinfo=ISTANBUL_TZ),
        do_cloud_pull=False,
        db_path=db_file,
    )
    assert decision["open"] is False
    assert decision["reason"] == "TJK_COOLDOWN_ACTIVE"


def test_quality_gate_and_deep_research_scoring(tmp_path: Path):
    from backend.engine.deep_research import score_runners_from_snippets
    from backend.engine.quality_gate import validate_card_integrity

    runners = [
        {"entry_id": 101, "race_number": 4, "program_no": 4, "horse_name": "AFŞARBEY", "scratched": 0},
        {"entry_id": 102, "race_number": 9, "program_no": 16, "horse_name": "KADİFE KIZ", "scratched": 0},
        {"entry_id": 103, "race_number": 5, "program_no": 1, "horse_name": "DEEP IRON", "scratched": 0},
    ]
    snippets = [
        {
            "source": "TestPress",
            "title": "Antalya Tahmin",
            "link": "https://example.com/1",
            "snippet": "4. Kosuda AFSARBEY banko adayidir, son idman galop derecesi piril piril. 9. Kosuda KADIFE KIZ idman pistinde cok diri gorundu. DEEP IRON agir kilo ve uzun ara riski tasiyor.",
        }
    ]
    adjs, highlights = score_runners_from_snippets(runners, snippets)
    assert adjs[101] > 0.0 and adjs[101] <= 0.14
    assert adjs[102] > 0.0 and adjs[102] <= 0.14
    assert -0.14 <= adjs.get(103, 0.0) <= 0.14
    assert len(highlights) == 3

    # Verify /api/program/quality endpoint structure on empty DB
    db_file = tmp_path / "qg_empty.sqlite"
    from backend.db.schema import init_db

    init_db(db_file)
    app = create_app(db_path=db_file)
    client = TestClient(app)
    r_q = client.get("/api/program/quality")
    assert r_q.status_code == 200
    assert r_q.json()["passed"] is False
    qg = validate_card_integrity("2026-12-31", db_path=db_file)
    assert qg["passed"] is False
    assert qg["checks"]["zero_synthetic"] is True



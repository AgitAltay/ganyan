"""Tests for hybrid run_ledger priority protection, zero-token local_gate triggers, and multi-agent reports."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.db.schema import db_session
from backend.engine.agent_research import build_track_research_dossier, get_agent_reports, save_agent_report
from backend.engine.coupons import generate_coupons_for_date
from backend.engine.models import predict_dates, train_breed_model
from backend.engine.prelock import ISTANBUL_TZ, record_morning_draft_locks
from backend.hybrid_sync import get_ledger_entry, is_protected_by_local_agent, record_ledger
from backend.local_gate import evaluate_gate
from backend.scraper.benchmark_seed import seed_realistic_history


def test_ledger_priority_gate_triggers_and_agent_reports(tmp_path: Path):
    db_file = tmp_path / "hybrid.sqlite"
    models_dir = tmp_path / "models"
    seed_realistic_history(end_date=date(2026, 12, 31), num_days=35, seed=31, db_path=db_file)
    train_breed_model("INGILIZ", db_path=db_file, models_dir=models_dir, promote_champion=True)
    train_breed_model("ARAP", db_path=db_file, models_dir=models_dir, promote_champion=True)
    predict_dates(["2026-12-31"], db_path=db_file)
    generate_coupons_for_date("2026-12-31", db_path=db_file)
    record_morning_draft_locks("2026-12-31", db_path=db_file)

    # 1. Before any ledger entry, gate at 11:00 opens for MORNING_CATCHUP
    t_1100 = datetime(2026, 12, 31, 11, 0, tzinfo=ISTANBUL_TZ)
    dec1 = evaluate_gate(now_ist=t_1100, do_cloud_pull=False, db_path=db_file)
    assert dec1["open"] is True
    assert dec1["reason"] == "MORNING_CATCHUP"

    # 2. If CLOUD_ENGINE ran MORNING_DRAFT, gate opens once for PRO_AGENT_UPGRADE
    record_ledger("2026-12-31", "MORNING_DRAFT", actor="CLOUD_ENGINE", notes="cloud run", db_path=db_file)
    dec2 = evaluate_gate(now_ist=t_1100, do_cloud_pull=False, db_path=db_file)
    assert dec2["open"] is True
    assert dec2["reason"] == "PRO_AGENT_UPGRADE"

    # 3. LOCAL_PRO_AGENT upgrades ledger and CLOUD_ENGINE cannot overwrite it
    record_ledger("2026-12-31", "MORNING_DRAFT", actor="LOCAL_PRO_AGENT", notes="local pro", db_path=db_file)
    assert is_protected_by_local_agent("2026-12-31", "MORNING_DRAFT", incoming_actor="CLOUD_ENGINE", db_path=db_file) is True
    res_downgrade = record_ledger("2026-12-31", "MORNING_DRAFT", actor="CLOUD_ENGINE", notes="overwrite attempt", db_path=db_file)
    assert res_downgrade["updated"] is False
    assert get_ledger_entry("2026-12-31", "MORNING_DRAFT", db_path=db_file)["actor"] == "LOCAL_PRO_AGENT"

    # 4. At 11:00 with LOCAL_PRO_AGENT done and no T-30m due, gate is CLOSED (0 tokens!)
    dec3 = evaluate_gate(now_ist=t_1100, do_cloud_pull=False, db_path=db_file)
    assert dec3["open"] is False
    assert dec3["reason"] == "GATE_CLOSED"

    # 5. At 30 mins before Adana's 1st leg post time, gate opens for PRELOCK_T30
    with db_session(db_file) as conn:
        lk = conn.execute("SELECT track_id, first_leg_post_time FROM altili_locks WHERE race_date='2026-12-31' LIMIT 1").fetchone()
        tid = int(lk["track_id"])
        hh, mm = [int(x) for x in lk["first_leg_post_time"].split(":")]
    t_pre = datetime(2026, 12, 31, hh, mm, tzinfo=ISTANBUL_TZ) - timedelta(minutes=30)
    dec4 = evaluate_gate(now_ist=t_pre, do_cloud_pull=False, db_path=db_file)
    assert dec4["open"] is True
    assert dec4["reason"] == "PRELOCK_T30"

    # 6. Research dossier & agent report storage + API exposure
    dossier = build_track_research_dossier("2026-12-31", track_id=tid, db_path=db_file)
    assert len(dossier["tracks"]) == 1
    assert len(dossier["tracks"][0]["races"]) >= 6

    save_agent_report(
        "2026-12-31",
        tid,
        0,
        "## Test Baş Analist Raporu\n- Tek kaçak avantajı doğrulandı.",
        actor="LOCAL_PRO_AGENT",
        db_path=db_file,
    )
    reps = get_agent_reports("2026-12-31", track_id=tid, db_path=db_file)
    assert len(reps) == 1

    app = create_app(db_path=db_file)
    client = TestClient(app)
    r_prog = client.get(f"/api/program?date=2026-12-31&track_id={tid}")
    assert r_prog.status_code == 200
    assert len(r_prog.json()["agent_reports"]) == 1
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert len(r_health.json()["recent_ledger"]) >= 1

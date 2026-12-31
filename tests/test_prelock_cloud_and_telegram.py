"""Tests for dynamic T-30m pre-lock delta engine, Telegram formatting, static exporter, and cloud state bundle."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from backend.cloud_state import pack_cloud_state, unpack_cloud_state
from backend.db.schema import db_session
from backend.engine.coupons import generate_coupons_for_date
from backend.engine.models import predict_dates, train_breed_model
from backend.engine.prelock import (
    ISTANBUL_TZ,
    detect_track_deltas,
    find_due_altili_windows,
    record_morning_draft_locks,
    run_prelock_refresh,
)
from backend.exporter.static_site import export_static_site
from backend.notifier.telegram import format_morning_digest, format_prelock_alert
from backend.scraper.benchmark_seed import seed_realistic_history


def test_prelock_deltas_static_export_telegram_and_cloud_state(tmp_path: Path):
    db_file = tmp_path / "cloud_test.sqlite"
    models_dir = tmp_path / "models"
    mem_dir = tmp_path / "memory"
    mem_dir.mkdir(parents=True, exist_ok=True)
    (mem_dir / "lessons_learned.md").write_text("# Test Lessons\n", encoding="utf-8")

    seed_realistic_history(end_date=date(2026, 12, 29), num_days=35, seed=23, db_path=db_file)
    train_breed_model("INGILIZ", db_path=db_file, models_dir=models_dir, promote_champion=True)
    train_breed_model("ARAP", db_path=db_file, models_dir=models_dir, promote_champion=True)
    predict_dates(["2026-12-29"], db_path=db_file)
    generate_coupons_for_date("2026-12-29", lock_phase="MORNING_DRAFT", db_path=db_file)
    assert record_morning_draft_locks("2026-12-29", db_path=db_file) >= 2

    # Verify due-window detection around 30 mins before Adana's 1st leg post_time (14:00 -> check at 13:30)
    with db_session(db_file) as conn:
        first_lock = conn.execute(
            "SELECT * FROM altili_locks WHERE race_date = '2026-12-29' ORDER BY track_id LIMIT 1"
        ).fetchone()
        tid = int(first_lock["track_id"])
        post_hhmm = first_lock["first_leg_post_time"]
        hh, mm = [int(x) for x in post_hhmm.split(":")]
        t_minus_30 = datetime(2026, 12, 29, hh, mm, tzinfo=ISTANBUL_TZ) - timedelta(minutes=30)

        # Simulate 3 late T-30m real-world changes on race 2 of track `tid`:
        # 1) Scratch horse #1 (Koşmaz)
        # 2) Swap jockey on horse #2
        # 3) Smart-Money AGF surge (+9 points) & odds drop on horse #3
        r2 = conn.execute(
            "SELECT id FROM races WHERE race_date = '2026-12-29' AND track_id = ? AND race_number = 2",
            (tid,),
        ).fetchone()
        entries = conn.execute(
            "SELECT * FROM race_entries WHERE race_id = ? ORDER BY program_no ASC",
            (int(r2["id"]),),
        ).fetchall()
        conn.execute("UPDATE race_entries SET scratched = 1 WHERE id = ?", (int(entries[0]["id"]),))
        conn.execute(
            "UPDATE race_entries SET jockey_name = 'H.KARATAŞ_SONDAKIKA' WHERE id = ?",
            (int(entries[1]["id"]),),
        )
        old_agf = float(entries[2]["agf_pct_1"] or 8.0)
        old_odds = float(entries[2]["probable_odds"] or 10.0)
        conn.execute(
            "UPDATE race_entries SET agf_pct_1 = ?, probable_odds = ? WHERE id = ?",
            (round(old_agf + 9.0, 2), round(old_odds * 0.55, 2), int(entries[2]["id"])),
        )
        conn.execute("UPDATE races SET track_condition = 'Ağır' WHERE id = ?", (int(r2["id"]),))

    due = find_due_altili_windows("2026-12-29", now_ist=t_minus_30, db_path=db_file)
    assert any(w["track_id"] == tid for w in due)

    with db_session(db_file) as conn:
        deltas, smart_adjs = detect_track_deltas(conn, "2026-12-29", tid)
    delta_types = {d["type"] for d in deltas}
    assert "KOSMAZ_CIKAN_AT" in delta_types
    assert "JOKEY_DEGISIKLIGI" in delta_types
    assert "AKILLI_PARA_AGF" in delta_types
    assert "PIST_AGIRLASMASI" in delta_types
    assert int(entries[2]["id"]) in smart_adjs and smart_adjs[int(entries[2]["id"])] > 0

    # Run full T-30m prelock refresh
    pre_res = run_prelock_refresh(
        "2026-12-29",
        force_all=True,
        sync_live=False,
        send_telegram=False,
        db_path=db_file,
    )
    assert pre_res["triggered"] is True
    assert len(pre_res["locks"]) >= 2

    # Verify Telegram formatters produce clean HTML without crashing
    tg_morning = format_morning_digest("2026-12-29", db_path=db_file, site_url="https://example.github.io/ganyan/")
    tg_prelock = format_prelock_alert("2026-12-29", tid, db_path=db_file, site_url="https://example.github.io/ganyan/")
    assert "SON 30 DK KİLİTLİ KUPON" in tg_prelock
    assert "Çıkan At" in tg_prelock
    assert "https://example.github.io/ganyan/" in tg_morning

    # Verify static mobile site JSON export
    static_out = tmp_path / "static_data"
    exp = export_static_site(out_dir=static_out, db_path=db_file, max_days=5)
    assert exp["exported_days"] == 5
    assert (static_out / "manifest.json").exists()
    assert (static_out / "analytics.json").exists()
    day_json = json.loads((static_out / "days" / "2026-12-29.json").read_text(encoding="utf-8"))
    assert len(day_json["locks"]) >= 2
    assert day_json["locks"][0]["phase"] == "PRELOCK_T30"

    # Verify cloud state pack & unpack round-trip
    bundle = tmp_path / "bundle.tar.gz"
    packed = pack_cloud_state(bundle, db_path=db_file, models_dir=models_dir, memory_dir=mem_dir)
    assert packed["size_kb"] > 10.0
    restore_root = tmp_path / "restored"
    unpacked = unpack_cloud_state(bundle, base_dir=restore_root)
    assert unpacked["restored"] is True
    assert (restore_root / "data" / "ganyan.sqlite").exists()
    assert (restore_root / "memory" / "lessons_learned.md").exists()

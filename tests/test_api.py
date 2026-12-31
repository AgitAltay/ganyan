"""FastAPI REST endpoint integration tests."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.engine.coupons import generate_coupons_for_date
from backend.engine.learning import settle_and_evaluate_date
from backend.engine.models import predict_dates, train_breed_model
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

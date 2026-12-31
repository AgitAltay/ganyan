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

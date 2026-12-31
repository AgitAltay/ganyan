"""Custom Stdio MCP server (`ganyan-mcp`) exposing TJK racing intelligence tools to Antigravity."""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

# Ensure project root is on sys.path when invoked directly by path
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from mcp.server.mcpserver import MCPServer

from backend.config import DEFAULT_COUPON_BUDGETS, DEFAULT_UNIT_COST_TL, normalize_track_sehir_id
from backend.db.analytics import query_historical_stats as _query_stats
from backend.db.repository import get_db_summary, get_track_id
from backend.db.schema import db_session, init_db
from backend.engine.coupon_audit import analyze_historical_coupons, write_coupon_retrospective_md
from backend.engine.coupons import generate_coupons_for_date
from backend.engine.learning import settle_and_evaluate_date
from backend.engine.models import predict_dates
from backend.scraper.backfill import sync_single_day
from backend.scraper.tjk_client import TjkRateLimitCooldownError

mcp = MCPServer(
    name="ganyan-mcp",
    instructions="TJK Yurt İçi At Yarışı Kantitatif Analiz, Kupon Optimizasyon ve Öz-Öğrenme MCP Sunucusu.",
)


@mcp.tool()
async def fetch_daily_program(race_date: str, track_name: str | None = None) -> str:
    """Belirtilen tarih (YYYY-MM-DD) için TJK yurt içi günlük yarış programını ve AGF verilerini çeker."""
    init_db()
    sid = normalize_track_sehir_id(track_name) if track_name else None
    try:
        res = await sync_single_day(date.fromisoformat(race_date), is_results=False, only_sehir_id=sid)
        return json.dumps({"status": "ok", **res}, ensure_ascii=False)
    except TjkRateLimitCooldownError as exc:
        return json.dumps(
            {"status": "cooldown", "message": str(exc), "cooldown_until": exc.cooldown_until},
            ensure_ascii=False,
        )


@mcp.tool()
async def fetch_race_results(race_date: str, track_name: str | None = None) -> str:
    """Belirtilen tarih (YYYY-MM-DD) için TJK yurt içi resmi yarış sonuçlarını ve tevzilerini çeker."""
    init_db()
    sid = normalize_track_sehir_id(track_name) if track_name else None
    try:
        res = await sync_single_day(date.fromisoformat(race_date), is_results=True, only_sehir_id=sid)
        return json.dumps({"status": "ok", **res}, ensure_ascii=False)
    except TjkRateLimitCooldownError as exc:
        return json.dumps(
            {"status": "cooldown", "message": str(exc), "cooldown_until": exc.cooldown_until},
            ensure_ascii=False,
        )


@mcp.tool()
def run_race_predictions(race_date: str, track_name: str | None = None) -> str:
    """İngiliz ve Arap şampiyon LightGBM + Benter modelleri ile Stern-Harville ikili tahminlerini çalıştırır."""
    init_db()
    tid = None
    if track_name:
        with db_session() as conn:
            tid = get_track_id(conn, name=track_name)
    res = predict_dates([race_date], only_track_id=tid)
    return json.dumps({"status": "ok", **res}, ensure_ascii=False)


@mcp.tool()
def generate_optimal_coupons(
    race_date: str,
    track_name: str | None = None,
    ekonomik_tl: float = DEFAULT_COUPON_BUDGETS["EKONOMIK"],
    dengeli_tl: float = DEFAULT_COUPON_BUDGETS["DENGELI"],
    genis_tl: float = DEFAULT_COUPON_BUDGETS["GENIS"],
    unit_cost_tl: float = DEFAULT_UNIT_COST_TL,
) -> str:
    """Bütçe kısıtlı Ekonomik / Dengeli / Geniş 6'lı Ganyan ve Value Tek/İkili kuponlarını üretip kaydeder."""
    init_db()
    tid = None
    if track_name:
        with db_session() as conn:
            tid = get_track_id(conn, name=track_name)
    coupons = generate_coupons_for_date(
        race_date,
        track_id=tid,
        budgets={"EKONOMIK": ekonomik_tl, "DENGELI": dengeli_tl, "GENIS": genis_tl},
        unit_cost_tl=unit_cost_tl,
    )
    return json.dumps({"status": "ok", "race_date": race_date, "coupons": coupons}, ensure_ascii=False)


@mcp.tool()
def evaluate_post_mortem(race_date: str) -> str:
    """Tamamlanan yarış gününün kuponlarını TJK resmi kurallarıyla sonuçlandırır, Brier/Log-Loss/ROI ve öz-öğrenme güncellemesi yapar."""
    init_db()
    reports = settle_and_evaluate_date(race_date, sync_memory=True)
    day_audit = analyze_historical_coupons(date_from=race_date, date_to=race_date)
    return json.dumps(
        {
            "status": "ok",
            "race_date": race_date,
            "reports": reports,
            "coupon_audit_summary": {
                "total_settled_coupons": day_audit["meta"]["total_settled_coupons"],
                "dominance_violations": day_audit["dominance_violations"]["count"],
                "subset_violation_cards": day_audit["dominance_violations"].get("subset_violation_cards", 0),
                "near_miss_5of6_count": len(day_audit.get("near_miss_5of6", [])),
                "tier_summary": day_audit["tier_summary"],
            },
        },
        ensure_ascii=False,
    )


@mcp.tool()
def audit_historical_coupons(
    tier: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    write_markdown: bool = False,
) -> str:
    """Sonuçlanmış geçmiş kuponlarda kademe ROI, 5/6 kırılma maliyeti, model sırası ve EKONOMIK⊆DENGELI⊆GENIS monotonluk denetimi yapar."""
    init_db()
    tier_filter: list[str] | str | None = None
    if tier:
        parts = [t.strip() for t in tier.split(",") if t.strip()]
        tier_filter = parts if len(parts) > 1 else (parts[0] if parts else None)
    audit = analyze_historical_coupons(
        tier_filter=tier_filter,
        date_from=date_from,
        date_to=date_to,
    )
    payload: dict[str, Any] = {"status": "ok", **audit}
    if write_markdown:
        md_path = write_coupon_retrospective_md(audit)
        payload["retrospective_md_path"] = str(md_path)
    return json.dumps(payload, ensure_ascii=False)


@mcp.tool()
def query_historical_stats(
    track_name: str | None = None,
    surface: str | None = None,
    breed: str | None = None,
    distance_min: int | None = None,
    distance_max: int | None = None,
    group_by: str = "start_gate",
) -> str:
    """DuckDB analitik motoruyla geçmiş yurt içi yarış verilerinde kulvar, pist, pedigri, jokey veya AGF istatistiği sorgular."""
    init_db()
    rows = _query_stats(
        group_by=group_by,
        track_name=track_name,
        surface=surface,
        breed=breed,
        distance_min=distance_min,
        distance_max=distance_max,
        min_starts=1,
    )
    summary = get_db_summary()
    return json.dumps(
        {"status": "ok", "group_by": group_by, "db_races_total": summary["races_total"], "rows": rows},
        ensure_ascii=False,
    )


if __name__ == "__main__":
    mcp.run(transport="stdio")

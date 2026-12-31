"""Live & recent hippodrome meteorology enrichment via free Open-Meteo API."""

from __future__ import annotations

import logging
import ssl
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx

from backend.config import DB_PATH
from backend.db.schema import db_session

logger = logging.getLogger(__name__)

# Exact coordinates (lat, lon) for all 10 official TJK domestic hippodromes
TRACK_COORDS: dict[int, tuple[float, float]] = {
    1: (36.985, 35.270),   # Adana Yeşiloba
    2: (38.384, 27.151),   # İzmir Şirinyer
    3: (40.985, 28.887),   # İstanbul Veliefendi
    4: (39.956, 32.748),   # Ankara 75. Yıl
    5: (40.252, 29.018),   # Bursa Osmangazi
    6: (38.601, 39.282),   # Elazığ
    7: (37.818, 40.211),   # Diyarbakır
    8: (37.135, 38.852),   # Şanlıurfa
    9: (40.742, 30.025),   # Kocaeli Kartepe
    10: (37.002, 30.603),  # Antalya Döşemealtı
}


def _ssl_ctx() -> ssl.SSLContext:
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        return ssl.create_default_context()


def _parse_hour(post_time: str | None) -> int:
    if not post_time:
        return 15
    try:
        return max(0, min(23, int(str(post_time).replace(".", ":").split(":")[0])))
    except Exception:
        return 15


def fetch_track_hourly_weather(
    sehir_id: int,
    race_date: str | date,
    *,
    timeout_sec: float = 10.0,
) -> dict[str, Any] | None:
    """Fetch hourly temperature, humidity, precipitation, and wind for a domestic track."""
    coords = TRACK_COORDS.get(int(sehir_id))
    if not coords:
        return None
    d_obj = race_date if isinstance(race_date, date) else date.fromisoformat(str(race_date))
    prev_d = d_obj - timedelta(days=1)
    today = date.today()
    lat, lon = coords

    if (today - d_obj).days <= 5:
        base_url = "https://api.open-meteo.com/v1/forecast"
        params = {
            "latitude": lat,
            "longitude": lon,
            "hourly": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m",
            "timezone": "Europe/Istanbul",
            "past_days": 2,
            "forecast_days": 2,
        }
    else:
        base_url = "https://archive-api.open-meteo.com/v1/archive"
        params = {
            "latitude": lat,
            "longitude": lon,
            "start_date": prev_d.isoformat(),
            "end_date": d_obj.isoformat(),
            "hourly": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m",
            "timezone": "Europe/Istanbul",
        }

    try:
        with httpx.Client(verify=_ssl_ctx(), timeout=timeout_sec) as client:
            resp = client.get(base_url, params=params)
            resp.raise_for_status()
            payload = resp.json()
    except Exception as exc:
        logger.debug("Open-Meteo weather fetch skipped for sehir_id=%s date=%s: %s", sehir_id, d_obj, exc)
        return None

    hourly = payload.get("hourly") or {}
    times: list[str] = hourly.get("time") or []
    temps = hourly.get("temperature_2m") or []
    hums = hourly.get("relative_humidity_2m") or []
    precs = hourly.get("precipitation") or []
    winds = hourly.get("wind_speed_10m") or []
    if not times:
        return None

    d_prefix = d_obj.isoformat()
    by_hour: dict[int, dict[str, float]] = {}
    for idx, t_str in enumerate(times):
        if t_str.startswith(d_prefix) and len(t_str) >= 13:
            hr = int(t_str[11:13])
            # Cumulative precipitation over preceding 24h ending at idx
            lo = max(0, idx - 23)
            rain_24h = sum(float(precs[j] or 0.0) for j in range(lo, idx + 1) if j < len(precs))
            by_hour[hr] = {
                "temperature_c": round(float(temps[idx]), 1) if idx < len(temps) and temps[idx] is not None else 18.0,
                "humidity_pct": round(float(hums[idx]), 1) if idx < len(hums) and hums[idx] is not None else 55.0,
                "precip_mm": round(float(precs[idx] or 0.0), 2) if idx < len(precs) else 0.0,
                "rain_24h_mm": round(rain_24h, 2),
                "wind_kmh": round(float(winds[idx] or 0.0), 1) if idx < len(winds) else 0.0,
            }
    return {"race_date": d_prefix, "sehir_id": sehir_id, "by_hour": by_hour}


def enrich_day_weather(
    race_date: str,
    *,
    db_path: Path | str | None = None,
    timeout_sec: float = 10.0,
) -> dict[str, Any]:
    """Update `temperature_c`, `humidity_pct`, and rain-derived wet `track_condition` on all races of `race_date`."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    with db_session(target_db) as conn:
        races = [
            dict(r)
            for r in conn.execute(
                """
                SELECT r.id, r.track_id, t.sehir_id, t.name AS track_name,
                       r.race_number, r.post_time, r.surface, r.track_condition
                FROM races r
                JOIN tracks t ON t.id = r.track_id
                WHERE r.race_date = ?
                """,
                (race_date,),
            ).fetchall()
        ]

    if not races:
        return {"race_date": race_date, "status": "no_races", "updated_races": 0, "tracks": {}}

    sehir_ids = sorted({int(r["sehir_id"]) for r in races})
    weather_by_sid: dict[int, dict[str, Any]] = {}
    for sid in sehir_ids:
        w = fetch_track_hourly_weather(sid, race_date, timeout_sec=timeout_sec)
        if w and w.get("by_hour"):
            weather_by_sid[sid] = w

    updated = 0
    track_summaries: dict[str, dict[str, Any]] = {}
    with db_session(target_db) as conn:
        for r in races:
            sid = int(r["sehir_id"])
            w = weather_by_sid.get(sid)
            if not w:
                continue
            hr = _parse_hour(r.get("post_time"))
            reading = w["by_hour"].get(hr) or next(iter(w["by_hour"].values()))
            cond = (r.get("track_condition") or "Normal").strip()
            rain24 = float(reading["rain_24h_mm"])
            surf = (r.get("surface") or "").strip()
            if cond == "Normal" and surf in ("Kum", "Çim"):
                if rain24 >= 10.0:
                    cond = "Ağır"
                elif rain24 >= 3.5:
                    cond = "Nemli"

            conn.execute(
                """
                UPDATE races
                SET temperature_c = ?, humidity_pct = ?, track_condition = ?
                WHERE id = ?
                """,
                (reading["temperature_c"], reading["humidity_pct"], cond, int(r["id"])),
            )
            updated += 1
            track_summaries[r["track_name"]] = {
                "temperature_c": reading["temperature_c"],
                "humidity_pct": reading["humidity_pct"],
                "rain_24h_mm": rain24,
                "wind_kmh": reading["wind_kmh"],
                "track_condition": cond,
            }

    return {
        "race_date": race_date,
        "status": "ok" if updated > 0 else "unavailable",
        "updated_races": updated,
        "tracks": track_summaries,
    }

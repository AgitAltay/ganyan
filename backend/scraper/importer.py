"""CSV and saved TJK HTML importers for offline/fallback data ingestion."""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

from backend.config import DB_PATH, DOMESTIC_TRACKS, normalize_track_sehir_id
from backend.db.analytics import refresh_analytics_parquet
from backend.db.repository import assign_altili_legs_for_day, get_track_id, upsert_race_card
from backend.db.schema import db_session
from backend.scraper.tjk_parser import (
    extract_origin,
    parse_age_sex_breed,
    parse_city_html,
    parse_time_to_seconds,
    parse_turkish_amount,
    parse_weight_kg,
)


def import_tjk_html(
    html_text: str,
    *,
    race_date: str | date,
    track_name: str,
    is_results: bool = False,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Parse and persist a saved TJK HTML file (program or results)."""
    sid = normalize_track_sehir_id(track_name)
    if sid is None:
        raise ValueError(f"Sadece yurt içi hipodromlar desteklenir: {track_name}")
    cards = parse_city_html(
        html_text,
        race_date=race_date,
        sehir_id=sid,
        track_name=DOMESTIC_TRACKS[sid]["name"],
        is_results=is_results,
        source="html_import",
    )
    if not cards:
        return {"imported_races": 0, "imported_entries": 0, "track": DOMESTIC_TRACKS[sid]["name"]}

    entries_cnt = 0
    with db_session(db_path or DB_PATH) as conn:
        for card in cards:
            upsert_race_card(conn, card, record_agf_snapshot=not is_results)
            entries_cnt += len(card["entries"])
        tid = get_track_id(conn, sehir_id=sid)
        if tid is not None:
            rd = race_date.isoformat() if isinstance(race_date, date) else str(race_date)
            assign_altili_legs_for_day(conn, rd, tid)

    refresh_analytics_parquet(db_path=db_path or DB_PATH)
    return {
        "imported_races": len(cards),
        "imported_entries": entries_cnt,
        "track": DOMESTIC_TRACKS[sid]["name"],
        "race_date": str(race_date),
    }


def _parse_date_flexible(val: str) -> str | None:
    s = (val or "").strip().lstrip("\ufeff")
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def import_race_csv(
    csv_text: str,
    *,
    default_date: str | None = None,
    default_track: str | None = None,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Import domestic race cards from CSV (TJK export or standard flat race schema)."""
    cleaned = csv_text.lstrip("\ufeff")
    sample = cleaned[:2000]
    delimiter = ";" if sample.count(";") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(cleaned), delimiter=delimiter)

    grouped: dict[tuple[str, int, int], dict[str, Any]] = {}
    skipped_foreign = 0

    for row in reader:
        norm = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        horse_no_raw = norm.get("program_no") or norm.get("horse_no") or norm.get("no") or norm.get("at_no") or ""
        if not horse_no_raw.isdigit():
            continue
        program_no = int(horse_no_raw)

        venue = norm.get("track_name") or norm.get("venue") or norm.get("hipodrom") or norm.get("sehir") or default_track or ""
        sid = normalize_track_sehir_id(venue)
        if sid is None:
            skipped_foreign += 1
            continue

        rdate = _parse_date_flexible(norm.get("race_date") or norm.get("file_date") or norm.get("tarih") or (default_date or ""))
        if not rdate:
            continue

        race_no_raw = norm.get("race_number") or norm.get("race_no") or norm.get("kosu") or "1"
        m_rno = re.search(r"\d+", race_no_raw)
        race_no = int(m_rno.group(0)) if m_rno else 1

        dist_raw = norm.get("distance_m") or norm.get("distance") or norm.get("mesafe") or "1400"
        m_dist = re.search(r"\d{3,4}", dist_raw)
        distance_m = int(m_dist.group(0)) if m_dist else 1400

        surface_raw = norm.get("surface") or norm.get("distance_track") or norm.get("pist") or "Kum"
        if "sentetik" in surface_raw.lower():
            surface = "Sentetik"
        elif "çim" in surface_raw.lower() or "cim" in surface_raw.lower():
            surface = "Çim"
        else:
            surface = "Kum"

        breed_raw = norm.get("breed") or norm.get("horse_type") or norm.get("irk") or "INGILIZ"
        breed = "ARAP" if "arap" in breed_raw.lower() or "arab" in breed_raw.lower() else "INGILIZ"

        key = (rdate, sid, race_no)
        if key not in grouped:
            grouped[key] = {
                "race_date": rdate,
                "sehir_id": sid,
                "track_name": DOMESTIC_TRACKS[sid]["name"],
                "race_number": race_no,
                "breed": breed,
                "race_type": norm.get("race_type") or "Şartlı",
                "distance_m": distance_m,
                "surface": surface,
                "track_condition": norm.get("track_condition") or "Normal",
                "source": "csv_import",
                "entries": [],
                "payouts": [],
            }

        raw_name = norm.get("horse_name") or norm.get("at_adi") or ""
        # Strip trailing equipment tokens like "SK", "KG", "DB", "SKG", "K", "GKR"
        equip_tokens = []
        name_parts = raw_name.split()
        while len(name_parts) > 1 and name_parts[-1] in {"KG", "DB", "SK", "SKG", "GKR", "K", "ÖG", "BB", "YP"}:
            equip_tokens.insert(0, name_parts.pop())
        clean_name = " ".join(name_parts)
        equipment = norm.get("equipment") or (" ".join(equip_tokens) if equip_tokens else None)

        age_years, sex, _ = parse_age_sex_breed(norm.get("age") or "", breed)
        sire, dam, dam_sire = extract_origin(norm.get("origin") or norm.get("sire") or "")
        finish_raw = norm.get("finish_position") or norm.get("sonuc") or ""
        finish_pos = int(finish_raw) if finish_raw.isdigit() else None

        grouped[key]["entries"].append(
            {
                "program_no": program_no,
                "start_gate": int(norm["start_gate"]) if (norm.get("start_gate") or "").isdigit() else program_no,
                "horse_name": clean_name or raw_name,
                "age_years": age_years,
                "sex": sex,
                "sire": sire,
                "dam": dam,
                "dam_sire": dam_sire,
                "weight_kg": parse_weight_kg(norm.get("weight_kg") or norm.get("weight")),
                "jockey_name": norm.get("jockey_name") or norm.get("jockey") or None,
                "is_apprentice": " AP" in (norm.get("jockey") or "").upper(),
                "trainer_name": norm.get("trainer_name") or norm.get("owner_trainer") or None,
                "hp": parse_turkish_amount(norm.get("hp")),
                "kgs": int(norm["kgs"]) if (norm.get("kgs") or "").isdigit() else None,
                "s20": int(norm["s20"]) if (norm.get("s20") or "").isdigit() else None,
                "equipment": equipment,
                "agf_pct_1": parse_turkish_amount(norm.get("agf_pct_1") or norm.get("agf")),
                "closing_ganyan": parse_turkish_amount(norm.get("closing_ganyan") or norm.get("ganyan")),
                "finish_position": finish_pos,
                "finish_time_sec": parse_time_to_seconds(norm.get("finish_time_str") or norm.get("derece")),
                "scratched": norm.get("scratched", "").lower() in ("1", "true", "yes", "koşmaz"),
            }
        )

    imported_entries = 0
    touched_days: set[tuple[str, int]] = set()
    with db_session(db_path or DB_PATH) as conn:
        for card in grouped.values():
            upsert_race_card(conn, card)
            imported_entries += len(card["entries"])
            tid = get_track_id(conn, sehir_id=card["sehir_id"])
            if tid is not None:
                touched_days.add((card["race_date"], tid))
        for rd, tid in touched_days:
            assign_altili_legs_for_day(conn, rd, tid)

    if grouped:
        refresh_analytics_parquet(db_path=db_path or DB_PATH)

    return {
        "imported_races": len(grouped),
        "imported_entries": imported_entries,
        "skipped_foreign_rows": skipped_foreign,
    }

"""Dynamic T-30 Minute Pre-Race Delta Analysis & Altılı Ganyan Coupon Locking Engine.

Monitors each domestic hippodrome's 6'lı Ganyan 1st-leg post time (`Europe/Istanbul`),
triggers ~30 minutes before lock, compares morning baseline snapshots against latest
scratched horses (Koşmaz), jockey swaps, equipment changes, wet/heavy track shifts,
and Smart Money AGF / probable odds movements, re-runs probabilities & locks final coupons.
"""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np

from backend.config import DB_PATH, DEFAULT_COUPON_BUDGETS, DEFAULT_UNIT_COST_TL
from backend.db.repository import utcnow_iso
from backend.db.schema import db_session, init_db
from backend.engine.coupons import generate_coupons_for_date
from backend.engine.deep_research import run_deep_web_research
from backend.engine.models import predict_dates
from backend.engine.quality_gate import validate_card_integrity
from backend.hybrid_sync import is_protected_by_local_agent, record_ledger
from backend.notifier.telegram import format_prelock_alert, is_telegram_configured, send_telegram_message
from backend.scraper.backfill import sync_single_day
from backend.scraper.tjk_client import TjkRateLimitCooldownError

ISTANBUL_TZ = timezone(timedelta(hours=3))


def istanbul_now() -> datetime:
    return datetime.now(ISTANBUL_TZ)


def get_track_altili_windows(conn, race_date: str) -> list[dict[str, Any]]:
    """Compute each domestic track's 6'lı Ganyan start time windows for `race_date`."""
    rows = conn.execute(
        """
        SELECT r.id, r.track_id, t.sehir_id, t.name AS track_name,
               r.race_number, r.post_time, r.status
        FROM races r
        JOIN tracks t ON t.id = r.track_id
        WHERE r.race_date = ?
        ORDER BY r.track_id ASC, r.race_number ASC
        """,
        (race_date,),
    ).fetchall()

    by_track: dict[int, list[dict[str, Any]]] = {}
    for r in rows:
        by_track.setdefault(int(r["track_id"]), []).append(dict(r))

    windows: list[dict[str, Any]] = []
    for tid, races in by_track.items():
        n = len(races)
        if n < 6:
            continue
        # Primary Altılı (last 6 races)
        primary_no = 2 if n >= 9 else 1
        primary_slice = races[-6:]
        windows.append(
            {
                "race_date": race_date,
                "track_id": tid,
                "sehir_id": primary_slice[0]["sehir_id"],
                "track_name": primary_slice[0]["track_name"],
                "altili_no": primary_no,
                "first_leg_race_no": int(primary_slice[0]["race_number"]),
                "first_leg_post_time": primary_slice[0]["post_time"] or "14:30",
                "leg_race_ids": [int(x["id"]) for x in primary_slice],
            }
        )
        # If 9+ races, also include 1st Altılı (races 1..6)
        if n >= 9:
            first_slice = races[:6]
            windows.append(
                {
                    "race_date": race_date,
                    "track_id": tid,
                    "sehir_id": first_slice[0]["sehir_id"],
                    "track_name": first_slice[0]["track_name"],
                    "altili_no": 1,
                    "first_leg_race_no": int(first_slice[0]["race_number"]),
                    "first_leg_post_time": first_slice[0]["post_time"] or "13:30",
                    "leg_race_ids": [int(x["id"]) for x in first_slice],
                }
            )
    return windows


def _parse_post_dt(race_date: str, hhmm: str) -> datetime | None:
    try:
        d = date.fromisoformat(race_date)
        parts = hhmm.strip().replace(".", ":").split(":")
        return datetime(d.year, d.month, d.day, int(parts[0]), int(parts[1]), tzinfo=ISTANBUL_TZ)
    except Exception:
        return None


def find_due_altili_windows(
    race_date: str,
    *,
    now_ist: datetime | None = None,
    min_lead_min: int = 12,
    max_lead_min: int = 55,
    force_all: bool = False,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Return Altılı windows due for T-30m pre-lock analysis & locking."""
    now_dt = now_ist or istanbul_now()
    due: list[dict[str, Any]] = []
    with db_session(db_path or DB_PATH) as conn:
        windows = get_track_altili_windows(conn, race_date)
        for w in windows:
            existing = conn.execute(
                "SELECT phase FROM altili_locks WHERE race_date = ? AND track_id = ? AND altili_no = ?",
                (race_date, w["track_id"], w["altili_no"]),
            ).fetchone()
            already_locked = bool(existing and existing["phase"] == "PRELOCK_T30")
            post_dt = _parse_post_dt(race_date, w["first_leg_post_time"])
            mins_left = ((post_dt - now_dt).total_seconds() / 60.0) if post_dt else 30.0
            w["minutes_until_start"] = round(mins_left, 1)
            w["already_locked"] = already_locked

            if force_all:
                due.append(w)
            elif (not already_locked) and (min_lead_min <= mins_left <= max_lead_min):
                due.append(w)
    return due


def record_morning_draft_locks(race_date: str, *, db_path: Path | str | None = None) -> int:
    """Register initial MORNING_DRAFT entries in altili_locks after the 10:30 run."""
    now = utcnow_iso()
    count = 0
    with db_session(db_path or DB_PATH) as conn:
        windows = get_track_altili_windows(conn, race_date)
        for w in windows:
            conn.execute(
                """
                INSERT INTO altili_locks (
                    race_date, track_id, altili_no, first_leg_race_no, first_leg_post_time,
                    phase, locked_at, changes_count, deltas_json, delta_summary_md
                )
                VALUES (?, ?, ?, ?, ?, 'MORNING_DRAFT', ?, 0, '[]', ?)
                ON CONFLICT(race_date, track_id, altili_no) DO NOTHING
                """,
                (
                    race_date,
                    w["track_id"],
                    w["altili_no"],
                    w["first_leg_race_no"],
                    w["first_leg_post_time"],
                    now,
                    f"Sabah ön bülteni oluşturuldu. 6'lı Ganyan 1. Ayak başlangıcı: {w['first_leg_post_time']} (T-30 dk son dakika kilidi bekleniyor).",
                ),
            )
            count += 1
    return count


def detect_track_deltas(
    conn,
    race_date: str,
    track_id: int,
) -> tuple[list[dict[str, Any]], dict[int, float]]:
    """Compare earliest morning snapshot vs latest runner state for all 5 T-30m late variables."""
    rows = conn.execute(
        """
        SELECT
            r.id AS race_id, r.race_number, r.surface, r.track_condition, r.distance_m,
            re.id AS entry_id, re.program_no, re.jockey_name, re.equipment,
            re.agf_pct_1, re.probable_odds, re.scratched,
            h.name AS horse_name,
            p.running_style
        FROM race_entries re
        JOIN races r ON r.id = re.race_id
        JOIN horses h ON h.id = re.horse_id
        LEFT JOIN predictions p ON p.race_entry_id = re.id AND p.id = (
            SELECT p2.id FROM predictions p2 WHERE p2.race_entry_id = re.id ORDER BY p2.id DESC LIMIT 1
        )
        WHERE r.race_date = ? AND r.track_id = ?
        ORDER BY r.race_number ASC, re.program_no ASC
        """,
        (race_date, track_id),
    ).fetchall()

    deltas: list[dict[str, Any]] = []
    smart_money_adjs: dict[int, float] = {}
    wet_races_flagged: set[int] = set()

    for r in rows:
        eid = int(r["entry_id"])
        rno = int(r["race_number"])
        pno = int(r["program_no"])
        hname = r["horse_name"]

        # Check wet / heavy track condition once per race
        cond = (r["track_condition"] or "Normal").strip()
        if rno not in wet_races_flagged and any(k in cond.casefold() for k in ("ağır", "yumuşak", "ıslak", "sulu")):
            wet_races_flagged.add(rno)
            deltas.append(
                {
                    "type": "PIST_AGIRLASMASI",
                    "label": "Pist / Hava Uyarısı",
                    "race_number": rno,
                    "severity": "high",
                    "detail": f"{rno}. Koşu ({r['distance_m']}m {r['surface']}): Pist durumu '{cond}' — ağır pist pedigrisi ağırlıklandırıldı.",
                }
            )

        # Fetch earliest morning snapshot for this entry
        snap = conn.execute(
            "SELECT * FROM agf_snapshots WHERE race_entry_id = ? ORDER BY taken_at ASC, id ASC LIMIT 1",
            (eid,),
        ).fetchone()
        if snap is None:
            continue

        # 1. Scratched runner (Koşmaz)
        if int(snap["scratched"] or 0) == 0 and int(r["scratched"] or 0) == 1:
            style_note = " (KAÇAK at çıktı — tempo senaryosu değişti!)" if r["running_style"] == "KACAK" else ""
            agf_note = f" (Sabah AGF %{snap['agf_pct']:.1f})" if snap["agf_pct"] is not None else ""
            deltas.append(
                {
                    "type": "KOSMAZ_CIKAN_AT",
                    "label": "Çıkan At (Koşmaz)",
                    "race_number": rno,
                    "program_no": pno,
                    "severity": "high",
                    "detail": f"{rno}. Koşu #{pno} {hname} koşudan çıktı{agf_note}{style_note}",
                }
            )
            continue

        # 2. Late Jockey Change
        old_j = (snap["jockey_name"] or "").strip()
        new_j = (r["jockey_name"] or "").strip()
        if old_j and new_j and old_j != new_j:
            deltas.append(
                {
                    "type": "JOKEY_DEGISIKLIGI",
                    "label": "Jokey Değişikliği",
                    "race_number": rno,
                    "program_no": pno,
                    "severity": "medium",
                    "detail": f"{rno}. Koşu #{pno} {hname}: {old_j} → {new_j}",
                }
            )

        # 3. Late Equipment Change
        old_eq = (snap["equipment"] or "").strip()
        new_eq = (r["equipment"] or "").strip()
        if old_eq != new_eq and (old_eq or new_eq):
            deltas.append(
                {
                    "type": "TAKI_DEGISIKLIGI",
                    "label": "Takı Değişikliği",
                    "race_number": rno,
                    "program_no": pno,
                    "severity": "low",
                    "detail": f"{rno}. Koşu #{pno} {hname}: '{old_eq or 'Yok'}' → '{new_eq or 'Yok'}'",
                }
            )

        # 4. Smart Money AGF / Probable Odds Drift
        old_agf = float(snap["agf_pct"]) if snap["agf_pct"] is not None else None
        new_agf = float(r["agf_pct_1"]) if r["agf_pct_1"] is not None else None
        old_odds = float(snap["probable_odds"]) if snap["probable_odds"] is not None else None
        new_odds = float(r["probable_odds"]) if r["probable_odds"] is not None else None

        agf_diff = (new_agf - old_agf) if (old_agf is not None and new_agf is not None) else 0.0
        rel_jump = (new_agf / max(0.5, old_agf)) if (old_agf is not None and new_agf is not None) else 1.0
        odds_drop_pct = ((old_odds - new_odds) / max(0.5, old_odds)) if (old_odds and new_odds) else 0.0

        if (agf_diff >= 3.5) or (old_agf is not None and old_agf >= 3.0 and rel_jump >= 1.30 and (new_agf or 0) >= 6.0) or (odds_drop_pct >= 0.28):
            boost = float(np.clip(0.08 + max(0.0, agf_diff) * 0.012, 0.08, 0.16))
            smart_money_adjs[eid] = round(boost, 4)
            odds_part = f" | Ganyan {old_odds:.2f}→{new_odds:.2f}" if (old_odds and new_odds) else ""
            deltas.append(
                {
                    "type": "AKILLI_PARA_AGF",
                    "label": "Akıllı Para / AGF Yüklenmesi",
                    "race_number": rno,
                    "program_no": pno,
                    "severity": "high",
                    "detail": f"{rno}. Koşu #{pno} {hname}: AGF %{old_agf:.1f} → %{new_agf:.1f} ({agf_diff:+.1f}p){odds_part}",
                }
            )
        elif old_agf is not None and old_agf >= 18.0 and agf_diff <= -4.5:
            smart_money_adjs[eid] = -0.08
            deltas.append(
                {
                    "type": "FAVORI_SOGUMASI",
                    "label": "Favoride Piyasa Soğuması",
                    "race_number": rno,
                    "program_no": pno,
                    "severity": "medium",
                    "detail": f"{rno}. Koşu #{pno} {hname}: Sabah AGF %{old_agf:.1f} → %{new_agf:.1f} ({agf_diff:+.1f}p düşüş)",
                }
            )

    return deltas, smart_money_adjs


def run_prelock_refresh(
    race_date: str | None = None,
    *,
    force_all: bool = False,
    sync_live: bool = True,
    send_telegram: bool = True,
    actor: str = "LOCAL_ENGINE",
    budgets: dict[str, float] | None = None,
    unit_cost_tl: float = DEFAULT_UNIT_COST_TL,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Check due T-30m Altılı windows, refresh late variables, re-predict, lock coupons, and alert Telegram."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    init_db(target_db)
    eff_date = race_date or istanbul_now().date().isoformat()

    due_windows = find_due_altili_windows(eff_date, force_all=force_all, db_path=target_db)
    if not due_windows:
        return {"race_date": eff_date, "triggered": False, "locks": []}

    now = utcnow_iso()
    locked_results: list[dict[str, Any]] = []
    synced_tracks: set[int] = set()

    for w in due_windows:
        tid = int(w["track_id"])
        sid = int(w["sehir_id"])
        altili_no = int(w["altili_no"])
        ledger_key = f"PRELOCK_T30_T{tid}_A{altili_no}"
        if (not force_all) and is_protected_by_local_agent(eff_date, ledger_key, incoming_actor=actor, db_path=target_db):
            continue
        sync_status = "skipped"

        if sync_live and tid not in synced_tracks:
            try:
                asyncio.run(
                    sync_single_day(
                        date.fromisoformat(eff_date),
                        is_results=False,
                        only_sehir_id=sid,
                        force_refresh=True,
                        db_path=target_db,
                    )
                )
                sync_status = "live_ok"
            except TjkRateLimitCooldownError as exc:
                sync_status = f"cooldown:{exc.cooldown_until}"
            except Exception as exc:
                sync_status = f"error:{exc}"
            synced_tracks.add(tid)

        with db_session(target_db) as conn:
            deltas, smart_adjs = detect_track_deltas(conn, eff_date, tid)

        # Merge multi-source public web Deep Research consensus with T-30m smart-money drift
        try:
            dr_res = run_deep_web_research(
                eff_date, track_id=tid, db_path=target_db, persist_reports=True, actor=actor
            )
            web_adjs = dr_res.get("entry_log_odds") or {}
        except Exception:
            web_adjs = {}

        merged_adjs: dict[int, float] = dict(smart_adjs)
        for eid, adj in web_adjs.items():
            merged_adjs[eid] = round(float(np.clip(merged_adjs.get(eid, 0.0) + float(adj), -0.20, 0.20)), 4)

        # Re-run probabilities incorporating scratched runners, jockey/track updates, smart-money drift, and web consensus
        predict_dates([eff_date], db_path=target_db, only_track_id=tid, extra_entry_log_odds=merged_adjs)
        generate_coupons_for_date(
            eff_date,
            track_id=tid,
            budgets=budgets or DEFAULT_COUPON_BUDGETS,
            unit_cost_tl=unit_cost_tl,
            lock_phase="PRELOCK_T30",
            db_path=target_db,
        )
        quality = validate_card_integrity(eff_date, track_id=tid, db_path=target_db)

        if deltas:
            md_lines = [
                f"### {w['track_name']} — Son 30 Dk Kilitli Değişim Raporu (Başlangıç: {w['first_leg_post_time']})",
                *[f"- **{d['label']}**: {d['detail']}" for d in deltas],
            ]
        else:
            md_lines = [
                f"### {w['track_name']} — Son 30 Dk Kilit Raporu (Başlangıç: {w['first_leg_post_time']})",
                "- Sabaha göre kritik çıkan at, jokey veya pist sapması görülmedi; güncel AGF ile kupon kilitlendi.",
            ]
        summary_md = "\n".join(md_lines)

        with db_session(target_db) as conn:
            conn.execute(
                """
                INSERT INTO altili_locks (
                    race_date, track_id, altili_no, first_leg_race_no, first_leg_post_time,
                    phase, locked_at, changes_count, deltas_json, delta_summary_md, notified_telegram
                )
                VALUES (?, ?, ?, ?, ?, 'PRELOCK_T30', ?, ?, ?, ?, 0)
                ON CONFLICT(race_date, track_id, altili_no) DO UPDATE SET
                    phase = 'PRELOCK_T30',
                    locked_at = excluded.locked_at,
                    changes_count = excluded.changes_count,
                    deltas_json = excluded.deltas_json,
                    delta_summary_md = excluded.delta_summary_md
                """,
                (
                    eff_date,
                    tid,
                    altili_no,
                    int(w["first_leg_race_no"]),
                    w["first_leg_post_time"],
                    now,
                    len(deltas),
                    json.dumps(deltas, ensure_ascii=False),
                    summary_md,
                ),
            )

        tg_res = {"sent": False, "reason": "disabled"}
        if send_telegram and is_telegram_configured():
            msg = format_prelock_alert(eff_date, tid, altili_no=altili_no, db_path=target_db)
            tg_res = send_telegram_message(msg)
            if tg_res.get("sent"):
                with db_session(target_db) as conn:
                    conn.execute(
                        "UPDATE altili_locks SET notified_telegram = 1 WHERE race_date = ? AND track_id = ? AND altili_no = ?",
                        (eff_date, tid, altili_no),
                    )

        record_ledger(
            eff_date,
            ledger_key,
            actor=actor,
            notes=f"{w['track_name']} {altili_no}. 6'lı T-30m kilitlendi ({len(deltas)} değişim).",
            db_path=target_db,
        )

        locked_results.append(
            {
                "track_id": tid,
                "track_name": w["track_name"],
                "altili_no": altili_no,
                "first_leg_post_time": w["first_leg_post_time"],
                "sync_status": sync_status,
                "changes_count": len(deltas),
                "deltas": deltas,
                "quality_gate": quality,
                "telegram": tg_res,
            }
        )

    return {"race_date": eff_date, "triggered": True, "locks": locked_results}

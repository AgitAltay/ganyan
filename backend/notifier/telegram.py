"""Lightweight HTML-safe Telegram Bot notifier for morning, T-30m pre-lock, and evening alerts."""

from __future__ import annotations

import html
import json
import os
from pathlib import Path
from typing import Any

import httpx

from backend.config import BASE_DIR, DB_PATH
from backend.db.schema import db_session
from backend.engine.quality_gate import validate_card_integrity


def _load_dotenv_if_present() -> None:
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def get_telegram_config() -> tuple[str | None, str | None, str | None]:
    _load_dotenv_if_present()
    token = os.environ.get("TELEGRAM_BOT_TOKEN") or None
    chat_id = os.environ.get("TELEGRAM_CHAT_ID") or None
    site_url = os.environ.get("PUBLIC_SITE_URL") or None
    return token, chat_id, site_url


def is_telegram_configured() -> bool:
    token, chat_id, _ = get_telegram_config()
    return bool(token and chat_id)


def _split_chunks(text: str, max_len: int = 3800) -> list[str]:
    if len(text) <= max_len:
        return [text]
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for line in text.splitlines(keepends=True):
        if cur_len + len(line) > max_len and cur:
            chunks.append("".join(cur))
            cur = []
            cur_len = 0
        cur.append(line)
        cur_len += len(line)
    if cur:
        chunks.append("".join(cur))
    return chunks


def send_telegram_message(
    text: str,
    *,
    token: str | None = None,
    chat_id: str | None = None,
) -> dict[str, Any]:
    """Send HTML-formatted message to Telegram Bot API, splitting safely if long."""
    env_token, env_chat, _ = get_telegram_config()
    tk = token or env_token
    cid = chat_id or env_chat
    if not tk or not cid:
        return {
            "sent": False,
            "reason": "TELEGRAM_BOT_TOKEN veya TELEGRAM_CHAT_ID tanımlı değil (CLOUD_SETUP.md rehberine bakın).",
        }

    url = f"https://api.telegram.org/bot{tk}/sendMessage"
    message_ids: list[int] = []
    with httpx.Client(timeout=15.0) as client:
        for chunk in _split_chunks(text):
            resp = client.post(
                url,
                json={
                    "chat_id": cid,
                    "text": chunk,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
            )
            resp.raise_for_status()
            body = resp.json()
            if body.get("ok") and body.get("result", {}).get("message_id"):
                message_ids.append(int(body["result"]["message_id"]))
    return {"sent": True, "chunks": len(message_ids), "message_ids": message_ids}


def _esc(val: Any) -> str:
    return html.escape(str(val or ""))


def format_morning_digest(
    race_date: str,
    *,
    db_path: Path | str | None = None,
    site_url: str | None = None,
) -> str:
    _, _, env_url = get_telegram_config()
    url = site_url or env_url
    lines = [
        f"☀️ <b>GANYAN SABAH ÖN BÜLTENİ — {_esc(race_date)}</b>",
        "<i>(Not: Bu sabah taslağıdır; her hipodromun 6'lı Ganyan başlangıcına 30 dk kala son dakika kilitli kupon ayrıca gönderilecektir.)</i>",
        "",
    ]
    with db_session(db_path or DB_PATH) as conn:
        tracks = conn.execute(
            """
            SELECT DISTINCT t.id AS track_id, t.name AS track_name,
                   MIN(r.post_time) AS first_post, COUNT(*) AS races_cnt
            FROM races r
            JOIN tracks t ON t.id = r.track_id
            WHERE r.race_date = ?
            GROUP BY t.id
            ORDER BY t.sehir_id
            """,
            (race_date,),
        ).fetchall()
        for tr in tracks:
            tid = int(tr["track_id"])
            lines.append(f"🏇 <b>{_esc(tr['track_name'])}</b> ({tr['races_cnt']} koşu · İlk start {_esc(tr['first_post'] or '-')})")
            # Show top 2 Value Tek or top Dengeli Banko
            tek_row = conn.execute(
                "SELECT legs_json FROM coupons WHERE race_date = ? AND track_id = ? AND tier = 'VALUE_TEK' ORDER BY id DESC LIMIT 1",
                (race_date, tid),
            ).fetchone()
            if tek_row:
                picks = json.loads(tek_row["legs_json"])[:2]
                for p in picks:
                    lines.append(
                        f"  • {p['race_number']}.K: <b>#{p['program_no']} {_esc(p['horse_name'])}</b> "
                        f"(Model %{p['p_combined']*100:.1f} · Edge {p['edge_pct']:+.0f}%)"
                    )
            lines.append("")

    try:
        qg = validate_card_integrity(race_date, db_path=db_path or DB_PATH)
        cov = qg.get("coverage") or {}
        gate_icon = "✅" if qg.get("passed") else "⚠️"
        lines.append(
            f"{gate_icon} <b>Veri Kalite Kapısı:</b> Gerçek Kariyer At %{cov.get('horse_history_match_pct', 0):.0f} · "
            f"Jokey %{cov.get('jockey_history_match_pct', 0):.0f} · "
            f"Hava: {'Var' if qg.get('checks', {}).get('weather_enriched') else 'Yok'} · "
            f"Web Analiz: {'Var' if qg.get('checks', {}).get('deep_research_present') else 'Yok'}"
        )
    except Exception:
        pass

    if url:
        lines.append(f"📱 Mobil Analiz & Kupon Paneli: {_esc(url)}")
    return "\n".join(lines).strip()


def format_prelock_alert(
    race_date: str,
    track_id: int,
    altili_no: int = 1,
    *,
    db_path: Path | str | None = None,
    site_url: str | None = None,
) -> str:
    """Format the critical T-30m pre-lock alert with last-minute deltas and locked 3-tier coupons."""
    _, _, env_url = get_telegram_config()
    url = site_url or env_url

    with db_session(db_path or DB_PATH) as conn:
        tr = conn.execute("SELECT name FROM tracks WHERE id = ?", (track_id,)).fetchone()
        track_name = tr["name"] if tr else f"Hipodrom #{track_id}"
        lock = conn.execute(
            "SELECT * FROM altili_locks WHERE race_date = ? AND track_id = ? AND altili_no = ?",
            (race_date, track_id, altili_no),
        ).fetchone()
        coupons = conn.execute(
            """
            SELECT * FROM coupons
            WHERE race_date = ? AND track_id = ?
            ORDER BY CASE tier WHEN 'EKONOMIK' THEN 1 WHEN 'DENGELI' THEN 2 WHEN 'GENIS' THEN 3 WHEN 'VALUE_TEK' THEN 4 ELSE 5 END
            """,
            (race_date, track_id),
        ).fetchall()

    post_t = lock["first_leg_post_time"] if lock else "-"
    deltas = json.loads(lock["deltas_json"]) if (lock and lock["deltas_json"]) else []

    lines = [
        f"🔒 <b>SON 30 DK KİLİTLİ KUPON — {_esc(track_name.upper())} ({_esc(race_date)})</b>",
        f"⏰ 6'lı Ganyan 1. Ayak Başlangıç: <b>{_esc(post_t)}</b>",
        "",
    ]

    if deltas:
        lines.append(f"⚡ <b>Sabaha Göre Son 30 Dk Değişimleri ({len(deltas)}):</b>")
        for d in deltas[:8]:
            lines.append(f"  • <b>{_esc(d.get('label', d.get('type')))}</b>: {_esc(d.get('detail'))}")
    else:
        lines.append("✅ Sabaha göre kritik çıkan at / jokey / pist sapması yok; son AGF ile kilitlendi.")
    lines.append("")

    for c in coupons:
        tier = c["tier"]
        legs = json.loads(c["legs_json"])
        if tier in ("EKONOMIK", "DENGELI", "GENIS"):
            lines.append(
                f"🎫 <b>{_esc(tier)} 6'LI</b> — <code>{c['total_cost_tl']:.2f} TL</code> "
                f"({c['total_combinations']} komb · Tutma %{c['hit_probability']*100:.2f})"
            )
            for lg in legs:
                nos_str = ",".join(str(x) for x in lg["program_nos"])
                tag = " ⭐BANKO" if len(lg["program_nos"]) == 1 else ""
                lines.append(f"  {lg['leg']}.Ayak ({lg['race_number']}.K): <code>{nos_str}</code>{tag}")
            lines.append("")
        elif tier == "VALUE_TEK" and legs:
            top = ", ".join(f"{p['race_number']}.K #{p['program_no']} {_esc(p['horse_name'])}" for p in legs[:2])
            lines.append(f"🎯 <b>Value Tekli:</b> {top}")
        elif tier == "VALUE_IKILI" and legs:
            top = ", ".join(f"{p['race_number']}.K ({_esc(p['combo'])})" for p in legs[:2])
            lines.append(f"💎 <b>Value İkili:</b> {top}")

    try:
        qg = validate_card_integrity(race_date, track_id=track_id, db_path=db_path or DB_PATH)
        cov = qg.get("coverage") or {}
        gate_icon = "✅" if qg.get("passed") else "⚠️"
        lines.append(
            f"{gate_icon} <b>Veri & Deep Research Kapısı:</b> Gerçek Geçmiş At %{cov.get('horse_history_match_pct', 0):.0f} · "
            f"Jokey %{cov.get('jockey_history_match_pct', 0):.0f} · "
            f"Hava: {'Aktif' if qg.get('checks', {}).get('weather_enriched') else 'Yok'} · "
            f"Web Analiz: {'Aktif' if qg.get('checks', {}).get('deep_research_present') else 'Yok'}"
        )
    except Exception:
        pass

    if url:
        lines.append("")
        lines.append(f"📱 Detaylı Analiz & Bütçe Ayarı: {_esc(url)}")
    return "\n".join(lines).strip()


def format_evening_digest(
    race_date: str,
    *,
    db_path: Path | str | None = None,
    site_url: str | None = None,
) -> str:
    _, _, env_url = get_telegram_config()
    url = site_url or env_url
    lines = [f"📊 <b>GANYAN GECE KARNE & ÖZ-ÖĞRENME — {_esc(race_date)}</b>", ""]
    with db_session(db_path or DB_PATH) as conn:
        pms = conn.execute(
            """
            SELECT pm.*, t.name AS track_name
            FROM post_mortems pm
            JOIN tracks t ON t.id = pm.track_id
            WHERE pm.race_date = ?
            ORDER BY t.sehir_id
            """,
            (race_date,),
        ).fetchall()
        for pm in pms:
            lines.append(
                f"🏇 <b>{_esc(pm['track_name'])}</b>: Top-1 %{(pm['top1_hit_rate'] or 0)*100:.1f} · "
                f"Banko {pm['banko_hits']}/{pm['banko_total']} · Brier {pm['brier_score']} · "
                f"<b>ROI {pm['roi_pct']:+.1f}%</b>"
            )
    if url:
        lines.append("")
        lines.append(f"📱 Tam Post-Mortem Raporu: {_esc(url)}")
    return "\n".join(lines).strip()

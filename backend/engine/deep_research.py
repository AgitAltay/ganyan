"""Multi-source public web Deep Research intelligence engine for Turkish horse racing.

Queries open public news/search RSS feeds (Google News TR RSS & Bing News RSS),
inspects clean HTTP-200 public racing preview snippets (never bypassing CAPTCHAs or
anti-bot gates), matches declared active runners by Turkish-normalized names to extract
external consensus (mentions, banko calls, workout/galop praise, caution notes), computes
a bounded `[-0.14, +0.14]` Stage-2 log-odds signal, and persists a cited Turkish Markdown
Deep Research report in `agent_reports`.
"""

from __future__ import annotations

import html
import logging
import re
import ssl
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import httpx
import numpy as np
from bs4 import BeautifulSoup

from backend.config import DB_PATH
from backend.db.schema import db_session
from backend.engine.agent_research import build_track_research_dossier, save_agent_report
from backend.scraper.tjk_cdn_csv import normalize_horse_key

logger = logging.getLogger(__name__)

_TR_MONTHS = {
    1: "Ocak",
    2: "Şubat",
    3: "Mart",
    4: "Nisan",
    5: "Mayıs",
    6: "Haziran",
    7: "Temmuz",
    8: "Ağustos",
    9: "Eylül",
    10: "Ekim",
    11: "Kasım",
    12: "Aralık",
}

_BANKO_KWS = ("BANKO", "TEK", "GECILMEZ", "ALTERNATIF TEK", "RISKSIZ", "GUNUN BANKOSU")
_WORKOUT_KWS = ("IDMAN", "GALOP", "KENTER", "DIRI", "HAZIR", "PIRIL PIRIL", "SPRINT", "DERECE", "FORMDA")
_CAUTION_KWS = ("AGIR KILO", "UZUN ARA", "EKSIK", "RISK", "PIST SECER", "SURPRIZE ACIK", "ZORLU")


def _ssl_ctx() -> ssl.SSLContext:
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        return ssl.create_default_context()


def _parse_rss_items(xml_text: str, source_label: str) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    if not xml_text or "<item" not in xml_text.lower():
        return items
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return items

    for item in root.findall(".//item")[:10]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        desc_raw = (item.findtext("description") or "").strip()
        desc = BeautifulSoup(html.unescape(desc_raw), "html.parser").get_text(" ", strip=True) if desc_raw else ""
        if title or desc:
            items.append(
                {
                    "source": source_label,
                    "title": html.unescape(title),
                    "link": link,
                    "snippet": f"{html.unescape(title)} {desc}".strip(),
                }
            )
    return items


def _fetch_public_web_snippets(
    race_date: str,
    track_name: str,
    *,
    timeout_sec: float = 10.0,
    max_article_fetches: int = 4,
) -> list[dict[str, str]]:
    """Collect public RSS headlines/snippets + up to `max_article_fetches` clean HTTP-200 public pages."""
    d = date.fromisoformat(race_date)
    d_tr_words = f"{d.day} {_TR_MONTHS[d.month]} {d.year}"
    d_dot = d.strftime("%d.%m.%Y")

    queries = [
        f"{d_tr_words} {track_name} altılı ganyan tahminleri",
        f"{d_dot} {track_name} at yarışı yorumları idman",
    ]
    collected: list[dict[str, str]] = []
    seen_links: set[str] = set()

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.5",
    }

    try:
        with httpx.Client(verify=_ssl_ctx(), timeout=timeout_sec, follow_redirects=True, headers=headers) as client:
            for q in queries:
                encoded = quote_plus(q)
                feeds = [
                    ("Google News TR", f"https://news.google.com/rss/search?q={encoded}&hl=tr&gl=TR&ceid=TR:tr"),
                    ("Bing News TR", f"https://www.bing.com/news/search?q={encoded}&format=rss&mkt=tr-TR"),
                ]
                for lbl, url in feeds:
                    try:
                        resp = client.get(url)
                        if resp.status_code == 200:
                            for it in _parse_rss_items(resp.text, lbl):
                                if it["link"] not in seen_links:
                                    seen_links.add(it["link"])
                                    collected.append(it)
                    except Exception as exc:
                        logger.debug("RSS fetch skipped (%s): %s", lbl, exc)

            # Politely extract visible text from up to `max_article_fetches` direct non-redirecting public articles
            fetched = 0
            for item in collected:
                if fetched >= max_article_fetches:
                    break
                link = item.get("link") or ""
                if not link.startswith("http") or "news.google.com" in link or "bing.com/news/apiclick" in link:
                    continue
                try:
                    r = client.get(link, timeout=min(timeout_sec, 6.0))
                    if r.status_code == 200 and "text/html" in (r.headers.get("content-type") or "").lower():
                        # Never attempt to handle CAPTCHA / challenge pages
                        low = r.text[:4000].lower()
                        if any(ch in low for ch in ("cf-turnstile", "captcha", "verify you are human", "just a moment")):
                            continue
                        soup = BeautifulSoup(r.text, "html.parser")
                        for tag in soup(["script", "style", "noscript", "nav", "footer"]):
                            tag.decompose()
                        body_txt = " ".join(soup.get_text(" ", strip=True).split())
                        if len(body_txt) > 200:
                            item["snippet"] = (item["snippet"] + " " + body_txt[:4500]).strip()
                            fetched += 1
                except Exception:
                    continue
    except Exception as exc:
        logger.debug("Deep web research HTTP client error: %s", exc)

    return collected


def score_runners_from_snippets(
    runners: list[dict[str, Any]],
    snippets: list[dict[str, str]],
) -> tuple[dict[int, float], list[dict[str, Any]]]:
    """Match active runner names against external text snippets and produce bounded [-0.14, +0.14] log-odds."""
    norm_docs = [
        {
            "source": s.get("source", "Web"),
            "title": s.get("title", ""),
            "link": s.get("link", ""),
            "norm_text": normalize_horse_key(s.get("snippet", "")),
        }
        for s in snippets
        if s.get("snippet")
    ]

    log_odds: dict[int, float] = {}
    highlights: list[dict[str, Any]] = []

    for r in runners:
        if r.get("scratched"):
            continue
        eid = int(r["entry_id"])
        hkey = normalize_horse_key(r.get("horse_name"))
        if len(hkey) < 4:
            continue
        pattern = re.compile(rf"(?:^|\s){re.escape(hkey)}(?:\s|$)")

        mentions = 0
        banko_hits = 0
        workout_hits = 0
        caution_hits = 0
        matched_sources: list[str] = []

        for doc in norm_docs:
            txt = doc["norm_text"]
            m = pattern.search(txt)
            if not m:
                continue
            mentions += 1
            if doc["title"] and doc["title"] not in matched_sources:
                matched_sources.append(doc["title"][:90])
            start = max(0, m.start() - 120)
            end = min(len(txt), m.end() + 120)
            ctx = txt[start:end]
            if any(kw in ctx for kw in _BANKO_KWS):
                banko_hits += 1
            if any(kw in ctx for kw in _WORKOUT_KWS):
                workout_hits += 1
            if any(kw in ctx for kw in _CAUTION_KWS):
                caution_hits += 1

        if mentions > 0:
            raw_adj = (
                0.035 * min(3, mentions)
                + 0.045 * min(2, banko_hits)
                + 0.035 * min(2, workout_hits)
                - 0.040 * min(2, caution_hits)
            )
            adj = round(float(np.clip(raw_adj, -0.14, 0.14)), 4)
            if abs(adj) >= 0.01:
                log_odds[eid] = adj
            highlights.append(
                {
                    "entry_id": eid,
                    "race_number": int(r["race_number"]),
                    "program_no": int(r["program_no"]),
                    "horse_name": r["horse_name"],
                    "mentions": mentions,
                    "banko_hits": banko_hits,
                    "workout_hits": workout_hits,
                    "caution_hits": caution_hits,
                    "log_odds_adj": adj,
                    "sources": matched_sources[:3],
                }
            )

    highlights.sort(key=lambda x: (abs(x["log_odds_adj"]), x["mentions"]), reverse=True)
    return log_odds, highlights


def run_deep_web_research(
    race_date: str,
    *,
    track_id: int | None = None,
    db_path: Path | str | None = None,
    timeout_sec: float = 10.0,
    persist_reports: bool = True,
    actor: str = "LOCAL_PRO_AGENT",
) -> dict[str, Any]:
    """Run automated multi-source Web Deep Research + Weather + DuckDB synthesis for `race_date`."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    with db_session(target_db) as conn:
        t_sql = """
            SELECT DISTINCT t.id AS track_id, t.name AS track_name, t.sehir_id
            FROM races r
            JOIN tracks t ON t.id = r.track_id
            WHERE r.race_date = ?
        """
        params: list[Any] = [race_date]
        if track_id is not None:
            t_sql += " AND t.id = ?"
            params.append(track_id)
        t_sql += " ORDER BY t.sehir_id ASC"
        tracks = [dict(r) for r in conn.execute(t_sql, params).fetchall()]

    all_log_odds: dict[int, float] = {}
    track_outputs: list[dict[str, Any]] = []
    total_sources = 0

    for tr in tracks:
        tid = int(tr["track_id"])
        tname = tr["track_name"]
        with db_session(target_db) as conn:
            runners = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT re.id AS entry_id, r.race_number, re.program_no, re.scratched,
                           re.workout_800_sec, re.workout_score, h.name AS horse_name,
                           r.temperature_c, r.humidity_pct, r.track_condition, r.surface
                    FROM race_entries re
                    JOIN races r ON r.id = re.race_id
                    JOIN horses h ON h.id = re.horse_id
                    WHERE r.race_date = ? AND r.track_id = ?
                    ORDER BY r.race_number ASC, re.program_no ASC
                    """,
                    (race_date, tid),
                ).fetchall()
            ]

        snippets = _fetch_public_web_snippets(race_date, tname, timeout_sec=timeout_sec)
        total_sources += len(snippets)
        tr_adjs, highlights = score_runners_from_snippets(runners, snippets)
        all_log_odds.update(tr_adjs)

        # Gather real DuckDB dossier + track weather context
        dossier_pack = build_track_research_dossier(race_date, track_id=tid, db_path=target_db)
        dossier = dossier_pack["dossiers"][0] if dossier_pack.get("dossiers") else {}

        temp_vals = [float(r["temperature_c"]) for r in runners if r.get("temperature_c") is not None]
        hum_vals = [float(r["humidity_pct"]) for r in runners if r.get("humidity_pct") is not None]
        conds = sorted({str(r["track_condition"]) for r in runners if r.get("track_condition")})
        workout_standouts = [
            r for r in runners if (not r["scratched"]) and r.get("workout_800_sec") is not None
        ]
        workout_standouts.sort(key=lambda x: float(x["workout_800_sec"]))

        md_lines = [
            f"## {tname} ({race_date}) — Çoklu Kaynak Deep Research & Hava/İdman Raporu",
            "",
            f"- **Taranan Açık İnternet Kaynağı**: `{len(snippets)}` haber/bülten özeti",
            f"- **Pist & Meteoroloji (Open-Meteo)**: "
            + (
                f"{np.mean(temp_vals):.1f}°C · Nem %{np.mean(hum_vals):.0f} · Pist: {', '.join(conds)}"
                if temp_vals
                else f"Pist: {', '.join(conds) or 'Normal'}"
            ),
            f"- **Gerçek İdman Verisi Eşleşen At**: `{len(workout_standouts)}`",
            "",
        ]

        if highlights:
            md_lines.append("### İnternet Bülten & İdman Konsensüsü (Sınırlandırılmış Stage-2 Sinyali)")
            for h in highlights[:12]:
                tags = []
                if h["banko_hits"]:
                    tags.append(f"Banko/Tek x{h['banko_hits']}")
                if h["workout_hits"]:
                    tags.append(f"İdman Övgüsü x{h['workout_hits']}")
                if h["caution_hits"]:
                    tags.append(f"Dikkat/Risk x{h['caution_hits']}")
                tag_str = f" · {', '.join(tags)}" if tags else ""
                md_lines.append(
                    f"- **{h['race_number']}. Koşu #{h['program_no']} {h['horse_name']}**: "
                    f"`{h['mentions']}` kaynak{tag_str} → Log-Odds: `{h['log_odds_adj']:+.3f}`"
                )
            md_lines.append("")
        else:
            md_lines.append(
                "_Açık RSS akışlarında bu hipodrom için doğrudan at ismi eşleşmesi bulunamadı; saf gerçek TJK kariyer verisi + meteoroloji esas alındı._"
            )
            md_lines.append("")

        if workout_standouts:
            md_lines.append("### En Hızlı Sabah 800m Galopları")
            for w in workout_standouts[:6]:
                md_lines.append(
                    f"- **{w['race_number']}. Koşu #{w['program_no']} {w['horse_name']}**: "
                    f"800m `{w['workout_800_sec']:.2f} sn` (İdman Puanı: `{w['workout_score']}`)"
                )
            md_lines.append("")

        if dossier.get("races"):
            md_lines.append("### Koşu Bazlı Kantitatif & Tempo Özeti")
            for rb in dossier["races"]:
                top_names = ", ".join(
                    f"#{c['program_no']} {c['horse_name']} (%{c['p_combined_pct']}, Edge {c['edge_pct'] or 0:+.0f}%)"
                    for c in (rb.get("top_contenders") or [])[:3]
                )
                md_lines.append(
                    f"- **{rb['race_number']}. Koşu ({rb['distance_m']}m {rb['surface']} · {rb['breed']})**: "
                    f"Kaçak `{rb.get('kacak_nos', [])}` | {top_names}"
                )
            md_lines.append("")

        if snippets:
            md_lines.append("### Referans Kaynaklar")
            for s in snippets[:8]:
                md_lines.append(f"- [{s['title'][:100]}]({s['link']}) ({s['source']})")

        report_md = "\n".join(md_lines)
        if persist_reports:
            save_agent_report(race_date, tid, 0, report_md, actor=actor, db_path=target_db)

        track_outputs.append(
            {
                "track_id": tid,
                "track_name": tname,
                "sources_count": len(snippets),
                "matched_runners": len(highlights),
                "adjusted_entries": len(tr_adjs),
                "highlights": highlights[:8],
            }
        )

    return {
        "race_date": race_date,
        "tracks": track_outputs,
        "entry_log_odds": all_log_odds,
        "sources_count": total_sources,
    }

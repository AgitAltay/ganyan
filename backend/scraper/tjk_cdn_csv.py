"""Official TJK static CDN CSV fetcher & parser (`medya-cdn.tjk.org`).

Fetches canonical domestic TJK `GunlukYarisProgrami-TR.csv` and
`GunlukYarisSonuclari-TR.csv` report files directly from TJK's public CDN
without touching `www.tjk.org` HTML rate limits. Pairs Program CSV
(`program_no`, 2-decimal dual AGF, overweight kg, surface-coded `Son 6`,
`KGS`, `s20`, `EnİyiDerece`, eküri) with Results CSV (`finish_position`,
`Derece`, `Ganyan`, `Fark`, official pool payouts) by normalized horse name.
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import logging
import re
import ssl
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from backend.config import DOMESTIC_SEHIR_IDS, DOMESTIC_TRACKS, RAW_CACHE_DIR
from backend.scraper.tjk_parser import (
    is_non_runner,
    parse_age_sex_breed,
    parse_payout_cards,
    parse_race_header,
    parse_time_to_seconds,
    parse_turkish_amount,
    parse_weight_kg,
)

logger = logging.getLogger(__name__)

TJK_CDN_CSV_BASE = "https://medya-cdn.tjk.org/raporftp/TJKPDF"

_EQUIP_TOKENS = frozenset({"KG", "K", "DB", "SK", "SKG", "GKR", "ÖG", "OG", "BB", "YP", "DS"})
_RACE_HDR_RE = re.compile(r"^\s*(\d+)\.\s*Ko[sş]u\s*:\s*(\d{1,2}[.:]\d{2})\s*;?(.*)$", re.IGNORECASE)
_PRIZE_RE = re.compile(r"1\.\)\s*([\d.]+)\s*(?:TL|t\b|₺)", re.IGNORECASE)
_AGF_PAIR_RE = re.compile(r"%(\d+(?:[.,]\d+)?)\s*\((\d+)\)")
_EKURI_BRACKET_RE = re.compile(r"\[([^\]]+)\]")
_EKURI_NUM_RE = re.compile(r"\((\d+)\)")


def _build_ssl_context() -> ssl.SSLContext:
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        return ssl.create_default_context()


def normalize_horse_key(name: str | None) -> str:
    """Canonical Turkish-safe uppercase matching key for joining Program & Results CSV rows."""
    if not name:
        return ""
    s = re.sub(r"\([^)]*\)", " ", name)
    s = s.replace("İ", "I").replace("ı", "I").replace("i", "I")
    s = s.replace("Ş", "S").replace("ş", "S")
    s = s.replace("Ğ", "G").replace("ğ", "G")
    s = s.replace("Ü", "U").replace("ü", "U")
    s = s.replace("Ö", "O").replace("ö", "O")
    s = s.replace("Ç", "C").replace("ç", "C")
    s = re.sub(r"[^A-Z0-9]+", " ", s.upper()).strip()
    return s


def _strip_horse_name_and_equipment(raw_name: str) -> tuple[str, str | None, bool]:
    """Extract clean horse name, trailing equipment codes, and scratched flag from CSV `At İsmi`."""
    s = " ".join((raw_name or "").split())
    scratched = is_non_runner(s)
    s = re.sub(r"\(\s*Ko[sş]maz\s*\)", "", s, flags=re.IGNORECASE).strip()
    # Strip trailing parentheticals like (1) or (USA) ONLY when numeric; keep country codes like (USA)
    s = re.sub(r"\(\d+\)", "", s).strip()

    parts = s.split()
    equip: list[str] = []
    while len(parts) > 1 and parts[-1].upper() in _EQUIP_TOKENS:
        tok = parts.pop().upper()
        if tok == "OG":
            tok = "ÖG"
        if tok not in equip:
            equip.insert(0, tok)
    clean_name = " ".join(parts).strip()
    return clean_name, (" ".join(equip) if equip else None), scratched


def _parse_jockey_and_apprentice(raw_jockey: str) -> tuple[str | None, bool]:
    s = " ".join((raw_jockey or "").split())
    if not s:
        return None, False
    is_ap = False
    if re.search(r"\bAP\b$", s, re.IGNORECASE) or "apranti" in s.casefold():
        is_ap = True
        s = re.sub(r"\s+\bAP\b$", "", s, flags=re.IGNORECASE).strip()
    return s or None, is_ap


def _parse_start_gate(raw_st: str) -> tuple[int | None, bool]:
    """Parse `11 - DS` or `6` -> (start_gate, has_ds_flag)."""
    s = " ".join((raw_st or "").split())
    if not s:
        return None, False
    has_ds = "DS" in s.upper().split()
    m = re.match(r"(\d+)", s)
    return (int(m.group(1)) if m else None), has_ds


def _parse_csv_agf_cell(raw_agf: str) -> tuple[float | None, int | None, float | None, int | None]:
    """Parse `%22.53(1)  %22.58(1)` or `%10.41(5)` -> (pct1, rank1, pct2, rank2)."""
    matches = _AGF_PAIR_RE.findall(raw_agf or "")
    if not matches:
        return None, None, None, None
    p1 = parse_turkish_amount(matches[0][0])
    r1 = int(matches[0][1])
    if len(matches) >= 2:
        p2 = parse_turkish_amount(matches[1][0])
        r2 = int(matches[1][1])
        return p1, r1, p2, r2
    return p1, r1, None, None


def _parse_footer_ekuri_map(footer_text: str) -> dict[int, str]:
    """Parse `[(3)BABA TUNA,(10)MAVİ DÜŞ,] eküridir.` -> {3: '1', 10: '1'}."""
    ekuri_map: dict[int, str] = {}
    if not footer_text or ("eküri" not in footer_text.casefold() and "ekuri" not in footer_text.casefold()):
        return ekuri_map
    grp = 0
    for bracket in _EKURI_BRACKET_RE.findall(footer_text):
        pnos = [int(x) for x in _EKURI_NUM_RE.findall(bracket)]
        if len(pnos) >= 2:
            grp += 1
            lbl = str(grp)
            for pno in pnos:
                ekuri_map[pno] = lbl
    return ekuri_map


def _parse_origin_dam_cell(raw_dam: str) -> tuple[str | None, str | None]:
    s = " ".join((raw_dam or "").split())
    if not s:
        return None, None
    if "/" in s:
        dam, dam_sire = [p.strip() for p in s.split("/", 1)]
        return dam or None, dam_sire or None
    return s, None


def _split_race_blocks(csv_text: str) -> list[list[str]]:
    lines = csv_text.lstrip("\ufeff").splitlines()
    blocks: list[list[str]] = []
    cur: list[str] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if _RACE_HDR_RE.match(line):
            if cur:
                blocks.append(cur)
            cur = [line]
        elif cur:
            cur.append(line)
    if cur:
        blocks.append(cur)
    return blocks


def _parse_block_header(block: list[str]) -> tuple[dict[str, Any], int]:
    """Parse race metadata header + prize line and return (header_dict, table_header_idx)."""
    first_line = block[0]
    m_hdr = _RACE_HDR_RE.match(first_line)
    if not m_hdr:
        raise ValueError(f"Geçersiz koşu başlığı: {first_line[:80]}")
    rno = int(m_hdr.group(1))
    post_time = m_hdr.group(2).replace(".", ":")
    rest = m_hdr.group(3)
    hdr = parse_race_header(f"{rno}. Koşu {post_time}", rest.replace(";", ", "))

    first_prize = hdr.get("first_prize_tl")
    table_hdr_idx = -1
    for i, ln in enumerate(block[1:], start=1):
        if first_prize is None:
            m_p = _PRIZE_RE.search(ln)
            if m_p:
                first_prize = parse_turkish_amount(m_p.group(1))
        if ln.lower().startswith("at no;") or ln.lower().startswith("at no,"):
            table_hdr_idx = i
            break
    hdr["first_prize_tl"] = first_prize
    return hdr, table_hdr_idx


def parse_tjk_program_csv(
    csv_text: str,
    *,
    race_date: date | str,
    sehir_id: int,
    source: str = "tjk_official_csv",
) -> list[dict[str, Any]]:
    """Parse an official TJK `GunlukYarisProgrami-TR.csv` file into canonical race cards."""
    if sehir_id not in DOMESTIC_SEHIR_IDS:
        return []
    track_name = DOMESTIC_TRACKS[sehir_id]["name"]
    date_str = race_date.isoformat() if isinstance(race_date, date) else str(race_date)
    raw_hash = hashlib.sha256(csv_text.encode("utf-8", errors="ignore")).hexdigest()[:16]

    cards: list[dict[str, Any]] = []
    for block in _split_race_blocks(csv_text):
        hdr, tbl_idx = _parse_block_header(block)
        if tbl_idx < 0:
            continue

        entries: list[dict[str, Any]] = []
        footer_lines: list[str] = []
        for ln in block[tbl_idx + 1 :]:
            cols = next(csv.reader(io.StringIO(ln), delimiter=";"))
            if not cols or not cols[0].strip().isdigit():
                footer_lines.append(ln)
                continue
            pno = int(cols[0].strip())
            # Pad to 16 columns safely
            while len(cols) < 16:
                cols.append("")
            raw_name = cols[1].strip()
            clean_name, equip, scratched_name = _strip_horse_name_and_equipment(raw_name)
            if not clean_name:
                continue
            age_years, sex, _ = parse_age_sex_breed(cols[2].strip(), hdr["race_group"])
            sire = " ".join(cols[3].split()) or None
            dam, dam_sire = _parse_origin_dam_cell(cols[4])
            weight_kg = parse_weight_kg(cols[5])
            jockey_name, is_ap = _parse_jockey_and_apprentice(cols[6])
            owner_name = " ".join(cols[7].split()) or None
            trainer_name = " ".join(cols[8].split()) or None
            start_gate, has_ds = _parse_start_gate(cols[9])
            if has_ds:
                equip = f"{equip} DS".strip() if equip else "DS"
            agf1, rank1, agf2, rank2 = _parse_csv_agf_cell(cols[10])
            hp = parse_turkish_amount(cols[11])
            last6 = " ".join(cols[12].split()) or None
            kgs = int(cols[13].strip()) if cols[13].strip().isdigit() else None
            s20 = int(cols[14].strip()) if cols[14].strip().isdigit() else None
            eid_raw = " ".join(cols[15].split()) or None
            eid_sec = parse_time_to_seconds(eid_raw)
            scratched = scratched_name or is_non_runner(jockey_name)

            entries.append(
                {
                    "program_no": pno,
                    "start_gate": start_gate if start_gate is not None else pno,
                    "horse_name": clean_name,
                    "age_years": age_years,
                    "sex": sex,
                    "sire": sire,
                    "dam": dam,
                    "dam_sire": dam_sire,
                    "weight_kg": weight_kg,
                    "jockey_name": jockey_name,
                    "is_apprentice": is_ap,
                    "trainer_name": trainer_name,
                    "owner_name": owner_name,
                    "ekuri_group": None,
                    "hp": hp,
                    "kgs": kgs,
                    "s20": s20,
                    "eid_str": eid_raw,
                    "eid_sec": eid_sec,
                    "last_six_str": last6,
                    "equipment": equip,
                    "agf_pct_1": agf1,
                    "agf_rank_1": rank1,
                    "agf_pct_2": agf2,
                    "agf_rank_2": rank2,
                    "probable_odds": None,
                    "scratched": scratched,
                }
            )

        if not entries:
            continue

        ekuri_map = _parse_footer_ekuri_map(" ".join(footer_lines))
        if ekuri_map:
            for e in entries:
                eg = ekuri_map.get(int(e["program_no"]))
                if eg:
                    e["ekuri_group"] = eg

        cards.append(
            {
                "race_date": date_str,
                "sehir_id": sehir_id,
                "track_name": track_name,
                "race_number": hdr["race_number"],
                "post_time": hdr["post_time"],
                "breed": hdr["breed"],
                "race_group": hdr["race_group"],
                "race_type": hdr["race_type"],
                "distance_m": hdr["distance_m"],
                "surface": hdr["surface"],
                "track_condition": hdr["track_condition"],
                "first_prize_tl": hdr["first_prize_tl"],
                "son_800_str": None,
                "son_800_sec": None,
                "status": "scheduled",
                "source": source,
                "raw_hash": raw_hash,
                "entries": entries,
                "payouts": [],
            }
        )
    return cards


def parse_tjk_results_csv(
    csv_text: str,
    *,
    race_date: date | str,
    sehir_id: int,
    program_cards: list[dict[str, Any]] | None = None,
    source: str = "tjk_official_csv",
) -> list[dict[str, Any]]:
    """Parse an official TJK `GunlukYarisSonuclari-TR.csv`, pairing `program_no` from Program CSV."""
    if sehir_id not in DOMESTIC_SEHIR_IDS:
        return []
    track_name = DOMESTIC_TRACKS[sehir_id]["name"]
    date_str = race_date.isoformat() if isinstance(race_date, date) else str(race_date)
    raw_hash = hashlib.sha256(csv_text.encode("utf-8", errors="ignore")).hexdigest()[:16]

    prog_by_race: dict[int, dict[str, dict[str, Any]]] = {}
    prog_by_gate: dict[int, dict[int, dict[str, Any]]] = {}
    for pc in program_cards or []:
        rno = int(pc["race_number"])
        prog_by_race[rno] = {}
        prog_by_gate[rno] = {}
        for pe in pc.get("entries", []):
            prog_by_race[rno][normalize_horse_key(pe["horse_name"])] = pe
            if pe.get("start_gate") is not None:
                prog_by_gate[rno][int(pe["start_gate"])] = pe

    cards: list[dict[str, Any]] = []
    for block in _split_race_blocks(csv_text):
        hdr, tbl_idx = _parse_block_header(block)
        if tbl_idx < 0:
            continue

        rno = int(hdr["race_number"])
        p_name_map = prog_by_race.get(rno, {})
        p_gate_map = prog_by_gate.get(rno, {})

        raw_rows: list[list[str]] = []
        footer_lines: list[str] = []
        for ln in block[tbl_idx + 1 :]:
            cols = next(csv.reader(io.StringIO(ln), delimiter=";"))
            if not cols or not cols[0].strip().isdigit():
                footer_lines.append(ln)
                continue
            while len(cols) < 15:
                cols.append("")
            raw_rows.append(cols)

        if not raw_rows:
            continue

        footer_blob = " ".join(footer_lines)
        payouts, plase_map = parse_payout_cards(footer_blob, rno)
        ekuri_map = _parse_footer_ekuri_map(footer_blob)

        # Winner program_no from official GANYAN(<pno>) payout (fallback when Program CSV missing)
        ganyan_winner_no: int | None = None
        for pay in payouts:
            if pay["pool_type"] == "ganyan" and str(pay["winning_combo"]).isdigit():
                ganyan_winner_no = int(pay["winning_combo"])
                break

        used_pnos: set[int] = set()
        entries: list[dict[str, Any]] = []
        unmatched_indices: list[int] = []

        for row_idx, cols in enumerate(raw_rows):
            order_no = int(cols[0].strip())
            clean_name, equip, scratched_name = _strip_horse_name_and_equipment(cols[1].strip())
            if not clean_name:
                continue
            age_years, sex, _ = parse_age_sex_breed(cols[2].strip(), hdr["race_group"])
            sire = " ".join(cols[3].split()) or None
            dam, dam_sire = _parse_origin_dam_cell(cols[4])
            weight_kg = parse_weight_kg(cols[5])
            jockey_name, is_ap = _parse_jockey_and_apprentice(cols[6])
            owner_name = " ".join(cols[7].split()) or None
            trainer_name = " ".join(cols[8].split()) or None
            start_gate, has_ds = _parse_start_gate(cols[9])
            if has_ds:
                equip = f"{equip} DS".strip() if equip else "DS"
            agf1, rank1, agf2, rank2 = _parse_csv_agf_cell(cols[10])
            hp = parse_turkish_amount(cols[11])
            derece_raw = cols[12].strip()
            gny = parse_turkish_amount(cols[13])
            fark_raw = " ".join(cols[14].split()) or None

            scratched = scratched_name or is_non_runner(derece_raw)
            finish_pos = None if scratched else order_no
            finish_time_str = None if scratched else (derece_raw or None)
            finish_time_sec = None if scratched else parse_time_to_seconds(finish_time_str)

            # Match against Program CSV to preserve canonical TJK program_no + pre-race card stats
            hkey = normalize_horse_key(clean_name)
            prog_entry = p_name_map.get(hkey)
            if prog_entry is None and start_gate is not None:
                cand = p_gate_map.get(start_gate)
                if cand and int(cand["program_no"]) not in used_pnos:
                    prog_entry = cand

            pno: int | None = None
            if prog_entry is not None and int(prog_entry["program_no"]) not in used_pnos:
                pno = int(prog_entry["program_no"])
                used_pnos.add(pno)
            elif finish_pos == 1 and ganyan_winner_no is not None and ganyan_winner_no not in used_pnos:
                pno = ganyan_winner_no
                used_pnos.add(pno)

            entry = {
                "program_no": pno,
                "start_gate": start_gate,
                "horse_name": clean_name,
                "age_years": age_years,
                "sex": sex,
                "sire": sire,
                "dam": dam,
                "dam_sire": dam_sire,
                "weight_kg": weight_kg,
                "jockey_name": jockey_name,
                "is_apprentice": is_ap,
                "trainer_name": trainer_name,
                "owner_name": owner_name,
                "ekuri_group": (prog_entry.get("ekuri_group") if prog_entry else None),
                "hp": hp if hp is not None else (prog_entry.get("hp") if prog_entry else None),
                "kgs": prog_entry.get("kgs") if prog_entry else None,
                "s20": prog_entry.get("s20") if prog_entry else None,
                "eid_str": prog_entry.get("eid_str") if prog_entry else None,
                "eid_sec": prog_entry.get("eid_sec") if prog_entry else None,
                "last_six_str": prog_entry.get("last_six_str") if prog_entry else None,
                "equipment": equip or (prog_entry.get("equipment") if prog_entry else None),
                "agf_pct_1": agf1 if agf1 is not None else (prog_entry.get("agf_pct_1") if prog_entry else None),
                "agf_rank_1": rank1 if rank1 is not None else (prog_entry.get("agf_rank_1") if prog_entry else None),
                "agf_pct_2": agf2 if agf2 is not None else (prog_entry.get("agf_pct_2") if prog_entry else None),
                "agf_rank_2": rank2 if rank2 is not None else (prog_entry.get("agf_rank_2") if prog_entry else None),
                "closing_ganyan": gny,
                "plase_payout_tl": None,
                "finish_position": finish_pos,
                "finish_time_str": finish_time_str,
                "finish_time_sec": finish_time_sec,
                "margin_str": None if scratched else fark_raw,
                "scratched": scratched,
            }
            if pno is None:
                unmatched_indices.append(len(entries))
            entries.append(entry)

        # Assign unique fallback program_nos only if Program CSV was unavailable
        next_free = 1
        for idx in unmatched_indices:
            while next_free in used_pnos:
                next_free += 1
            entries[idx]["program_no"] = next_free
            used_pnos.add(next_free)

        for e in entries:
            pno_int = int(e["program_no"])
            e["plase_payout_tl"] = plase_map.get(pno_int)
            if not e["ekuri_group"] and pno_int in ekuri_map:
                e["ekuri_group"] = ekuri_map[pno_int]

        # Ensure deterministic ordering by program_no
        entries.sort(key=lambda x: int(x["program_no"]))

        cards.append(
            {
                "race_date": date_str,
                "sehir_id": sehir_id,
                "track_name": track_name,
                "race_number": rno,
                "post_time": hdr["post_time"],
                "breed": hdr["breed"],
                "race_group": hdr["race_group"],
                "race_type": hdr["race_type"],
                "distance_m": hdr["distance_m"],
                "surface": hdr["surface"],
                "track_condition": hdr["track_condition"],
                "first_prize_tl": hdr["first_prize_tl"],
                "son_800_str": None,
                "son_800_sec": None,
                "status": "completed",
                "source": source,
                "raw_hash": raw_hash,
                "entries": entries,
                "payouts": payouts,
            }
        )
    return cards


def _cdn_csv_url(race_date: date, track_name: str, *, is_results: bool) -> str:
    kind = "GunlukYarisSonuclari" if is_results else "GunlukYarisProgrami"
    d_iso = race_date.isoformat()
    d_tr = race_date.strftime("%d.%m.%Y")
    fname = quote(f"{d_tr}-{track_name}-{kind}-TR.csv")
    return f"{TJK_CDN_CSV_BASE}/{race_date.year}/{d_iso}/CSV/{kind}/{fname}"


def _cdn_cache_path(race_date: date, sehir_id: int, *, is_results: bool, cache_dir: Path) -> Path:
    sub = "results" if is_results else "program"
    p = cache_dir / "cdn_csv" / sub / f"{race_date.isoformat()}_sehir_{sehir_id}.csv"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


async def _fetch_single_csv(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    race_date: date,
    sehir_id: int,
    *,
    is_results: bool,
    force_refresh: bool,
    cache_dir: Path,
) -> str | None:
    cpath = _cdn_cache_path(race_date, sehir_id, is_results=is_results, cache_dir=cache_dir)
    miss_marker = cpath.with_suffix(".404")
    if not force_refresh:
        if cpath.exists():
            return cpath.read_text(encoding="utf-8-sig", errors="replace")
        if miss_marker.exists() and is_results:
            return None

    track_name = DOMESTIC_TRACKS[sehir_id]["name"]
    url = _cdn_csv_url(race_date, track_name, is_results=is_results)
    async with sem:
        try:
            resp = await client.get(url)
        except Exception as exc:
            logger.debug("CDN CSV fetch failed for %s %s: %s", race_date, track_name, exc)
            return None
    if resp.status_code == 404:
        # Only cache 404 marker for historical results dates (never cache today's program 404)
        if is_results and race_date < date.today():
            try:
                miss_marker.write_text("", encoding="utf-8")
            except OSError:
                pass
        return None
    if resp.status_code != 200 or len(resp.content) < 200:
        return None

    text = resp.content.decode("utf-8-sig", errors="replace")
    try:
        cpath.write_text(text, encoding="utf-8")
        if miss_marker.exists():
            miss_marker.unlink(missing_ok=True)
    except OSError:
        pass
    return text


async def fetch_day_from_cdn_csv(
    race_date: date,
    *,
    is_results: bool = False,
    only_sehir_id: int | None = None,
    force_refresh: bool = False,
    cache_dir: Path | str | None = None,
    client: httpx.AsyncClient | None = None,
    concurrency: int = 5,
) -> list[dict[str, Any]]:
    """Fetch all domestic TJK cards for `race_date` from official `medya-cdn.tjk.org` CSVs."""
    cdir = Path(cache_dir) if cache_dir is not None else RAW_CACHE_DIR
    sids = [only_sehir_id] if (only_sehir_id in DOMESTIC_SEHIR_IDS) else sorted(DOMESTIC_SEHIR_IDS)
    sem = asyncio.Semaphore(max(1, concurrency))

    own_client = client is None
    if own_client:
        client = httpx.AsyncClient(
            verify=_build_ssl_context(),
            timeout=20.0,
            follow_redirects=True,
            headers={"User-Agent": "GanyanIntelligence/2.0 (TJK Official CSV Client)"},
        )

    try:
        tasks = [
            _fetch_single_csv(
                client,
                sem,
                race_date,
                sid,
                is_results=is_results,
                force_refresh=force_refresh,
                cache_dir=cdir,
            )
            for sid in sids
        ]
        texts = await asyncio.gather(*tasks)

        all_cards: list[dict[str, Any]] = []
        if not is_results:
            for sid, txt in zip(sids, texts):
                if txt:
                    all_cards.extend(parse_tjk_program_csv(txt, race_date=race_date, sehir_id=sid))
            return all_cards

        # For results: also fetch matching Program CSVs for tracks that raced so program_no + pre-race stats pair 100%
        active_results = [(sid, txt) for sid, txt in zip(sids, texts) if txt]
        if not active_results:
            return []

        prog_tasks = [
            _fetch_single_csv(
                client,
                sem,
                race_date,
                sid,
                is_results=False,
                force_refresh=False,
                cache_dir=cdir,
            )
            for sid, _ in active_results
        ]
        prog_texts = await asyncio.gather(*prog_tasks)

        for (sid, res_txt), prog_txt in zip(active_results, prog_texts):
            prog_cards = parse_tjk_program_csv(prog_txt, race_date=race_date, sehir_id=sid) if prog_txt else None
            all_cards.extend(
                parse_tjk_results_csv(res_txt, race_date=race_date, sehir_id=sid, program_cards=prog_cards)
            )
        return all_cards
    finally:
        if own_client:
            await client.aclose()

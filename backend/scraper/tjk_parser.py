"""TJK HTML parser with strict handling of Turkish horse-racing conventions."""

from __future__ import annotations

import hashlib
import re
from datetime import date
from typing import Any

from bs4 import BeautifulSoup, Tag

from backend.config import DOMESTIC_SEHIR_IDS, DOMESTIC_TRACKS, normalize_track_sehir_id

# Program column classes
_P = "gunluk-GunlukYarisProgrami"
# Results column classes
_R = "gunluk-GunlukYarisSonuclari"

# Equipment prefix regex: TJK concatenates code + Turkish explanation without space
# e.g. "KGKapalı gözlük takılacağını ifade eder."
_EQUIPMENT_CODE_RE = re.compile(r"^([A-ZİÇĞÖŞÜ]+?)[A-ZİÇĞÖŞÜ][a-zçğıöşü]")
_WEIGHT_RE = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*(?:\+\s*(\d+(?:[.,]\d+)?))?")

# Strict payout patterns supporting both TJK HTML (`GANYAN 13 5,00`) and official CSV (`GANYAN(13) :5,00 TL`)
_SINGLE_POOL_PATTERNS: dict[str, re.Pattern[str]] = {
    "ganyan": re.compile(r"(?<![\w'İ])GANYAN\s*\(?(\d{1,3})\)?\s*:?\s*([\d.,]+)"),
    "ikili": re.compile(r"(?<![\w'İ])İKİLİ\s*\(?(\d+/\d+)\)?\s*:?\s*([\d.,]+)"),
    "sirali_ikili": re.compile(r"(?<![\w'İ])SIRALI\s+İKİLİ\s*\(?(\d+/\d+)\)?\s*:?\s*([\d.,]+)"),
    "uclu": re.compile(r"(?<![\w'İ])ÜÇLÜ\s+BAHİS\s*\(?(\d+/\d+/\d+)\)?\s*:?\s*([\d.,]+)"),
}
_PLASE_PATTERN = re.compile(r"(?<![\w'İ])PLASE\s*\(?(\d{1,3})\)?\s*:?\s*([\d.,]+)")
_MULTI_POOL_PATTERNS: dict[str, re.Pattern[str]] = {
    "5li": re.compile(r"(?<![\w'İ])5'L[İI]\s+GANYAN\s*\(?(\d+(?:,\d+)*(?:/\d+(?:,\d+)*){4})\)?\s*:?\s*([\d.,]+)"),
    "6li": re.compile(r"(?:([12])\.\s*)?(?<![\w'İ])6'L[İI]\s+GANYAN\s*\(?(\d+(?:,\d+)*(?:/\d+(?:,\d+)*){5})\)?\s*:?\s*([\d.,]+)"),
    "7li": re.compile(r"(?<![\w'İ])7'L[İI]\s+GANYAN\s*\(?(\d+(?:,\d+)*(?:/\d+(?:,\d+)*){6})\)?\s*:?\s*([\d.,]+)"),
}


def parse_turkish_amount(text: str | None) -> float | None:
    """Parse Turkish number format like '3.450,75', '350.000', or '51,20' into float."""
    if not text:
        return None
    cleaned = text.strip().replace("TL", "").replace(" ", "")
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    elif re.match(r"^\d{1,3}(?:\.\d{3})+$", cleaned):
        cleaned = cleaned.replace(".", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_weight_kg(text: str | None) -> float | None:
    """Parse carried weight in kg, summing overweight like '55+0.70Fazla Kilo' -> 55.7."""
    if not text:
        return None
    m = _WEIGHT_RE.match(text)
    if not m:
        return None
    base = float(m.group(1).replace(",", "."))
    extra = float(m.group(2).replace(",", ".")) if m.group(2) else 0.0
    return round(base + extra, 2)


def parse_time_to_seconds(text: str | None) -> float | None:
    """Parse TJK race/split time '1.24.55', '1:53.76', or '0.58.40' to seconds."""
    if not text:
        return None
    s = text.strip()
    m = re.match(r"(\d+)[:.](\d{2})[:.](\d{2})", s)
    if m:
        return round(int(m.group(1)) * 60 + int(m.group(2)) + int(m.group(3)) / 100.0, 2)
    m2 = re.match(r"(\d{1,2})[:.](\d{2})$", s)
    if m2:
        return round(int(m2.group(1)) + int(m2.group(2)) / 100.0, 2)
    return None


def is_non_runner(text: str | None) -> bool:
    """Detect TJK's 'Koşmaz' marker for scratched horses."""
    if not text:
        return False
    folded = text.strip().casefold().replace("ş", "s").strip("()")
    return "kosmaz" in folded or "koşmaz" in text.strip().casefold()


def parse_equipment_cell(td: Tag | None) -> str | None:
    """Extract space-separated equipment codes (KG, DB, SK, SKG, GKR...) from <sup> tags."""
    if td is None:
        return None
    codes: list[str] = []
    for sup in td.find_all("sup"):
        txt = sup.get_text(strip=True)
        if not txt:
            continue
        folded = txt.casefold()
        if "eküri" in folded or "ekuri" in folded:
            continue
        m = _EQUIPMENT_CODE_RE.match(txt)
        if m:
            code = m.group(1)
            if code not in codes and len(code) <= 4:
                codes.append(code)
    return " ".join(codes) if codes else None


def _normalize_ekuri_label(raw: str | None) -> str | None:
    """Extract a canonical eküri group digit or short label like '1', '2', 'A'."""
    if not raw:
        return None
    m_digit = re.search(r"(\d+)", raw)
    if m_digit:
        return m_digit.group(1)
    # Match single uppercase group letter right before 'Eküri' (e.g., 'AEküri' -> 'A')
    m_letter = re.search(r"\b([A-Z])\s*(?:ek[üu]ri)?\b", raw.strip(), re.IGNORECASE)
    if m_letter:
        ch = m_letter.group(1).upper()
        if ch != "E":
            return ch
    return None


def extract_ekuri_group(tr: Tag, name_td: Tag | None = None) -> str | None:
    """Extract TJK eküri group label ('1', '2', ...) from name cell or row badges.

    Inspects:
      1) `span[class*="ekuri"]` (case-insensitive class match)
      2) `img[src*="ekuri"]` (case-insensitive src match)
      3) `<sup>` elements mentioning 'Eküri' / 'ekuri'
    """
    scopes = [s for s in (name_td, tr) if s is not None]
    for scope in scopes:
        # 1) span[class*="ekuri"] (case-insensitive)
        for sp in scope.find_all("span"):
            classes = " ".join(sp.get("class") or [])
            if "ekuri" not in classes.casefold():
                continue
            for candidate in (
                sp.get_text(" ", strip=True),
                str(sp.get("data-ekuri") or ""),
                str(sp.get("title") or ""),
                classes,
            ):
                label = _normalize_ekuri_label(candidate)
                if label:
                    return label
            return "1"

        # 2) img[src*="ekuri"] (case-insensitive)
        for img in scope.find_all("img"):
            src = str(img.get("src") or "")
            if "ekuri" not in src.casefold():
                continue
            m_src = re.search(r"ekuri[-_]?(\d+)", src, re.IGNORECASE)
            if m_src:
                return m_src.group(1)
            for candidate in (str(img.get("alt") or ""), str(img.get("title") or "")):
                label = _normalize_ekuri_label(candidate)
                if label:
                    return label
            return "1"

        # 3) <sup> mentioning Eküri / ekuri
        for sup in scope.find_all("sup"):
            txt = sup.get_text(" ", strip=True)
            title = str(sup.get("title") or "")
            combined = f"{txt} {title}".strip()
            if "eküri" not in combined.casefold() and "ekuri" not in combined.casefold():
                continue
            for candidate in (txt, title):
                label = _normalize_ekuri_label(candidate)
                if label:
                    return label
            return "1"

    return None


def extract_agf_pair(tr: Tag, prefix: str) -> tuple[float | None, int | None, float | None, int | None]:
    """Extract primary (agf_pct_1, agf_rank_1) and optional secondary (agf_pct_2, agf_rank_2)
    for dual 6'lı Ganyan days when a row contains 2 AGFORAN cells (or 2 values in one cell).
    """
    cells = tr.select(f"td[class*='{prefix}-AGFORAN']")
    if not cells:
        return None, None, None, None
    if len(cells) >= 2:
        p1, r1 = extract_agf(cells[0].get_text(" ", strip=True))
        p2, r2 = extract_agf(cells[1].get_text(" ", strip=True))
        return p1, r1, p2, r2
    raw = cells[0].get_text(" ", strip=True)
    matches = re.findall(r"%(\d+(?:[.,]\d+)?)\s*\((\d+)\)", raw)
    if len(matches) >= 2:
        p1 = parse_turkish_amount(matches[0][0])
        r1 = int(matches[0][1])
        p2 = parse_turkish_amount(matches[1][0])
        r2 = int(matches[1][1])
        return p1, r1, p2, r2
    p1, r1 = extract_agf(raw)
    return p1, r1, None, None


def extract_margin_str(tr: Tag, *, scratched: bool = False) -> str | None:
    """Extract beating/winning margin string from `td.gunluk-GunlukYarisSonuclari-Fark`."""
    if scratched:
        return None
    fark_td = tr.select_one(f"td.{_R}-Fark")
    if fark_td is None:
        return None
    cleaned = " ".join(fark_td.get_text(" ", strip=True).split())
    if not cleaned or cleaned in ("-", "--"):
        return None
    return cleaned


def extract_at_id(td: Tag | None) -> int | None:
    if td is None:
        return None
    link = td.select_one("a[href]")
    if not link:
        return None
    href = str(link.get("href", ""))
    m = re.search(r"QueryParameter_AtId=(\d+)", href)
    return int(m.group(1)) if m else None


def extract_clean_horse_name(td: Tag | None) -> tuple[str, int | None]:
    """Return (clean_horse_name, embedded_program_no_if_present).

    Preserves country suffixes like '(USA)', strips numeric '(N)' markers.
    """
    if td is None:
        return "", None
    link = td.select_one("a")
    raw = link.get_text(strip=True) if link else td.get_text(strip=True)
    m_no = re.search(r"\((\d+)\)", raw)
    embedded_no = int(m_no.group(1)) if m_no else None
    cleaned = re.sub(r"\(\d+\)", "", raw)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned, embedded_no


def extract_origin(text: str) -> tuple[str | None, str | None, str | None]:
    """Split TJK origin cell like 'TURBO - ANNE ADI / KISRAK BABASI' or 'VICTORY GALLOP (CAN) - DAM'."""
    if not text:
        return None, None, None
    s = " ".join(text.split())
    sire: str | None = None
    dam: str | None = None
    dam_sire: str | None = None
    if " - " in s:
        parts = s.split(" - ", 1)
        sire = parts[0].strip()
        rest = parts[1].strip()
        if "/" in rest:
            dam, dam_sire = [p.strip() for p in rest.split("/", 1)]
        else:
            dam = rest
    elif "/" in s:
        sire, dam = [p.strip() for p in s.split("/", 1)]
    else:
        sire = s
    return sire or None, dam or None, dam_sire or None


def extract_agf(text: str) -> tuple[float | None, int | None]:
    """Parse AGF cell like '%34.50(1)' or '%17(2)' -> (34.5, 1)."""
    if not text or text.strip() == "-":
        return None, None
    m_pct = re.search(r"%(\d+(?:[.,]\d+)?)", text)
    m_rank = re.search(r"\((\d+)\)", text)
    pct = parse_turkish_amount(m_pct.group(1)) if m_pct else None
    rank = int(m_rank.group(1)) if m_rank else None
    return pct, rank


def parse_age_sex_breed(text: str, race_header: str = "") -> tuple[int | None, str | None, str]:
    """Parse TJK age cell '4y k a' or '3y d e' alongside race header for breed."""
    age = None
    sex = None
    m_age = re.match(r"(\d+)\s*y", text.strip().lower())
    if m_age:
        age = int(m_age.group(1))
    tokens = text.strip().lower().split()
    if len(tokens) >= 3:
        sex = tokens[-1]
    elif len(tokens) == 2:
        sex = tokens[-1]

    hdr_low = race_header.casefold()
    if "arap" in hdr_low:
        breed = "ARAP"
    elif "ingiliz" in hdr_low or "i̇ngiliz" in hdr_low:
        breed = "INGILIZ"
    else:
        # Fallback: TJK Arap age strings often contain 'a' at end or 'k a'/'d a'
        breed = "ARAP" if (len(tokens) >= 3 and tokens[-1] == "a") else "INGILIZ"
    return age, sex, breed


def parse_race_header(race_no_text: str, race_config_text: str) -> dict[str, Any]:
    """Extract race number, post time, breed, group, type, distance, surface, and condition."""
    m_no = re.search(r"(\d+)\.\s*Koşu", race_no_text, re.IGNORECASE) or re.search(r"(\d+)\.", race_no_text)
    race_number = int(m_no.group(1)) if m_no else 1

    m_time = re.search(r"(\d{2}[:.]\d{2})", race_no_text)
    post_time = m_time.group(1).replace(".", ":") if m_time else None

    cfg = " ".join(race_config_text.split())
    cfg_low = cfg.casefold()

    breed = "ARAP" if "arap" in cfg_low else "INGILIZ"

    m_dist = re.search(r"\b(\d{3,4})\s*(?:m\b|metre|kum|çim|cim|sentetik)", cfg_low)
    distance_m = int(m_dist.group(1)) if m_dist else 1400

    if "sentetik" in cfg_low:
        surface = "Sentetik"
    elif "çim" in cfg_low or "cim" in cfg_low:
        surface = "Çim"
    else:
        surface = "Kum"

    condition = "Normal"
    for cond_kw, cond_label in [
        ("çok ağır", "Çok Ağır"),
        ("ağır", "Ağır"),
        ("çok yumuşak", "Çok Yumuşak"),
        ("yumuşak", "Yumuşak"),
        ("sulu", "Sulu"),
        ("ıslak", "Islak"),
        ("nemli", "Nemli"),
    ]:
        if cond_kw in cfg_low:
            condition = cond_label
            break

    race_type = "Şartlı"
    for kw, label in [
        ("grup 1", "Grup 1"),
        ("grup 2", "Grup 2"),
        ("grup 3", "Grup 3"),
        ("kv-", "Kısa Vade"),
        ("kısa vade", "Kısa Vade"),
        ("handikap", "Handikap"),
        ("maiden", "Maiden"),
        ("satış", "Satış"),
        ("şartlı", "Şartlı"),
    ]:
        if kw in cfg_low:
            race_type = label
            break

    m_prize = re.search(r"1\.\)\s*([\d.]+)\s*(?:tl|t\b|₺)", cfg, re.IGNORECASE)
    first_prize = parse_turkish_amount(m_prize.group(1)) if m_prize else None

    return {
        "race_number": race_number,
        "post_time": post_time,
        "breed": breed,
        "race_group": cfg[:120],
        "race_type": race_type,
        "distance_m": distance_m,
        "surface": surface,
        "track_condition": condition,
        "first_prize_tl": first_prize,
    }


def parse_payout_cards(block_text: str, race_number: int) -> tuple[list[dict[str, Any]], dict[int, float]]:
    """Parse bahisSonucCard text into structured race_payouts and per-horse plase map."""
    payouts: list[dict[str, Any]] = []
    plase_map: dict[int, float] = {}
    if not block_text:
        return payouts, plase_map

    text = " ".join(block_text.split()).upper()

    for pool_type, pattern in _SINGLE_POOL_PATTERNS.items():
        for m in pattern.finditer(text):
            amt = parse_turkish_amount(m.group(2))
            if amt is not None:
                payouts.append(
                    {
                        "race_number": race_number,
                        "pool_type": pool_type,
                        "winning_combo": m.group(1),
                        "payout_tl": amt,
                    }
                )

    for m in _PLASE_PATTERN.finditer(text):
        prog_no = int(m.group(1))
        amt = parse_turkish_amount(m.group(2))
        if amt is not None:
            plase_map[prog_no] = amt
            payouts.append(
                {
                    "race_number": race_number,
                    "pool_type": "plase",
                    "winning_combo": str(prog_no),
                    "payout_tl": amt,
                }
            )

    for pool_type, pattern in _MULTI_POOL_PATTERNS.items():
        matches = list(pattern.finditer(text))
        for idx, m in enumerate(matches, start=1):
            if pool_type == "6li":
                explicit_no = m.group(1)
                combo = m.group(2)
                amt = parse_turkish_amount(m.group(3))
                key = f"6li_{explicit_no}" if explicit_no else f"6li_{idx}"
            else:
                combo = m.group(1)
                amt = parse_turkish_amount(m.group(2))
                key = pool_type
            if amt is not None:
                payouts.append(
                    {
                        "race_number": race_number,
                        "pool_type": key,
                        "winning_combo": combo,
                        "payout_tl": amt,
                    }
                )

    return payouts, plase_map


def parse_domestic_track_tabs(page_html: str) -> list[tuple[int, str]]:
    """Extract domestic Turkish tracks (SehirId 1..10) from TJK daily page tabs."""
    soup = BeautifulSoup(page_html, "html.parser")
    tracks: list[tuple[int, str]] = []
    seen: set[int] = set()
    for a in soup.select("ul.gunluk-tabs li a[data-sehir-id]"):
        raw_id = a.get("data-sehir-id")
        if not raw_id:
            continue
        try:
            sid = int(str(raw_id).strip())
        except ValueError:
            continue
        if sid in DOMESTIC_SEHIR_IDS and sid not in seen:
            seen.add(sid)
            tracks.append((sid, DOMESTIC_TRACKS[sid]["name"]))
    return tracks


def _safe_int(text: str | None) -> int | None:
    if not text:
        return None
    m = re.search(r"(\d+)", text.strip())
    return int(m.group(1)) if m else None


def _cell_link_or_text(td: Tag | None) -> str:
    if td is None:
        return ""
    a = td.select_one("a")
    return a.get_text(strip=True) if a else td.get_text(strip=True)


def parse_pane_ekuri_map(pane: Tag) -> dict[int, str]:
    """Parse TJK `<span class='tablo-ekuri'>[(3)BABA TUNA,(10)MAVİ DÜŞ] eküridir.</span>` blocks."""
    ekuri_map: dict[int, str] = {}
    group_idx = 0
    for sp in pane.select("span.tablo-ekuri"):
        txt = sp.get_text(" ", strip=True)
        if not txt:
            continue
        for bracket in re.findall(r"\[([^\]]+)\]", txt):
            pnos = [int(x) for x in re.findall(r"\((\d+)\)", bracket)]
            if len(pnos) >= 2:
                group_idx += 1
                label = str(group_idx)
                for pno in pnos:
                    ekuri_map[pno] = label
    return ekuri_map


def parse_city_html(
    html: str,
    *,
    race_date: str | date,
    sehir_id: int | None = None,
    track_name: str | None = None,
    is_results: bool = False,
    source: str = "tjk_live",
) -> list[dict[str, Any]]:
    """Parse a TJK city program or results HTML fragment into canonical race card dicts."""
    resolved_sid = sehir_id if sehir_id in DOMESTIC_SEHIR_IDS else normalize_track_sehir_id(track_name)
    if resolved_sid is None:
        return []
    canonical_track = DOMESTIC_TRACKS[resolved_sid]["name"]
    date_str = race_date.isoformat() if isinstance(race_date, date) else str(race_date)
    raw_hash = hashlib.sha256(html.encode("utf-8", errors="ignore")).hexdigest()[:16]

    soup = BeautifulSoup(html, "html.parser")
    panes = soup.select("div.races-panes > div")
    if not panes:
        # Fallback if a single-race HTML fragment was supplied
        panes = [soup]

    cards: list[dict[str, Any]] = []
    for pane in panes:
        detail = pane.select_one("div.race-details")
        table = pane.select_one("table.tablesorter")
        if detail is None or table is None:
            continue

        race_no_el = detail.select_one("h3.race-no")
        race_cfg_el = detail.select_one("h3.race-config")
        hdr = parse_race_header(
            race_no_el.get_text(" ", strip=True) if race_no_el else "",
            race_cfg_el.get_text(" ", strip=True) if race_cfg_el else "",
        )

        son_800_str = None
        son_800_sec = None
        son_800_div = pane.select_one("div.bsinfo-Son800") if is_results else None
        if son_800_div:
            txt = son_800_div.get_text(" ", strip=True)
            m800 = re.search(r"(\d\.\d{2}\.\d{2})", txt)
            if m800:
                son_800_str = m800.group(1)
                son_800_sec = parse_time_to_seconds(son_800_str)

        payout_text = " ".join(c.get_text(" ", strip=True) for c in pane.select("div.bahisSonucCard"))
        payouts, plase_map = parse_payout_cards(payout_text, hdr["race_number"]) if is_results else ([], {})
        pane_ekuri_map = parse_pane_ekuri_map(pane)

        entries: list[dict[str, Any]] = []
        tbody = table.select_one("tbody") or table
        for idx, tr in enumerate(tbody.select("tr"), start=1):
            if is_results:
                name_td = tr.select_one(f"td.{_R}-AtAdi3") or tr.select_one(f"td.{_R}-AtAdi")
                if name_td is None:
                    continue
                horse_name, embedded_prog_no = extract_clean_horse_name(name_td)
                if not horse_name:
                    continue
                start_gate = _safe_int(tr.select_one(f"td.{_R}-StartId").get_text(strip=True)) if tr.select_one(f"td.{_R}-StartId") else None
                program_no = embedded_prog_no if embedded_prog_no is not None else idx
                finish_td = tr.select_one(f"td.{_R}-SONUCNO")
                time_td = tr.select_one(f"td.{_R}-Derece")
                finish_txt = finish_td.get_text(strip=True) if finish_td else ""
                time_txt = time_td.get_text(strip=True) if time_td else ""
                scratched = is_non_runner(finish_txt) or is_non_runner(time_txt)
                finish_pos = None if scratched else _safe_int(finish_txt)
                finish_sec = None if scratched else parse_time_to_seconds(time_txt)

                age_txt = tr.select_one(f"td.{_R}-Yas").get_text(strip=True) if tr.select_one(f"td.{_R}-Yas") else ""
                age_years, sex, _ = parse_age_sex_breed(age_txt, hdr["race_group"])
                origin_txt = tr.select_one(f"td.{_R}-Baba").get_text(" ", strip=True) if tr.select_one(f"td.{_R}-Baba") else ""
                sire, dam, dam_sire = extract_origin(origin_txt)
                weight_kg = parse_weight_kg(tr.select_one(f"td.{_R}-Kilo").get_text(" ", strip=True) if tr.select_one(f"td.{_R}-Kilo") else None)
                jockey_td = tr.select_one(f"td.{_R}-JokeAdi")
                jockey_name = _cell_link_or_text(jockey_td)
                is_ap = "ap" in (jockey_td.get_text(" ", strip=True).lower() if jockey_td else "") and "apranti" in (jockey_td.get_text(" ", strip=True).lower() if jockey_td else "")
                trainer_name = _cell_link_or_text(tr.select_one(f"td.{_R}-AntronorAdi"))
                owner_name = _cell_link_or_text(tr.select_one(f"td.{_R}-SahipAdi"))
                gny = parse_turkish_amount(tr.select_one(f"td.{_R}-Gny").get_text(strip=True) if tr.select_one(f"td.{_R}-Gny") else None)
                agf_pct, agf_rank, agf_pct_2, agf_rank_2 = extract_agf_pair(tr, _R)
                hp = parse_turkish_amount(tr.select_one(f"td.{_R}-Hc").get_text(strip=True) if tr.select_one(f"td.{_R}-Hc") else None)
                equipment = parse_equipment_cell(name_td)
                ekuri_group = extract_ekuri_group(tr, name_td) or pane_ekuri_map.get(program_no)
                margin_str = extract_margin_str(tr, scratched=scratched)

                entries.append(
                    {
                        "program_no": program_no,
                        "start_gate": start_gate,
                        "tjk_at_id": extract_at_id(name_td),
                        "horse_name": horse_name,
                        "age_years": age_years,
                        "sex": sex,
                        "sire": sire,
                        "dam": dam,
                        "dam_sire": dam_sire,
                        "weight_kg": weight_kg,
                        "jockey_name": jockey_name or None,
                        "is_apprentice": is_ap,
                        "trainer_name": trainer_name or None,
                        "owner_name": owner_name or None,
                        "ekuri_group": ekuri_group,
                        "hp": hp,
                        "equipment": equipment,
                        "agf_pct_1": agf_pct,
                        "agf_rank_1": agf_rank,
                        "agf_pct_2": agf_pct_2,
                        "agf_rank_2": agf_rank_2,
                        "closing_ganyan": gny,
                        "plase_payout_tl": plase_map.get(program_no),
                        "finish_position": finish_pos,
                        "finish_time_str": time_txt or None,
                        "finish_time_sec": finish_sec,
                        "margin_str": margin_str,
                        "scratched": scratched,
                    }
                )
            else:
                name_td = tr.select_one(f"td.{_P}-AtAdi")
                if name_td is None:
                    continue
                horse_name, embedded_prog_no = extract_clean_horse_name(name_td)
                if not horse_name:
                    continue
                sira_td = tr.select_one(f"td.{_P}-SiraId")
                start_td = tr.select_one(f"td.{_P}-StartId")
                program_no = _safe_int(sira_td.get_text(strip=True)) if sira_td else (embedded_prog_no or idx)
                start_gate = _safe_int(start_td.get_text(strip=True)) if start_td else program_no

                age_txt = tr.select_one(f"td.{_P}-Yas").get_text(strip=True) if tr.select_one(f"td.{_P}-Yas") else ""
                age_years, sex, _ = parse_age_sex_breed(age_txt, hdr["race_group"])
                origin_txt = tr.select_one(f"td.{_P}-Baba").get_text(" ", strip=True) if tr.select_one(f"td.{_P}-Baba") else ""
                sire, dam, dam_sire = extract_origin(origin_txt)
                weight_kg = parse_weight_kg(tr.select_one(f"td.{_P}-Kilo").get_text(" ", strip=True) if tr.select_one(f"td.{_P}-Kilo") else None)
                jockey_td = tr.select_one(f"td.{_P}-JokeAdi")
                jockey_name = _cell_link_or_text(jockey_td)
                is_ap = "apranti" in (jockey_td.get_text(" ", strip=True).lower() if jockey_td else "")
                trainer_name = _cell_link_or_text(tr.select_one(f"td.{_P}-AntronorAdi"))
                owner_name = _cell_link_or_text(tr.select_one(f"td.{_P}-SahipAdi"))
                hp = parse_turkish_amount(tr.select_one(f"td.{_P}-Hc").get_text(strip=True) if tr.select_one(f"td.{_P}-Hc") else None)
                kgs = _safe_int(tr.select_one(f"td.{_P}-KGS").get_text(strip=True)) if tr.select_one(f"td.{_P}-KGS") else None
                s20 = _safe_int(tr.select_one(f"td.{_P}-s20").get_text(strip=True)) if tr.select_one(f"td.{_P}-s20") else None
                last6 = tr.select_one(f"td.{_P}-Son6Yaris").get_text(strip=True) if tr.select_one(f"td.{_P}-Son6Yaris") else None
                eid_td = tr.select_one(f"td.{_P}-DERECE")
                eid_str = None
                if eid_td:
                    span = eid_td.select_one("span#aciklamaFancyDrc")
                    raw_eid = span.get_text(strip=True) if span else eid_td.get_text(strip=True)
                    m_eid = re.match(r"([\d.]+)", raw_eid)
                    eid_str = m_eid.group(1) if m_eid else None
                gny = parse_turkish_amount(tr.select_one(f"td.{_P}-Gny").get_text(strip=True) if tr.select_one(f"td.{_P}-Gny") else None)
                agf_pct, agf_rank, agf_pct_2, agf_rank_2 = extract_agf_pair(tr, _P)
                equipment = parse_equipment_cell(name_td)
                ekuri_group = extract_ekuri_group(tr, name_td) or pane_ekuri_map.get(program_no)
                scratched = is_non_runner(name_td.get_text(" ", strip=True)) or is_non_runner(jockey_name)

                entries.append(
                    {
                        "program_no": program_no,
                        "start_gate": start_gate,
                        "tjk_at_id": extract_at_id(name_td),
                        "horse_name": horse_name,
                        "age_years": age_years,
                        "sex": sex,
                        "sire": sire,
                        "dam": dam,
                        "dam_sire": dam_sire,
                        "weight_kg": weight_kg,
                        "jockey_name": jockey_name or None,
                        "is_apprentice": is_ap,
                        "trainer_name": trainer_name or None,
                        "owner_name": owner_name or None,
                        "ekuri_group": ekuri_group,
                        "hp": hp,
                        "kgs": kgs,
                        "s20": s20,
                        "eid_str": eid_str,
                        "eid_sec": parse_time_to_seconds(eid_str),
                        "last_six_str": last6 or None,
                        "equipment": equipment,
                        "agf_pct_1": agf_pct,
                        "agf_rank_1": agf_rank,
                        "agf_pct_2": agf_pct_2,
                        "agf_rank_2": agf_rank_2,
                        "probable_odds": gny,
                        "scratched": scratched,
                    }
                )

        if not entries:
            continue

        cards.append(
            {
                "race_date": date_str,
                "sehir_id": resolved_sid,
                "track_name": canonical_track,
                "race_number": hdr["race_number"],
                "post_time": hdr["post_time"],
                "breed": hdr["breed"],
                "race_group": hdr["race_group"],
                "race_type": hdr["race_type"],
                "distance_m": hdr["distance_m"],
                "surface": hdr["surface"],
                "track_condition": hdr["track_condition"],
                "first_prize_tl": hdr["first_prize_tl"],
                "son_800_str": son_800_str,
                "son_800_sec": son_800_sec,
                "status": "completed" if is_results else "scheduled",
                "source": source,
                "raw_hash": raw_hash,
                "entries": entries,
                "payouts": payouts,
            }
        )

    return cards

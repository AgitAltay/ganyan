"""Tests for TJK HTML parser edge cases, SQLite repository, CSV importer, and DuckDB analytics."""

from __future__ import annotations

from pathlib import Path

from backend.db.analytics import get_analytics_overview, query_historical_stats, refresh_analytics_parquet
from backend.db.repository import assign_altili_legs_for_day, get_db_summary, upsert_race_card
from backend.db.schema import db_session, init_db
from backend.scraper.importer import import_race_csv, import_tjk_html
from backend.scraper.tjk_parser import (
    parse_city_html,
    parse_domestic_track_tabs,
    parse_payout_cards,
    parse_turkish_amount,
    parse_weight_kg,
)

SAMPLE_TABS_HTML = """
<ul class="gunluk-tabs">
  <li><a data-sehir-id="3" href="#">İstanbul</a></li>
  <li><a data-sehir-id="1" href="#">Adana</a></li>
  <li><a data-sehir-id="99" href="#">Gulfstream Park ABD</a></li>
  <li><a data-sehir-id="8" href="#">Şanlıurfa</a></li>
</ul>
"""

SAMPLE_PROGRAM_HTML = """
<div class="races-panes">
  <div>
    <div class="race-details">
      <h3 class="race-no">1. Koşu : 14:30</h3>
      <h3 class="race-config">Handikap 15 / 4 ve Yukarı Araplar, 1400m Kum Normal 1.) 350.000 TL</h3>
    </div>
    <table class="tablesorter">
      <tbody>
        <tr>
          <td class="gunluk-GunlukYarisProgrami-SiraId">4</td>
          <td class="gunluk-GunlukYarisProgrami-AtAdi">
            <a href="../../Query/ConnectedPage/AtKosuBilgileri?1=1&QueryParameter_AtId=109699&Era=today">KAFKAS FIRTINASI(4)</a>
            <sup>KGKapalı gözlük takılacağını ifade eder.</sup>
            <sup>DBDil bağı takılacağını ifade eder.</sup>
          </td>
          <td class="gunluk-GunlukYarisProgrami-Yas">5y k a</td>
          <td class="gunluk-GunlukYarisProgrami-Baba">KAİZBERT (RU) - NAZLI KIZ / TURBO</td>
          <td class="gunluk-GunlukYarisProgrami-Kilo">55+0.70Fazla Kilo</td>
          <td class="gunluk-GunlukYarisProgrami-JokeAdi"><a href="#">A.ÇELİK</a></td>
          <td class="gunluk-GunlukYarisProgrami-SahipAdi"><a href="#">M.KAYA</a></td>
          <td class="gunluk-GunlukYarisProgrami-AntronorAdi"><a href="#">S.DEMİR</a></td>
          <td class="gunluk-GunlukYarisProgrami-StartId">11</td>
          <td class="gunluk-GunlukYarisProgrami-Hc">64</td>
          <td class="gunluk-GunlukYarisProgrami-Son6Yaris">121341</td>
          <td class="gunluk-GunlukYarisProgrami-KGS">18</td>
          <td class="gunluk-GunlukYarisProgrami-s20">19</td>
          <td class="gunluk-GunlukYarisProgrami-DERECE"><span id="aciklamaFancyDrc">1.35.42</span></td>
          <td class="gunluk-GunlukYarisProgrami-Gny">2,45</td>
          <td class="gunluk-GunlukYarisProgrami-AGFORAN">%32,5(1)</td>
        </tr>
        <tr>
          <td class="gunluk-GunlukYarisProgrami-SiraId">7</td>
          <td class="gunluk-GunlukYarisProgrami-AtAdi">
            <a href="../../Query/ConnectedPage/AtKosuBilgileri?1=1&QueryParameter_AtId=110001&Era=today">SKY TURK(7) (USA)</a>
            <sup>SKGStart kutusu gözlüğü takılacağını ifade eder.</sup>
          </td>
          <td class="gunluk-GunlukYarisProgrami-Yas">4y d a</td>
          <td class="gunluk-GunlukYarisProgrami-Baba">TURBO - GÜLHANIM / ÖZGÜNHAN</td>
          <td class="gunluk-GunlukYarisProgrami-Kilo">58,5</td>
          <td class="gunluk-GunlukYarisProgrami-JokeAdi"><a href="#">E.BOZDAĞ</a><sup>APApranti</sup></td>
          <td class="gunluk-GunlukYarisProgrami-SahipAdi"><a href="#">A.YILMAZ</a></td>
          <td class="gunluk-GunlukYarisProgrami-AntronorAdi"><a href="#">K.ARSLAN</a></td>
          <td class="gunluk-GunlukYarisProgrami-StartId">2</td>
          <td class="gunluk-GunlukYarisProgrami-Hc">59</td>
          <td class="gunluk-GunlukYarisProgrami-Son6Yaris">342122</td>
          <td class="gunluk-GunlukYarisProgrami-KGS">14</td>
          <td class="gunluk-GunlukYarisProgrami-s20">16</td>
          <td class="gunluk-GunlukYarisProgrami-DERECE">1.36.10</td>
          <td class="gunluk-GunlukYarisProgrami-Gny">5,80</td>
          <td class="gunluk-GunlukYarisProgrami-AGFORAN">%14(3)</td>
        </tr>
      </tbody>
    </table>
  </div>
</div>
"""

SAMPLE_RESULTS_HTML = """
<div class="races-panes">
  <div>
    <div class="race-details">
      <h3 class="race-no">1. Koşu : 14:30</h3>
      <h3 class="race-config">Handikap 15 / 4 ve Yukarı Araplar, 1400m Kum Normal</h3>
    </div>
    <div class="bsinfo-Son800">Son 800 : 0.54.80 - 0.55.10</div>
    <table class="tablesorter">
      <tbody>
        <tr>
          <td class="gunluk-GunlukYarisSonuclari-SONUCNO">1</td>
          <td class="gunluk-GunlukYarisSonuclari-AtAdi3"><a href="?QueryParameter_AtId=109699">(4)KAFKAS FIRTINASI</a></td>
          <td class="gunluk-GunlukYarisSonuclari-Yas">5y k a</td>
          <td class="gunluk-GunlukYarisSonuclari-Baba">KAİZBERT (RU) - NAZLI KIZ / TURBO</td>
          <td class="gunluk-GunlukYarisSonuclari-Kilo">55+0.70Fazla Kilo</td>
          <td class="gunluk-GunlukYarisSonuclari-JokeAdi"><a href="#">A.ÇELİK</a></td>
          <td class="gunluk-GunlukYarisSonuclari-SahipAdi"><a href="#">M.KAYA</a></td>
          <td class="gunluk-GunlukYarisSonuclari-AntronorAdi"><a href="#">S.DEMİR</a></td>
          <td class="gunluk-GunlukYarisSonuclari-Derece">1.35.12</td>
          <td class="gunluk-GunlukYarisSonuclari-Gny">2,65</td>
          <td class="gunluk-GunlukYarisSonuclari-AGFORAN">%33(1)</td>
          <td class="gunluk-GunlukYarisSonuclari-StartId">11</td>
          <td class="gunluk-GunlukYarisSonuclari-Hc">64</td>
        </tr>
        <tr>
          <td class="gunluk-GunlukYarisSonuclari-SONUCNO">0</td>
          <td class="gunluk-GunlukYarisSonuclari-AtAdi3"><a href="?QueryParameter_AtId=110001">SKY TURK(7) (USA)</a></td>
          <td class="gunluk-GunlukYarisSonuclari-Yas">4y d a</td>
          <td class="gunluk-GunlukYarisSonuclari-Baba">TURBO - GÜLHANIM / ÖZGÜNHAN</td>
          <td class="gunluk-GunlukYarisSonuclari-Kilo">58,5</td>
          <td class="gunluk-GunlukYarisSonuclari-JokeAdi"><a href="#">E.BOZDAĞ</a></td>
          <td class="gunluk-GunlukYarisSonuclari-SahipAdi"><a href="#">A.YILMAZ</a></td>
          <td class="gunluk-GunlukYarisSonuclari-AntronorAdi"><a href="#">K.ARSLAN</a></td>
          <td class="gunluk-GunlukYarisSonuclari-Derece">Koşmaz</td>
          <td class="gunluk-GunlukYarisSonuclari-Gny">-</td>
          <td class="gunluk-GunlukYarisSonuclari-AGFORAN">%14(3)</td>
          <td class="gunluk-GunlukYarisSonuclari-StartId">2</td>
          <td class="gunluk-GunlukYarisSonuclari-Hc">59</td>
        </tr>
      </tbody>
    </table>
    <div class="bahisSonucCard">
      7'Lİ GANYAN 1/2/3/4/5/6/4 125.450,80 TL
      6'LI GANYAN 2/3/4/5/6/4 18.720,50 TL
      GANYAN 4 2,65 TL
      PLASE 4 1,35 TL
      İKİLİ 4/7 14,90 TL
      SIRALI İKİLİ 4/7 29,10 TL
    </div>
  </div>
</div>
"""


def test_domestic_track_filtering():
    tabs = parse_domestic_track_tabs(SAMPLE_TABS_HTML)
    ids = [sid for sid, _ in tabs]
    assert ids == [3, 1, 8]
    assert 99 not in ids


def test_tjk_parser_program_and_results_edge_cases():
    assert parse_weight_kg("55+0.70Fazla Kilo") == 55.7
    assert parse_weight_kg("58,5") == 58.5
    assert parse_turkish_amount("18.720,50") == 18720.50

    prog_cards = parse_city_html(SAMPLE_PROGRAM_HTML, race_date="2026-12-28", sehir_id=3, is_results=False)
    assert len(prog_cards) == 1
    card = prog_cards[0]
    assert card["breed"] == "ARAP"
    assert card["distance_m"] == 1400
    assert card["surface"] == "Kum"
    assert card["first_prize_tl"] == 350000.0
    e0, e1 = card["entries"]
    # Program No vs physical Start Gate separation
    assert e0["program_no"] == 4
    assert e0["start_gate"] == 11
    assert e0["tjk_at_id"] == 109699
    assert e0["horse_name"] == "KAFKAS FIRTINASI"
    assert e0["equipment"] == "KG DB"
    assert e0["weight_kg"] == 55.7
    assert e0["sire"] == "KAİZBERT (RU)"
    assert e0["dam_sire"] == "TURBO"
    assert e0["agf_pct_1"] == 32.5
    assert e0["agf_rank_1"] == 1

    assert e1["program_no"] == 7
    assert e1["start_gate"] == 2
    assert e1["horse_name"] == "SKY TURK (USA)"
    assert e1["equipment"] == "SKG"
    assert e1["is_apprentice"] is True

    res_cards = parse_city_html(SAMPLE_RESULTS_HTML, race_date="2026-12-28", sehir_id=3, is_results=True)
    assert len(res_cards) == 1
    rc = res_cards[0]
    assert rc["son_800_sec"] == 54.8
    re0, re1 = rc["entries"]
    assert re0["program_no"] == 4
    assert re0["start_gate"] == 11
    assert re0["finish_position"] == 1
    assert re0["scratched"] is False
    assert re0["plase_payout_tl"] == 1.35

    assert re1["program_no"] == 7
    assert re1["start_gate"] == 2
    assert re1["scratched"] is True
    assert re1["finish_position"] is None

    # Ensure 7'Lİ GANYAN does not leak into single GANYAN
    payouts, _ = parse_payout_cards(
        "7'Lİ GANYAN 1/2/3/4/5/6/4 125.450,80 TL GANYAN 4 2,65 TL 6'LI GANYAN 2/3/4/5/6/4 18.720,50 TL", 1
    )
    ganyan_rows = [p for p in payouts if p["pool_type"] == "ganyan"]
    assert len(ganyan_rows) == 1
    assert ganyan_rows[0]["payout_tl"] == 2.65
    six_rows = [p for p in payouts if p["pool_type"] == "6li_1"]
    assert len(six_rows) == 1
    assert six_rows[0]["payout_tl"] == 18720.5


def test_db_upsert_csv_import_and_duckdb_analytics(tmp_path: Path):
    db_file = tmp_path / "test_ganyan.sqlite"
    pq_file = tmp_path / "entries.parquet"
    init_db(db_file)

    import_tjk_html(SAMPLE_PROGRAM_HTML, race_date="2026-12-28", track_name="İstanbul", is_results=False, db_path=db_file)
    import_tjk_html(SAMPLE_RESULTS_HTML, race_date="2026-12-28", track_name="İstanbul", is_results=True, db_path=db_file)

    csv_sample = (
        "program_no,horse_name,age,origin,weight,jockey,owner_trainer,venue,file_date,race_no,distance_m,surface,breed,finish_position,closing_ganyan,agf_pct_1\n"
        "1,YILDIRIM HAN KG SK,4y d e,TOROK (IRE) - MELİSA,58,H.KARATAŞ,M.YILMAZ,Ankara,2026-12-27,1,1600,Çim,INGILIZ,1,3.20,28.5\n"
        "2,FOREIGN HORSE,4y d e,GALILEO,58,J.DOE,T.DOE,Gulfstream Park,2026-12-27,1,1600,Çim,INGILIZ,1,2.10,40.0\n"
    )
    imp = import_race_csv(csv_sample, db_path=db_file)
    assert imp["imported_races"] == 1
    assert imp["skipped_foreign_rows"] == 1

    summary = get_db_summary(db_file)
    assert summary["races_total"] == 2
    assert summary["completed_races"] == 2
    assert summary["domestic_tracks_count"] == 10

    refresh_analytics_parquet(db_path=db_file, parquet_path=pq_file)
    stats = query_historical_stats(group_by="track", min_starts=1, db_path=db_file, parquet_path=pq_file)
    assert len(stats) == 2
    overview = get_analytics_overview(db_path=db_file, parquet_path=pq_file)
    assert overview["summary"]["races"] == 2


SAMPLE_EKURI_DUAL_AGF_PROGRAM_HTML = """
<div class="races-panes">
  <div>
    <div class="race-details">
      <h3 class="race-no">4. Koşu : 16:00</h3>
      <h3 class="race-config">Şartlı 4 / 3 ve Yukarı İngilizler, 1400m Çim Normal 1.) 420.000 TL</h3>
    </div>
    <table class="tablesorter">
      <tbody>
        <tr>
          <td class="gunluk-GunlukYarisProgrami-SiraId">1</td>
          <td class="gunluk-GunlukYarisProgrami-AtAdi">
            <a href="?QueryParameter_AtId=200001">GOLDEN ARROW(1)</a>
            <span class="ekuri-icon ekuri-1" title="1. Eküri">1</span>
            <sup>KGKapalı gözlük takılacağını ifade eder.</sup>
          </td>
          <td class="gunluk-GunlukYarisProgrami-Yas">4y d e</td>
          <td class="gunluk-GunlukYarisProgrami-Baba">TOROK (IRE) - STAR LADY / LUXOR</td>
          <td class="gunluk-GunlukYarisProgrami-Kilo">58</td>
          <td class="gunluk-GunlukYarisProgrami-JokeAdi"><a href="#">H.KARATAŞ</a></td>
          <td class="gunluk-GunlukYarisProgrami-SahipAdi"><a href="#">E.YILMAZ</a></td>
          <td class="gunluk-GunlukYarisProgrami-AntronorAdi"><a href="#">M.DEMİR</a></td>
          <td class="gunluk-GunlukYarisProgrami-StartId">3</td>
          <td class="gunluk-GunlukYarisProgrami-Hc">72</td>
          <td class="gunluk-GunlukYarisProgrami-Son6Yaris">112314</td>
          <td class="gunluk-GunlukYarisProgrami-KGS">21</td>
          <td class="gunluk-GunlukYarisProgrami-s20">18</td>
          <td class="gunluk-GunlukYarisProgrami-DERECE">1.22.40</td>
          <td class="gunluk-GunlukYarisProgrami-Gny">2,30</td>
          <td class="gunluk-GunlukYarisProgrami-AGFORAN">%34,5(1)</td>
          <td class="gunluk-GunlukYarisProgrami-AGFORAN">%29,0(2)</td>
        </tr>
        <tr>
          <td class="gunluk-GunlukYarisProgrami-SiraId">2</td>
          <td class="gunluk-GunlukYarisProgrami-AtAdi">
            <a href="?QueryParameter_AtId=200002">SILVER ARROW(2)</a>
            <img src="/static/img/ekuri_1.png" alt="Eküri 1" />
          </td>
          <td class="gunluk-GunlukYarisProgrami-Yas">4y k e</td>
          <td class="gunluk-GunlukYarisProgrami-Baba">TOROK (IRE) - MOON LADY / LUXOR</td>
          <td class="gunluk-GunlukYarisProgrami-Kilo">57,5</td>
          <td class="gunluk-GunlukYarisProgrami-JokeAdi"><a href="#">G.KOCAKAYA</a></td>
          <td class="gunluk-GunlukYarisProgrami-SahipAdi"><a href="#">E.YILMAZ</a></td>
          <td class="gunluk-GunlukYarisProgrami-AntronorAdi"><a href="#">M.DEMİR</a></td>
          <td class="gunluk-GunlukYarisProgrami-StartId">7</td>
          <td class="gunluk-GunlukYarisProgrami-Hc">66</td>
          <td class="gunluk-GunlukYarisProgrami-Son6Yaris">243215</td>
          <td class="gunluk-GunlukYarisProgrami-KGS">16</td>
          <td class="gunluk-GunlukYarisProgrami-s20">15</td>
          <td class="gunluk-GunlukYarisProgrami-DERECE">1.23.10</td>
          <td class="gunluk-GunlukYarisProgrami-Gny">4,50</td>
          <td class="gunluk-GunlukYarisProgrami-AGFORAN">%18,2(3)</td>
          <td class="gunluk-GunlukYarisProgrami-AGFORAN">%21,4(3)</td>
        </tr>
        <tr>
          <td class="gunluk-GunlukYarisProgrami-SiraId">3</td>
          <td class="gunluk-GunlukYarisProgrami-AtAdi">
            <a href="?QueryParameter_AtId=200003">RED STORM(3)</a>
            <sup>2Eküri atı ifade eder.</sup>
            <sup>DBDil bağı takılacağını ifade eder.</sup>
          </td>
          <td class="gunluk-GunlukYarisProgrami-Yas">5y a e</td>
          <td class="gunluk-GunlukYarisProgrami-Baba">VICTORY GALLOP (CAN) - STORM QUEEN</td>
          <td class="gunluk-GunlukYarisProgrami-Kilo">59</td>
          <td class="gunluk-GunlukYarisProgrami-JokeAdi"><a href="#">A.SÖZEN</a></td>
          <td class="gunluk-GunlukYarisProgrami-SahipAdi"><a href="#">K.ARSLAN</a></td>
          <td class="gunluk-GunlukYarisProgrami-AntronorAdi"><a href="#">T.KAYA</a></td>
          <td class="gunluk-GunlukYarisProgrami-StartId">10</td>
          <td class="gunluk-GunlukYarisProgrami-Hc">68</td>
          <td class="gunluk-GunlukYarisProgrami-Son6Yaris">312241</td>
          <td class="gunluk-GunlukYarisProgrami-KGS">25</td>
          <td class="gunluk-GunlukYarisProgrami-s20">17</td>
          <td class="gunluk-GunlukYarisProgrami-DERECE">1.22.90</td>
          <td class="gunluk-GunlukYarisProgrami-Gny">6,10</td>
          <td class="gunluk-GunlukYarisProgrami-AGFORAN">%12,0(4)</td>
          <td class="gunluk-GunlukYarisProgrami-AGFORAN">%14,5(4)</td>
        </tr>
        <tr>
          <td class="gunluk-GunlukYarisProgrami-SiraId">4</td>
          <td class="gunluk-GunlukYarisProgrami-AtAdi">
            <a href="?QueryParameter_AtId=200004">LONE RANGER(4)</a>
          </td>
          <td class="gunluk-GunlukYarisProgrami-Yas">3y d e</td>
          <td class="gunluk-GunlukYarisProgrami-Baba">NATIVE KHAN - NIGHT SONG</td>
          <td class="gunluk-GunlukYarisProgrami-Kilo">55</td>
          <td class="gunluk-GunlukYarisProgrami-JokeAdi"><a href="#">M.KAYA</a></td>
          <td class="gunluk-GunlukYarisProgrami-SahipAdi"><a href="#">S.AK</a></td>
          <td class="gunluk-GunlukYarisProgrami-AntronorAdi"><a href="#">B.CAN</a></td>
          <td class="gunluk-GunlukYarisProgrami-StartId">5</td>
          <td class="gunluk-GunlukYarisProgrami-Hc">60</td>
          <td class="gunluk-GunlukYarisProgrami-Son6Yaris">543216</td>
          <td class="gunluk-GunlukYarisProgrami-KGS">30</td>
          <td class="gunluk-GunlukYarisProgrami-s20">12</td>
          <td class="gunluk-GunlukYarisProgrami-DERECE">1.24.05</td>
          <td class="gunluk-GunlukYarisProgrami-Gny">11,40</td>
          <td class="gunluk-GunlukYarisProgrami-AGFORAN">%6,5(5)</td>
        </tr>
      </tbody>
    </table>
  </div>
</div>
"""

SAMPLE_EKURI_DUAL_AGF_RESULTS_HTML = """
<div class="races-panes">
  <div>
    <div class="race-details">
      <h3 class="race-no">4. Koşu : 16:00</h3>
      <h3 class="race-config">Şartlı 4 / 3 ve Yukarı İngilizler, 1400m Çim Normal</h3>
    </div>
    <div class="bsinfo-Son800">Son 800 : 0.47.60</div>
    <table class="tablesorter">
      <tbody>
        <tr>
          <td class="gunluk-GunlukYarisSonuclari-SONUCNO">1</td>
          <td class="gunluk-GunlukYarisSonuclari-AtAdi3">
            <a href="?QueryParameter_AtId=200001">(1)GOLDEN ARROW</a>
            <span class="ekuri1" title="1. Eküri">1</span>
            <sup>KGKapalı gözlük takılacağını ifade eder.</sup>
          </td>
          <td class="gunluk-GunlukYarisSonuclari-Yas">4y d e</td>
          <td class="gunluk-GunlukYarisSonuclari-Baba">TOROK (IRE) - STAR LADY / LUXOR</td>
          <td class="gunluk-GunlukYarisSonuclari-Kilo">58</td>
          <td class="gunluk-GunlukYarisSonuclari-JokeAdi"><a href="#">H.KARATAŞ</a></td>
          <td class="gunluk-GunlukYarisSonuclari-SahipAdi"><a href="#">E.YILMAZ</a></td>
          <td class="gunluk-GunlukYarisSonuclari-AntronorAdi"><a href="#">M.DEMİR</a></td>
          <td class="gunluk-GunlukYarisSonuclari-Derece">1.22.15</td>
          <td class="gunluk-GunlukYarisSonuclari-Gny">2,40</td>
          <td class="gunluk-GunlukYarisSonuclari-AGFORAN">%35,0(1)</td>
          <td class="gunluk-GunlukYarisSonuclari-AGFORAN">%31,2(1)</td>
          <td class="gunluk-GunlukYarisSonuclari-StartId">3</td>
          <td class="gunluk-GunlukYarisSonuclari-Fark">1,5 Boy</td>
          <td class="gunluk-GunlukYarisSonuclari-Hc">72</td>
        </tr>
        <tr>
          <td class="gunluk-GunlukYarisSonuclari-SONUCNO">2</td>
          <td class="gunluk-GunlukYarisSonuclari-AtAdi3">
            <a href="?QueryParameter_AtId=200002">(2)SILVER ARROW</a>
            <img src="/Content/img/ekuri_1.gif" alt="Eküri" />
          </td>
          <td class="gunluk-GunlukYarisSonuclari-Yas">4y k e</td>
          <td class="gunluk-GunlukYarisSonuclari-Baba">TOROK (IRE) - MOON LADY / LUXOR</td>
          <td class="gunluk-GunlukYarisSonuclari-Kilo">57,5</td>
          <td class="gunluk-GunlukYarisSonuclari-JokeAdi"><a href="#">G.KOCAKAYA</a></td>
          <td class="gunluk-GunlukYarisSonuclari-SahipAdi"><a href="#">E.YILMAZ</a></td>
          <td class="gunluk-GunlukYarisSonuclari-AntronorAdi"><a href="#">M.DEMİR</a></td>
          <td class="gunluk-GunlukYarisSonuclari-Derece">1.22.40</td>
          <td class="gunluk-GunlukYarisSonuclari-Gny">4,60</td>
          <td class="gunluk-GunlukYarisSonuclari-AGFORAN">%18,5(3)</td>
          <td class="gunluk-GunlukYarisSonuclari-AGFORAN">%22,0(2)</td>
          <td class="gunluk-GunlukYarisSonuclari-StartId">7</td>
          <td class="gunluk-GunlukYarisSonuclari-Fark">Burun</td>
          <td class="gunluk-GunlukYarisSonuclari-Hc">66</td>
        </tr>
        <tr>
          <td class="gunluk-GunlukYarisSonuclari-SONUCNO">3</td>
          <td class="gunluk-GunlukYarisSonuclari-AtAdi3">
            <a href="?QueryParameter_AtId=200003">(3)RED STORM</a>
            <sup>Eküri 2</sup>
          </td>
          <td class="gunluk-GunlukYarisSonuclari-Yas">5y a e</td>
          <td class="gunluk-GunlukYarisSonuclari-Baba">VICTORY GALLOP (CAN) - STORM QUEEN</td>
          <td class="gunluk-GunlukYarisSonuclari-Kilo">59</td>
          <td class="gunluk-GunlukYarisSonuclari-JokeAdi"><a href="#">A.SÖZEN</a></td>
          <td class="gunluk-GunlukYarisSonuclari-SahipAdi"><a href="#">K.ARSLAN</a></td>
          <td class="gunluk-GunlukYarisSonuclari-AntronorAdi"><a href="#">T.KAYA</a></td>
          <td class="gunluk-GunlukYarisSonuclari-Derece">1.22.42</td>
          <td class="gunluk-GunlukYarisSonuclari-Gny">6,30</td>
          <td class="gunluk-GunlukYarisSonuclari-AGFORAN">%11,8(4)</td>
          <td class="gunluk-GunlukYarisSonuclari-AGFORAN">%13,9(4)</td>
          <td class="gunluk-GunlukYarisSonuclari-StartId">10</td>
          <td class="gunluk-GunlukYarisSonuclari-Fark">Baş</td>
          <td class="gunluk-GunlukYarisSonuclari-Hc">68</td>
        </tr>
        <tr>
          <td class="gunluk-GunlukYarisSonuclari-SONUCNO">0</td>
          <td class="gunluk-GunlukYarisSonuclari-AtAdi3"><a href="?QueryParameter_AtId=200004">(4)LONE RANGER</a></td>
          <td class="gunluk-GunlukYarisSonuclari-Yas">3y d e</td>
          <td class="gunluk-GunlukYarisSonuclari-Baba">NATIVE KHAN - NIGHT SONG</td>
          <td class="gunluk-GunlukYarisSonuclari-Kilo">55</td>
          <td class="gunluk-GunlukYarisSonuclari-JokeAdi"><a href="#">M.KAYA</a></td>
          <td class="gunluk-GunlukYarisSonuclari-SahipAdi"><a href="#">S.AK</a></td>
          <td class="gunluk-GunlukYarisSonuclari-AntronorAdi"><a href="#">B.CAN</a></td>
          <td class="gunluk-GunlukYarisSonuclari-Derece">Koşmaz</td>
          <td class="gunluk-GunlukYarisSonuclari-Gny">-</td>
          <td class="gunluk-GunlukYarisSonuclari-AGFORAN">%6,5(5)</td>
          <td class="gunluk-GunlukYarisSonuclari-StartId">5</td>
          <td class="gunluk-GunlukYarisSonuclari-Fark">-</td>
          <td class="gunluk-GunlukYarisSonuclari-Hc">60</td>
        </tr>
      </tbody>
    </table>
  </div>
</div>
"""


def test_tjk_parser_ekuri_dual_agf_and_margin(tmp_path: Path):
    prog_cards = parse_city_html(
        SAMPLE_EKURI_DUAL_AGF_PROGRAM_HTML,
        race_date="2026-12-29",
        sehir_id=3,
        is_results=False,
    )
    assert len(prog_cards) == 1
    pe = prog_cards[0]["entries"]
    assert len(pe) == 4

    # Program eküri badges: span, img, sup, and none
    assert pe[0]["ekuri_group"] == "1"
    assert pe[0]["equipment"] == "KG"
    assert pe[0]["agf_pct_1"] == 34.5 and pe[0]["agf_rank_1"] == 1
    assert pe[0]["agf_pct_2"] == 29.0 and pe[0]["agf_rank_2"] == 2

    assert pe[1]["ekuri_group"] == "1"
    assert pe[1]["agf_pct_1"] == 18.2 and pe[1]["agf_rank_1"] == 3
    assert pe[1]["agf_pct_2"] == 21.4 and pe[1]["agf_rank_2"] == 3

    assert pe[2]["ekuri_group"] == "2"
    assert pe[2]["equipment"] == "DB"  # Eküri <sup> must not leak into equipment
    assert pe[2]["agf_pct_2"] == 14.5 and pe[2]["agf_rank_2"] == 4

    assert pe[3]["ekuri_group"] is None
    assert pe[3]["agf_pct_1"] == 6.5 and pe[3]["agf_rank_1"] == 5
    assert pe[3]["agf_pct_2"] is None and pe[3]["agf_rank_2"] is None

    res_cards = parse_city_html(
        SAMPLE_EKURI_DUAL_AGF_RESULTS_HTML,
        race_date="2026-12-29",
        sehir_id=3,
        is_results=True,
    )
    assert len(res_cards) == 1
    re_list = res_cards[0]["entries"]
    assert len(re_list) == 4

    assert re_list[0]["ekuri_group"] == "1"
    assert re_list[0]["agf_pct_1"] == 35.0 and re_list[0]["agf_rank_1"] == 1
    assert re_list[0]["agf_pct_2"] == 31.2 and re_list[0]["agf_rank_2"] == 1
    assert re_list[0]["margin_str"] == "1,5 Boy"

    assert re_list[1]["ekuri_group"] == "1"
    assert re_list[1]["agf_pct_2"] == 22.0 and re_list[1]["agf_rank_2"] == 2
    assert re_list[1]["margin_str"] == "Burun"

    assert re_list[2]["ekuri_group"] == "2"
    assert re_list[2]["margin_str"] == "Baş"

    assert re_list[3]["scratched"] is True
    assert re_list[3]["ekuri_group"] is None
    assert re_list[3]["margin_str"] is None

    # End-to-end persistence in SQLite using tmp_path
    db_file = tmp_path / "ekuri_dual_agf.sqlite"
    init_db(db_file)
    import_tjk_html(
        SAMPLE_EKURI_DUAL_AGF_PROGRAM_HTML,
        race_date="2026-12-29",
        track_name="İstanbul",
        is_results=False,
        db_path=db_file,
    )
    import_tjk_html(
        SAMPLE_EKURI_DUAL_AGF_RESULTS_HTML,
        race_date="2026-12-29",
        track_name="İstanbul",
        is_results=True,
        db_path=db_file,
    )
    with db_session(db_file) as conn:
        db_rows = {
            int(r["program_no"]): dict(r)
            for r in conn.execute("SELECT program_no, ekuri_group, agf_pct_2, agf_rank_2, margin_str FROM race_entries").fetchall()
        }
    assert db_rows[1]["ekuri_group"] == "1"
    assert db_rows[1]["agf_pct_2"] == 31.2
    assert db_rows[1]["agf_rank_2"] == 1
    assert db_rows[1]["margin_str"] == "1,5 Boy"
    assert db_rows[2]["ekuri_group"] == "1"
    assert db_rows[2]["margin_str"] == "Burun"
    assert db_rows[3]["ekuri_group"] == "2"
    assert db_rows[3]["margin_str"] == "Baş"
    assert db_rows[4]["margin_str"] is None


def test_tjk_official_cdn_csv_program_and_results_pairing():
    from backend.scraper.tjk_cdn_csv import parse_tjk_program_csv, parse_tjk_results_csv

    sample_prog_csv = """İzmir;(19. Yarış Günü);31/12/2026
8. Kosu :   18.00;SATIŞ 2/DHÖW; 3 Yaşlı Araplar; 57.00kg; 1600m; Kum;;;;Rekor Derece :1.48.55
İkramiye;;;;;Yetiştirici Primi;;;;
1.)445.000 TL;2.)178.000 TL;3.)89.000 TL;4.)44.500 TL;5.)22.250 TL;
At No;At İsmi;Yaş;Orijin(Baba);Orijin(Anne);Kilo;Jokey Adı;Sahip Adı;Antrenör Adı;St;AGF;H;Son 6 Yarış;KGS;s20;EnİyiDerece
4;YANGIN YERİ KG;3y a  e;DEMİRTURBO;TANKERNECLA;57;Y.GÖKÇE AP;MEHMET AYDOĞAN;A.AYDOĞAN;1;%12.78(3)  %13.10(2);41;K2K1K6K4K4K5;14;16;1:54.10
13;RÜZGAR TINAS KG K DB;3y k  e;MERTADAM;TİGİN;54 +1.70;A.MEH.ALTIN;YILDIRAY KURAK;O.AKTAŞ;2 - DS;%10.41(5)  %11.20(4);49;K4K1K4K7K6K0;13;16;1:53.91
14;KÜÇÜK HASO KG DB SK (Koşmaz);3y k  e;AKARÇAY;HANIMZEYNO;54;Y.Ş.GÜMÜŞ AP;HÜSEYİN ÇELİK;EM.KESKİN;12;%0(16);41;K5K0K0S8K1K0;17;19;
[(4)YANGIN YERİ,(13)RÜZGAR TINAS,] eküridir.
"""

    sample_res_csv = """İzmir;(19. Yarış Günü);31/12/2026
8. Kosu :   18.00;SATIŞ 2/DHÖW; 3 Yaşlı Araplar; 57.00kg; 1600m; Kum;;;;Rekor Derece :1.48.55
İkramiye;;;;;Yetiştirici Primi;;;;
1.)445.000 TL;2.)178.000 TL;3.)89.000 TL;4.)44.500 TL;5.)22.250 TL;
At No;At İsmi;Yaş;Orijin(Baba);Orijin(Anne);Kilo;Jokey Adı;Sahip Adı;Antrenör Adı;St;AGF;H;Derece;Ganyan;Fark
1;RÜZGAR TINAS KG K DB;3y k  e;MERTADAM;TİGİN;54 +1.70;A.MEH.ALTIN;YILDIRAY KURAK;O.AKTAŞ;2;%10.41(5);49;1:53.76;5,00;2 Boy
2;YANGIN YERİ KG;3y a  e;DEMİRTURBO;TANKERNECLA;57;Y.GÖKÇE AP;MEHMET AYDOĞAN;A.AYDOĞAN;1;%12.78(3);41;1:54.08;6,10;Baş
3;KÜÇÜK HASO KG DB SK (Koşmaz);3y k  e;AKARÇAY;HANIMZEYNO;54;Y.Ş.GÜMÜŞ AP;HÜSEYİN ÇELİK;EM.KESKİN;12;%0(16);41;Koşmaz;;
GANYAN(13) :5,00 TL, 2. 6'LI GANYAN(8/4/1/1/6/13) :198.642,37 TL, İKİLİ(4/13) :19,60 TL, PLASE(13) :1,95 TL
"""

    prog_cards = parse_tjk_program_csv(sample_prog_csv, race_date="2026-12-31", sehir_id=2)
    assert len(prog_cards) == 1
    pc = prog_cards[0]
    assert pc["distance_m"] == 1600
    assert pc["first_prize_tl"] == 445000.0
    assert pc["breed"] == "ARAP"
    p_by_no = {e["program_no"]: e for e in pc["entries"]}
    assert p_by_no[13]["horse_name"] == "RÜZGAR TINAS"
    assert p_by_no[13]["weight_kg"] == 55.7
    assert p_by_no[13]["start_gate"] == 2
    assert p_by_no[13]["agf_pct_1"] == 10.41 and p_by_no[13]["agf_pct_2"] == 11.2
    assert p_by_no[13]["ekuri_group"] == "1"
    assert p_by_no[4]["ekuri_group"] == "1"
    assert p_by_no[4]["is_apprentice"] is True and p_by_no[4]["jockey_name"] == "Y.GÖKÇE"
    assert p_by_no[14]["scratched"] is True

    res_cards = parse_tjk_results_csv(sample_res_csv, race_date="2026-12-31", sehir_id=2, program_cards=prog_cards)
    assert len(res_cards) == 1
    rc = res_cards[0]
    r_by_no = {e["program_no"]: e for e in rc["entries"]}
    assert r_by_no[13]["finish_position"] == 1
    assert r_by_no[13]["finish_time_sec"] == 113.76
    assert r_by_no[13]["closing_ganyan"] == 5.0
    assert r_by_no[13]["margin_str"] == "2 Boy"
    assert r_by_no[13]["plase_payout_tl"] == 1.95
    assert r_by_no[13]["kgs"] == 13
    assert r_by_no[4]["finish_position"] == 2
    assert r_by_no[14]["scratched"] is True and r_by_no[14]["finish_position"] is None

    six2 = [p for p in rc["payouts"] if p["pool_type"] == "6li_2"]
    assert len(six2) == 1 and six2[0]["payout_tl"] == 198642.37


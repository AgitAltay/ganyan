---
name: ganyan-daily-analysis
description: >-
  Use this skill to run the complete daily TJK domestic horse-racing analysis pipeline:
  fetch today's domestic program and AGF, compute 62 leakage-free features, run separate
  INGILIZ and ARAP Champion models + Stern-Harville exotics, build 3-tier 6'lı Ganyan
  (Ekonomik / Dengeli / Geniş) and Value Tek/İkili coupons, and publish to the local dashboard.
---

# Günlük TJK Bülten Analizi ve Kupon Üretimi

## Adımlar

1. **Öğrenim Hafızasını Oku**:
   - `memory/lessons_learned.md`, `memory/hippodrome_profiles.md`, `memory/winning_factors_study.md` ve `memory/coupon_retrospective.md` dosyalarını okuyarak aktif BH-FDR hipodrom/pist sapmalarını ve 5/6 kupon kırılma derslerini kontrol et.
2. **Günlük Programı Çek ve Tahmin + Kupon Motorunu Çalıştır**:
   - `ganyan-mcp` araçları mevcutsa sırasıyla `fetch_daily_program`, `run_race_predictions`, `generate_optimal_coupons` çağır; ya da CLI üzerinden tek adımda çalıştır:
     `.\.venv\Scripts\python.exe -m backend.cli daily-run --date <YYYY-MM-DD>`
   - Eğer TJK MerlinCDN `HTTP 429` bekleme süresi aktifse kesinlikle yeniden deneme yağmuru yapma; bekleme bitiş saatini raporla ve mevcut önbellek/veritabanı bülteni ile devam et.
3. **Çıktıları ve Monotonluğu Doğrula**:
   - Her koşuda aktif (koşan) atların `p_combined` toplamının `1.00` olduğunu, `Koşmaz` atların `0.00` olduğunu ve 3 kademeli 6'lı Ganyan kurgularının bütçe tavanlarını aşmadığını doğrula.
   - **Katı Kademe Monotonluğu**: Her ayakta `S_r(EKONOMIK) ⊆ S_r(DENGELI) ⊆ S_r(GENIS)` iç-içe kapsama garantisinin sağlandığını ve kademe inversiyonu olmadığını doğrula.
4. **Türkçe Yönetici Özeti Üret**:
   - Hipodrom bazında günün **Banko (TEK)** önerilerini (`Model %`, `Saf %`, `AGF %`, `Edge %`), **Sahte Favori Riski** taşıyan ayakları, **Ekonomik / Dengeli / Geniş 6'lı Ganyan** şablonlarını ve **Günün Value Tekli / İkili** önerilerini net bir rapor halinde özetle.

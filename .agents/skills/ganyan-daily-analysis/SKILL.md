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
2. **Resmi TJK CSV + Meteoroloji + İnternet Deep Research Akışını Çalıştır**:
   - CLI üzerinden tek adımda çalıştır:
     `.\.venv\Scripts\python.exe -m backend.cli daily-run --date <YYYY-MM-DD>`
   - Bu akış sırasıyla: (a) TJK resmi `medya-cdn.tjk.org` CSV bültenini (2 ondalıklı çift AGF, fazla kilo, eküri, mesafe, ikramiye, `Son 6`) çeker, (b) Open-Meteo hipodrom saatlik hava/yağış verisini ve uygunsa `IdmanIstatistikleri` sabah galoplarını işler, (c) `deep-research` ile açık internet bülten/idman konsensüsünü sınırlandırılmış (`[-0.14, +0.14]`) log-odds sinyali olarak Stage-2 olasılıklarına ekler ve (d) `quality-check` 6'lı bütünlük kapısını doğrular.
   - Yerel etkileşimli oturumlarda ayrıca `search_web` ile günün hipodromuna ait açık yarış bültenlerini ve son dakika idman/padok yorumlarını çapraz kontrol et.
3. **Veri Kalite Kapısını ve Eküri/Monotonluk Kurallarını Doğrula (`quality-check`)**:
   - `.\.venv\Scripts\python.exe -m backend.cli quality-check --date <YYYY-MM-DD>` çıktısında `passed: true`, `zero_synthetic: true`, `complete_altili_agf: true` ve `ekuri_and_monotonicity_clean: true` olduğunu kontrol et.
   - Aynı eküri grubundaki iki atın aynı 6'lı ayağına asla çift yazılmadığını ve her ayakta `S_r(EKONOMIK) ⊆ S_r(DENGELI) ⊆ S_r(GENIS)` garantisinin korunduğunu doğrula.
4. **Türkçe Yönetici Özeti Üret**:
   - Hipodrom bazında günün **Banko (TEK)** önerilerini (`Model %`, `Saf %`, `AGF %`, `Edge %`), **Sahte Favori Riski** taşıyan ayakları, **Ekonomik / Dengeli / Geniş 6'lı Ganyan** şablonlarını ve **Günün Value Tekli / İkili** önerilerini net bir rapor halinde özetle.

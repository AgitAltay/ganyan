---
name: ganyan-post-mortem
description: >-
  Use this skill after domestic TJK races conclude to fetch official race results and payouts,
  settle daily 6'lı Ganyan and Value coupons with official TJK Koşmaz->AGF#1 and Eküri rules,
  compute Brier/Log-Loss/ROI metrics, diagnose miss root causes, and update the n>=30
  self-learning memory files.
---

# Yarış Sonrası Değerlendirme ve Öz-Öğrenme (Post-Mortem)

## Adımlar

1. **Resmi Sonuçları Çek ve Kuponları Değerlendir**:
   - `ganyan-mcp` üzerinden `fetch_race_results`, `evaluate_post_mortem` ve `audit_historical_coupons` araçlarını çalıştır veya CLI ile:
     `.\.venv\Scripts\python.exe -m backend.cli evening-settle --date <YYYY-MM-DD>`
     `.\.venv\Scripts\python.exe -m backend.cli coupon-audit`
2. **Kök Neden, Kalibrasyon ve Kupon Öz-Denetim İncelemesi**:
   - Her hipodrom için üretilen `Brier Skoru`, `Log-Loss`, `Top-1 / Top-3 İsabet`, `Banko İsabeti`, `Kupon ROI (%)` ve `error_breakdown` (`TEMPO_YANILGISI`, `PIST_NEM_SAPMASI`, `SAHTE_AGF_FAVORISI`, `KULVAR_DEZAVANTAJI`, `SINIF_IDMAN_SURPRIZI`) dağılımını incele.
   - `memory/coupon_retrospective.md` çıktısından `EKONOMIK ⊆ DENGELI ⊆ GENIS` monotonluk ihlali (`0` olmalı), `5/6` tek ayaktan yatan kuponların karşı-olgusal kurtarma maliyetleri ve kazananın model sırası dağılımını incele.
3. **Aşırı Uyum ve BH-FDR Koruması Doğrulaması**:
   - `.\.venv\Scripts\python.exe -m backend.cli mine-factors` ile 10 faktörlü istatistik madenciliğini yenile; `memory/winning_factors_study.md`, `memory/lessons_learned.md` ve `memory/hippodrome_profiles.md` dosyalarının güncellendiğini doğrula.
   - Yalnızca üçlü kapıyı (`n >= 30`, `|fark| >= %5` ve Benjamini-Hochberg `q <= 0.10`) geçen kuralların aktif olduğunu kontrol et.
4. **Akşam Öz-Eleştiri Raporu Sun**:
   - Neyi doğru yaptık (tutan bankolar, yakalanan value sürprizler), nerede yanıldık (yatan ayakların teknik gerekçeleri) ve sistemin yeni öğrendiği doğrulanmış istatistiksel bulguları Türkçe özetle.

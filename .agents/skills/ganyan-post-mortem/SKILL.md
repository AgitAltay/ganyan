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
   - `ganyan-mcp` üzerinden `fetch_race_results` ve `evaluate_post_mortem` araçlarını çalıştır veya CLI ile:
     `.\.venv\Scripts\python.exe -m backend.cli evening-settle --date <YYYY-MM-DD>`
2. **Kök Neden ve Kalibrasyon İncelemesi**:
   - Her hipodrom için üretilen `Brier Skoru`, `Log-Loss`, `Top-1 / Top-3 İsabet`, `Banko İsabeti`, `Kupon ROI (%)` ve `error_breakdown` (`TEMPO_YANILGISI`, `PIST_NEM_SAPMASI`, `SAHTE_AGF_FAVORISI`, `KULVAR_DEZAVANTAJI`, `SINIF_IDMAN_SURPRIZI`) dağılımını incele.
3. **Aşırı Uyum (Overfitting) Koruması Doğrulaması**:
   - `memory/lessons_learned.md` dosyasının güncellendiğini ve yalnızca `n >= 30` ile `|fark| >= %5` koşulunu sağlayan kuralların aktif olduğunu kontrol et.
4. **Akşam Öz-Eleştiri Raporu Sun**:
   - Neyi doğru yaptık (tutan bankolar, yakalanan value sürprizler), nerede yanıldık (yatan ayakların teknik gerekçeleri) ve sistemin yeni öğrendiği doğrulanmış istatistiksel bulguları Türkçe özetle.

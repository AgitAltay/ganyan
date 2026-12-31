---
name: ganyan-historical-research
description: >-
  Use this skill to investigate historical Turkish domestic horse-racing patterns across
  hippodromes, surfaces, breeds (INGILIZ vs ARAP), distances, start gates, sires, and
  jockey-trainer combinations using the DuckDB Parquet analytics engine or resumable backfill.
---

# Geçmiş Yarış ve İstatistik Madenciliği

## Adımlar

1. **Veri Kapsamını ve Arşivi Kontrol Et**:
   - `.\.venv\Scripts\python.exe -m backend.cli stats` komutuyla tarih aralığını, toplam koşu sayısını ve veri kaynağını kontrol et.
   - Eksik geçmiş günler için nazik/checkpoint'li arşiv çekimi gerekiyorsa:
     `.\.venv\Scripts\python.exe -m backend.cli backfill --years 2 --max-days 14`
2. **DuckDB Çok Boyutlu Analiz Çalıştır**:
   - `ganyan-mcp` üzerindeki `query_historical_stats` aracını veya CLI'ı kullan:
     `.\.venv\Scripts\python.exe -m backend.cli stats --group-by start_gate --track Şanlıurfa --surface Kum`
   - Desteklenen `group_by` kırılımları: `start_gate`, `track`, `surface`, `breed`, `distance_bucket`, `sire`, `jockey`, `trainer`, `jockey_trainer`, `agf_rank`, `track_condition`.
3. **İstatistiksel Anlamlılık Kuralı**:
   - `starts < 30` olan küçük örneklemleri kesin kural olarak sunma; mutlaka örneklem sayısını (`n`), kazanma yüzdesini, tabela yüzdesini ve düz bahis ROI'sini birlikte raporla.

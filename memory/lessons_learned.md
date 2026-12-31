# Öğrenilmiş İstatistiksel Dersler (`lessons_learned.md`)

> Son Güncelleme: `2026-12-31T16:03:21Z` | Aşırı Uyum ve Çoklu Test (FDR) Koruması: Yalnızca **`n >= 30`**, **`|fark| >= %5`** ve **Benjamini-Hochberg `q <= 0.10`** üçlü eşiğini geçen kalıplar aktif kural olarak uygulanır.

## Aktif FDR Doğrulanmış Kurallar

| Kural Anahtarı | n | Gerçekleşen % | Beklenen % | Fark (Δ) | z | FDR q | ROI % | Log-Odds Düzeltme |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `elazığ_kum_arap_inside_gate_sprint` | 214 | %18.7 | %10.9 | +7.8p | +3.92 | 0.0042 | +34.8% | `+0.109` |
| `istanbul_çim_arap_heavy_weight_arap` | 185 | %14.6 | %7.6 | +7.0p | +3.85 | 0.0042 | -30.2% | `+0.099` |
| `ankara_kum_arap_inside_gate_sprint` | 215 | %14.9 | %7.9 | +6.9p | +3.91 | 0.0042 | -3.2% | `+0.097` |
| `istanbul_çim_arap_inside_gate_sprint` | 163 | %12.9 | %6.9 | +5.9p | +3.23 | 0.0255 | -48.0% | `+0.083` |

- **`elazığ_kum_arap_inside_gate_sprint`** (log-odds: `+0.109`, FDR `q=0.0042`): Elazığ Kum (ARAP): 1500m ve altı koşularda iç kulvar (1-3) avantajı/sapması — Örneklem n=214, Beklenen %10.9 vs Gerçekleşen %18.7 (Fark +7.8 puan, z=+3.92, p=9.02e-05, FDR q=0.0042, ROI=+34.8%).
- **`istanbul_çim_arap_heavy_weight_arap`** (log-odds: `+0.099`, FDR `q=0.0042`): İstanbul Çim (ARAP): Arap atlarında yüksek sıklet (>= 59.5 kg) etkisi — Örneklem n=185, Beklenen %7.6 vs Gerçekleşen %14.6 (Fark +7.0 puan, z=+3.85, p=0.0001, FDR q=0.0042, ROI=-30.2%).
- **`ankara_kum_arap_inside_gate_sprint`** (log-odds: `+0.097`, FDR `q=0.0042`): Ankara Kum (ARAP): 1500m ve altı koşularda iç kulvar (1-3) avantajı/sapması — Örneklem n=215, Beklenen %7.9 vs Gerçekleşen %14.9 (Fark +6.9 puan, z=+3.91, p=9.21e-05, FDR q=0.0042, ROI=-3.2%).
- **`istanbul_çim_arap_inside_gate_sprint`** (log-odds: `+0.083`, FDR `q=0.0255`): İstanbul Çim (ARAP): 1500m ve altı koşularda iç kulvar (1-3) avantajı/sapması — Örneklem n=163, Beklenen %6.9 vs Gerçekleşen %12.9 (Fark +5.9 puan, z=+3.23, p=0.0012, FDR q=0.0255, ROI=-48.0%).

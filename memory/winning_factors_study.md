# Geçmiş Yarışlarda Kazanan Atların Matematiksel ve İstatistiksel Faktör Analizi

> Son Güncelleme: `2026-12-31T14:44:43Z` | Tamamlanan Koşu: **2940** | Aktif Start: **29210** | Modellenmiş Start: **16760**
> Çoklu Test ve Aşırı Uyum Koruması: Poisson-Binomial z-testi + **Benjamini-Hochberg FDR** (Aktif kural eşiği: `n >= 30`, `|Δ| >= %5`, `q <= 0.10`).

## 1. Irk Karşılaştırması (`INGILIZ` vs `ARAP`)

| Irk | Koşu | Start | AGF #1 Kazanma % | Sürpriz % (AGF 4+) | İç Kulvar (<=1500m) % | Dış Kulvar (<=1500m) % | Ort. Kazanan Ganyan |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| INGILIZ | 1455 | 14446 | %22.5 | %48.2 | %11.0 (n=2207) | %9.3 (n=1469) | 9.06 |
| ARAP | 1485 | 14764 | %27.1 | %42.3 | %11.0 (n=2226) | %8.3 (n=1482) | 8.49 |

## 2. Pist Bazlı Dağılım (`Kum` / `Çim` / `Sentetik`)

| Pist | Koşu | Start | AGF #1 Kazanma % | Sürpriz % (AGF 4+) | İç Kulvar (<=1500m) % | Dış Kulvar (<=1500m) % | Ort. Kazanan Ganyan |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Kum | 1588 | 15810 | %26.1 | %44.9 | %11.9 (n=2438) | %8.1 (n=1615) | 8.76 |
| Çim | 1044 | 10355 | %25.1 | %44.1 | %9.5 (n=1521) | %10.1 (n=1011) | 8.65 |
| Sentetik | 308 | 3045 | %17.3 | %51.0 | %11.2 (n=474) | %8.3 (n=325) | 9.20 |

## 3. 10 Kantitatif Faktör İstatistiksel Analiz Tablosu (Genel + BH FDR)

| Faktör | Açıklama | n | Gerçekleşen % | Beklenen % | Fark (Δ) | z-Skoru | p-Değeri | FDR q-Değeri | Düz Bahis ROI % | Durum |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `inside_gate_sprint` | 1500m ve altı koşularda iç kulvar (1-3) avantajı/sapması | 4433 | %11.0 | %10.2 | +0.8p | +1.89 | 0.0590 | 0.5306 | -7.6% | Eşik Altı |
| `outside_gate_sprint` | 1500m ve altı koşularda dış kulvar (9+) dezavantajı/sapması | 2951 | %8.8 | %9.2 | -0.4p | -0.74 | 0.4576 | 0.8236 | -15.4% | Eşik Altı |
| `lone_speed_kacak` | Kaçak (önde giden) koşu stilinin gerçekleşen vs beklenen kazanma farkı | 3817 | %13.4 | %13.4 | -0.0p | -0.05 | 0.9597 | 0.9886 | -9.9% | Eşik Altı |
| `wet_track_pedigree` | Ağır/ıslak/nemli pistte güçlü pedigri (pedigree_score >= 60) avantajı | 239 | %11.7 | %11.7 | +0.0p | +0.01 | 0.9886 | 0.9886 | +21.0% | Eşik Altı |
| `class_drop_edge` | Yüksek form ve idman ivmesi (form_workout_score >= 68) etkisi | 2220 | %22.5 | %21.7 | +0.8p | +0.97 | 0.3324 | 0.8236 | +7.8% | Eşik Altı |
| `fresh_14_28d` | İdeal dinlenme aralığı (14-28 gün KGS) tazelik avantajı | 356 | %12.9 | %10.5 | +2.4p | +1.54 | 0.1244 | 0.5599 | -7.5% | Eşik Altı |
| `layoff_60d_penalty` | Uzun ara (KGS >= 60 gün) sonrası kondisyon sapması | 0 | %0.0 | %0.0 | +0.0p | +0.00 | 1.0000 | 1.0000 | - | Yetersiz n |
| `equip_change_lift` | Kapalı gözlük (KG) veya dil bağı (DB) donanım etkisi | 17866 | %10.0 | %10.1 | -0.1p | -0.24 | 0.8138 | 0.9886 | -13.8% | Eşik Altı |
| `heavy_weight_arap` | Arap atlarında yüksek sıklet (>= 59.5 kg) etkisi | 125 | %28.8 | %29.4 | -0.6p | -0.16 | 0.8758 | 0.9886 | +3.9% | Eşik Altı |
| `false_agf_favorite` | Sahte AGF #1 favorisi (edge_pct <= -18%) kırılma sinyali | 1051 | %22.1 | %21.1 | +1.0p | +0.83 | 0.4092 | 0.8236 | -36.7% | Eşik Altı |

## 4. Irk × Pist ve Hipodrom × Pist Bazlı Öne Çıkan FDR Bulguları

- **`false_agf_favorite` · İzmir Çim (ARAP)**: n=41, Gerçekleşen %46.3 vs Beklenen %23.8 (Δ=+22.6p, z=+3.49, q=0.0885, ROI=+19.7%).

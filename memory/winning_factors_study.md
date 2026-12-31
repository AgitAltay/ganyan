# Geçmiş Yarışlarda Kazanan Atların Matematiksel ve İstatistiksel Faktör Analizi

> Son Güncelleme: `2026-12-31T16:03:21Z` | Tamamlanan Koşu: **2808** | Aktif Start: **31666** | Modellenmiş Start: **18302**
> Çoklu Test ve Aşırı Uyum Koruması: Poisson-Binomial z-testi + **Benjamini-Hochberg FDR** (Aktif kural eşiği: `n >= 30`, `|Δ| >= %5`, `q <= 0.10`).

## 1. Irk Karşılaştırması (`INGILIZ` vs `ARAP`)

| Irk | Koşu | Start | AGF #1 Kazanma % | Sürpriz % (AGF 4+) | İç Kulvar (<=1500m) % | Dış Kulvar (<=1500m) % | Ort. Kazanan Ganyan |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| INGILIZ | 1536 | 16064 | %37.8 | %34.6 | %12.4 (n=3040) | %7.1 (n=2302) | 6.07 |
| ARAP | 1272 | 15602 | %35.8 | %42.0 | %10.9 (n=2738) | %7.3 (n=3163) | 6.99 |

## 2. Pist Bazlı Dağılım (`Kum` / `Çim` / `Sentetik`)

| Pist | Koşu | Start | AGF #1 Kazanma % | Sürpriz % (AGF 4+) | İç Kulvar (<=1500m) % | Dış Kulvar (<=1500m) % | Ort. Kazanan Ganyan |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Kum | 1712 | 18258 | %33.5 | %36.8 | %12.3 (n=3336) | %6.5 (n=3039) | 6.56 |
| Çim | 574 | 6899 | %44.2 | %38.5 | %11.7 (n=1096) | %7.3 (n=1004) | 6.22 |
| Sentetik | 522 | 6509 | %39.7 | %41.2 | %10.2 (n=1346) | %8.7 (n=1422) | 6.58 |

## 3. 10 Kantitatif Faktör İstatistiksel Analiz Tablosu (Genel + BH FDR)

| Faktör | Açıklama | n | Gerçekleşen % | Beklenen % | Fark (Δ) | z-Skoru | p-Değeri | FDR q-Değeri | Düz Bahis ROI % | Durum |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `inside_gate_sprint` | 1500m ve altı koşularda iç kulvar (1-3) avantajı/sapması | 5778 | %11.7 | %9.7 | +1.9p | +5.38 | 7.29e-08 | 3.56e-07 | -31.3% | Eşik Altı |
| `outside_gate_sprint` | 1500m ve altı koşularda dış kulvar (9+) dezavantajı/sapması | 5465 | %7.2 | %7.0 | +0.2p | +0.56 | 0.5727 | 0.5917 | -41.1% | Eşik Altı |
| `lone_speed_kacak` | Kaçak (önde giden) koşu stilinin gerçekleşen vs beklenen kazanma farkı | 4744 | %12.7 | %11.5 | +1.1p | +2.66 | 0.0077 | 0.0174 | -39.0% | Eşik Altı |
| `wet_track_pedigree` | Ağır/ıslak/nemli pistte güçlü pedigri (pedigree_score >= 60) avantajı | 0 | %0.0 | %0.0 | +0.0p | +0.00 | 1.0000 | 1.0000 | - | Yetersiz n |
| `class_drop_edge` | Yüksek form ve idman ivmesi (form_workout_score >= 68) etkisi | 1732 | %15.6 | %15.2 | +0.4p | +0.54 | 0.5917 | 0.5917 | -29.1% | Eşik Altı |
| `fresh_14_28d` | İdeal dinlenme aralığı (14-28 gün KGS) tazelik avantajı | 13846 | %11.2 | %10.0 | +1.3p | +5.37 | 7.91e-08 | 3.56e-07 | -32.5% | Eşik Altı |
| `layoff_60d_penalty` | Uzun ara (KGS >= 60 gün) sonrası kondisyon sapması | 2211 | %5.5 | %6.0 | -0.5p | -1.04 | 0.2968 | 0.3816 | -62.4% | Eşik Altı |
| `equip_change_lift` | Kapalı gözlük (KG) veya dil bağı (DB) donanım etkisi | 26265 | %9.6 | %8.7 | +0.9p | +5.25 | 1.49e-07 | 4.46e-07 | -36.8% | Eşik Altı |
| `heavy_weight_arap` | Arap atlarında yüksek sıklet (>= 59.5 kg) etkisi | 2571 | %11.6 | %10.6 | +0.9p | +1.60 | 0.1096 | 0.1973 | -33.9% | Eşik Altı |
| `false_agf_favorite` | Sahte AGF #1 favorisi (edge_pct <= -18%) kırılma sinyali | 1476 | %31.8 | %30.2 | +1.7p | +1.47 | 0.1412 | 0.2118 | -32.9% | Eşik Altı |

## 4. Irk × Pist ve Hipodrom × Pist Bazlı Öne Çıkan FDR Bulguları

- **`inside_gate_sprint` · Elazığ Kum (ARAP)**: n=214, Gerçekleşen %18.7 vs Beklenen %10.9 (Δ=+7.8p, z=+3.92, q=0.0039, ROI=+34.8%).
- **`heavy_weight_arap` · İstanbul Çim (ARAP)**: n=185, Gerçekleşen %14.6 vs Beklenen %7.6 (Δ=+7.0p, z=+3.85, q=0.0039, ROI=-30.2%).
- **`inside_gate_sprint` · Ankara Kum (ARAP)**: n=215, Gerçekleşen %14.9 vs Beklenen %7.9 (Δ=+6.9p, z=+3.91, q=0.0039, ROI=-3.2%).
- **`inside_gate_sprint` · İstanbul Çim (ARAP)**: n=163, Gerçekleşen %12.9 vs Beklenen %6.9 (Δ=+5.9p, z=+3.23, q=0.0294, ROI=-48.0%).
- **`false_agf_favorite` · GENEL Sentetik (INGILIZ)**: n=236, Gerçekleşen %36.9 vs Beklenen %30.2 (Δ=+6.6p, z=+2.36, q=0.0973, ROI=-30.3%).

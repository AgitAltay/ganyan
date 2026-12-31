# Geçmiş Kupon Retrospektif Denetim Raporu (`coupon_retrospective.md`)

> Üretim Zamanı: `2026-12-31T16:03:21Z` | Sonuçlanmış Kupon: **588** | 6'lı Ganyan Kartı: **117**

## 1. Kademe Bazlı Performans ve Bacak Dağılımı

| Kademe | Adet | İsabet | İsabet % | Toplam Yatırım (TL) | Toplam Kazanç (TL) | Net K/Z (TL) | ROI % | 6/6 | 5/6 | 4/6 | <=3/6 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **EKONOMIK** | 117 | 7 | %6.0 | 17,370.00 | 32,977.36 | +15,607.36 | %+89.8 | 7 | 19 | 39 | 52 |
| **DENGELI** | 117 | 10 | %8.6 | 56,796.25 | 47,429.48 | -9,366.77 | %-16.5 | 10 | 24 | 41 | 42 |
| **GENIS** | 117 | 15 | %12.8 | 173,183.75 | 104,096.71 | -69,087.04 | %-39.9 | 15 | 32 | 39 | 31 |
| **VALUE_TEK** | 116 | 33 | %28.4 | 14,100.00 | 9,522.50 | -4,577.50 | %-32.5 | - | - | - | - |
| **VALUE_IKILI** | 121 | 54 | %44.6 | 18,150.00 | 18,511.50 | +361.50 | %+2.0 | - | - | - | - |

## 2. Kademe Monotonluğu ve İnversiyon Denetimi (`EKONOMIK ⊆ DENGELI ⊆ GENIS`)

- **Kazanma İnversiyonu Sayısı**: `0`
- **Alt-Küme Kuralı İhlal Edilen Kart Sayısı**: `0`

_Hiçbir kartta kazanma kademesi inversiyonu tespit edilmedi._

## 3. Kaçan 6'lı Ayakların Kantitatif Kırılımı

Toplam incelenen 6'lı ayağı: **2106** | Kaçan ayak: **749**

### 3.1 Ayak Stratejisine Göre Kayıp Oranı

| Strateji | Toplam Ayak | Kaçan Ayak | Yatış Oranı % | Tüm Kayıplardaki Payı % |
| :--- | ---: | ---: | ---: | ---: |
| TEK (BANKO) | 506 | 289 | %57.1 | %38.6 |
| DAR ÇATI | 588 | 237 | %40.3 | %31.6 |
| GENİŞ | 1012 | 223 | %22.0 | %29.8 |

### 3.2 Kaçan Ayaklarda Kazanan Atın Model Sırası ve AGF Sırası

| Sıra | Model Sırası (Adet / %) | AGF Sırası (Adet / %) |
| :--- | ---: | ---: |
| **1** | 1 (%0.1) | 3 (%0.4) |
| **2** | 101 (%13.5) | 109 (%14.6) |
| **3** | 95 (%12.7) | 78 (%10.4) |
| **4** | 88 (%11.8) | 123 (%16.4) |
| **5** | 127 (%17.0) | 121 (%16.1) |
| **6+** | 319 (%42.6) | 294 (%39.2) |
| **unknown** | 18 (%2.4) | 21 (%2.8) |

### 3.3 Kaçan Ayaklarda Kazanan Atın Tempo Stili ve Edge Dağılımı

| Tempo Stili | Adet | Pay % |
| :--- | ---: | ---: |
| TAKIPCI | 338 | %45.1 |
| KACAK | 222 | %29.6 |
| BEKLEME | 171 | %22.8 |
| BILINMIYOR | 18 | %2.4 |

| Edge Aralığı | Adet | Pay % |
| :--- | ---: | ---: |
| negative (<-10%) | 276 | %36.9 |
| neutral (-10% to +10%) | 107 | %14.3 |
| mild_value (+10% to +25%) | 57 | %7.6 |
| strong_value (+25% to +50%) | 70 | %9.3 |
| extreme_value (>=+50%) | 218 | %29.1 |
| unknown | 21 | %2.8 |

## 4. Tek Ayaktan Yatan (5/6) Kuponlar ve Karşı-Olgusal Kurtarma Analizi (75 Kupon)

| Tarih | Hipodrom | Kademe | Yatan Ayak | Strateji | Kazanan At | Model Sırası | Ek At | Ek Maliyet (TL) | Resmi 6'lı İkramiye (TL) |
| :--- | :--- | :--- | ---: | :--- | :--- | ---: | ---: | ---: | ---: |
| 2026-11-03 | Adana | GENIS | 5. Ayak (8. Koşu) | GENİŞ | #4 SOSAN AĞA | 9 | 5 | 1,837.50 | 356,865.62 |
| 2026-11-04 | İstanbul | GENIS | 2. Ayak (5. Koşu) | GENİŞ | #15 ARAM SAMSAM | 8 | 1 | 187.50 | 10,017.93 |
| 2026-11-07 | Ankara | DENGELI | 1. Ayak (3. Koşu) | TEK (BANKO) | #3 ANGLE RISING | 3 | 2 | 900.00 | 22,511.62 |
| 2026-11-07 | Ankara | EKONOMIK | 1. Ayak (3. Koşu) | TEK (BANKO) | #3 ANGLE RISING | 3 | 2 | 300.00 | 22,511.62 |
| 2026-11-07 | Ankara | GENIS | 1. Ayak (3. Koşu) | TEK (BANKO) | #3 ANGLE RISING | 3 | 2 | 3,000.00 | 22,511.62 |
| 2026-11-10 | Adana | DENGELI | 5. Ayak (8. Koşu) | DAR ÇATI | #5 ERDİ BEY | 4 | 2 | 480.00 | 9,027.00 |
| 2026-11-10 | Adana | EKONOMIK | 5. Ayak (8. Koşu) | DAR ÇATI | #5 ERDİ BEY | 4 | 2 | 135.00 | 9,027.00 |
| 2026-11-10 | Adana | GENIS | 5. Ayak (8. Koşu) | DAR ÇATI | #5 ERDİ BEY | 4 | 1 | 500.00 | 9,027.00 |
| 2026-11-11 | Elazığ | GENIS | 2. Ayak (4. Koşu) | DAR ÇATI | #12 GÖZE ÇARPAN | 6 | 4 | 3,000.00 | 36,318.45 |
| 2026-11-11 | İstanbul | GENIS | 5. Ayak (8. Koşu) | TEK (BANKO) | #1 ATEŞİZİ | 3 | 2 | 3,000.00 | 17,909.18 |
| 2026-11-12 | Ankara | DENGELI | 3. Ayak (6. Koşu) | GENİŞ | #3 DERTSAÇANKIZ | 6 | 2 | 250.00 | 15,398.93 |
| 2026-11-12 | Ankara | EKONOMIK | 3. Ayak (6. Koşu) | DAR ÇATI | #3 DERTSAÇANKIZ | 6 | 3 | 150.00 | 15,398.93 |
| 2026-11-12 | Ankara | GENIS | 3. Ayak (6. Koşu) | GENİŞ | #3 DERTSAÇANKIZ | 6 | 2 | 750.00 | 15,398.93 |
| 2026-11-13 | İstanbul | DENGELI | 6. Ayak (9. Koşu) | DAR ÇATI | #11 DANCING KING | 6 | 4 | 960.00 | 1,360.56 |
| 2026-11-13 | İstanbul | EKONOMIK | 6. Ayak (9. Koşu) | DAR ÇATI | #11 DANCING KING | 6 | 4 | 300.00 | 1,360.56 |
| 2026-11-13 | İstanbul | GENIS | 6. Ayak (9. Koşu) | GENİŞ | #11 DANCING KING | 6 | 2 | 720.00 | 1,360.56 |
| 2026-11-14 | İzmir | EKONOMIK | 4. Ayak (6. Koşu) | TEK (BANKO) | #2 GOLDEN CITY | 2 | 1 | 150.00 | 4,613.75 |
| 2026-11-17 | Adana | DENGELI | 4. Ayak (5. Koşu) | GENİŞ | #11 ORÇUNTAY | 8 | 3 | 300.00 | 9,092.62 |
| 2026-11-17 | Adana | EKONOMIK | 4. Ayak (5. Koşu) | GENİŞ | #11 ORÇUNTAY | 8 | 4 | 150.00 | 9,092.62 |
| 2026-11-18 | İstanbul | DENGELI | 3. Ayak (6. Koşu) | GENİŞ | #4 PESENHAN | 7 | 1 | 75.00 | 17,163.43 |
| 2026-11-18 | İstanbul | GENIS | 3. Ayak (6. Koşu) | GENİŞ | #4 PESENHAN | 7 | 1 | 250.00 | 17,163.43 |
| 2026-11-19 | Antalya | DENGELI | 5. Ayak (7. Koşu) | DAR ÇATI | #4 NINE TREES | 3 | 1 | 250.00 | 6,324.43 |
| 2026-11-19 | Antalya | EKONOMIK | 5. Ayak (7. Koşu) | TEK (BANKO) | #4 NINE TREES | 3 | 2 | 300.00 | 6,324.43 |
| 2026-11-19 | İzmir | DENGELI | 5. Ayak (6. Koşu) | TEK (BANKO) | #2 ÇORLİ | 5 | 4 | 2,000.00 | 208,072.75 |
| 2026-11-19 | İzmir | GENIS | 5. Ayak (6. Koşu) | TEK (BANKO) | #2 ÇORLİ | 5 | 4 | 6,000.00 | 208,072.75 |
| 2026-11-21 | Adana | GENIS | 3. Ayak (6. Koşu) | TEK (BANKO) | #3 DRAGON KINGDOM | 7 | 6 | 9,000.00 | 142,560.56 |
| 2026-11-21 | İstanbul | GENIS | 1. Ayak (3. Koşu) | TEK (BANKO) | #2 EL QUIQUE | 3 | 2 | 2,880.00 | 3,065.37 |
| 2026-11-23 | Bursa | GENIS | 5. Ayak (8. Koşu) | GENİŞ | #7 MANGAL DAĞI | 7 | 2 | 600.00 | 41,753.68 |
| 2026-11-27 | İzmir | GENIS | 5. Ayak (5. Koşu) | TEK (BANKO) | #2 KIRKLAR DAĞI | 2 | 1 | 1,500.00 | 34,205.43 |
| 2026-11-29 | İzmir | DENGELI | 3. Ayak (4. Koşu) | GENİŞ | #2 BABA KUNTER | 7 | 3 | 360.00 | 66,177.56 |
| 2026-11-29 | İzmir | EKONOMIK | 3. Ayak (4. Koşu) | DAR ÇATI | #2 BABA KUNTER | 7 | 5 | 375.00 | 66,177.56 |
| 2026-11-29 | İzmir | GENIS | 3. Ayak (4. Koşu) | GENİŞ | #2 BABA KUNTER | 7 | 2 | 490.00 | 66,177.56 |
| 2026-12-01 | Antalya | DENGELI | 1. Ayak (2. Koşu) | TEK (BANKO) | #6 KÖKŞUBAR | 6 | 5 | 2,250.00 | 11,609.25 |
| 2026-12-01 | Antalya | EKONOMIK | 1. Ayak (2. Koşu) | TEK (BANKO) | #6 KÖKŞUBAR | 6 | 5 | 750.00 | 11,609.25 |
| 2026-12-01 | Antalya | GENIS | 1. Ayak (2. Koşu) | TEK (BANKO) | #6 KÖKŞUBAR | 6 | 5 | 7,087.50 | 11,609.25 |
| 2026-12-03 | Antalya | DENGELI | 2. Ayak (5. Koşu) | GENİŞ | #2 AZRAKTAY | 6 | 2 | 250.00 | 63,322.18 |
| 2026-12-03 | Antalya | GENIS | 2. Ayak (5. Koşu) | GENİŞ | #2 AZRAKTAY | 6 | 2 | 750.00 | 63,322.18 |
| 2026-12-04 | İzmir | DENGELI | 5. Ayak (7. Koşu) | TEK (BANKO) | #5 RÜZGARIN ESİNTİSİ | 3 | 2 | 900.00 | 10,739.68 |
| 2026-12-04 | İzmir | EKONOMIK | 5. Ayak (7. Koşu) | TEK (BANKO) | #5 RÜZGARIN ESİNTİSİ | 3 | 2 | 300.00 | 10,739.68 |
| 2026-12-04 | İzmir | GENIS | 5. Ayak (7. Koşu) | DAR ÇATI | #5 RÜZGARIN ESİNTİSİ | 3 | 1 | 735.00 | 10,739.68 |
| 2026-12-06 | İzmir | GENIS | 2. Ayak (3. Koşu) | GENİŞ | #4 KOĞ TEPESİ | 6 | 1 | 300.00 | 35,591.06 |
| 2026-12-07 | Şanlıurfa | DENGELI | 5. Ayak (7. Koşu) | TEK (BANKO) | #1 GLACIUS BOREAS | 3 | 2 | 1,000.00 | 95,705.50 |
| 2026-12-07 | Şanlıurfa | EKONOMIK | 5. Ayak (7. Koşu) | TEK (BANKO) | #1 GLACIUS BOREAS | 3 | 2 | 250.00 | 95,705.50 |
| 2026-12-07 | Şanlıurfa | GENIS | 5. Ayak (7. Koşu) | TEK (BANKO) | #1 GLACIUS BOREAS | 3 | 2 | 2,940.00 | 95,705.50 |
| 2026-12-08 | Adana | DENGELI | 1. Ayak (3. Koşu) | TEK (BANKO) | #5 MİA STAR | 2 | 1 | 500.00 | 86,783.06 |
| 2026-12-08 | Adana | EKONOMIK | 1. Ayak (3. Koşu) | TEK (BANKO) | #5 MİA STAR | 2 | 1 | 150.00 | 86,783.06 |
| 2026-12-08 | Adana | GENIS | 1. Ayak (3. Koşu) | TEK (BANKO) | #5 MİA STAR | 2 | 1 | 1,470.00 | 86,783.06 |
| 2026-12-10 | Antalya | DENGELI | 3. Ayak (4. Koşu) | TEK (BANKO) | #10 MONIQUE | 4 | 3 | 1,500.00 | 61,889.25 |
| 2026-12-10 | Antalya | GENIS | 3. Ayak (4. Koşu) | TEK (BANKO) | #10 MONIQUE | 4 | 3 | 4,500.00 | 61,889.25 |
| 2026-12-11 | Bursa | DENGELI | 2. Ayak (3. Koşu) | DAR ÇATI | #10 STAR OF VICTORY | 5 | 3 | 750.00 | 10,072.12 |
| 2026-12-11 | Bursa | EKONOMIK | 2. Ayak (3. Koşu) | TEK (BANKO) | #10 STAR OF VICTORY | 5 | 4 | 600.00 | 10,072.12 |
| 2026-12-12 | İstanbul | DENGELI | 6. Ayak (9. Koşu) | TEK (BANKO) | #1 HULUSİBEY | 5 | 4 | 2,000.00 | 23,269.62 |
| 2026-12-12 | İstanbul | EKONOMIK | 6. Ayak (9. Koşu) | TEK (BANKO) | #1 HULUSİBEY | 5 | 4 | 600.00 | 23,269.62 |
| 2026-12-12 | İstanbul | GENIS | 6. Ayak (9. Koşu) | TEK (BANKO) | #1 HULUSİBEY | 5 | 4 | 5,760.00 | 23,269.62 |
| 2026-12-15 | Antalya | DENGELI | 5. Ayak (6. Koşu) | DAR ÇATI | #1 KING MAHİR | 3 | 1 | 250.00 | 22,834.06 |
| 2026-12-15 | Antalya | EKONOMIK | 5. Ayak (6. Koşu) | DAR ÇATI | #1 KING MAHİR | 3 | 1 | 75.00 | 22,834.06 |
| 2026-12-17 | Antalya | GENIS | 2. Ayak (3. Koşu) | DAR ÇATI | #8 AEGEAN WOLF | 4 | 1 | 500.00 | 7,871.75 |
| 2026-12-17 | İzmir | DENGELI | 3. Ayak (6. Koşu) | DAR ÇATI | #1 EXIT FOR GLORY | 3 | 1 | 250.00 | 8,344.00 |
| 2026-12-19 | İstanbul | DENGELI | 5. Ayak (7. Koşu) | DAR ÇATI | #10 STERN COMMANDER | 4 | 2 | 500.00 | 1,244.81 |
| 2026-12-19 | İstanbul | EKONOMIK | 5. Ayak (7. Koşu) | TEK (BANKO) | #10 STERN COMMANDER | 4 | 3 | 450.00 | 1,244.81 |
| 2026-12-19 | İstanbul | GENIS | 5. Ayak (7. Koşu) | DAR ÇATI | #10 STERN COMMANDER | 4 | 2 | 1,500.00 | 1,244.81 |
| 2026-12-20 | İzmir | DENGELI | 5. Ayak (7. Koşu) | TEK (BANKO) | #4 CALL ME FREE | 3 | 2 | 900.00 | 510.18 |
| 2026-12-20 | İzmir | GENIS | 5. Ayak (7. Koşu) | TEK (BANKO) | #4 CALL ME FREE | 3 | 2 | 3,000.00 | 510.18 |
| 2026-12-22 | Adana | GENIS | 3. Ayak (4. Koşu) | GENİŞ | #4 MY BOY GÖKSU | 5 | 1 | 375.00 | 19,046.37 |
| 2026-12-24 | Antalya | GENIS | 5. Ayak (7. Koşu) | DAR ÇATI | #7 KAVALA GÜCÜ | 8 | 6 | 4,500.00 | 1,112,118.00 |
| 2026-12-25 | Bursa | GENIS | 2. Ayak (4. Koşu) | GENİŞ | #4 ALTIN HANÇER | 9 | 4 | 1,200.00 | 148,429.00 |
| 2026-12-25 | İzmir | DENGELI | 5. Ayak (5. Koşu) | TEK (BANKO) | #6 TUTMAÇ | 2 | 1 | 500.00 | 6,836.18 |
| 2026-12-25 | İzmir | EKONOMIK | 5. Ayak (5. Koşu) | TEK (BANKO) | #6 TUTMAÇ | 2 | 1 | 150.00 | 6,836.18 |
| 2026-12-25 | İzmir | GENIS | 5. Ayak (5. Koşu) | TEK (BANKO) | #6 TUTMAÇ | 2 | 1 | 1,500.00 | 6,836.18 |
| 2026-12-26 | İstanbul | DENGELI | 1. Ayak (4. Koşu) | GENİŞ | #3 ARABELLA | 5 | 1 | 125.00 | 1,958.25 |
| 2026-12-26 | İstanbul | EKONOMIK | 1. Ayak (4. Koşu) | GENİŞ | #3 ARABELLA | 5 | 1 | 37.50 | 1,958.25 |
| 2026-12-26 | İstanbul | GENIS | 1. Ayak (4. Koşu) | GENİŞ | #3 ARABELLA | 5 | 1 | 360.00 | 1,958.25 |
| 2026-12-27 | Adana | DENGELI | 2. Ayak (4. Koşu) | TEK (BANKO) | #2 ANGEL SHINE | 9 | 8 | 3,600.00 | 6,389.56 |
| 2026-12-27 | Adana | EKONOMIK | 2. Ayak (4. Koşu) | TEK (BANKO) | #2 ANGEL SHINE | 9 | 8 | 1,200.00 | 6,389.56 |
| 2026-12-27 | Adana | GENIS | 2. Ayak (4. Koşu) | TEK (BANKO) | #2 ANGEL SHINE | 9 | 8 | 11,760.00 | 6,389.56 |

## 5. Veri Odaklı İyileştirme Önerileri

- Kademe Monotonluğu Doğrulandı: İncelenen dönem boyunca EKONOMIK ⊆ DENGELI ⊆ GENIS kademe inversiyonu tespit edilmedi.
- Banko (TEK) İsabet Baskısı: TEK geçilen 506 ayağın 289 tanesi (%57.1) yattı. Entropisi yüksek veya AGF edge'i negatif (<-10%) ayaklarda ikinci TEK zorlaması yerine en yüksek olasılıklı tek ayağa odaklanılmalıdır.
- Model Sırası Analizi: Kaçan 749 ayağın %37.9'inde kazanan at modelin 2.-4. sırasındaydı (6+ sıra sürpriz oranı %42.6). DENGELİ kademede 2.-4. model sıralarını sistematik kapsamak ROI verimliliğini doğrudan artırır.
- Pozitif Edge Sürpriz Kaçışı: Kaçan ayakların %38.5'ini >=+%25 Edge'li değer atları kazandı. GENİŞ kademede yüksek entropili ve kırılgan favorili ayaklara >=+%20 Edge değer bombalarının öncelikli eklenmesi gereklidir.
- Tek Ayaktan Yatan (5/6) Kurtarma Potansiyeli: Toplam 75 adet 5/6 kupon bulundu; bunların 35 tanesinde yatan ayağın kazananı modelin ilk 4 sırasındaydı. Ortalama karşı-olgusal ek maliyet 1456.33 TL olup 18 kupon <=250 TL ek bütçe ile 6/6'ya dönebilirdi.
- Kademe ROI Özeti: En yüksek getiri EKONOMIK kademesinde gerçekleşti (ROI %+89.8, Net +15607.36 TL, İsabet 7/117).

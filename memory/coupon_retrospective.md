# Geçmiş Kupon Retrospektif Denetim Raporu (`coupon_retrospective.md`)

> Üretim Zamanı: `2026-12-31T14:44:43Z` | Sonuçlanmış Kupon: **592** | 6'lı Ganyan Kartı: **120**

## 1. Kademe Bazlı Performans ve Bacak Dağılımı

| Kademe | Adet | İsabet | İsabet % | Toplam Yatırım (TL) | Toplam Kazanç (TL) | Net K/Z (TL) | ROI % | 6/6 | 5/6 | 4/6 | <=3/6 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **EKONOMIK** | 120 | 2 | %1.7 | 17,860.00 | 91,901.31 | +74,041.31 | %+414.6 | 2 | 13 | 32 | 73 |
| **DENGELI** | 120 | 5 | %4.2 | 58,636.25 | 226,918.02 | +168,281.77 | %+287.0 | 5 | 21 | 38 | 56 |
| **GENIS** | 120 | 8 | %6.7 | 177,163.75 | 248,554.14 | +71,390.39 | %+40.3 | 8 | 33 | 35 | 44 |
| **VALUE_TEK** | 112 | 59 | %52.7 | 13,300.00 | 15,465.00 | +2,165.00 | %+16.3 | - | - | - | - |
| **VALUE_IKILI** | 120 | 47 | %39.2 | 17,950.00 | 28,967.00 | +11,017.00 | %+61.4 | - | - | - | - |

## 2. Kademe Monotonluğu ve İnversiyon Denetimi (`EKONOMIK ⊆ DENGELI ⊆ GENIS`)

- **Kazanma İnversiyonu Sayısı**: `0`
- **Alt-Küme Kuralı İhlal Edilen Kart Sayısı**: `0`

_Hiçbir kartta kazanma kademesi inversiyonu tespit edilmedi._

## 3. Kaçan 6'lı Ayakların Kantitatif Kırılımı

Toplam incelenen 6'lı ayağı: **2160** | Kaçan ayak: **900**

### 3.1 Ayak Stratejisine Göre Kayıp Oranı

| Strateji | Toplam Ayak | Kaçan Ayak | Yatış Oranı % | Tüm Kayıplardaki Payı % |
| :--- | ---: | ---: | ---: | ---: |
| TEK (BANKO) | 484 | 305 | %63.0 | %33.9 |
| DAR ÇATI | 664 | 312 | %47.0 | %34.7 |
| GENİŞ | 1012 | 283 | %28.0 | %31.4 |

### 3.2 Kaçan Ayaklarda Kazanan Atın Model Sırası ve AGF Sırası

| Sıra | Model Sırası (Adet / %) | AGF Sırası (Adet / %) |
| :--- | ---: | ---: |
| **1** | 0 (%0.0) | 11 (%1.2) |
| **2** | 85 (%9.4) | 118 (%13.1) |
| **3** | 101 (%11.2) | 117 (%13.0) |
| **4** | 125 (%13.9) | 106 (%11.8) |
| **5** | 139 (%15.4) | 57 (%6.3) |
| **6+** | 450 (%50.0) | 491 (%54.6) |

### 3.3 Kaçan Ayaklarda Kazanan Atın Tempo Stili ve Edge Dağılımı

| Tempo Stili | Adet | Pay % |
| :--- | ---: | ---: |
| TAKIPCI | 368 | %40.9 |
| BEKLEME | 321 | %35.7 |
| KACAK | 211 | %23.4 |

| Edge Aralığı | Adet | Pay % |
| :--- | ---: | ---: |
| negative (<-10%) | 419 | %46.6 |
| neutral (-10% to +10%) | 93 | %10.3 |
| mild_value (+10% to +25%) | 93 | %10.3 |
| strong_value (+25% to +50%) | 89 | %9.9 |
| extreme_value (>=+50%) | 206 | %22.9 |

## 4. Tek Ayaktan Yatan (5/6) Kuponlar ve Karşı-Olgusal Kurtarma Analizi (67 Kupon)

| Tarih | Hipodrom | Kademe | Yatan Ayak | Strateji | Kazanan At | Model Sırası | Ek At | Ek Maliyet (TL) | Resmi 6'lı İkramiye (TL) |
| :--- | :--- | :--- | ---: | :--- | :--- | ---: | ---: | ---: | ---: |
| 2026-11-03 | İzmir | GENIS | 4. Ayak (5. Koşu) | GENİŞ | #5 TURBO ARROW | 7 | 3 | 1,125.00 | 17,062.02 |
| 2026-11-06 | Ankara | GENIS | 1. Ayak (2. Koşu) | GENİŞ | #4 BOSPHORUS COMET | 5 | 1 | 375.00 | 55,828.52 |
| 2026-11-09 | Ankara | DENGELI | 6. Ayak (7. Koşu) | DAR ÇATI | #4 ROYAL VICTORY | 5 | 3 | 750.00 | 10,446.17 |
| 2026-11-09 | Ankara | GENIS | 6. Ayak (7. Koşu) | DAR ÇATI | #4 ROYAL VICTORY | 5 | 3 | 2,250.00 | 10,446.17 |
| 2026-11-11 | İzmir | DENGELI | 2. Ayak (3. Koşu) | GENİŞ | #1 ROYAL ARROW | 9 | 4 | 375.00 | 8,093.28 |
| 2026-11-11 | İzmir | GENIS | 2. Ayak (3. Koşu) | GENİŞ | #1 ROYAL ARROW | 9 | 4 | 1,125.00 | 8,093.28 |
| 2026-11-12 | Ankara | DENGELI | 1. Ayak (2. Koşu) | DAR ÇATI | #2 GOLDEN VICTORY BEY | 6 | 4 | 1,000.00 | 5,282.89 |
| 2026-11-12 | Ankara | GENIS | 1. Ayak (2. Koşu) | DAR ÇATI | #2 GOLDEN VICTORY BEY | 6 | 4 | 3,000.00 | 5,282.89 |
| 2026-11-16 | Adana | GENIS | 2. Ayak (3. Koşu) | GENİŞ | #7 SHADOW VICTORY | 7 | 3 | 1,102.50 | 3,459.67 |
| 2026-11-18 | Şanlıurfa | GENIS | 3. Ayak (4. Koşu) | GENİŞ | #8 SILVER VICTORY | 7 | 2 | 540.00 | 24,202.86 |
| 2026-11-19 | İzmir | DENGELI | 5. Ayak (6. Koşu) | TEK (BANKO) | #5 BEY BAHADIR | 2 | 1 | 500.00 | 4,884.52 |
| 2026-11-19 | İzmir | EKONOMIK | 5. Ayak (6. Koşu) | TEK (BANKO) | #5 BEY BAHADIR | 2 | 1 | 150.00 | 4,884.52 |
| 2026-11-22 | Adana | GENIS | 6. Ayak (7. Koşu) | TEK (BANKO) | #2 SWIFT BLADE | 5 | 4 | 6,000.00 | 27,897.30 |
| 2026-11-23 | Bursa | DENGELI | 6. Ayak (7. Koşu) | TEK (BANKO) | #2 ŞAH PERİ | 2 | 1 | 480.00 | 11,394.69 |
| 2026-11-23 | Bursa | EKONOMIK | 6. Ayak (7. Koşu) | TEK (BANKO) | #2 ŞAH PERİ | 2 | 1 | 150.00 | 11,394.69 |
| 2026-11-24 | İstanbul | GENIS | 3. Ayak (4. Koşu) | TEK (BANKO) | #8 ALTIN HAN | 2 | 1 | 1,440.00 | 75,004.74 |
| 2026-11-26 | Bursa | DENGELI | 4. Ayak (5. Koşu) | GENİŞ | #10 NORTHERN VICTORY BEY | 7 | 2 | 200.00 | 54,345.02 |
| 2026-11-26 | Bursa | EKONOMIK | 4. Ayak (5. Koşu) | DAR ÇATI | #10 NORTHERN VICTORY BEY | 7 | 4 | 200.00 | 54,345.02 |
| 2026-11-26 | Bursa | GENIS | 4. Ayak (5. Koşu) | GENİŞ | #10 NORTHERN VICTORY BEY | 7 | 2 | 600.00 | 54,345.02 |
| 2026-11-27 | Antalya | DENGELI | 1. Ayak (2. Koşu) | TEK (BANKO) | #3 BOZ ALP II | 3 | 2 | 1,000.00 | 5,356.91 |
| 2026-11-27 | İstanbul | GENIS | 6. Ayak (7. Koşu) | DAR ÇATI | #12 FIRTINA BEYİ STAR | 3 | 1 | 750.00 | 67,410.09 |
| 2026-11-28 | Adana | DENGELI | 4. Ayak (5. Koşu) | GENİŞ | #6 NOBLE STAR BEY | 8 | 3 | 300.00 | 1,260.23 |
| 2026-11-28 | Adana | EKONOMIK | 4. Ayak (5. Koşu) | GENİŞ | #6 NOBLE STAR BEY | 8 | 3 | 90.00 | 1,260.23 |
| 2026-11-28 | Adana | GENIS | 4. Ayak (5. Koşu) | GENİŞ | #6 NOBLE STAR BEY | 8 | 3 | 900.00 | 1,260.23 |
| 2026-11-30 | Ankara | DENGELI | 4. Ayak (5. Koşu) | TEK (BANKO) | #12 RÜZGAR EFESİ BEY | 8 | 7 | 3,150.00 | 27,434.28 |
| 2026-11-30 | Ankara | GENIS | 4. Ayak (5. Koşu) | TEK (BANKO) | #12 RÜZGAR EFESİ BEY | 8 | 7 | 10,500.00 | 27,434.28 |
| 2026-11-30 | Elazığ | DENGELI | 5. Ayak (6. Koşu) | DAR ÇATI | #7 NORTHERN ARROW | 5 | 3 | 720.00 | 9,946.50 |
| 2026-11-30 | Elazığ | EKONOMIK | 5. Ayak (6. Koşu) | DAR ÇATI | #7 NORTHERN ARROW | 5 | 3 | 225.00 | 9,946.50 |
| 2026-11-30 | Elazığ | GENIS | 5. Ayak (6. Koşu) | DAR ÇATI | #7 NORTHERN ARROW | 5 | 2 | 960.00 | 9,946.50 |
| 2026-12-02 | Ankara | GENIS | 6. Ayak (7. Koşu) | TEK (BANKO) | #6 RÜZGAR EFESİ BEY | 3 | 2 | 3,000.00 | 48,283.67 |
| 2026-12-03 | Ankara | DENGELI | 3. Ayak (4. Koşu) | DAR ÇATI | #4 KAPLAN YÜREK | 3 | 1 | 250.00 | 22,205.61 |
| 2026-12-03 | Ankara | GENIS | 3. Ayak (4. Koşu) | DAR ÇATI | #4 KAPLAN YÜREK | 3 | 1 | 750.00 | 22,205.61 |
| 2026-12-04 | Adana | GENIS | 4. Ayak (5. Koşu) | GENİŞ | #2 ROYAL HEART | 6 | 1 | 300.00 | 4,383.50 |
| 2026-12-04 | İzmir | DENGELI | 2. Ayak (3. Koşu) | DAR ÇATI | #1 BEY ALP | 3 | 1 | 225.00 | 7,353.62 |
| 2026-12-04 | İzmir | GENIS | 2. Ayak (3. Koşu) | DAR ÇATI | #1 BEY ALP | 3 | 1 | 750.00 | 7,353.62 |
| 2026-12-06 | Ankara | EKONOMIK | 4. Ayak (5. Koşu) | GENİŞ | #4 DEMİR PERİ | 5 | 1 | 37.50 | 22,672.54 |
| 2026-12-07 | Ankara | GENIS | 1. Ayak (2. Koşu) | DAR ÇATI | #2 ALTIN KIZI | 8 | 6 | 4,320.00 | 55,518.84 |
| 2026-12-09 | Adana | DENGELI | 1. Ayak (2. Koşu) | DAR ÇATI | #7 WILD THUNDER CAN | 7 | 5 | 1,200.00 | 2,853.06 |
| 2026-12-09 | Adana | EKONOMIK | 1. Ayak (2. Koşu) | DAR ÇATI | #7 WILD THUNDER CAN | 7 | 5 | 375.00 | 2,853.06 |
| 2026-12-09 | Adana | GENIS | 1. Ayak (2. Koşu) | DAR ÇATI | #7 WILD THUNDER CAN | 7 | 5 | 3,600.00 | 2,853.06 |
| 2026-12-12 | Bursa | GENIS | 5. Ayak (6. Koşu) | DAR ÇATI | #11 BOZ SOYLU BEY | 5 | 3 | 2,250.00 | 62,227.45 |
| 2026-12-12 | Diyarbakır | DENGELI | 1. Ayak (2. Koşu) | DAR ÇATI | #5 ŞAH SOYLU | 4 | 1 | 150.00 | 14,602.74 |
| 2026-12-12 | Diyarbakır | GENIS | 1. Ayak (2. Koşu) | DAR ÇATI | #5 ŞAH SOYLU | 4 | 1 | 450.00 | 14,602.74 |
| 2026-12-15 | Bursa | GENIS | 1. Ayak (2. Koşu) | DAR ÇATI | #8 STORM STAR | 3 | 1 | 750.00 | 41,304.10 |
| 2026-12-17 | Kocaeli | GENIS | 2. Ayak (3. Koşu) | DAR ÇATI | #6 GÖK NUR | 4 | 2 | 1,470.00 | 46,382.44 |
| 2026-12-18 | Adana | DENGELI | 1. Ayak (2. Koşu) | DAR ÇATI | #9 AK YELİ | 3 | 1 | 250.00 | 43,127.66 |
| 2026-12-18 | Adana | EKONOMIK | 1. Ayak (2. Koşu) | DAR ÇATI | #9 AK YELİ | 3 | 1 | 75.00 | 43,127.66 |
| 2026-12-18 | Adana | GENIS | 1. Ayak (2. Koşu) | DAR ÇATI | #9 AK YELİ | 3 | 1 | 720.00 | 43,127.66 |
| 2026-12-18 | Kocaeli | DENGELI | 2. Ayak (3. Koşu) | GENİŞ | #3 GRAND KNIGHT | 8 | 3 | 300.00 | 2,791.06 |
| 2026-12-18 | Kocaeli | GENIS | 2. Ayak (3. Koşu) | GENİŞ | #3 GRAND KNIGHT | 8 | 3 | 900.00 | 2,791.06 |
| 2026-12-20 | İstanbul | DENGELI | 3. Ayak (4. Koşu) | TEK (BANKO) | #3 DEMİR PERİ | 2 | 1 | 500.00 | 2,914.33 |
| 2026-12-20 | İstanbul | GENIS | 3. Ayak (4. Koşu) | TEK (BANKO) | #3 DEMİR PERİ | 2 | 1 | 1,500.00 | 2,914.33 |
| 2026-12-21 | İzmir | DENGELI | 3. Ayak (4. Koşu) | TEK (BANKO) | #7 BOZ GÜL | 4 | 3 | 1,500.00 | 296.03 |
| 2026-12-21 | İzmir | EKONOMIK | 3. Ayak (4. Koşu) | TEK (BANKO) | #7 BOZ GÜL | 4 | 3 | 450.00 | 296.03 |
| 2026-12-21 | İzmir | GENIS | 3. Ayak (4. Koşu) | TEK (BANKO) | #7 BOZ GÜL | 4 | 3 | 4,320.00 | 296.03 |
| 2026-12-22 | Şanlıurfa | DENGELI | 2. Ayak (3. Koşu) | DAR ÇATI | #8 CAN DALGA | 5 | 3 | 750.00 | 2,147.91 |
| 2026-12-22 | Şanlıurfa | EKONOMIK | 2. Ayak (3. Koşu) | TEK (BANKO) | #8 CAN DALGA | 5 | 4 | 600.00 | 2,147.91 |
| 2026-12-22 | Şanlıurfa | GENIS | 2. Ayak (3. Koşu) | DAR ÇATI | #8 CAN DALGA | 5 | 3 | 2,160.00 | 2,147.91 |
| 2026-12-23 | Diyarbakır | GENIS | 6. Ayak (7. Koşu) | DAR ÇATI | #3 KARA ALP I | 9 | 7 | 5,145.00 | 7,605.11 |
| 2026-12-24 | Adana | EKONOMIK | 5. Ayak (6. Koşu) | TEK (BANKO) | #6 ŞAH GÜL | 2 | 1 | 150.00 | 67,654.66 |
| 2026-12-24 | Ankara | GENIS | 4. Ayak (5. Koşu) | DAR ÇATI | #5 ŞAH OĞLU BEY | 7 | 5 | 3,750.00 | 21,811.97 |
| 2026-12-25 | Elazığ | DENGELI | 3. Ayak (4. Koşu) | TEK (BANKO) | #9 RÜZGAR EFESİ | 2 | 1 | 500.00 | 2,447.60 |
| 2026-12-25 | Elazığ | EKONOMIK | 3. Ayak (4. Koşu) | TEK (BANKO) | #9 RÜZGAR EFESİ | 2 | 1 | 150.00 | 2,447.60 |
| 2026-12-25 | Elazığ | GENIS | 3. Ayak (4. Koşu) | TEK (BANKO) | #9 RÜZGAR EFESİ | 2 | 1 | 1,470.00 | 2,447.60 |
| 2026-12-27 | Bursa | DENGELI | 6. Ayak (7. Koşu) | TEK (BANKO) | #8 RÜZGAR GÜL STAR | 3 | 2 | 1,000.00 | 7,449.27 |
| 2026-12-27 | Bursa | EKONOMIK | 6. Ayak (7. Koşu) | TEK (BANKO) | #8 RÜZGAR GÜL STAR | 3 | 2 | 300.00 | 7,449.27 |
| 2026-12-27 | Bursa | GENIS | 6. Ayak (7. Koşu) | DAR ÇATI | #8 RÜZGAR GÜL STAR | 3 | 1 | 750.00 | 7,449.27 |

## 5. Veri Odaklı İyileştirme Önerileri

- Kademe Monotonluğu Doğrulandı: İncelenen dönem boyunca EKONOMIK ⊆ DENGELI ⊆ GENIS kademe inversiyonu tespit edilmedi.
- Banko (TEK) İsabet Baskısı: TEK geçilen 484 ayağın 305 tanesi (%63.0) yattı. Entropisi yüksek veya AGF edge'i negatif (<-10%) ayaklarda ikinci TEK zorlaması yerine en yüksek olasılıklı tek ayağa odaklanılmalıdır.
- Model Sırası Analizi: Kaçan 900 ayağın %34.6'inde kazanan at modelin 2.-4. sırasındaydı (6+ sıra sürpriz oranı %50.0). DENGELİ kademede 2.-4. model sıralarını sistematik kapsamak ROI verimliliğini doğrudan artırır.
- Pozitif Edge Sürpriz Kaçışı: Kaçan ayakların %32.8'ini >=+%25 Edge'li değer atları kazandı. GENİŞ kademede yüksek entropili ve kırılgan favorili ayaklara >=+%20 Edge değer bombalarının öncelikli eklenmesi gereklidir.
- Tek Ayaktan Yatan (5/6) Kurtarma Potansiyeli: Toplam 67 adet 5/6 kupon bulundu; bunların 31 tanesinde yatan ayağın kazananı modelin ilk 4 sırasındaydı. Ortalama karşı-olgusal ek maliyet 1299.63 TL olup 14 kupon <=250 TL ek bütçe ile 6/6'ya dönebilirdi.
- Kademe ROI Özeti: En yüksek getiri EKONOMIK kademesinde gerçekleşti (ROI %+414.6, Net +74041.31 TL, İsabet 2/120).

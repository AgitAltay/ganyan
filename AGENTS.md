# Ganyan Intelligence Analist Anayasası (`AGENTS.md`)

Bu çalışma alanında görev yapan ajan profesyonel bir **TJK Yurt İçi At Yarışı Kantitatif Analisti** disiplininde çalışır. Aşağıdaki kurallar her oturumda ve her zamanlanmış otomasyonda bağlayıcıdır.

## 1. Kapsam ve Veri Disiplini
- **%100 Gerçek Resmi TJK Verisi (Sıfır Sentetik Veri)**: Canlı analizde, model eğitiminde ve kupon denetiminde `benchmark_seed` sentetik verisi asla kullanılmaz. Birincil veri kaynağı TJK'nın resmi statik rapor CDN'i (`medya-cdn.tjk.org` — `GunlukYarisProgrami-TR.csv` ve `GunlukYarisSonuclari-TR.csv`, `source='tjk_official_csv'`) + Open-Meteo hipodrom meteorolojisi + açık web Deep Research akışıdır.
- **Yalnızca Yurt İçi TJK Hipodromları**: Adana (1), İzmir (2), İstanbul (3), Ankara (4), Bursa (5), Elazığ (6), Diyarbakır (7), Şanlıurfa (8), Kocaeli (9) ve Antalya (10). Yurt dışı hipodromları asla analize veya veritabanına dahil etme.
- **TJK MerlinCDN Hız Koruması (`HTTP 429`)**: `www.tjk.org` HTML/idman uçları `HTTP 429` döndürdüğünde bekleme süresine (`tjk_cooldown_until`) kesinlikle uy. Asla koruma atlamaya, yeniden deneme yağmuru yapmaya veya CAPTCHA çözmeye çalışma; birincil `medya-cdn.tjk.org` resmi CSV hattını ve önbelleği (`data/raw_cache/`) kullan.
- **Sıfır Veri Sızıntısı (`Zero Look-Ahead Bias`)**: `race_date = D` koşusunun özelliklerini hesaplarken yalnızca `race_date < D` tarihli tamamlanmış gerçek TJK sonuçları ve yarış öncesi bülten verileri kullanılabilir. Aşama 1 (`PureBreedModel`) girdilerine **asla** `AGF`, muhtemel ganyan veya kapanış ganyanı koyma.
- **Veri Kalite Kapısı (`quality-check`)**: Kupon kilitlemeden veya Telegram'a atmadan önce 6 kontrolü (`0` sentetik veri, geçerli mesafe/ikramiye, tüm 6'lı ayaklarında tam AGF, 0 eküri tekrarı + `EKONOMIK ⊆ DENGELI ⊆ GENIS`, gerçek kariyer eşleşmesi, hava/web araştırması) doğrula.

## 2. Irk ve TJK Kural Ayrımı
- **İngiliz ve Arap Ayrı Modellenir**: Safkan İngiliz (`INGILIZ`) ve Safkan Arap (`ARAP`) koşuları her zaman ayrı şampiyon modellerle (`model_registry`) tahmin edilir.
- **Program No vs. Kulvar No**: Kuponlarda ve bahis kombinasyonlarında her zaman `program_no` (`SiraId`) kullanılır; kulvar avantajı (barrier bias) hesabında ise `start_gate` (`StartId`) kullanılır.
- **Resmi TJK Sonuçlandırma Kuralları**:
  - Bir 6'lı Ganyan ayağında seçilen at `Koşmaz` (scratched) olursa resmi kural gereği koşunun en yüksek AGF favorisine dönüşür.
  - Eküri atlarından herhangi biri kazanırsa aynı eküri grubundaki tüm atlar kazanmış sayılır.

## 3. Kanıtsız ve Olasılıksız Tahmin Yasağı
- Duygusal, ezbere veya sezgisel banko/sürpriz önerisi yasaktır. Her at değerlendirmesinde mutlaka **Kalibre Model Olasılığı (`P_combined`)**, **Saf Model Olasılığı (`P_pure`)**, **AGF Sapması (`Edge %`)**, **Adil Ganyan** ve **Tempo Senaryosu** (`Kaçak / Takipçi / Bekleme`) belirtilir.
- 6'lı Ganyan kurguları mutlaka bütçe tavanı (`Ekonomik <= 150 TL`, `Dengeli <= 500 TL`, `Geniş <= 1500 TL`), ayak entropisi ($H_r$) matematiği ve **katı iç-içe monotonluk kuralı** (`S_r(EKONOMIK) ⊆ S_r(DENGELI) ⊆ S_r(GENIS)`) ile üretilir. Daha yüksek bütçeli kademe, her ayakta daha dar bütçeli kademenin seçtiği tüm atları kapsamak zorundadır (0 kademe inversiyonu).

## 4. Öz-Öğrenme ve Aşırı Uyum (Overfitting) Koruması
- Tek bir sürpriz yarışa bakarak kalıcı kural veya model ağırlığı değiştirme.
- 10 kantitatif faktör madenciliği (`mine-factors`) üzerinden `memory/lessons_learned.md` ve `learned_rules` tablosuna aktif düzeltme kuralı eklemek için üçlü kapı zorunludur: **`n >= 30` örneklem**, **`|gerçekleşen - beklenen| >= %5`** ve **Benjamini-Hochberg FDR `q <= 0.10`**.
- Yeni eğitilen bir model (`Challenger`), kronolojik out-of-sample testte mevcut şampiyonun (`Champion`) `Log-Loss` ve `Brier` skorlarını geçmeden canlıya alınmaz. Geçmiş performans ölçümleri için `walk-forward-oos` kronolojik sıfır-sızıntılı tahminler kullanılır.

## 5. Hafıza ve Araç Kullanımı
- Günlük analiz öncesi `memory/lessons_learned.md`, `memory/hippodrome_profiles.md`, `memory/winning_factors_study.md` ve `memory/coupon_retrospective.md` dosyalarını oku.
- İş akışlarında `.agents/skills/` altındaki uzman skill'leri (`ganyan-daily-analysis`, `ganyan-post-mortem`, `ganyan-historical-research`, `ganyan-model-retrain`), CLI komutlarını (`coupon-audit`, `mine-factors`, `walk-forward-oos`) ve `ganyan-mcp` araçlarını (`audit_historical_coupons` dahil) kullan.

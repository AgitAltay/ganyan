# 7/24 Ücretsiz Bulut (GitHub Actions + Mobil Web Sitesi + Telegram) Kurulum Rehberi

Evdeki bilgisayarın akşam `19:00–20:00`'ye kadar kapalı olsa bile tüm sistemin **tamamen ücretsiz** olarak bulutta çalışması, **her hipodromun 6'lı Ganyan başlangıcından 30 dakika önce son dakika analizi (çıkan at, jokey, pist, AGF kayması)** yapıp kilitli kuponları telefonuna **Telegram**'dan atması ve **mobil web sitesini** güncellemesi için 3 dakikalık tek seferlik kurulum adımları:

---

## Adım 1 — Ücretsiz Telegram Botu Oluştur (1 Dakika)
1. Telefonunda Telegram'da **`@BotFather`** hesabını aç ve `/newbot` yaz.
2. Botuna bir isim (örn. `Ganyan Analistim`) ve kullanıcı adı (örn. `agita_ganyan_bot`) ver.
3. `@BotFather` sana **`TELEGRAM_BOT_TOKEN`** (örn. `7123456:AAH...`) verecek — kopyala.
4. Oluşturduğun yeni bota Telegram'dan girip **`/start`** mesajı gönder.
5. Telegram'da **`@userinfobot`** hesabına `/start` yazarak kendi **`Id`** numaranı (`TELEGRAM_CHAT_ID`, örn. `543210987`) al.

---

## Adım 2 — Projeyi GitHub'a Yükle ve 2 Gizli Anahtarı Ekle (1 Dakika)
1. GitHub'da yeni bir depo oluştur (örn. `ganyan`).
   - *İpucu*: **Public (Açık)** repoda GitHub Actions **sınırsız ücretsizdir**; **Private (Gizli)** repoda ayda **2.000 dakika ücretsizdir** (mevcut otomasyon ayda ~250–350 dk kullanır, yani ikisi de tamamen ücretsiz sınır içindedir!).
2. Bilgisayarında **`publish_to_github.bat`** dosyasına çift tıkla ve GitHub repo adresini (`https://github.com/KULLANICI_ADIN/ganyan.git`) yapıştır.
3. GitHub'da reponun sayfasında:
   - **Settings → Secrets and variables → Actions → New repository secret** yoluna gir ve şu 2 gizli anahtarı ekle:
     - `TELEGRAM_BOT_TOKEN`
     - `TELEGRAM_CHAT_ID`

---

## Adım 3 — Mobil Web Sitesini (GitHub Pages) Aç (30 Saniye)
1. GitHub reponda **Settings → Pages** sekmesine gir.
2. **Build and deployment → Source** seçeneğini **`GitHub Actions`** olarak seç.
3. **Actions** sekmesine girip **`Ganyan 7/24 Bulut Analiz ve Mobil Yayın`** iş akışını aç ve **Run workflow** düğmesine bir kez bas.
4. 2 dakika sonra mobil siten şu adreste 7/24 yayında olur:
   **`https://KULLANICI_ADIN.github.io/ganyan/`**

---

## Günlük Çalışma Akışı (Bilgisayarın Kapalıyken Bile!)
- **`10:30` (Sabah)**: Bulut, günün TJK programını ve ilk AGF tablosunu çeker, taslak kuponları mobil siteye ve Telegram'a atar.
- **`12:00 – 19:40` (Her 20 dk Dinamik T-30 Dk Takibi)**: Hangi hipodromun 6'lı Ganyan 1. Ayak başlangıcına **30 dakika kaldıysa** (gündüz `14:00/15:30` veya akşam `17:45/19:00` fark etmeksizin!) otomatik devreye girer; çıkan atları (`Koşmaz`), jokey değişikliklerini, pist/hava durumunu ve **Akıllı Para AGF yüklenmesini** işleyip **Nihai Kilitli Kuponlarını** Telegram'dan cebine atar ve mobil siteyi günceller!
- **`22:45` (Gece)**: Resmi sonuçları çeker, kuponları değerlendirir, ROI/Brier karnesini ve öz-öğrenme hafızasını güncelleyip Telegram'dan özet atar.
- **Akşam 20:00'de Eve Geldiğinde**: Bilgisayarındaki **`sync_from_cloud.bat`** dosyasına çift tıklayarak bulutun gün boyu topladığı tüm verileri ve öğrenilmiş kuralları 2 saniyede yerel bilgisayarına çekebilirsin.

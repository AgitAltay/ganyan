---
name: ganyan-model-retrain
description: >-
  Use this skill to run chronological Walk-Forward retraining for separate INGILIZ and ARAP
  LightGBM + Benter models and apply the Champion vs Challenger out-of-sample promotion gate.
---

# Walk-Forward Model Yeniden Eğitimi (Champion vs. Challenger)

## Adımlar

1. **Sızıntısızlık Testini Çalıştır**:
   - Eğitim öncesi `.\.venv\Scripts\python.exe -m pytest tests/test_no_leakage.py -q` komutunu çalıştırıp Aşama 1 özelliklerinde AGF veya gelecek tarih sızıntısı olmadığını doğrula.
2. **Eğitim ve Şampiyon Kapısını Çalıştır**:
   - `.\.venv\Scripts\python.exe -m backend.cli train`
   - Eğitim motoru her ırk (`INGILIZ`, `ARAP`) için en eski %72 tarihte eğitim, sonraki %16 tarihte sıcaklık (`T`) ve Benter (`alpha`, `beta`) kalibrasyonu, en yeni %12 tarihte ise kesin out-of-sample kapı testi yapar.
3. **Terfi Kararını Raporla**:
   - Yeni aday (`Challenger`), mevcut şampiyonun (`Champion`) out-of-sample `val_log_loss` ve `val_brier` değerlerini iyileştirmedikçe `is_champion = 1` yapılmaz. Sonuçları her iki ırk için tablo halinde raporla.

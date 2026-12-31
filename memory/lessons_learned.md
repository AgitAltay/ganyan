# Öğrenilmiş İstatistiksel Dersler (`lessons_learned.md`)

> Son Güncelleme: `2026-12-31T14:44:42Z` | Aşırı Uyum ve Çoklu Test (FDR) Koruması: Yalnızca **`n >= 30`**, **`|fark| >= %5`** ve **Benjamini-Hochberg `q <= 0.10`** üçlü eşiğini geçen kalıplar aktif kural olarak uygulanır.

## Aktif FDR Doğrulanmış Kurallar

- Şu an `n >= 30`, `|Δ| >= %5` ve `FDR q <= 0.10` üçlü eşiğini aşan aktif düzeltme kuralı bulunmuyor; mevcut model kalibrasyonu dengeli.

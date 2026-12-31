---
name: ganyan-hybrid-pro-research
description: >-
  Use this skill when the local computer is on to run the full professional multi-agent
  Turkish horse-racing workflow: pull cloud state, fetch/refresh TJK program or T-30m
  deltas as LOCAL_PRO_AGENT, spawn parallel research subagents per hippodrome over the
  DuckDB dossier, persist deep Turkish expert reports, and push back to GitHub Cloud.
---

# Yerel Profesyonel Çoklu-Ajan Araştırma ve Hibrit Senkronizasyon

## Adımlar

1. **Bulut Durumunu Çek (`hybrid-pull`)**:
   - `.\.venv\Scripts\python.exe -m backend.cli hybrid-pull`
   - GitHub Bulut'un bilgisayar kapalıyken topladığı verileri yerel veritabanıyla güvenle birleştirir.
2. **Matematiksel Motoru `LOCAL_PRO_AGENT` Olarak Çalıştır**:
   - Sabah/Telafi için: `.\.venv\Scripts\python.exe -m backend.cli daily-run --date <YYYY-MM-DD> --actor LOCAL_PRO_AGENT`
   - Yarışa 30 dk kala (T-30m) kilit için: `.\.venv\Scripts\python.exe -m backend.cli prelock-check --date <YYYY-MM-DD> --actor LOCAL_PRO_AGENT`
3. **Çoklu-Ajan Derin Araştırma Dosyası (`dossier`) & Alt-Ajanlar**:
   - `.\.venv\Scripts\python.exe -m backend.cli dossier --date <YYYY-MM-DD>` komutuyla aktif her hipodromun kulvar bias, baba hattı (pedigri), jokey-antrenör sinerji, tempo haritası, yüksek entropi ve `P_pure vs AGF` sapma dosyasını çıkar.
   - Her aktif hipodrom için `research` alt-ajanı (`invoke_subagent`) başlatarak koşu koşu derin tempo, kulvar, pedigri ve sahte favori analizi ürettir.
   - Üretilen Türkçe Baş Analist raporlarını `.\.venv\Scripts\python.exe -m backend.cli save-report --date <YYYY-MM-DD> --track-id <ID> --race-no 0 --file <rapor.md>` ile veritabanına (`agent_reports`) kaydet.
4. **Buluta ve Mobil Siteye İt (`hybrid-push`)**:
   - `.\.venv\Scripts\python.exe -m backend.cli hybrid-push`
   - Statik mobil site verisini (`static_data`) yeniler ve GitHub `ganyan-state` dalı bağlıysa tek sıkıştırılmış commit olarak senkronize eder; böylece GitHub Bulut bir sonraki turda yerel Pro Ajanın derin analizini ezmez.

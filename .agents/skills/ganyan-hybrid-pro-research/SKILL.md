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
3. **Gerçek Çoklu-Kaynak İnternet Deep Research (`deep-research` + `search_web` + `dossier`)**:
   - Otomatik açık internet bülten/RSS konsensüsü + Open-Meteo hava durumu + gerçek TJK kariyer verisi için:
     `.\.venv\Scripts\python.exe -m backend.cli deep-research --date <YYYY-MM-DD>`
   - Aktif her hipodrom için `.\.venv\Scripts\python.exe -m backend.cli dossier --date <YYYY-MM-DD>` dosyasını incele ve **ağ erişimine sahip `self` alt-ajanı (`invoke_subagent`, TypeName=`self`)** veya doğrudan `search_web` ile günün açık yarış bültenlerini, sabah idman/galop övgülerini, eküri/pist haberlerini tarayarak gerçek kariyer istatistikleriyle sentezle *(Not: `research` alt-ajanı ağsız sandbox'ta çalıştığı için internet aramasında `self` veya ana ajandaki `search_web` kullanılır)*.
   - Üretilen Türkçe Baş Analist raporlarını `.\.venv\Scripts\python.exe -m backend.cli save-report --date <YYYY-MM-DD> --track-id <ID> --race-no 0 --file <rapor.md>` ile veritabanına (`agent_reports`) kaydet ve `quality-check` kapısını doğrula.
4. **Buluta ve Mobil Siteye İt (`hybrid-push`)**:
   - `.\.venv\Scripts\python.exe -m backend.cli hybrid-push`
   - Statik mobil site verisini (`static_data`) yeniler ve GitHub `ganyan-state` dalı bağlıysa tek sıkıştırılmış commit olarak senkronize eder; böylece GitHub Bulut bir sonraki turda yerel Pro Ajanın derin analizini ezmez.

import React, { useState } from 'react';
import { AlertTriangle, Cloud, Database, Download, Lock, Play, RefreshCw, Send, Trash2, Upload } from 'lucide-react';
import { api } from '../api';
import type { HealthData } from '../types';

interface Props {
  health: HealthData | null;
  selectedDate: string;
  isStaticCloud: boolean;
  onRefreshAll: () => Promise<void>;
}

export const ControlTab: React.FC<Props> = ({ health, selectedDate, isStaticCloud, onRefreshAll }) => {
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [logOutput, setLogOutput] = useState<string>('');
  const [uploadTrack, setUploadTrack] = useState('İstanbul');
  const [uploadDate, setUploadDate] = useState(selectedDate || '2026-12-29');
  const [uploadIsResults, setUploadIsResults] = useState(false);

  const exec = async (name: string, fn: () => Promise<any>) => {
    setBusyAction(name);
    try {
      const res = await fn();
      setLogOutput(JSON.stringify(res, null, 2));
      await onRefreshAll();
    } catch (e: any) {
      setLogOutput(`HATA: ${e.message || e}`);
    } finally {
      setBusyAction(null);
    }
  };

  const handleFile = async (ev: React.ChangeEvent<HTMLInputElement>) => {
    const f = ev.target.files?.[0];
    if (!f) return;
    await exec('import', () => api.uploadFile(f, uploadDate, uploadTrack, uploadIsResults));
    ev.target.value = '';
  };

  return (
    <div className="space-y-6">
      {isStaticCloud && (
        <div className="rounded-xl border border-sky-500/40 bg-sky-950/30 p-4 text-xs leading-relaxed text-sky-200">
          <div className="flex items-center gap-2 text-sm font-bold text-sky-300">
            <Cloud className="h-4 w-4" />
            <span>7/24 GitHub Bulut (Mobil Salt-Okunur) Görünümündesin</span>
          </div>
          <p className="mt-1.5">
            Evdeki bilgisayarın kapalıyken GitHub Actions her gün <strong>10:30</strong>, yarıştan <strong>30 dk önce (T-30m)</strong> ve{' '}
            <strong>22:45</strong>&apos;te bu siteyi otomatik günceller ve Telegram&apos;dan bildirim gönderir. Manuel veri çekme
            düğmeleri yerel bilgisayarında veya GitHub Actions &rarr; <em>Run workflow</em> üzerinden tetiklenir.
          </p>
        </div>
      )}

      {/* TJK Live Status & Provenance Banner */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-100">
            <Database className="h-4 w-4 text-emerald-400" />
            <span>Veri Kaynağı & Arşiv Durumu</span>
          </div>
          <div className="mt-3 space-y-1.5 text-xs text-slate-300">
            <div>
              Toplam Koşu: <span className="font-mono font-bold text-slate-100">{health?.races_total ?? 0}</span> (
              {health?.completed_races ?? 0} sonuçlanmış)
            </div>
            <div>
              Toplam Start Kaydı:{' '}
              <span className="font-mono font-bold text-slate-100">{health?.entries_total?.toLocaleString('tr-TR') ?? 0}</span>
            </div>
            <div>
              Tarih Aralığı:{' '}
              <span className="font-mono text-emerald-300">
                {health?.min_date ?? '-'} → {health?.max_date ?? '-'}
              </span>
            </div>
            <div className="pt-1">
              Kaynak Dağılımı:{' '}
              {Object.entries(health?.sources || {}).map(([src, cnt]) => (
                <span key={src} className="mr-2 rounded bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-amber-300">
                  {src}: {cnt}
                </span>
              ))}
            </div>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-100">
            <AlertTriangle
              className={`h-4 w-4 ${health?.tjk_cooldown?.active ? 'text-amber-400' : 'text-emerald-400'}`}
            />
            <span>TJK Canlı Bağlantı & MerlinCDN Hız Koruması</span>
          </div>
          <div className="mt-3 text-xs leading-relaxed text-slate-300">
            {health?.tjk_cooldown?.active ? (
              <div className="rounded-lg border border-amber-500/40 bg-amber-950/30 p-2.5 text-amber-200">
                TJK MerlinCDN <strong>HTTP 429</strong> bekleme süresi aktif. Bitiş:{' '}
                <span className="font-mono">{health.tjk_cooldown.cooldown_until}</span> (
                {Math.ceil(health.tjk_cooldown.remaining_seconds / 60)} dk kaldı). Sistem hız sınırına saygı duyar ve süre
                dolmadan istek göndermez.
              </div>
            ) : (
              <div className="rounded-lg border border-emerald-500/40 bg-emerald-950/30 p-2.5 text-emerald-200">
                TJK canlı bağlantısı istek kabul etmeye hazır (ardışık 2.5 sn nazik hız sınırı + kalıcı yerel HTML
                önbellek aktif).
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Action Buttons Grid */}
      {!isStaticCloud && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <button
            disabled={!!busyAction}
            onClick={() => exec('prelock', () => api.runAction('prelock', { race_date: selectedDate }))}
            className="flex items-center justify-center gap-2 rounded-xl border border-emerald-600/60 bg-emerald-950/30 p-4 text-sm font-semibold text-emerald-200 transition hover:bg-emerald-900/40 disabled:opacity-50"
          >
            <Lock className="h-4 w-4 text-emerald-400" />
            Son 30 Dk (T-30m) Kilit Analizi
          </button>

          <button
            disabled={!!busyAction}
            onClick={() => exec('telegram', () => api.runAction('test-telegram'))}
            className="flex items-center justify-center gap-2 rounded-xl border border-sky-600/60 bg-sky-950/30 p-4 text-sm font-semibold text-sky-200 transition hover:bg-sky-900/40 disabled:opacity-50"
          >
            <Send className="h-4 w-4 text-sky-400" />
            Telegram Test Bildirimi
          </button>

          <button
            disabled={!!busyAction}
            onClick={() => exec('sync-prog', () => api.runAction('sync-day', { race_date: selectedDate, is_results: false }))}
            className="flex items-center justify-center gap-2 rounded-xl border border-slate-700 bg-slate-900 p-4 text-sm font-semibold text-slate-100 transition hover:border-emerald-500 hover:bg-slate-800 disabled:opacity-50"
          >
            <Download className="h-4 w-4 text-emerald-400" />
            TJK Günün Programını Çek
          </button>

          <button
            disabled={!!busyAction}
            onClick={() => exec('predict', () => api.runAction('predict-day', { race_date: selectedDate }))}
            className="flex items-center justify-center gap-2 rounded-xl border border-slate-700 bg-slate-900 p-4 text-sm font-semibold text-slate-100 transition hover:border-sky-500 hover:bg-slate-800 disabled:opacity-50"
          >
            <Play className="h-4 w-4 text-sky-400" />
            Analiz & 3'lü Kupon Yenile
          </button>

          <button
            disabled={!!busyAction}
            onClick={() => exec('settle', () => api.runAction('settle-day', { race_date: selectedDate }))}
            className="flex items-center justify-center gap-2 rounded-xl border border-slate-700 bg-slate-900 p-4 text-sm font-semibold text-slate-100 transition hover:border-amber-500 hover:bg-slate-800 disabled:opacity-50"
          >
            <RefreshCw className="h-4 w-4 text-amber-400" />
            Sonuçları Değerlendir (Post-Mortem)
          </button>

          <button
            disabled={!!busyAction}
            onClick={() => exec('retrain', () => api.runAction('retrain'))}
            className="flex items-center justify-center gap-2 rounded-xl border border-slate-700 bg-slate-900 p-4 text-sm font-semibold text-slate-100 transition hover:border-violet-500 hover:bg-slate-800 disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 text-violet-400 ${busyAction === 'retrain' ? 'animate-spin' : ''}`} />
            İngiliz & Arap Yeniden Eğit
          </button>

          <button
            disabled={!!busyAction}
            onClick={() => exec('backfill', () => api.runAction('backfill', { years: 2, max_days: 14 }))}
            className="flex items-center justify-center gap-2 rounded-xl border border-slate-700 bg-slate-900 p-4 text-sm font-semibold text-slate-100 transition hover:border-cyan-500 hover:bg-slate-800 disabled:opacity-50"
          >
            <Download className="h-4 w-4 text-cyan-400" />
            2 Yıllık TJK Backfill (14 Gün)
          </button>

          <button
            disabled={!!busyAction}
            onClick={() => exec('hybrid-pull', () => api.runAction('hybrid-pull'))}
            className="flex items-center justify-center gap-2 rounded-xl border border-violet-600/60 bg-violet-950/30 p-4 text-sm font-semibold text-violet-200 transition hover:bg-violet-900/40 disabled:opacity-50"
          >
            <Cloud className="h-4 w-4 text-violet-400" />
            Buluttan Çek (Cloud Pull)
          </button>

          <button
            disabled={!!busyAction}
            onClick={() => exec('hybrid-push', () => api.runAction('hybrid-push'))}
            className="flex items-center justify-center gap-2 rounded-xl border border-teal-600/60 bg-teal-950/30 p-4 text-sm font-semibold text-teal-200 transition hover:bg-teal-900/40 disabled:opacity-50"
          >
            <Cloud className="h-4 w-4 text-teal-400" />
            Buluta & Mobil Siteye Gönder
          </button>

          <button
            disabled={!!busyAction}
            onClick={() => exec('purge', () => api.runAction('purge-benchmark'))}
            className="flex items-center justify-center gap-2 rounded-xl border border-rose-800/70 bg-rose-950/30 p-4 text-sm font-semibold text-rose-200 transition hover:bg-rose-900/40 disabled:opacity-50"
          >
            <Trash2 className="h-4 w-4 text-rose-400" />
            Simülasyon Verisini Temizle
          </button>
        </div>
      )}

      {/* Hybrid Local <-> Cloud Run Ledger */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-bold text-slate-200">
            <Cloud className="h-4 w-4 text-violet-400" />
            <span>Hibrit Nöbet Defteri (Yerel Pro Ajan ↔ GitHub Bulut)</span>
          </div>
          <span className="font-mono text-xs text-slate-400">
            GitHub Origin: {health?.git_remote_configured ? 'BAĞLI' : 'Henüz bağlı değil (publish_to_github.bat)'}
          </span>
        </div>
        {(health?.recent_ledger || []).length === 0 ? (
          <div className="text-xs text-slate-400">Henüz görev kaydı bulunmuyor.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th className="py-2">Tarih</th>
                  <th className="py-2">Görev</th>
                  <th className="py-2">Çalıştıran Aktör</th>
                  <th className="py-2">Zaman (UTC)</th>
                  <th className="py-2">Özet</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {(health?.recent_ledger || []).slice(0, 12).map((row) => (
                  <tr key={row.id}>
                    <td className="py-1.5 font-mono text-slate-300">{row.race_date}</td>
                    <td className="py-1.5 font-mono font-semibold text-slate-200">{row.task_key}</td>
                    <td className="py-1.5">
                      <span
                        className={`rounded px-2 py-0.5 font-mono text-[10px] font-bold ${
                          row.actor === 'LOCAL_PRO_AGENT'
                            ? 'bg-violet-500/25 text-violet-300'
                            : row.actor === 'CLOUD_ENGINE'
                              ? 'bg-sky-500/25 text-sky-300'
                              : 'bg-slate-800 text-slate-300'
                        }`}
                      >
                        {row.actor}
                      </span>
                    </td>
                    <td className="py-1.5 font-mono text-slate-400">{row.completed_at}</td>
                    <td className="py-1.5 text-slate-300">{row.notes || '-'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Offline HTML / CSV Importer */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="mb-3 flex items-center gap-2 text-sm font-bold text-slate-200">
          <Upload className="h-4 w-4 text-emerald-400" />
          <span>Yerel TJK HTML veya CSV Bülten / Sonuç İçe Aktarma</span>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-xs">
          <input
            type="date"
            value={uploadDate}
            onChange={(e) => setUploadDate(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-slate-100"
          />
          <select
            value={uploadTrack}
            onChange={(e) => setUploadTrack(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-100"
          >
            {(health?.tracks || []).map((t) => (
              <option key={t.sehir_id} value={t.name}>
                {t.name}
              </option>
            ))}
          </select>
          <label className="flex items-center gap-1.5 text-slate-300">
            <input
              type="checkbox"
              checked={uploadIsResults}
              onChange={(e) => setUploadIsResults(e.target.checked)}
            />
            Resmi Sonuç Dosyası
          </label>
          <label className="cursor-pointer rounded-lg bg-slate-800 px-3 py-1.5 font-semibold text-emerald-300 hover:bg-slate-700">
            CSV / HTML Dosyası Seç
            <input type="file" accept=".csv,.html,.htm" onChange={handleFile} className="hidden" />
          </label>
        </div>
      </div>

      {/* Action Log Output */}
      {logOutput && (
        <div className="rounded-xl border border-slate-800 bg-slate-950 p-4">
          <div className="mb-1.5 text-xs font-bold uppercase tracking-wider text-slate-400">Son İşlem Çıktısı</div>
          <pre className="max-h-72 overflow-auto font-mono text-xs text-emerald-300">{logOutput}</pre>
        </div>
      )}
    </div>
  );
};

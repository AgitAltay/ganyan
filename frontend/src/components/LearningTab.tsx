import React, { useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Brain, CheckCircle2, FileText } from 'lucide-react';
import { api } from '../api';

export const LearningTab: React.FC = () => {
  const [data, setData] = useState<any>(null);

  useEffect(() => {
    api.getLearningDashboard().then(setData).catch(() => {});
  }, []);

  if (!data) {
    return <div className="p-8 text-center text-slate-400">Öz-öğrenme ve performans karnesi yükleniyor...</div>;
  }

  const kpis = data.kpis || {};

  return (
    <div className="space-y-6">
      {/* KPI Cards */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Kümülatif Kupon ROI</div>
          <div
            className={`mt-1 font-mono text-2xl font-bold tabular-nums ${
              (kpis.cum_roi_pct ?? 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'
            }`}
          >
            {(kpis.cum_roi_pct ?? 0) >= 0 ? '+' : ''}
            {kpis.cum_roi_pct ?? 0}%
          </div>
          <div className="mt-0.5 font-mono text-[11px] text-slate-400">
            Net: {(kpis.cum_net_pnl_tl ?? 0) >= 0 ? '+' : ''}
            {(kpis.cum_net_pnl_tl ?? 0).toLocaleString('tr-TR')} TL
          </div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Top-1 İsabet Oranı</div>
          <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-sky-400">
            %{kpis.avg_top1_pct ?? 0}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-400">{kpis.days_evaluated ?? 0} yarış günü</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Banko (TEK) İsabet</div>
          <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-amber-400">
            %{kpis.banko_hit_pct ?? 0}
          </div>
          <div className="mt-0.5 font-mono text-[11px] text-slate-400">
            {kpis.banko_hits ?? 0} / {kpis.banko_total ?? 0} ayak
          </div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Ort. Brier Skoru</div>
          <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-emerald-300">
            {kpis.avg_brier ?? '-'}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-400">Düşük = Daha Kalibre</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Ort. Log-Loss</div>
          <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-violet-300">
            {kpis.avg_log_loss ?? '-'}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-400">Olasılık Keskinliği</div>
        </div>
      </div>

      {/* Charts: Cumulative P&L + Calibration Curve */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="mb-3 text-sm font-bold text-slate-200">Kümülatif Kupon Kâr / Zarar Eğrisi (TL)</h3>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={data.roi_series || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="date" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} />
                <Tooltip contentStyle={{ backgroundColor: '#0f172a', border: '1px solid #334155', fontSize: 12 }} />
                <Line type="monotone" dataKey="cum_net_pnl_tl" name="Kümülatif Net (TL)" stroke="#10b981" strokeWidth={2.5} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="mb-3 text-sm font-bold text-slate-200">Model Kalibrasyon Eğrisi (Tahmin % vs Gerçekleşen %)</h3>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.calibration_curve || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="bucket" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} unit="%" />
                <Tooltip contentStyle={{ backgroundColor: '#0f172a', border: '1px solid #334155', fontSize: 12 }} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Bar dataKey="predicted_pct" name="Tahmin Edilen %" fill="#38bdf8" radius={[3, 3, 0, 0]} />
                <Bar dataKey="actual_pct" name="Gerçekleşen %" fill="#10b981" radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Error Attribution & Learned Rules */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="mb-3 text-sm font-bold text-slate-200">Neden Yattık? (Hata Kök Neden Dağılımı)</h3>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart layout="vertical" data={data.error_breakdown || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis type="number" stroke="#94a3b8" fontSize={11} />
                <YAxis type="category" dataKey="label" stroke="#94a3b8" fontSize={11} width={160} />
                <Tooltip contentStyle={{ backgroundColor: '#0f172a', border: '1px solid #334155', fontSize: 12 }} />
                <Bar dataKey="count" name="Koşu Sayısı" fill="#f43f5e" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="mb-3 flex items-center gap-2 text-sm font-bold text-emerald-300">
            <Brain className="h-4 w-4" />
            <span>Öğrenilmiş İstatistiksel Kurallar (n ≥ 30 Korumalı)</span>
          </div>
          <div className="max-h-56 space-y-2 overflow-y-auto pr-1 text-xs">
            {(data.learned_rules || []).length === 0 ? (
              <div className="text-slate-400">Henüz değerlendirilmiş kural adayı yok.</div>
            ) : (
              (data.learned_rules || []).slice(0, 12).map((r: any) => (
                <div
                  key={r.rule_key}
                  className={`rounded-lg border p-2.5 ${
                    r.active
                      ? 'border-emerald-500/40 bg-emerald-950/20 text-slate-200'
                      : 'border-slate-800 bg-slate-950/60 text-slate-400'
                  }`}
                >
                  <div className="flex items-center justify-between font-mono text-[11px]">
                    <span className="font-bold">{r.rule_key}</span>
                    <span className={r.active ? 'text-emerald-400' : 'text-slate-500'}>
                      {r.active ? `AKTİF (${r.adjustment_weight >= 0 ? '+' : ''}${r.adjustment_weight})` : `İzleniyor (n=${r.sample_size})`}
                    </span>
                  </div>
                  <p className="mt-1">{r.description_tr}</p>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* Model Registry Champion vs Challenger */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <h3 className="mb-3 text-sm font-bold text-slate-200">Aktif Şampiyon Modeller (İngiliz & Arap Ayrı)</h3>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 text-slate-400">
              <tr>
                <th className="py-2">Model Sürümü</th>
                <th className="py-2">Irk</th>
                <th className="py-2 text-right">Eğitim / Test Koşu</th>
                <th className="py-2 text-right">Val Log-Loss</th>
                <th className="py-2 text-right">Val Brier</th>
                <th className="py-2 text-right">Val Top-1</th>
                <th className="py-2 text-right">Benter (α / β)</th>
                <th className="py-2 text-center">Durum</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
              {(data.model_registry || []).map((m: any) => (
                <tr key={m.version}>
                  <td className="py-2 text-slate-200">{m.version}</td>
                  <td className="py-2 font-sans font-bold text-amber-300">{m.breed}</td>
                  <td className="py-2 text-right text-slate-300">
                    {m.train_races} / {m.val_races}
                  </td>
                  <td className="py-2 text-right text-slate-200">{m.val_log_loss}</td>
                  <td className="py-2 text-right text-slate-200">{m.val_brier}</td>
                  <td className="py-2 text-right text-emerald-400">%{(m.val_top1 * 100).toFixed(1)}</td>
                  <td className="py-2 text-right text-sky-300">
                    {m.alpha} / {m.beta}
                  </td>
                  <td className="py-2 text-center">
                    {m.is_champion ? (
                      <span className="inline-flex items-center gap-1 rounded bg-emerald-500/20 px-2 py-0.5 font-sans font-bold text-emerald-300">
                        <CheckCircle2 className="h-3 w-3" /> ŞAMPİYON
                      </span>
                    ) : (
                      <span className="font-sans text-slate-500">Arşiv</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Daily Post-Mortem Reports */}
      <div className="space-y-3">
        <div className="flex items-center gap-2 text-sm font-bold text-slate-200">
          <FileText className="h-4 w-4 text-amber-400" />
          <span>Günlük Post-Mortem Değerlendirme Raporları</span>
        </div>
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          {(data.post_mortems || []).slice(0, 8).map((pm: any) => (
            <div key={pm.id} className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 text-xs">
              <div className="flex items-center justify-between border-b border-slate-800 pb-2">
                <span className="font-bold text-slate-100">
                  {pm.race_date} · {pm.track_name}
                </span>
                <span
                  className={`font-mono font-bold ${
                    (pm.roi_pct ?? 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'
                  }`}
                >
                  ROI: {(pm.roi_pct ?? 0) >= 0 ? '+' : ''}
                  {pm.roi_pct ?? 0}%
                </span>
              </div>
              <pre className="mt-2 whitespace-pre-wrap font-sans leading-relaxed text-slate-300">{pm.summary_md}</pre>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};

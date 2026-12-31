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
import { AlertTriangle, Brain, CheckCircle2, FileText, ShieldCheck, Sparkles, Target } from 'lucide-react';
import { api } from '../api';
import type { CouponAuditResponse, WinningFactorsResponse } from '../types';

const TIER_ORDER = ['EKONOMIK', 'DENGELI', 'GENIS', 'VALUE_TEK', 'VALUE_IKILI'];
const SIX_TIERS = new Set(['EKONOMIK', 'DENGELI', 'GENIS']);
const RANK_ORDER = ['1', '2', '3', '4', '5', '6+'];

function fmtQ(q: number): string {
  if (q < 0.0001) return q.toExponential(1);
  return q.toFixed(4);
}

export const LearningTab: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [couponAudit, setCouponAudit] = useState<CouponAuditResponse | null>(null);
  const [winningFactors, setWinningFactors] = useState<WinningFactorsResponse | null>(null);

  useEffect(() => {
    api.getLearningDashboard().then(setData).catch(() => {});
    api.getCouponAudit().then(setCouponAudit).catch(() => {});
    api.getWinningFactors().then(setWinningFactors).catch(() => {});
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

      {/* Panel A: Kupon Öz-Denetim & 5/6 Kırılma Analizi */}
      {couponAudit && (
        <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/75 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
            <div className="flex items-center gap-2">
              <Target className="h-4 w-4 text-emerald-400" />
              <h3 className="text-sm font-bold text-slate-100">Kupon Öz-Denetim &amp; 5/6 Kırılma Analizi</h3>
              <span className="rounded bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-300">
                {couponAudit.meta.total_settled_coupons} sonuçlanmış kupon · {couponAudit.meta.total_settled_6li_cards} 6&apos;lı kartı
              </span>
            </div>
            {couponAudit.dominance_violations.count === 0 &&
            couponAudit.dominance_violations.subset_violation_cards === 0 ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-950/50 px-3 py-1 text-xs font-semibold text-emerald-300">
                <ShieldCheck className="h-3.5 w-3.5" />0 Kademe İnversiyonu · EKONOMIK ⊆ DENGELI ⊆ GENIS
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-rose-500/40 bg-rose-950/50 px-3 py-1 text-xs font-semibold text-rose-300">
                <AlertTriangle className="h-3.5 w-3.5" />
                {couponAudit.dominance_violations.count} İnversiyon /{' '}
                {couponAudit.dominance_violations.subset_violation_cards} Alt-Küme İhlali
              </span>
            )}
          </div>

          {/* Tier Summary Table */}
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th className="py-2 pr-3">Kademe</th>
                  <th className="py-2 text-right">Adet</th>
                  <th className="py-2 text-right">İsabet</th>
                  <th className="py-2 text-right">Yatırım (TL)</th>
                  <th className="py-2 text-right">Kazanç (TL)</th>
                  <th className="py-2 text-right">Net K/Z (TL)</th>
                  <th className="py-2 text-right">ROI %</th>
                  <th className="py-2 text-right">6/6 · 5/6 · 4/6 · ≤3/6</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                {TIER_ORDER.filter((t) => couponAudit.tier_summary[t]).map((tier) => {
                  const s = couponAudit.tier_summary[tier];
                  const ld = s.leg_distribution;
                  return (
                    <tr key={tier}>
                      <td className="py-2 pr-3 font-sans font-bold text-slate-200">{tier}</td>
                      <td className="py-2 text-right text-slate-300">{s.count}</td>
                      <td className="py-2 text-right text-sky-300">
                        {s.hits} (%{s.hit_rate_pct.toFixed(1)})
                      </td>
                      <td className="py-2 text-right text-slate-300">{s.total_staked_tl.toLocaleString('tr-TR')}</td>
                      <td className="py-2 text-right text-slate-200">{s.total_payout_tl.toLocaleString('tr-TR')}</td>
                      <td className={`py-2 text-right font-semibold ${s.net_pnl_tl >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
                        {s.net_pnl_tl >= 0 ? '+' : ''}
                        {s.net_pnl_tl.toLocaleString('tr-TR')}
                      </td>
                      <td className={`py-2 text-right font-bold ${s.roi_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
                        {s.roi_pct >= 0 ? '+' : ''}
                        {s.roi_pct.toFixed(1)}%
                      </td>
                      <td className="py-2 text-right text-slate-400">
                        {SIX_TIERS.has(tier) ? `${ld['6/6']} · ${ld['5/6']} · ${ld['4/6']} · ${ld['<=3/6']}` : '-'}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Strategy Miss Breakdown + Winner Model-Rank Distribution */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-lg border border-slate-800/90 bg-slate-950/60 p-3">
              <div className="mb-2 text-xs font-bold text-slate-200">
                Kaçan Ayak Strateji Dağılımı ({couponAudit.miss_diagnostics.total_missed_legs} /{' '}
                {couponAudit.miss_diagnostics.total_6li_legs} ayak)
              </div>
              <div className="space-y-2">
                {Object.entries(couponAudit.miss_diagnostics.by_strategy || {}).map(([strat, st]) => (
                  <div key={strat} className="space-y-1 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-200">{strat}</span>
                      <span className="font-mono text-[11px] text-slate-300">
                        {st.missed_legs}/{st.total_legs} yattı (Yatma %{st.miss_rate_pct.toFixed(1)} · Pay %
                        {st.share_of_misses_pct.toFixed(1)})
                      </span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                      <div
                        className="h-full rounded-full bg-rose-500/80"
                        style={{ width: `${Math.min(100, st.miss_rate_pct)}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-lg border border-slate-800/90 bg-slate-950/60 p-3">
              <div className="mb-2 text-xs font-bold text-slate-200">Yatan Ayaklarda Kazananın Model Sırası</div>
              <div className="grid grid-cols-6 gap-2 pt-1">
                {RANK_ORDER.map((rk) => {
                  const bucket = couponAudit.miss_diagnostics.by_model_rank?.[rk] || { count: 0, pct: 0 };
                  return (
                    <div key={rk} className="rounded-lg border border-slate-800 bg-slate-900/80 p-2 text-center">
                      <div className="text-[10px] font-semibold text-slate-400">Sıra {rk}</div>
                      <div className="mt-0.5 font-mono text-sm font-bold text-amber-300">%{bucket.pct.toFixed(1)}</div>
                      <div className="font-mono text-[10px] text-slate-500">{bucket.count} ayak</div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>

          {/* Top 5/6 Near-Misses Table */}
          {couponAudit.near_miss_5of6.length > 0 && (
            <div className="rounded-lg border border-slate-800/90 bg-slate-950/60 p-3">
              <div className="mb-2 flex items-center justify-between">
                <span className="text-xs font-bold text-amber-300">
                  Tek Ayaktan Yatanlar (5/6) — Karşı-Olgusal Kurtarma Maliyeti ({couponAudit.near_miss_5of6.length} kupon)
                </span>
                <span className="text-[11px] text-slate-400">En düşük ek maliyetli ilk 10 örnek</span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[11px]">
                  <thead className="border-b border-slate-800 text-slate-400">
                    <tr>
                      <th className="py-1.5 pr-2">Tarih · Hipodrom</th>
                      <th className="py-1.5 pr-2">Kademe</th>
                      <th className="py-1.5 pr-2">Yatan Ayak</th>
                      <th className="py-1.5 pr-2">Kazanan At (Model / AGF)</th>
                      <th className="py-1.5 text-right">Ek At</th>
                      <th className="py-1.5 text-right">Ek Maliyet</th>
                      <th className="py-1.5 text-right">Resmi 6&apos;lı</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                    {[...couponAudit.near_miss_5of6]
                      .sort(
                        (a, b) =>
                          (a.counterfactual_extra_cost_tl ?? 1e9) - (b.counterfactual_extra_cost_tl ?? 1e9),
                      )
                      .slice(0, 10)
                      .map((nm) => (
                        <tr key={`${nm.coupon_id}-${nm.missed_leg}`}>
                          <td className="py-1.5 pr-2 font-sans text-slate-200">
                            {nm.race_date} · {nm.track_name}
                          </td>
                          <td className="py-1.5 pr-2 font-sans font-bold text-sky-300">{nm.tier}</td>
                          <td className="py-1.5 pr-2 text-slate-300">
                            {nm.missed_leg}. Ayak ({nm.race_number}.K · {nm.leg_strategy})
                          </td>
                          <td className="py-1.5 pr-2 font-sans text-slate-200">
                            #{nm.winner_program_no ?? '?'} {nm.winner_horse_name ?? '-'}{' '}
                            <span className="font-mono text-amber-300">
                              (M#{nm.winner_model_rank ?? '-'} / AGF#{nm.winner_agf_rank ?? '-'})
                            </span>
                          </td>
                          <td className="py-1.5 text-right text-slate-300">+{nm.extra_horses_needed ?? '-'}</td>
                          <td className="py-1.5 text-right font-semibold text-amber-300">
                            {nm.counterfactual_extra_cost_tl != null
                              ? `+${nm.counterfactual_extra_cost_tl.toLocaleString('tr-TR')} TL`
                              : '-'}
                          </td>
                          <td className="py-1.5 text-right text-emerald-400">
                            {nm.official_6li_payout_tl != null
                              ? `${nm.official_6li_payout_tl.toLocaleString('tr-TR')} TL`
                              : '-'}
                          </td>
                        </tr>
                      ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Actionable Turkish Recommendations */}
          {couponAudit.recommendations_tr.length > 0 && (
            <div className="rounded-lg border border-emerald-500/20 bg-emerald-950/15 p-3 text-xs">
              <div className="mb-1.5 font-bold text-emerald-300">Aksiyon Önerileri</div>
              <ul className="list-disc space-y-1 pl-4 text-slate-200">
                {couponAudit.recommendations_tr.map((rec, i) => (
                  <li key={i}>{rec}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {/* Panel B: Kazanan Atların İstatistiksel Şifresi (10 Faktör + FDR) */}
      {winningFactors && (
        <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/75 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-amber-400" />
              <h3 className="text-sm font-bold text-slate-100">
                Kazanan Atların İstatistiksel Şifresi (10 Faktör + BH-FDR)
              </h3>
            </div>
            <span className="rounded bg-slate-800 px-2.5 py-0.5 font-mono text-[11px] text-slate-300">
              {winningFactors.total_races.toLocaleString('tr-TR')} koşu ·{' '}
              {winningFactors.total_starters.toLocaleString('tr-TR')} start · FDR Eşiği: n≥30, |Δ|≥%5, q≤
              {winningFactors.fdr_threshold}
            </span>
          </div>

          {/* Breed & Surface Compact Summary */}
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <div className="rounded-lg border border-slate-800/90 bg-slate-950/60 p-3">
              <div className="mb-2 text-xs font-bold text-amber-300">Irk Karşılaştırması (INGILIZ vs ARAP)</div>
              <div className="grid grid-cols-2 gap-2 text-xs">
                {(['INGILIZ', 'ARAP'] as const).map((brd) => {
                  const bm = winningFactors.breed_comparison?.[brd];
                  if (!bm) return null;
                  return (
                    <div key={brd} className="rounded border border-slate-800 bg-slate-900/70 p-2.5">
                      <div className="flex items-center justify-between">
                        <span className="font-bold text-slate-100">{brd}</span>
                        <span className="font-mono text-[11px] text-slate-400">{bm.races} koşu</span>
                      </div>
                      <div className="mt-1.5 space-y-0.5 font-mono text-[11px] text-slate-300">
                        <div>AGF #1: %{bm.agf1_win_pct.toFixed(1)} · Sürpriz: %{bm.surprise_pct.toFixed(1)}</div>
                        <div>
                          İç Kulvar: %{bm.inside_win_pct.toFixed(1)} · Dış: %{bm.outside_win_pct.toFixed(1)}
                        </div>
                        <div>Ort. Kazanan Ganyan: {bm.avg_win_ganyan != null ? bm.avg_win_ganyan.toFixed(2) : '-'}</div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            <div className="rounded-lg border border-slate-800/90 bg-slate-950/60 p-3">
              <div className="mb-2 text-xs font-bold text-sky-300">Pist Bazlı Özet (Kum / Çim / Sentetik)</div>
              <div className="grid grid-cols-3 gap-2 text-xs">
                {Object.entries(winningFactors.surface_breakdown || {}).map(([surf, sm]) => (
                  <div key={surf} className="rounded border border-slate-800 bg-slate-900/70 p-2">
                    <div className="font-bold text-slate-100">{surf}</div>
                    <div className="mt-1 space-y-0.5 font-mono text-[11px] text-slate-300">
                      <div>{sm.races} koşu</div>
                      <div>AGF#1 %{sm.agf1_win_pct.toFixed(1)}</div>
                      <div>Sürpriz %{sm.surprise_pct.toFixed(1)}</div>
                      <div>İç %{sm.inside_win_pct.toFixed(1)}</div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          {/* 10 Quantitative Factors + BH-FDR Table */}
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th className="py-2 pr-3">Faktör</th>
                  <th className="py-2 text-right">n</th>
                  <th className="py-2 text-right">Gerçekleşen</th>
                  <th className="py-2 text-right">Beklenen</th>
                  <th className="py-2 text-right">Fark (Δ)</th>
                  <th className="py-2 text-right">z-Skor</th>
                  <th className="py-2 text-right">FDR q</th>
                  <th className="py-2 text-right">ROI %</th>
                  <th className="py-2 text-center">FDR Kapısı</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                {winningFactors.overall_factors.map((f) => (
                  <tr key={f.factor_key} className={f.significant_fdr ? 'bg-emerald-950/20' : ''}>
                    <td className="py-2 pr-3 font-sans">
                      <div className="font-mono text-[11px] font-bold text-slate-200">{f.factor_key}</div>
                      <div className="text-[11px] text-slate-400">{f.label_tr}</div>
                    </td>
                    <td className="py-2 text-right text-slate-300">{f.sample_size}</td>
                    <td className="py-2 text-right text-slate-200">%{(f.observed_rate * 100).toFixed(1)}</td>
                    <td className="py-2 text-right text-slate-400">%{(f.expected_rate * 100).toFixed(1)}</td>
                    <td
                      className={`py-2 text-right font-bold ${
                        f.effect_delta >= 0.05
                          ? 'text-emerald-400'
                          : f.effect_delta <= -0.05
                          ? 'text-rose-400'
                          : 'text-slate-300'
                      }`}
                    >
                      {f.effect_delta >= 0 ? '+' : ''}
                      {(f.effect_delta * 100).toFixed(1)}p
                    </td>
                    <td className="py-2 text-right text-slate-300">
                      {f.z_score >= 0 ? '+' : ''}
                      {f.z_score.toFixed(2)}
                    </td>
                    <td className="py-2 text-right text-sky-300">{fmtQ(f.q_value)}</td>
                    <td
                      className={`py-2 text-right font-semibold ${
                        f.roi_pct == null
                          ? 'text-slate-500'
                          : f.roi_pct >= 0
                          ? 'text-emerald-400'
                          : 'text-rose-400'
                      }`}
                    >
                      {f.roi_pct != null ? `${f.roi_pct >= 0 ? '+' : ''}${f.roi_pct.toFixed(1)}%` : '-'}
                    </td>
                    <td className="py-2 text-center font-sans">
                      {f.significant_fdr ? (
                        <span className="inline-flex items-center gap-1 rounded bg-emerald-500/20 px-2 py-0.5 text-[10px] font-bold text-emerald-300">
                          <CheckCircle2 className="h-3 w-3" /> FDR AKTİF
                        </span>
                      ) : f.sample_size < 30 ? (
                        <span className="rounded bg-slate-800 px-2 py-0.5 text-[10px] text-slate-400">Yetersiz n</span>
                      ) : (
                        <span className="rounded bg-slate-800 px-2 py-0.5 text-[10px] text-slate-400">Eşik Altı</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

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

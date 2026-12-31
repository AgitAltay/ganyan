import React, { useEffect, useState } from 'react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { api } from '../api';
import type { HealthData } from '../types';

interface Props {
  health: HealthData | null;
}

export const AnalyticsTab: React.FC<Props> = ({ health }) => {
  const [track, setTrack] = useState('ALL');
  const [surface, setSurface] = useState('ALL');
  const [breed, setBreed] = useState('ALL');
  const [distBand, setDistBand] = useState('ALL');
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);

  const loadData = async () => {
    setLoading(true);
    try {
      const filters: Record<string, string> = { track_name: track, surface, breed };
      if (distBand === 'SPRINT') {
        filters.distance_max = '1399';
      } else if (distBand === 'ORTA') {
        filters.distance_min = '1400';
        filters.distance_max = '1800';
      } else if (distBand === 'UZUN') {
        filters.distance_min = '1900';
      }
      const res = await api.getAnalyticsOverview(filters);
      setData(res);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [track, surface, breed, distBand]);

  return (
    <div className="space-y-6">
      {/* Filter Bar */}
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-800 bg-slate-900/80 p-4 text-sm">
        <select
          value={track}
          onChange={(e) => setTrack(e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-slate-100"
        >
          <option value="ALL">Tüm Yurt İçi Hipodromlar</option>
          {(health?.tracks || []).map((t) => (
            <option key={t.sehir_id} value={t.name}>
              {t.name}
            </option>
          ))}
        </select>
        <select
          value={surface}
          onChange={(e) => setSurface(e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-slate-100"
        >
          <option value="ALL">Tüm Pistler</option>
          <option value="Çim">Çim</option>
          <option value="Kum">Kum</option>
          <option value="Sentetik">Sentetik</option>
        </select>
        <select
          value={breed}
          onChange={(e) => setBreed(e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-slate-100"
        >
          <option value="ALL">İngiliz + Arap</option>
          <option value="INGILIZ">Safkan İngiliz</option>
          <option value="ARAP">Safkan Arap</option>
        </select>
        <select
          value={distBand}
          onChange={(e) => setDistBand(e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-slate-100"
        >
          <option value="ALL">Tüm Mesafeler</option>
          <option value="SPRINT">Sprint (&lt;1400m)</option>
          <option value="ORTA">Orta (1400-1800m)</option>
          <option value="UZUN">Uzun (1900m+)</option>
        </select>
        {loading && <span className="text-xs text-emerald-400">DuckDB sorgulanıyor...</span>}
      </div>

      {data && (
        <>
          {/* Summary KPIs */}
          <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs text-slate-400">Analiz Edilen Koşu</div>
              <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-slate-100">
                {data.summary?.races?.toLocaleString('tr-TR') ?? 0}
              </div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs text-slate-400">AGF #1 Favori Kazanma %</div>
              <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-emerald-400">
                %{data.summary?.agf1_win_rate_pct ?? 0}
              </div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs text-slate-400">Sürpriz Payı (AGF 4+)</div>
              <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-amber-400">
                %{data.summary?.surprise_winner_share_pct ?? 0}
              </div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <div className="text-xs text-slate-400">Ort. Kazanan Ganyan</div>
              <div className="mt-1 font-mono text-2xl font-bold tabular-nums text-sky-400">
                {data.summary?.avg_winning_ganyan ?? 0} TL
              </div>
            </div>
          </div>

          {/* Charts Row: Start Gate Bias & AGF Rank Win Rates */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <h3 className="mb-3 text-sm font-bold text-slate-200">Kulvar (Start No) Kazanma Yüzdesi Haritası</h3>
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.gate_bias || []}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="bucket" stroke="#94a3b8" fontSize={12} />
                    <YAxis stroke="#94a3b8" fontSize={12} unit="%" />
                    <Tooltip
                      contentStyle={{ backgroundColor: '#0f172a', border: '1px solid #334155', fontSize: 12 }}
                    />
                    <Bar dataKey="win_rate_pct" name="Kazanma %" fill="#10b981" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <h3 className="mb-3 text-sm font-bold text-slate-200">AGF Sırasına Göre Gerçekleşen Kazanma %</h3>
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={data.agf_rank_stats || []}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="bucket" stroke="#94a3b8" fontSize={12} />
                    <YAxis stroke="#94a3b8" fontSize={12} unit="%" />
                    <Tooltip
                      contentStyle={{ backgroundColor: '#0f172a', border: '1px solid #334155', fontSize: 12 }}
                    />
                    <Bar dataKey="win_rate_pct" name="Kazanma %" fill="#f59e0b" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          {/* Leaderboards: Sires & Jockeys */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <h3 className="mb-3 text-sm font-bold text-slate-200">Baba Hattı (Pedigri) Liderlik Tablosu</h3>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-800 text-slate-400">
                    <tr>
                      <th className="py-2">Baba (Sire)</th>
                      <th className="py-2 text-right">Start</th>
                      <th className="py-2 text-right">1.lik</th>
                      <th className="py-2 text-right">Kazanma %</th>
                      <th className="py-2 text-right">Tabela %</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                    {(data.sire_leaderboard || []).slice(0, 10).map((r: any) => (
                      <tr key={r.bucket}>
                        <td className="py-2 font-sans font-medium text-slate-200">{r.bucket}</td>
                        <td className="py-2 text-right text-slate-400">{r.starts}</td>
                        <td className="py-2 text-right text-slate-200">{r.wins}</td>
                        <td className="py-2 text-right font-bold text-emerald-400">%{r.win_rate_pct}</td>
                        <td className="py-2 text-right text-sky-300">%{r.top3_rate_pct}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
              <h3 className="mb-3 text-sm font-bold text-slate-200">Jokey & Antrenör Sinerji Liderleri</h3>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-800 text-slate-400">
                    <tr>
                      <th className="py-2">Jokey / Antrenör</th>
                      <th className="py-2 text-right">Start</th>
                      <th className="py-2 text-right">1.lik</th>
                      <th className="py-2 text-right">Kazanma %</th>
                      <th className="py-2 text-right">Düz ROI</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60 font-mono tabular-nums">
                    {(data.jockey_trainer_leaderboard || []).slice(0, 10).map((r: any) => (
                      <tr key={r.bucket}>
                        <td className="py-2 font-sans font-medium text-slate-200">{r.bucket}</td>
                        <td className="py-2 text-right text-slate-400">{r.starts}</td>
                        <td className="py-2 text-right text-slate-200">{r.wins}</td>
                        <td className="py-2 text-right font-bold text-emerald-400">%{r.win_rate_pct}</td>
                        <td
                          className={`py-2 text-right ${
                            r.flat_win_roi_pct >= 0 ? 'text-emerald-400' : 'text-rose-400'
                          }`}
                        >
                          {r.flat_win_roi_pct >= 0 ? '+' : ''}
                          {r.flat_win_roi_pct}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>

          {/* Historical Winners Table */}
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
            <h3 className="mb-3 text-sm font-bold text-slate-200">Geçmiş Yarış Sonuçları (Son 40 Kazanan)</h3>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-800 text-slate-400">
                  <tr>
                    <th className="py-2">Tarih</th>
                    <th className="py-2">Hipodrom</th>
                    <th className="py-2">Koşu</th>
                    <th className="py-2">Pist / Mesafe</th>
                    <th className="py-2">Kazanan At</th>
                    <th className="py-2">Kulvar</th>
                    <th className="py-2">Jokey</th>
                    <th className="py-2 text-right">AGF</th>
                    <th className="py-2 text-right">Ganyan</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {(data.recent_winners || []).slice(0, 40).map((w: any, i: number) => (
                    <tr key={i} className="hover:bg-slate-800/40">
                      <td className="py-1.5 font-mono text-slate-400">{w.race_date}</td>
                      <td className="py-1.5 text-slate-200">{w.track_name}</td>
                      <td className="py-1.5 font-mono text-slate-300">
                        {w.race_number}. ({w.breed})
                      </td>
                      <td className="py-1.5 text-slate-300">
                        {w.distance_m}m {w.surface}
                      </td>
                      <td className="py-1.5 font-semibold text-emerald-300">
                        #{w.winner_no} {w.winner_name}
                      </td>
                      <td className="py-1.5 font-mono text-slate-300">{w.winner_gate}</td>
                      <td className="py-1.5 text-slate-300">{w.winner_jockey}</td>
                      <td className="py-1.5 text-right font-mono text-slate-300">
                        %{w.winner_agf_pct} ({w.winner_agf_rank})
                      </td>
                      <td className="py-1.5 text-right font-mono font-bold text-amber-300">{w.winner_ganyan}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
};

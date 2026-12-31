import React, { useEffect, useState } from 'react';
import { CheckCircle2, RefreshCw, ShieldCheck, Ticket, TrendingUp, XCircle } from 'lucide-react';
import { api } from '../api';
import type { AltiliLock, CouponAuditResponse, CouponRecord } from '../types';
import { PreLockBanner } from './PreLockBanner';

interface Props {
  raceDate: string | null;
  coupons: CouponRecord[];
  locks: AltiliLock[];
  isStaticCloud: boolean;
  onRecalculate: (budgets: { ekonomik_tl: number; dengeli_tl: number; genis_tl: number; unit_cost_tl: number }) => Promise<void>;
}

const TIER_META: Record<string, { title: string; badge: string; border: string }> = {
  EKONOMIK: { title: "Ekonomik 6'lı Ganyan", badge: 'bg-sky-500/20 text-sky-300', border: 'border-sky-500/40' },
  DENGELI: { title: "Dengeli 6'lı Ganyan", badge: 'bg-emerald-500/20 text-emerald-300', border: 'border-emerald-500/40' },
  GENIS: { title: "Geniş / Sürpriz Avcısı 6'lı", badge: 'bg-amber-500/20 text-amber-300', border: 'border-amber-500/40' },
};

export const CouponsTab: React.FC<Props> = ({ raceDate, coupons, locks, isStaticCloud, onRecalculate }) => {
  const [ekon, setEkon] = useState(150);
  const [deng, setDeng] = useState(500);
  const [genis, setGenis] = useState(1500);
  const [unitCost, setUnitCost] = useState(1.25);
  const [busy, setBusy] = useState(false);
  const [audit, setAudit] = useState<CouponAuditResponse | null>(null);

  useEffect(() => {
    api.getCouponAudit().then(setAudit).catch(() => {});
  }, []);

  const handleRecalc = async () => {
    setBusy(true);
    try {
      await onRecalculate({ ekonomik_tl: ekon, dengeli_tl: deng, genis_tl: genis, unit_cost_tl: unitCost });
    } finally {
      setBusy(false);
    }
  };

  // Group coupons by track
  const byTrack = coupons.reduce<Record<string, CouponRecord[]>>((acc, c) => {
    (acc[c.track_name] = acc[c.track_name] || []).push(c);
    return acc;
  }, {});

  // Check strict subset monotonicity EKONOMIK ⊆ DENGELI ⊆ GENIS on currently displayed coupons
  const cardMonotonicityOk = Object.values(byTrack).every((list) => {
    const eko = list.find((c) => c.tier === 'EKONOMIK');
    const den = list.find((c) => c.tier === 'DENGELI');
    const gen = list.find((c) => c.tier === 'GENIS');
    const isSubset = (a?: CouponRecord, b?: CouponRecord) => {
      if (!a || !b || a.legs.length !== b.legs.length) return true;
      return a.legs.every((legA: any, idx: number) => {
        const setB = new Set<number>(b.legs[idx]?.program_nos || []);
        return (legA.program_nos || []).every((p: number) => setB.has(p));
      });
    };
    return isSubset(eko, den) && isSubset(den, gen) && isSubset(eko, gen);
  });

  const histHits6 = audit
    ? ['EKONOMIK', 'DENGELI', 'GENIS'].reduce((s, t) => s + (audit.tier_summary[t]?.hits || 0), 0)
    : 0;
  const histNearMiss = audit ? audit.near_miss_5of6.length : 0;
  const histDomViol = audit ? audit.dominance_violations.count : 0;

  return (
    <div className="space-y-6">
      {/* Dynamic T-30m Lock & Delta Summary */}
      <PreLockBanner locks={locks} />

      {/* Monotonicity Guarantee & Historical Audit Strip */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-500/30 bg-emerald-950/20 px-4 py-2.5 text-xs">
        <div className="flex items-center gap-2 font-semibold text-emerald-300">
          <ShieldCheck className="h-4 w-4 shrink-0" />
          <span>
            Katı Kademe Monotonluğu: <span className="font-mono">EKONOMIK ⊆ DENGELI ⊆ GENIS</span>
          </span>
          <span
            className={`rounded px-2 py-0.5 text-[10px] font-bold ${
              cardMonotonicityOk ? 'bg-emerald-500/20 text-emerald-200' : 'bg-amber-500/20 text-amber-200'
            }`}
          >
            {cardMonotonicityOk ? 'DOĞRULANDI' : 'YENİDEN OPTİMİZE ÖNERİLİR'}
          </span>
        </div>
        {audit && (
          <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-slate-300">
            <span className="rounded bg-slate-900/80 px-2 py-0.5">
              Geçmiş 6&apos;lı İsabet: <strong className="text-emerald-400">{histHits6}</strong>
            </span>
            <span className="rounded bg-slate-900/80 px-2 py-0.5">
              5/6 Tek Ayak: <strong className="text-amber-300">{histNearMiss}</strong>
            </span>
            <span className="rounded bg-slate-900/80 px-2 py-0.5">
              Kademe İnversiyonu:{' '}
              <strong className={histDomViol === 0 ? 'text-emerald-400' : 'text-rose-400'}>{histDomViol}</strong>
            </span>
          </div>
        )}
      </div>

      {/* Interactive Budget Optimizer Bar */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/80 p-4">
        {isStaticCloud && (
          <div className="mb-3 rounded-lg border border-sky-500/30 bg-sky-950/30 px-3 py-1.5 text-xs text-sky-200">
            Mobil Bulut Modu Aktif: Bütçe tavanlarını telefonundan değiştirip anında tarayıcı içinde yeniden optimize edebilirsin.
          </div>
        )}
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="flex flex-wrap items-end gap-3">
            <div>
              <label className="block text-xs text-slate-400">Ekonomik Tavan (TL)</label>
              <input
                type="number"
                value={ekon}
                onChange={(e) => setEkon(Number(e.target.value))}
                className="mt-1 w-28 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-sm text-slate-100"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400">Dengeli Tavan (TL)</label>
              <input
                type="number"
                value={deng}
                onChange={(e) => setDeng(Number(e.target.value))}
                className="mt-1 w-28 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-sm text-slate-100"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400">Geniş Tavan (TL)</label>
              <input
                type="number"
                value={genis}
                onChange={(e) => setGenis(Number(e.target.value))}
                className="mt-1 w-28 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-sm text-slate-100"
              />
            </div>
            <div>
              <label className="block text-xs text-slate-400">Birim Bedel (TL)</label>
              <input
                type="number"
                step="0.25"
                value={unitCost}
                onChange={(e) => setUnitCost(Number(e.target.value))}
                className="mt-1 w-24 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-sm text-slate-100"
              />
            </div>
          </div>
          <button
            disabled={busy || !raceDate}
            onClick={handleRecalc}
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${busy ? 'animate-spin' : ''}`} />
            Kuponları Yeniden Optimize Et
          </button>
        </div>
      </div>

      {Object.keys(byTrack).length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-10 text-center text-slate-400">
          Seçili tarih için üretilmiş kupon bulunamadı.
        </div>
      ) : (
        Object.entries(byTrack).map(([trackName, list]) => {
          const altiliCoupons = list.filter((c) => ['EKONOMIK', 'DENGELI', 'GENIS'].includes(c.tier));
          const valueCoupons = list.filter((c) => ['VALUE_TEK', 'VALUE_IKILI'].includes(c.tier));
          return (
            <div key={trackName} className="space-y-4">
              <div className="flex items-center gap-2 border-b border-slate-800 pb-2">
                <Ticket className="h-5 w-5 text-emerald-400" />
                <h2 className="text-lg font-bold text-slate-100">{trackName} Hipodromu Kupon Kurguları</h2>
              </div>

              {/* 3-Tier 6'lı Ganyan Grid */}
              <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
                {altiliCoupons.map((c) => {
                  const meta = TIER_META[c.tier] || TIER_META.DENGELI;
                  return (
                    <div key={c.id} className={`flex flex-col rounded-xl border ${meta.border} bg-slate-900/80 p-4`}>
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <span className={`rounded px-2 py-0.5 text-xs font-bold ${meta.badge}`}>{meta.title}</span>
                          <div className="mt-1.5 font-mono text-lg font-bold tabular-nums text-slate-100">
                            {c.total_cost_tl.toFixed(2)} TL{' '}
                            <span className="text-xs font-normal text-slate-400">({c.total_combinations} komb.)</span>
                          </div>
                        </div>
                        <div className="text-right">
                          <div className="text-[11px] text-slate-400">Tutma Olasılığı</div>
                          <div className="font-mono text-base font-bold tabular-nums text-emerald-400">
                            %{(c.hit_probability * 100).toFixed(2)}
                          </div>
                          {c.status !== 'pending' && (
                            <span
                              className={`mt-1 inline-block rounded px-2 py-0.5 text-[10px] font-bold ${
                                c.status === 'won'
                                  ? 'bg-emerald-500 text-slate-950'
                                  : 'bg-rose-500/20 text-rose-300'
                              }`}
                            >
                              {c.status === 'won'
                                ? `TUTTU (+${c.actual_payout_tl.toLocaleString('tr-TR')} TL)`
                                : `${c.legs_won}/6 İSABET`}
                            </span>
                          )}
                        </div>
                      </div>

                      <div className="mt-3 flex-1 space-y-2">
                        {c.legs.map((leg: any) => {
                          const isTek = leg.program_nos.length === 1;
                          return (
                            <div
                              key={leg.leg}
                              className="rounded-lg border border-slate-800/90 bg-slate-950/70 px-3 py-2 text-xs"
                            >
                              <div className="flex items-center justify-between">
                                <div className="flex items-center gap-1.5">
                                  <span className="font-bold text-slate-200">{leg.leg}. Ayak</span>
                                  <span className="text-slate-400">({leg.race_number}. Koşu)</span>
                                  {isTek && (
                                    <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-bold text-amber-300">
                                      BANKO
                                    </span>
                                  )}
                                </div>
                                {leg.won === true && <CheckCircle2 className="h-4 w-4 text-emerald-400" />}
                                {leg.won === false && <XCircle className="h-4 w-4 text-rose-400" />}
                              </div>
                              <div className="mt-1 flex flex-wrap gap-1">
                                {(leg.horses || []).map((h: any) => (
                                  <span
                                    key={h.program_no}
                                    className={`rounded px-1.5 py-0.5 font-mono text-[11px] ${
                                      (leg.winning_nos || []).includes(h.program_no)
                                        ? 'bg-emerald-500 font-bold text-slate-950'
                                        : 'bg-slate-800 text-slate-200'
                                    }`}
                                  >
                                    {h.program_no} {h.horse_name.split(' ')[0]}
                                  </span>
                                ))}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Value Tek & Value İkili Cards */}
              {valueCoupons.length > 0 && (
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  {valueCoupons.map((vc) => (
                    <div key={vc.id} className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
                      <div className="mb-3 flex items-center justify-between">
                        <div className="flex items-center gap-2 font-bold text-emerald-300">
                          <TrendingUp className="h-4 w-4" />
                          <span>
                            {vc.tier === 'VALUE_TEK'
                              ? 'Günün Value Tekli (Ganyan) Tercihleri'
                              : 'Günün Value İkili Tercihleri (Stern-Harville)'}
                          </span>
                        </div>
                        {vc.status !== 'pending' && (
                          <span className="font-mono text-xs font-bold tabular-nums text-amber-300">
                            Net: {vc.net_pnl_tl >= 0 ? '+' : ''}
                            {vc.net_pnl_tl.toFixed(2)} TL
                          </span>
                        )}
                      </div>
                      <div className="space-y-2">
                        {vc.legs.map((p: any, idx: number) => (
                          <div key={idx} className="flex items-center justify-between rounded-lg bg-slate-950/70 px-3 py-2 text-xs">
                            <div>
                              <span className="font-bold text-slate-100">
                                {p.race_number}. Koşu ·{' '}
                                {vc.tier === 'VALUE_TEK' ? `#${p.program_no} ${p.horse_name}` : `İkili ${p.combo}`}
                              </span>
                              <div className="text-[11px] text-slate-400">
                                Olasılık %{((p.p_combined ?? p.probability) * 100).toFixed(1)} · Adil {p.fair_odds}
                                {p.edge_pct != null ? ` · Edge ${p.edge_pct >= 0 ? '+' : ''}${p.edge_pct}%` : ''}
                              </div>
                            </div>
                            <div>
                              {p.won === true && <CheckCircle2 className="h-4 w-4 text-emerald-400" />}
                              {p.won === false && <XCircle className="h-4 w-4 text-rose-400" />}
                              {p.won == null && <span className="font-mono text-slate-400">{p.stake_tl} TL</span>}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        })
      )}
    </div>
  );
};

import React from 'react';
import { AlertCircle, Clock, Lock, Zap } from 'lucide-react';
import type { AltiliLock } from '../types';

interface Props {
  locks: AltiliLock[];
  trackId?: number;
}

export const PreLockBanner: React.FC<Props> = ({ locks, trackId }) => {
  const relevant = trackId ? locks.filter((l) => l.track_id === trackId) : locks;
  if (!relevant.length) return null;

  return (
    <div className="space-y-3">
      {relevant.map((lk) => {
        const isLocked = lk.phase === 'PRELOCK_T30' || lk.phase === 'MANUAL_LOCK';
        return (
          <div
            key={`${lk.track_id}-${lk.altili_no}`}
            className={`rounded-xl border p-3.5 text-xs ${
              isLocked
                ? 'border-emerald-500/50 bg-emerald-950/25 text-slate-200'
                : 'border-amber-500/40 bg-amber-950/20 text-slate-200'
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                {isLocked ? (
                  <span className="inline-flex items-center gap-1 rounded bg-emerald-500 px-2 py-0.5 text-[11px] font-extrabold text-slate-950">
                    <Lock className="h-3 w-3" /> SON 30 DK KİLİTLİ KUPON
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded bg-amber-500/25 px-2 py-0.5 text-[11px] font-bold text-amber-300">
                    <Clock className="h-3 w-3" /> SABAH ÖN BÜLTEN TASLAĞI
                  </span>
                )}
                <span className="font-bold text-slate-100">
                  {lk.track_name} · {lk.altili_no}. 6'lı Ganyan (Başlangıç: {lk.first_leg_post_time})
                </span>
              </div>
              <span className="font-mono text-[11px] text-slate-400">
                {lk.changes_count > 0 ? `${lk.changes_count} son dakika değişimi işlendi` : 'Kritik sapma yok'}
              </span>
            </div>

            {lk.deltas && lk.deltas.length > 0 && (
              <div className="mt-2.5 grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                {lk.deltas.slice(0, 6).map((d, idx) => (
                  <div
                    key={idx}
                    className="flex items-start gap-1.5 rounded-lg border border-slate-800/80 bg-slate-950/70 px-2.5 py-1.5"
                  >
                    {d.severity === 'high' ? (
                      <Zap className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" />
                    ) : (
                      <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sky-400" />
                    )}
                    <div>
                      <span className="font-bold text-amber-300">{d.label}: </span>
                      <span className="text-slate-300">{d.detail}</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
};

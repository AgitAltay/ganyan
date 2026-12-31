import React, { useState } from 'react';
import { Bot, Flame, Gauge, ShieldAlert, Sparkles, Trophy, Zap } from 'lucide-react';
import type { AltiliLock, ProgramResponse, RunnerEntry } from '../types';
import { PreLockBanner } from './PreLockBanner';

interface Props {
  program: ProgramResponse | null;
  locks: AltiliLock[];
  onSelectTrack: (trackId: number) => void;
}

const SCORE_LABELS: { key: keyof RunnerEntry; label: string; color: string }[] = [
  { key: 'speed_score', label: 'Hız & Derece', color: 'bg-emerald-500' },
  { key: 'track_dist_score', label: 'Pist & Mesafe', color: 'bg-cyan-500' },
  { key: 'human_score', label: 'Jokey & Antrenör', color: 'bg-violet-500' },
  { key: 'pedigree_score', label: 'Kan Hattı (Pedigri)', color: 'bg-amber-500' },
  { key: 'form_workout_score', label: 'Form & İdman', color: 'bg-blue-500' },
  { key: 'pace_fit_score', label: 'Tempo Uyumu', color: 'bg-rose-500' },
];

export const ProgramTab: React.FC<Props> = ({ program, locks, onSelectTrack }) => {
  const [selectedRaceIdx, setSelectedRaceIdx] = useState(0);
  const [expandedEntry, setExpandedEntry] = useState<number | null>(null);

  if (!program || !program.races.length) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-10 text-center text-slate-400">
        Seçili tarih için yarış programı bulunamadı. Kontrol Merkezi üzerinden veri çekebilir veya tarih değiştirebilirsiniz.
      </div>
    );
  }

  const race = program.races[Math.min(selectedRaceIdx, program.races.length - 1)];
  const ikiliExotics = race.exotics.filter((e) => e.bet_type === 'IKILI').slice(0, 4);
  const siraliExotics = race.exotics.filter((e) => e.bet_type === 'SIRALI_IKILI').slice(0, 4);
  const trackReport = (program.agent_reports || []).find((rep) => rep.race_number === 0);
  const raceReport = (program.agent_reports || []).find((rep) => rep.race_number === race.race_number);

  return (
    <div className="space-y-5">
      {/* Dynamic T-30m Pre-Lock & Delta Status */}
      <PreLockBanner locks={locks} trackId={program.selected_track_id} />

      {/* Multi-Agent Pro Research Briefing */}
      {trackReport && (
        <div className="rounded-xl border border-violet-500/40 bg-violet-950/20 p-4 text-xs">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-bold text-violet-300">
              <Bot className="h-4 w-4" />
              <span>Çoklu-Ajan Derin Araştırma & Baş Analist Brifingi</span>
              <span className="rounded bg-violet-500/20 px-2 py-0.5 font-mono text-[10px] text-violet-200">
                {trackReport.actor}
              </span>
            </div>
            <span className="font-mono text-[11px] text-slate-400">{trackReport.created_at}</span>
          </div>
          <pre className="whitespace-pre-wrap font-sans leading-relaxed text-slate-200">{trackReport.expert_md}</pre>
          {raceReport && (
            <div className="mt-3 rounded-lg border border-violet-500/30 bg-slate-950/70 p-3">
              <div className="mb-1 text-[11px] font-bold text-emerald-300">
                {race.race_number}. Koşu Özel Ajan Senaryosu
              </div>
              <pre className="whitespace-pre-wrap font-sans leading-relaxed text-slate-300">{raceReport.expert_md}</pre>
            </div>
          )}
        </div>
      )}

      {/* Track & Race Selectors */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/80 p-3">
        <div className="flex flex-wrap items-center gap-2">
          {program.tracks.map((tr) => (
            <button
              key={tr.track_id}
              onClick={() => {
                setSelectedRaceIdx(0);
                onSelectTrack(tr.track_id);
              }}
              className={`rounded-lg px-3.5 py-1.5 text-sm font-semibold transition ${
                program.selected_track_id === tr.track_id
                  ? 'bg-emerald-600 text-white shadow-lg shadow-emerald-900/40'
                  : 'bg-slate-800 text-slate-300 hover:bg-slate-700'
              }`}
            >
              {tr.track_name}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {program.races.map((r, idx) => (
            <button
              key={r.id}
              onClick={() => {
                setSelectedRaceIdx(idx);
                setExpandedEntry(null);
              }}
              className={`rounded-lg px-3 py-1.5 text-xs font-semibold tabular-nums transition ${
                idx === selectedRaceIdx
                  ? 'bg-amber-500 text-slate-950'
                  : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
              }`}
            >
              {r.race_number}. Koşu
            </button>
          ))}
        </div>
      </div>

      {/* Race Header & Pace + Entropy Strip */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 lg:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <div className="flex items-center gap-2">
                <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-xs font-bold text-emerald-300">
                  {race.track_name} · {race.race_number}. KOŞU
                </span>
                <span
                  className={`rounded px-2 py-0.5 text-xs font-bold ${
                    race.breed === 'ARAP' ? 'bg-amber-500/20 text-amber-300' : 'bg-sky-500/20 text-sky-300'
                  }`}
                >
                  {race.breed}
                </span>
                <span className="rounded bg-slate-800 px-2 py-0.5 text-xs text-slate-300">
                  {race.distance_m}m {race.surface} ({race.track_condition})
                </span>
                {race.status === 'completed' && (
                  <span className="rounded bg-emerald-600/30 px-2 py-0.5 text-xs font-semibold text-emerald-300">
                    SONUÇLANDI
                  </span>
                )}
              </div>
              <p className="mt-1.5 text-sm text-slate-400">
                {race.race_group} {race.post_time ? `· Saat ${race.post_time}` : ''}
                {race.first_prize_tl ? ` · 1. İkramiye: ${race.first_prize_tl.toLocaleString('tr-TR')} TL` : ''}
              </p>
            </div>
            <div className="text-right">
              <div className="flex items-center justify-end gap-1.5 text-xs text-slate-400">
                <Gauge className="h-4 w-4 text-amber-400" />
                <span>Entropi / Zorluk</span>
              </div>
              <div className="mt-0.5 font-mono text-lg font-bold tabular-nums text-amber-300">
                {race.entropy.toFixed(2)} <span className="text-xs text-slate-400">(%{race.difficulty_pct})</span>
              </div>
            </div>
          </div>

          {/* Pace Map */}
          <div className="mt-4 rounded-lg border border-slate-800 bg-slate-950/70 p-3">
            <div className="mb-2 flex items-center gap-2 text-xs font-semibold text-slate-300">
              <Flame className="h-4 w-4 text-rose-400" />
              <span>Yarış İçi Tempo Haritası:</span>
              <span className="font-normal text-slate-400">{race.pace_verdict}</span>
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              {[
                { key: 'KACAK', title: 'Kaçak (Önde)', cls: 'border-rose-500/40 bg-rose-950/30 text-rose-300' },
                { key: 'TAKIPCI', title: 'Takipçi (Orta)', cls: 'border-amber-500/40 bg-amber-950/30 text-amber-300' },
                { key: 'BEKLEME', title: 'Bekleme / Sprintçi', cls: 'border-cyan-500/40 bg-cyan-950/30 text-cyan-300' },
              ].map((pg) => (
                <div key={pg.key} className={`rounded-lg border p-2 ${pg.cls}`}>
                  <div className="text-[11px] font-bold uppercase tracking-wide">{pg.title}</div>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {(race.pace_groups[pg.key] || []).length === 0 ? (
                      <span className="text-xs opacity-60">Yok</span>
                    ) : (
                      (race.pace_groups[pg.key] || []).map((h) => (
                        <span key={h.program_no} className="rounded bg-slate-900/70 px-1.5 py-0.5 text-xs font-mono">
                          #{h.program_no} {h.horse_name.split(' ')[0]}
                        </span>
                      ))
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* Stern-Harville Exotics Card */}
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="flex items-center gap-2 text-sm font-bold text-emerald-300">
            <Sparkles className="h-4 w-4" />
            <span>Stern-Harville İkili / Sıralı İkili</span>
          </div>
          <div className="mt-3 space-y-2">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">En Güçlü İkililer</div>
            {ikiliExotics.map((ex) => (
              <div key={`ik-${ex.combo}`} className="flex items-center justify-between rounded-lg bg-slate-950/80 px-2.5 py-1.5 text-xs">
                <span className="font-mono font-bold text-slate-100">{ex.combo}</span>
                <span className="tabular-nums text-emerald-400">%{(ex.probability * 100).toFixed(1)}</span>
                <span className="tabular-nums text-slate-400">Adil {ex.fair_odds.toFixed(2)}</span>
                <span className={`tabular-nums font-semibold ${(ex.value_score || 0) >= 10 ? 'text-amber-300' : 'text-slate-400'}`}>
                  {(ex.value_score || 0) >= 0 ? `+${(ex.value_score || 0).toFixed(0)}%` : `${(ex.value_score || 0).toFixed(0)}%`}
                </span>
              </div>
            ))}
            <div className="pt-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">Sıralı İkili (Exacta)</div>
            {siraliExotics.map((ex) => (
              <div key={`si-${ex.combo}`} className="flex items-center justify-between rounded-lg bg-slate-950/80 px-2.5 py-1.5 text-xs">
                <span className="font-mono font-bold text-sky-300">{ex.combo}</span>
                <span className="tabular-nums text-emerald-400">%{(ex.probability * 100).toFixed(1)}</span>
                <span className="tabular-nums text-slate-400">Adil {ex.fair_odds.toFixed(2)}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Main Runners Table */}
      <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900/70">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-slate-800 bg-slate-950/80 text-xs uppercase tracking-wider text-slate-400">
            <tr>
              <th className="px-3 py-3">No / Kulvar</th>
              <th className="px-3 py-3">At & Pedigri / Takı</th>
              <th className="px-3 py-3">Kilo / HP / KGS</th>
              <th className="px-3 py-3">Jokey / Antrenör</th>
              <th className="px-3 py-3 text-right">Model %</th>
              <th className="px-3 py-3 text-right">Saf Model %</th>
              <th className="px-3 py-3 text-right">AGF %</th>
              <th className="px-3 py-3 text-right">Adil Ganyan</th>
              <th className="px-3 py-3 text-right">Value Edge</th>
              <th className="px-3 py-3 text-center">Sonuç</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {race.entries.map((e, rowIdx) => {
              const isExpanded = expandedEntry === e.entry_id;
              const isWinner = e.finish_position === 1;
              const edge = e.edge_pct ?? 0;
              return (
                <React.Fragment key={e.entry_id}>
                  <tr
                    onClick={() => setExpandedEntry(isExpanded ? null : e.entry_id)}
                    className={`cursor-pointer transition hover:bg-slate-800/50 ${
                      e.scratched ? 'opacity-40 line-through' : isWinner ? 'bg-emerald-950/30' : ''
                    }`}
                  >
                    <td className="px-3 py-3 font-mono tabular-nums">
                      <div className="flex items-center gap-1.5">
                        <span
                          className={`inline-flex h-6 w-6 items-center justify-center rounded-md text-xs font-bold ${
                            rowIdx === 0 && !e.scratched
                              ? 'bg-emerald-500 text-slate-950'
                              : 'bg-slate-800 text-slate-200'
                          }`}
                        >
                          {e.program_no}
                        </span>
                        <span className="text-xs text-slate-400">K:{e.start_gate ?? '-'}</span>
                      </div>
                    </td>
                    <td className="px-3 py-3">
                      <div className="flex flex-wrap items-center gap-1.5 font-semibold text-slate-100">
                        <span>{e.horse_name}</span>
                        {e.equipment && (
                          <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-amber-300">
                            {e.equipment}
                          </span>
                        )}
                        {e.ekuri_group && (
                          <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 text-[10px] text-indigo-300">
                            EKÜRİ {e.ekuri_group}
                          </span>
                        )}
                        {e.is_value === 1 && !e.scratched && (
                          <span className="inline-flex items-center gap-0.5 rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] font-bold text-emerald-300">
                            <Zap className="h-3 w-3" /> VALUE
                          </span>
                        )}
                        {edge <= -20 && (e.agf_pct_1 || 0) >= 22 && !e.scratched && (
                          <span className="inline-flex items-center gap-0.5 rounded bg-rose-500/20 px-1.5 py-0.5 text-[10px] font-bold text-rose-300">
                            <ShieldAlert className="h-3 w-3" /> RİSKLİ FAV
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 text-xs text-slate-400">
                        Baba: <span className="text-slate-300">{e.sire || '-'}</span>
                        {e.last_six_str ? ` · Son 6: ${e.last_six_str}` : ''}
                        {e.workout_score ? ` · İdman: ${e.workout_score.toFixed(0)}` : ''}
                      </div>
                    </td>
                    <td className="px-3 py-3 font-mono text-xs tabular-nums text-slate-300">
                      <div>{e.weight_kg ? `${e.weight_kg} kg` : '-'}</div>
                      <div className="text-slate-400">
                        HP:{e.hp ?? '-'} · KGS:{e.kgs ?? '-'}
                      </div>
                    </td>
                    <td className="px-3 py-3 text-xs">
                      <div className="font-medium text-slate-200">
                        {e.jockey_name || '-'} {e.is_apprentice ? '(AP)' : ''}
                      </div>
                      <div className="text-slate-400">{e.trainer_name || '-'}</div>
                    </td>
                    <td className="px-3 py-3 text-right font-mono font-bold tabular-nums text-emerald-400">
                      {e.p_combined != null ? `%${(e.p_combined * 100).toFixed(1)}` : '-'}
                    </td>
                    <td className="px-3 py-3 text-right font-mono tabular-nums text-sky-300">
                      {e.p_pure != null ? `%${(e.p_pure * 100).toFixed(1)}` : '-'}
                    </td>
                    <td className="px-3 py-3 text-right font-mono tabular-nums text-slate-300">
                      {e.agf_pct_1 != null ? `%${e.agf_pct_1.toFixed(1)} (${e.agf_rank_1 ?? '-'})` : '-'}
                    </td>
                    <td className="px-3 py-3 text-right font-mono tabular-nums text-slate-200">
                      {e.fair_odds != null && e.fair_odds < 500 ? e.fair_odds.toFixed(2) : '-'}
                    </td>
                    <td
                      className={`px-3 py-3 text-right font-mono font-semibold tabular-nums ${
                        edge >= 15 ? 'text-emerald-400' : edge <= -15 ? 'text-rose-400' : 'text-slate-400'
                      }`}
                    >
                      {e.edge_pct != null ? `${edge >= 0 ? '+' : ''}${edge.toFixed(1)}%` : '-'}
                    </td>
                    <td className="px-3 py-3 text-center font-mono text-xs tabular-nums">
                      {e.scratched ? (
                        <span className="text-rose-400">KOŞMAZ</span>
                      ) : e.finish_position != null ? (
                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-bold ${
                            isWinner
                              ? 'bg-emerald-500 text-slate-950'
                              : e.finish_position <= 3
                                ? 'bg-amber-500/20 text-amber-300'
                                : 'bg-slate-800 text-slate-400'
                          }`}
                        >
                          {isWinner && <Trophy className="h-3 w-3" />}
                          {e.finish_position}.
                        </span>
                      ) : (
                        <span className="text-slate-500">—</span>
                      )}
                    </td>
                  </tr>
                  {isExpanded && !e.scratched && (
                    <tr className="bg-slate-950/90">
                      <td colSpan={10} className="px-4 py-4">
                        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                          <div className="space-y-2">
                            <div className="text-xs font-bold uppercase tracking-wider text-slate-400">
                              6 Eksenli Kantitatif Güç Kırılımı
                            </div>
                            {SCORE_LABELS.map((sl) => {
                              const val = Number(e[sl.key] ?? 50);
                              return (
                                <div key={sl.label} className="flex items-center gap-3 text-xs">
                                  <span className="w-36 text-slate-300">{sl.label}</span>
                                  <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-800">
                                    <div className={`h-full ${sl.color}`} style={{ width: `${Math.min(100, val)}%` }} />
                                  </div>
                                  <span className="w-10 text-right font-mono tabular-nums text-slate-200">{val.toFixed(0)}</span>
                                </div>
                              );
                            })}
                          </div>
                          <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-3 text-xs leading-relaxed text-slate-300">
                            <div className="mb-1.5 font-bold uppercase tracking-wider text-emerald-400">
                              Profesyonel Analist Değerlendirmesi
                            </div>
                            <p>{e.analyst_note || 'Analist notu üretilmedi.'}</p>
                            <div className="mt-3 flex flex-wrap gap-3 text-[11px] text-slate-400">
                              <span>Muhtemel / Ganyan: {e.closing_ganyan ?? e.probable_odds ?? '-'}</span>
                              <span>EID: {e.eid_str ?? '-'}</span>
                              <span>800m İdman: {e.workout_800_sec ? `${e.workout_800_sec}s` : '-'}</span>
                            </div>
                          </div>
                        </div>
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
};

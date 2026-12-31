import React, { useEffect, useState } from 'react';
import { Activity, BarChart3, Brain, Calendar, Cloud, Settings2, Ticket, Trophy } from 'lucide-react';
import { api } from './api';
import type { AltiliLock, CouponRecord, DateItem, HealthData, ProgramResponse } from './types';
import { ProgramTab } from './components/ProgramTab';
import { CouponsTab } from './components/CouponsTab';
import { AnalyticsTab } from './components/AnalyticsTab';
import { LearningTab } from './components/LearningTab';
import { ControlTab } from './components/ControlTab';

type TabKey = 'program' | 'coupons' | 'analytics' | 'learning' | 'control';

export default function App() {
  const [activeTab, setActiveTab] = useState<TabKey>('program');
  const [isStaticCloud, setIsStaticCloud] = useState(false);
  const [health, setHealth] = useState<HealthData | null>(null);
  const [dates, setDates] = useState<DateItem[]>([]);
  const [selectedDate, setSelectedDate] = useState<string>('');
  const [selectedTrackId, setSelectedTrackId] = useState<number | undefined>(undefined);
  const [program, setProgram] = useState<ProgramResponse | null>(null);
  const [coupons, setCoupons] = useState<CouponRecord[]>([]);
  const [locks, setLocks] = useState<AltiliLock[]>([]);
  const [error, setError] = useState<string | null>(null);

  const loadCore = async (dateOverride?: string, trackOverride?: number) => {
    try {
      setError(null);
      const staticMode = await api.isStaticCloudMode();
      setIsStaticCloud(staticMode);
      const [h, dRes] = await Promise.all([api.getHealth(), api.getDates()]);
      setHealth(h);
      setDates(dRes.dates);
      const effDate = dateOverride || selectedDate || dRes.dates[0]?.race_date || '';
      setSelectedDate(effDate);

      if (effDate) {
        const [pRes, cRes, lRes] = await Promise.all([
          api.getProgram(effDate, trackOverride),
          api.getCoupons(effDate),
          api.getLocks(effDate),
        ]);
        setProgram(pRes);
        setSelectedTrackId(pRes.selected_track_id);
        setCoupons(cRes.coupons);
        setLocks(lRes.locks);
      }
    } catch (e: any) {
      setError(e.message || 'Sunucuya bağlanılamadı');
    }
  };

  useEffect(() => {
    loadCore();
  }, []);

  const handleDateChange = async (newDate: string) => {
    setSelectedDate(newDate);
    setSelectedTrackId(undefined);
    const [pRes, cRes, lRes] = await Promise.all([
      api.getProgram(newDate),
      api.getCoupons(newDate),
      api.getLocks(newDate),
    ]);
    setProgram(pRes);
    setSelectedTrackId(pRes.selected_track_id);
    setCoupons(cRes.coupons);
    setLocks(lRes.locks);
  };

  const handleSelectTrack = async (trackId: number) => {
    setSelectedTrackId(trackId);
    const pRes = await api.getProgram(selectedDate, trackId);
    setProgram(pRes);
  };

  const handleRecalcCoupons = async (budgets: {
    ekonomik_tl: number;
    dengeli_tl: number;
    genis_tl: number;
    unit_cost_tl: number;
  }) => {
    if (!selectedDate) return;
    const res = await api.recalculateCoupons({ race_date: selectedDate, ...budgets });
    setCoupons(res.coupons);
  };

  const navItems: { key: TabKey; label: string; icon: React.ReactNode }[] = [
    { key: 'program', label: 'Günlük Bülten & Analiz', icon: <Activity className="h-4 w-4" /> },
    { key: 'coupons', label: "Kuponlarım (6'lı & Value)", icon: <Ticket className="h-4 w-4" /> },
    { key: 'analytics', label: 'İstatistik Laboratuvarı', icon: <BarChart3 className="h-4 w-4" /> },
    { key: 'learning', label: 'Öz-Öğrenme & Karne', icon: <Brain className="h-4 w-4" /> },
    { key: 'control', label: 'Kontrol Merkezi', icon: <Settings2 className="h-4 w-4" /> },
  ];

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      {/* Top Quantitative Header */}
      <header className="sticky top-0 z-30 border-b border-slate-800/90 bg-slate-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-emerald-500 to-teal-700 text-slate-950 shadow-lg shadow-emerald-900/40">
              <Trophy className="h-5 w-5" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-base font-extrabold tracking-tight text-slate-100">
                  GANYAN INTELLIGENCE ENGINE
                </h1>
                {isStaticCloud ? (
                  <span className="inline-flex items-center gap-1 rounded bg-sky-500/20 px-2 py-0.5 text-[10px] font-bold text-sky-300">
                    <Cloud className="h-3 w-3" /> BULUT MOBİL (7/24)
                  </span>
                ) : (
                  <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-[10px] font-bold text-emerald-300">
                    YEREL SUNUCU
                  </span>
                )}
                {health?.has_benchmark_data && (
                  <span className="rounded bg-amber-500/20 px-2 py-0.5 text-[10px] font-bold text-amber-300">
                    KALİBRASYON VERİSİ
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-400">
                TJK Yurt İçi · LightGBM + Benter + T-30 Dk Kilit · {health?.races_total ?? 0} Koşu Arşivi
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <div className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900 px-3 py-1.5 text-xs">
              <Calendar className="h-4 w-4 text-emerald-400" />
              <select
                value={selectedDate}
                onChange={(e) => handleDateChange(e.target.value)}
                className="bg-transparent font-mono text-slate-100 outline-none"
              >
                {dates.map((d) => (
                  <option key={d.race_date} value={d.race_date} className="bg-slate-900">
                    {d.race_date} ({d.track_names})
                  </option>
                ))}
              </select>
            </div>
          </div>
        </div>

        {/* Navigation Tabs */}
        <div className="mx-auto flex max-w-7xl gap-1 overflow-x-auto px-4 pb-2">
          {navItems.map((item) => (
            <button
              key={item.key}
              onClick={() => setActiveTab(item.key)}
              className={`inline-flex items-center gap-2 whitespace-nowrap rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
                activeTab === item.key
                  ? 'bg-emerald-600/20 text-emerald-300 ring-1 ring-emerald-500/50'
                  : 'text-slate-400 hover:bg-slate-900 hover:text-slate-200'
              }`}
            >
              {item.icon}
              {item.label}
            </button>
          ))}
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-7xl px-4 py-6">
        {error && (
          <div className="mb-4 rounded-xl border border-rose-500/40 bg-rose-950/40 p-3 text-sm text-rose-200">
            {error}
          </div>
        )}

        {activeTab === 'program' && <ProgramTab program={program} locks={locks} onSelectTrack={handleSelectTrack} />}
        {activeTab === 'coupons' && (
          <CouponsTab
            raceDate={selectedDate}
            coupons={coupons}
            locks={locks}
            isStaticCloud={isStaticCloud}
            onRecalculate={handleRecalcCoupons}
          />
        )}
        {activeTab === 'analytics' && <AnalyticsTab health={health} />}
        {activeTab === 'learning' && <LearningTab />}
        {activeTab === 'control' && (
          <ControlTab
            health={health}
            selectedDate={selectedDate}
            isStaticCloud={isStaticCloud}
            onRefreshAll={() => loadCore(selectedDate, selectedTrackId)}
          />
        )}
      </main>
    </div>
  );
}

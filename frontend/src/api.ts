import type {
  AltiliLock,
  CouponAuditResponse,
  CouponRecord,
  DateItem,
  HealthData,
  ProgramResponse,
  WinningFactorsResponse,
} from './types';
import { recalculateCouponsClientSide } from './couponOptimizer';

let staticModeResolved: boolean | null = null;
let manifestCache: any = null;
let analyticsCache: any = null;
const dayCache: Record<string, any> = {};

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  const ct = res.headers.get('content-type') || '';
  if (!res.ok || !ct.includes('application/json')) {
    const errText = await res.text();
    throw new Error(`HTTP ${res.status}: ${errText.slice(0, 120)}`);
  }
  return res.json() as Promise<T>;
}

async function ensureMode(): Promise<boolean> {
  if (staticModeResolved !== null) return staticModeResolved;
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 1800);
    const res = await fetch('/api/health', { signal: ctrl.signal });
    clearTimeout(timer);
    const ct = res.headers.get('content-type') || '';
    if (res.ok && ct.includes('application/json')) {
      staticModeResolved = false;
      return false;
    }
  } catch {
    // Fallback to static cloud JSON bundle (GitHub Pages)
  }
  staticModeResolved = true;
  return true;
}

async function getManifest(): Promise<any> {
  if (!manifestCache) {
    manifestCache = await fetchJson<any>('./static_data/manifest.json');
  }
  return manifestCache;
}

async function getStaticDay(raceDate: string): Promise<any> {
  if (!dayCache[raceDate]) {
    dayCache[raceDate] = await fetchJson<any>(`./static_data/days/${raceDate}.json`);
  }
  return dayCache[raceDate];
}

async function getAnalyticsBundle(): Promise<any> {
  if (!analyticsCache) {
    analyticsCache = await fetchJson<any>('./static_data/analytics.json');
  }
  return analyticsCache;
}

export const api = {
  isStaticCloudMode: async () => ensureMode(),

  getHealth: async (): Promise<HealthData> => {
    if (await ensureMode()) {
      const m = await getManifest();
      return m.health;
    }
    return fetchJson<HealthData>('/api/health');
  },

  getDates: async (): Promise<{ dates: DateItem[] }> => {
    if (await ensureMode()) {
      const m = await getManifest();
      return { dates: m.dates || [] };
    }
    return fetchJson<{ dates: DateItem[] }>('/api/dates?limit=60');
  },

  getProgram: async (date?: string, trackId?: number): Promise<ProgramResponse> => {
    if (await ensureMode()) {
      const m = await getManifest();
      const effDate = date || m.dates?.[0]?.race_date;
      if (!effDate) return { race_date: null, tracks: [], races: [] };
      const day = await getStaticDay(effDate);
      const firstTid = day.tracks?.[0]?.track_id;
      const chosen = String(trackId || firstTid || '');
      return day.programs?.[chosen] || { race_date: effDate, tracks: day.tracks || [], races: [] };
    }
    const qs = new URLSearchParams();
    if (date) qs.set('date', date);
    if (trackId) qs.set('track_id', String(trackId));
    return fetchJson<ProgramResponse>(`/api/program?${qs.toString()}`);
  },

  getCoupons: async (date?: string, trackId?: number): Promise<{ race_date: string | null; coupons: CouponRecord[] }> => {
    if (await ensureMode()) {
      const m = await getManifest();
      const effDate = date || m.dates?.[0]?.race_date;
      if (!effDate) return { race_date: null, coupons: [] };
      const day = await getStaticDay(effDate);
      const list: CouponRecord[] = day.coupons || [];
      return {
        race_date: effDate,
        coupons: trackId ? list.filter((c) => c.track_id === trackId) : list,
      };
    }
    const qs = new URLSearchParams();
    if (date) qs.set('date', date);
    if (trackId) qs.set('track_id', String(trackId));
    return fetchJson<{ race_date: string | null; coupons: CouponRecord[] }>(`/api/coupons?${qs.toString()}`);
  },

  getLocks: async (date?: string): Promise<{ race_date: string | null; locks: AltiliLock[] }> => {
    if (await ensureMode()) {
      const m = await getManifest();
      const effDate = date || m.dates?.[0]?.race_date;
      if (!effDate) return { race_date: null, locks: [] };
      const day = await getStaticDay(effDate);
      return { race_date: effDate, locks: day.locks || [] };
    }
    const qs = new URLSearchParams();
    if (date) qs.set('date', date);
    return fetchJson<{ race_date: string | null; locks: AltiliLock[] }>(`/api/locks?${qs.toString()}`);
  },

  recalculateCoupons: async (payload: {
    race_date: string;
    track_id?: number;
    ekonomik_tl: number;
    dengeli_tl: number;
    genis_tl: number;
    unit_cost_tl: number;
  }): Promise<{ status: string; coupons: CouponRecord[] }> => {
    if (await ensureMode()) {
      const day = await getStaticDay(payload.race_date);
      const recalced = recalculateCouponsClientSide(day.programs || {}, day.coupons || [], payload);
      day.coupons = recalced;
      return { status: 'ok', coupons: recalced };
    }
    await fetchJson<{ status: string; coupons: any[] }>('/api/coupons/recalculate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const refreshed = await fetchJson<{ race_date: string | null; coupons: CouponRecord[] }>(
      `/api/coupons?date=${payload.race_date}`,
    );
    return { status: 'ok', coupons: refreshed.coupons };
  },

  getAnalyticsOverview: async (filters: Record<string, string>) => {
    if (await ensureMode()) {
      const bundle = await getAnalyticsBundle();
      const key = `${filters.breed || 'ALL'}|${filters.surface || 'ALL'}`;
      return bundle.slices?.[key] || bundle.slices?.['ALL|ALL'];
    }
    const qs = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (v && v !== 'ALL') qs.set(k, v);
    });
    return fetchJson<any>(`/api/analytics/overview?${qs.toString()}`);
  },

  getCouponAudit: async (params?: {
    tier?: string;
    date_from?: string;
    date_to?: string;
  }): Promise<CouponAuditResponse> => {
    if (await ensureMode()) {
      const bundle = await getAnalyticsBundle();
      return bundle.coupon_audit as CouponAuditResponse;
    }
    const qs = new URLSearchParams();
    if (params?.tier) qs.set('tier', params.tier);
    if (params?.date_from) qs.set('date_from', params.date_from);
    if (params?.date_to) qs.set('date_to', params.date_to);
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    return fetchJson<CouponAuditResponse>(`/api/coupons/audit${suffix}`);
  },

  getWinningFactors: async (): Promise<WinningFactorsResponse> => {
    if (await ensureMode()) {
      const bundle = await getAnalyticsBundle();
      return bundle.winning_factors as WinningFactorsResponse;
    }
    return fetchJson<WinningFactorsResponse>('/api/learning/winning-factors');
  },

  getLearningDashboard: async () => {
    if (await ensureMode()) {
      const m = await getManifest();
      return m.learning;
    }
    return fetchJson<any>('/api/learning/dashboard');
  },

  runAction: (path: string, body: Record<string, any> = {}) =>
    fetchJson<any>(`/api/actions/${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),

  uploadFile: async (file: File, raceDate: string, trackName: string, isResults: boolean) => {
    const fd = new FormData();
    fd.append('file', file);
    if (raceDate) fd.append('race_date', raceDate);
    if (trackName) fd.append('track_name', trackName);
    fd.append('is_results', String(isResults));
    return fetchJson<any>('/api/actions/import-file', { method: 'POST', body: fd });
  },
};

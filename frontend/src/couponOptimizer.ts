import type { CouponRecord, ProgramResponse, RunnerEntry } from './types';

type SixTier = 'EKONOMIK' | 'DENGELI' | 'GENIS';

function activeRunners(runners: RunnerEntry[]): RunnerEntry[] {
  const active = runners.filter((r) => !r.scratched && (r.p_combined ?? 0) > 0);
  if (active.length > 0) return active;
  const nonScratched = runners.filter((r) => !r.scratched);
  return nonScratched.length > 0 ? nonScratched : [...runners];
}

function collapseEkuriRunners(runners: RunnerEntry[]): RunnerEntry[] {
  const active = activeRunners(runners);
  const groups = new Map<string, RunnerEntry[]>();
  const singles: RunnerEntry[] = [];
  for (const r of active) {
    const eg = (r.ekuri_group ?? '').trim();
    if (eg) {
      const arr = groups.get(eg) ?? [];
      arr.push(r);
      groups.set(eg, arr);
    } else {
      singles.push(r);
    }
  }
  const collapsed: RunnerEntry[] = [...singles];
  for (const members of groups.values()) {
    if (members.length === 1) {
      collapsed.push(members[0]);
      continue;
    }
    const sorted = [...members].sort((a, b) => {
      const dp = (b.p_combined ?? 0) - (a.p_combined ?? 0);
      if (dp !== 0) return dp;
      const dPure = (b.p_pure ?? b.p_combined ?? 0) - (a.p_pure ?? a.p_combined ?? 0);
      if (dPure !== 0) return dPure;
      return a.program_no - b.program_no;
    });
    const sumComb = Math.min(0.99, sorted.reduce((acc, m) => acc + (m.p_combined ?? 0), 0));
    const sumPure = Math.min(0.99, sorted.reduce((acc, m) => acc + (m.p_pure ?? m.p_combined ?? 0), 0));
    const hasAgf = sorted.some((m) => m.p_agf !== null && m.p_agf !== undefined);
    const sumAgf = hasAgf
      ? Math.min(0.99, sorted.reduce((acc, m) => acc + (m.p_agf ?? 0), 0))
      : sorted[0].p_agf;
    const edgePct =
      hasAgf && sumAgf !== null && sumAgf !== undefined
        ? Math.round(((sumPure / Math.max(1e-4, sumAgf)) - 1) * 10000) / 100
        : sorted[0].edge_pct;
    collapsed.push({
      ...sorted[0],
      p_combined: sumComb,
      p_pure: sumPure,
      p_agf: sumAgf,
      edge_pct: edgePct,
    });
  }
  return collapsed;
}

function dengeliUtility(runner: RunnerEntry): number {
  const pc = runner.p_combined ?? 0;
  const pp = runner.p_pure ?? pc;
  return 0.85 * pc + 0.15 * pp;
}

function isChaosOrVulnerableLeg(activeByProb: RunnerEntry[], entropy: number): boolean {
  if (entropy >= 1.75) return true;
  if (activeByProb.length === 0) return false;
  const top = activeByProb[0];
  const topP = top.p_combined ?? 0;
  const topEdge = top.edge_pct ?? 0;
  return topP < 0.28 || topEdge <= -10;
}

function genisUtility(runner: RunnerEntry, isChaosOrVuln: boolean): number {
  const pc = runner.p_combined ?? 0;
  const pp = runner.p_pure ?? pc;
  const edge = runner.edge_pct ?? 0;
  const base = 0.75 * pc + 0.25 * pp;
  if (edge >= 20 && pc >= 0.03) {
    return base * (isChaosOrVuln ? 1.45 : 1.2);
  }
  return base;
}

function rankRunnersForTier(
  runners: RunnerEntry[],
  tier: SixTier,
  baseSelected?: RunnerEntry[],
  entropy = 0,
): RunnerEntry[] {
  const active = activeRunners(runners);
  const byProb = [...active].sort((a, b) => {
    const dp = (b.p_combined ?? 0) - (a.p_combined ?? 0);
    if (dp !== 0) return dp;
    const dPure = (b.p_pure ?? b.p_combined ?? 0) - (a.p_pure ?? a.p_combined ?? 0);
    if (dPure !== 0) return dPure;
    return a.program_no - b.program_no;
  });

  const baseList = baseSelected ? [...baseSelected] : [];
  const baseNos = new Set(baseList.map((r) => r.program_no));
  const remaining = byProb.filter((r) => !baseNos.has(r.program_no));

  let orderedRem: RunnerEntry[];
  if (tier === 'EKONOMIK') {
    orderedRem = remaining;
  } else if (tier === 'DENGELI') {
    orderedRem = [...remaining].sort((a, b) => {
      const du = dengeliUtility(b) - dengeliUtility(a);
      if (du !== 0) return du;
      const dp = (b.p_combined ?? 0) - (a.p_combined ?? 0);
      if (dp !== 0) return dp;
      return a.program_no - b.program_no;
    });
  } else {
    const chaosOrVuln = isChaosOrVulnerableLeg(byProb, entropy);
    orderedRem = [...remaining].sort((a, b) => {
      const du = genisUtility(b, chaosOrVuln) - genisUtility(a, chaosOrVuln);
      if (du !== 0) return du;
      const dp = (b.p_combined ?? 0) - (a.p_combined ?? 0);
      if (dp !== 0) return dp;
      return a.program_no - b.program_no;
    });
  }

  return [...baseList, ...orderedRem];
}

interface BankoScore {
  score: number;
  topP: number;
  idx: number;
}

function computeBankoScores(legRunners: RunnerEntry[][], entropies: number[]): BankoScore[] {
  const scores = legRunners.map((lr, idx) => {
    const ords = rankRunnersForTier(lr, 'EKONOMIK');
    const topP = ords[0]?.p_combined ?? 0;
    const topEdge = ords[0]?.edge_pct ?? 0;
    const score = topP * 2.2 - (entropies[idx] ?? 0) * 0.35 + (topEdge >= 10 ? 0.12 : 0);
    return { score, topP, idx };
  });
  scores.sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score;
    if (b.topP !== a.topP) return b.topP - a.topP;
    return a.idx - b.idx;
  });
  return scores;
}

interface SixLegResult {
  selected: RunnerEntry[][];
  totalCombos: number;
  totalCost: number;
  hitProb: number;
}

function optimizeSixLegs(
  legRunners: RunnerEntry[][],
  entropies: number[],
  tier: SixTier,
  budgetCapTl: number,
  unitCostTl: number,
  baseSelected?: RunnerEntry[][],
  bankoScores?: BankoScore[],
  maxCombosOverride?: number,
): SixLegResult {
  const maxCombos =
    maxCombosOverride !== undefined
      ? Math.max(1, Math.floor(maxCombosOverride))
      : Math.max(1, Math.floor(budgetCapTl / Math.max(0.05, unitCostTl)));
  const scores = bankoScores ?? computeBankoScores(legRunners, entropies);

  const chaosFlags: boolean[] = [];
  const ordered = legRunners.map((lr, idx) => {
    const byProb = rankRunnersForTier(lr, 'EKONOMIK');
    chaosFlags.push(isChaosOrVulnerableLeg(byProb, entropies[idx] ?? 0));
    return rankRunnersForTier(lr, tier, baseSelected ? baseSelected[idx] : undefined, entropies[idx] ?? 0);
  });

  const kMins = ordered.map((_, idx) => (baseSelected ? Math.max(1, baseSelected[idx].length) : 1));

  const forcedTeks = new Set<number>();
  const primaryTek = scores[0].idx;
  if (tier === 'EKONOMIK') {
    forcedTeks.add(primaryTek);
    if (scores.length > 1 && scores[1].score > 0.1) forcedTeks.add(scores[1].idx);
  } else if (tier === 'DENGELI') {
    if (kMins[primaryTek] === 1) {
      forcedTeks.add(primaryTek);
    } else {
      const fallbackTek = scores.find((s) => kMins[s.idx] === 1);
      if (fallbackTek) forcedTeks.add(fallbackTek.idx);
    }
  }

  const maxPerLeg = tier === 'EKONOMIK' ? 5 : tier === 'DENGELI' ? 6 : 9;
  const kRanges = ordered.map((ords, idx) => {
    const nAvail = Math.max(1, ords.length);
    const lo = Math.min(kMins[idx], nAvail);
    if (forcedTeks.has(idx)) return [lo];
    const hi = Math.min(nAvail, Math.max(maxPerLeg, lo));
    const arr: number[] = [];
    for (let k = lo; k <= hi; k++) arr.push(k);
    return arr;
  });

  const cumP: number[][] = [];
  const cumU: number[][] = [];
  for (let idx = 0; idx < ordered.length; idx++) {
    const ords = ordered[idx];
    const isChaos = chaosFlags[idx];
    const cp: number[] = [];
    const cu: number[] = [];
    let accP = 0;
    let accU = 0;
    for (const r of ords) {
      const pc = r.p_combined ?? 0;
      accP += pc;
      const uVal =
        tier === 'EKONOMIK'
          ? Math.max(1e-9, pc)
          : tier === 'DENGELI'
            ? Math.max(1e-9, dengeliUtility(r))
            : Math.max(1e-9, genisUtility(r, isChaos));
      accU += uVal;
      cp.push(Math.min(1, accP));
      cu.push(accU);
    }
    cumP.push(cp.length ? cp : [1]);
    cumU.push(cu.length ? cu : [1]);
  }

  const suffixMinK = new Array<number>(7).fill(1);
  const suffixMaxObj = new Array<number>(7).fill(0);
  for (let i = 5; i >= 0; i--) {
    suffixMinK[i] = suffixMinK[i + 1] * kRanges[i][0];
    const lastK = kRanges[i][kRanges[i].length - 1];
    const legMaxObj =
      tier === 'EKONOMIK'
        ? Math.log(Math.max(1e-9, cumP[i][lastK - 1])) + 1e-4 * Math.log(Math.max(1e-9, cumU[i][lastK - 1]))
        : Math.log(Math.max(1e-9, cumU[i][lastK - 1]));
    suffixMaxObj[i] = suffixMaxObj[i + 1] + legMaxObj;
  }

  let bestKs = kRanges.map((kr) => kr[0]);
  let bestObj = -1e18;
  let bestProd = suffixMinK[0];
  let bestHitP = bestKs.reduce((acc, k, i) => acc * cumP[i][k - 1], 1);

  const kRangesDesc = kRanges.map((kr) => [...kr].reverse());
  const curKs = [...bestKs];

  function dfs(legIdx: number, prodK: number, objAcc: number, logP: number) {
    if (legIdx === 6) {
      if (objAcc > bestObj + 1e-12 || (Math.abs(objAcc - bestObj) <= 1e-12 && prodK < bestProd)) {
        bestObj = objAcc;
        bestProd = prodK;
        bestKs = [...curKs];
        bestHitP = Math.exp(logP);
      }
      return;
    }
    if (objAcc + suffixMaxObj[legIdx] < bestObj - 1e-12) return;
    const minRest = suffixMinK[legIdx + 1];
    for (const k of kRangesDesc[legIdx]) {
      const np = prodK * k;
      if (np * minRest > maxCombos) continue;
      curKs[legIdx] = k;
      const pLog = Math.log(Math.max(1e-9, cumP[legIdx][k - 1]));
      const uLog = Math.log(Math.max(1e-9, cumU[legIdx][k - 1]));
      const legObj = tier === 'EKONOMIK' ? pLog + 1e-4 * uLog : uLog;
      dfs(legIdx + 1, np, objAcc + legObj, logP + pLog);
    }
  }

  if (suffixMinK[0] <= maxCombos) {
    dfs(0, 1, 0, 0);
  }

  const selected = ordered.map((ords, i) => ords.slice(0, bestKs[i]));
  const totalCombos = bestKs.reduce((a, b) => a * b, 1);
  const totalCost = Math.round(totalCombos * unitCostTl * 100) / 100;
  return { selected, totalCombos, totalCost, hitProb: Math.round(Math.min(1, bestHitP) * 100000) / 100000 };
}

function optimizeNestedTiers(
  legRunners: RunnerEntry[][],
  entropies: number[],
  budgets: { ekonomik_tl: number; dengeli_tl: number; genis_tl: number; unit_cost_tl: number },
): Record<SixTier, SixLegResult> {
  const collapsedLegs = legRunners.map((lr) => collapseEkuriRunners(lr));
  const unit = Math.max(0.05, budgets.unit_cost_tl);
  const maxCombosGen = Math.max(1, Math.floor(budgets.genis_tl / unit));
  const maxCombosDen = Math.min(maxCombosGen, Math.max(1, Math.floor(budgets.dengeli_tl / unit)));
  const maxCombosEko = Math.min(maxCombosDen, Math.max(1, Math.floor(budgets.ekonomik_tl / unit)));

  const scores = computeBankoScores(collapsedLegs, entropies);
  const eko = optimizeSixLegs(
    collapsedLegs,
    entropies,
    'EKONOMIK',
    budgets.ekonomik_tl,
    budgets.unit_cost_tl,
    undefined,
    scores,
    maxCombosEko,
  );
  const den = optimizeSixLegs(
    collapsedLegs,
    entropies,
    'DENGELI',
    budgets.dengeli_tl,
    budgets.unit_cost_tl,
    eko.selected,
    scores,
    maxCombosDen,
  );
  const gen = optimizeSixLegs(
    collapsedLegs,
    entropies,
    'GENIS',
    budgets.genis_tl,
    budgets.unit_cost_tl,
    den.selected,
    scores,
    maxCombosGen,
  );

  return { EKONOMIK: eko, DENGELI: den, GENIS: gen };
}

/** Client-side budget recalculation for static GitHub Pages mobile mode. */
export function recalculateCouponsClientSide(
  programsByTrack: Record<string, ProgramResponse>,
  existingCoupons: CouponRecord[],
  budgets: { ekonomik_tl: number; dengeli_tl: number; genis_tl: number; unit_cost_tl: number },
): CouponRecord[] {
  const capMap: Record<SixTier, number> = {
    EKONOMIK: budgets.ekonomik_tl,
    DENGELI: budgets.dengeli_tl,
    GENIS: budgets.genis_tl,
  };

  // Precompute strictly nested 3-tier allocations once per track so S_r(EKO) ⊆ S_r(DEN) ⊆ S_r(GEN)
  const nestedByTrack: Record<string, Record<SixTier, SixLegResult>> = {};
  for (const [trackKey, prog] of Object.entries(programsByTrack)) {
    if (!prog || prog.races.length < 6) continue;
    const altiliRaces = prog.races.slice(-6);
    nestedByTrack[trackKey] = optimizeNestedTiers(
      altiliRaces.map((r) => r.entries),
      altiliRaces.map((r) => r.entropy),
      budgets,
    );
  }

  return existingCoupons.map((c) => {
    if (c.tier !== 'EKONOMIK' && c.tier !== 'DENGELI' && c.tier !== 'GENIS') return c;
    const trackKey = String(c.track_id);
    const prog = programsByTrack[trackKey];
    const nested = nestedByTrack[trackKey];
    if (!prog || prog.races.length < 6 || !nested) return c;
    const altiliRaces = prog.races.slice(-6);
    const tier: SixTier = c.tier;
    const { selected, totalCombos, totalCost, hitProb } = nested[tier];

    const newLegs = altiliRaces.map((raceObj, idx) => {
      const sel = selected[idx];
      return {
        leg: idx + 1,
        race_id: raceObj.id,
        race_number: raceObj.race_number,
        breed: raceObj.breed,
        distance_m: raceObj.distance_m,
        surface: raceObj.surface,
        entropy: raceObj.entropy,
        strategy: sel.length === 1 ? 'TEK (BANKO)' : sel.length <= 3 ? 'DAR ÇATI' : 'GENİŞ / SÜRPRİZ KORUMASI',
        program_nos: sel.map((x) => x.program_no),
        horses: sel.map((x) => ({
          program_no: x.program_no,
          horse_name: x.horse_name,
          p_combined: x.p_combined,
          edge_pct: x.edge_pct,
        })),
      };
    });

    return {
      ...c,
      unit_cost_tl: budgets.unit_cost_tl,
      budget_cap_tl: capMap[tier],
      total_combinations: totalCombos,
      total_cost_tl: totalCost,
      hit_probability: hitProb,
      legs: newLegs,
    };
  });
}

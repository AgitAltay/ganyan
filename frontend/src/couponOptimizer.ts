import type { CouponRecord, ProgramResponse, RunnerEntry } from './types';

function rankRunnersForTier(runners: RunnerEntry[], tier: 'EKONOMIK' | 'DENGELI' | 'GENIS'): RunnerEntry[] {
  const active = runners.filter((r) => !r.scratched && (r.p_combined ?? 0) > 0);
  if (tier === 'EKONOMIK') {
    return [...active].sort((a, b) => (b.p_combined ?? 0) - (a.p_combined ?? 0));
  }
  if (tier === 'DENGELI') {
    return [...active].sort(
      (a, b) =>
        0.82 * (b.p_combined ?? 0) +
        0.18 * (b.p_pure ?? 0) -
        (0.82 * (a.p_combined ?? 0) + 0.18 * (a.p_pure ?? 0)),
    );
  }
  return [...active].sort((a, b) => {
    const scoreA =
      0.65 * (a.p_combined ?? 0) +
      0.35 * (a.p_pure ?? 0) +
      ((a.edge_pct ?? 0) >= 25 && (a.p_combined ?? 0) >= 0.06 ? 0.045 : 0);
    const scoreB =
      0.65 * (b.p_combined ?? 0) +
      0.35 * (b.p_pure ?? 0) +
      ((b.edge_pct ?? 0) >= 25 && (b.p_combined ?? 0) >= 0.06 ? 0.045 : 0);
    return scoreB - scoreA;
  });
}

function optimizeSixLegs(
  legRunners: RunnerEntry[][],
  entropies: number[],
  tier: 'EKONOMIK' | 'DENGELI' | 'GENIS',
  budgetCapTl: number,
  unitCostTl: number,
) {
  const maxCombos = Math.max(1, Math.floor(budgetCapTl / Math.max(0.05, unitCostTl)));
  const ordered = legRunners.map((lr) => rankRunnersForTier(lr, tier));

  const bankoScores = ordered.map((ords, idx) => {
    const topP = ords[0]?.p_combined ?? 0;
    const topEdge = ords[0]?.edge_pct ?? 0;
    const score = topP * 2.2 - entropies[idx] * 0.35 + (topEdge >= 10 ? 0.12 : 0);
    return { score, idx };
  });
  bankoScores.sort((a, b) => b.score - a.score);

  const forcedTeks = new Set<number>();
  if (tier === 'EKONOMIK') {
    forcedTeks.add(bankoScores[0].idx);
    if (bankoScores.length > 1 && bankoScores[1].score > 0.1) forcedTeks.add(bankoScores[1].idx);
  } else if (tier === 'DENGELI') {
    forcedTeks.add(bankoScores[0].idx);
  }

  const maxPerLeg = tier === 'EKONOMIK' ? 5 : tier === 'DENGELI' ? 6 : 8;
  const kRanges = ordered.map((ords, idx) => {
    if (forcedTeks.has(idx)) return [1];
    const hi = Math.min(Math.max(1, ords.length), maxPerLeg);
    return Array.from({ length: hi }, (_, i) => i + 1);
  });

  const cumP: number[][] = [];
  const cumU: number[][] = [];
  for (const ords of ordered) {
    const cp: number[] = [];
    const cu: number[] = [];
    let accP = 0;
    let accU = 0;
    for (const r of ords) {
      const pc = r.p_combined ?? 0;
      const pp = r.p_pure ?? pc;
      accP += pc;
      const bonus = tier === 'GENIS' && (r.edge_pct ?? 0) >= 20 ? 1.18 : 1.0;
      accU += (0.85 * pc + 0.15 * pp) * bonus;
      cp.push(Math.min(1, accP));
      cu.push(Math.min(1.5, accU));
    }
    cumP.push(cp.length ? cp : [1]);
    cumU.push(cu.length ? cu : [1]);
  }

  const suffixMaxU = new Array(7).fill(0);
  for (let i = 5; i >= 0; i--) {
    const lastK = kRanges[i][kRanges[i].length - 1];
    suffixMaxU[i] = suffixMaxU[i + 1] + Math.log(Math.max(1e-9, cumU[i][lastK - 1]));
  }

  let bestObj = -1e18;
  let bestKs = [1, 1, 1, 1, 1, 1];
  let bestHitP = 0;
  const curKs = [1, 1, 1, 1, 1, 1];

  function dfs(legIdx: number, prodK: number, logU: number, logP: number) {
    if (legIdx === 6) {
      if (logU > bestObj) {
        bestObj = logU;
        bestKs = [...curKs];
        bestHitP = Math.exp(logP);
      }
      return;
    }
    if (logU + suffixMaxU[legIdx] <= bestObj) return;
    for (const k of kRanges[legIdx]) {
      const np = prodK * k;
      if (np > maxCombos) break;
      curKs[legIdx] = k;
      dfs(
        legIdx + 1,
        np,
        logU + Math.log(Math.max(1e-9, cumU[legIdx][k - 1])),
        logP + Math.log(Math.max(1e-9, cumP[legIdx][k - 1])),
      );
    }
  }

  dfs(0, 1, 0, 0);
  const selected = ordered.map((ords, i) => ords.slice(0, bestKs[i]));
  const totalCombos = bestKs.reduce((a, b) => a * b, 1);
  const totalCost = Math.round(totalCombos * unitCostTl * 100) / 100;
  return { selected, totalCombos, totalCost, hitProb: Math.round(bestHitP * 100000) / 100000 };
}

/** Client-side budget recalculation for static GitHub Pages mobile mode. */
export function recalculateCouponsClientSide(
  programsByTrack: Record<string, ProgramResponse>,
  existingCoupons: CouponRecord[],
  budgets: { ekonomik_tl: number; dengeli_tl: number; genis_tl: number; unit_cost_tl: number },
): CouponRecord[] {
  const capMap: Record<string, number> = {
    EKONOMIK: budgets.ekonomik_tl,
    DENGELI: budgets.dengeli_tl,
    GENIS: budgets.genis_tl,
  };

  return existingCoupons.map((c) => {
    if (!['EKONOMIK', 'DENGELI', 'GENIS'].includes(c.tier)) return c;
    const prog = programsByTrack[String(c.track_id)];
    if (!prog || prog.races.length < 6) return c;
    const altiliRaces = prog.races.slice(-6);
    const tier = c.tier as 'EKONOMIK' | 'DENGELI' | 'GENIS';
    const { selected, totalCombos, totalCost, hitProb } = optimizeSixLegs(
      altiliRaces.map((r) => r.entries),
      altiliRaces.map((r) => r.entropy),
      tier,
      capMap[tier],
      budgets.unit_cost_tl,
    );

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

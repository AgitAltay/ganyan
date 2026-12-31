export interface ChampionModel {
  version: string;
  breed: string;
  trained_at: string;
  train_races: number;
  val_races: number;
  val_log_loss: number;
  val_brier: number;
  val_top1: number;
  alpha: number;
  beta: number;
  stern_gamma: number;
  is_champion: number;
}

export interface HealthData {
  status: string;
  races_total: number;
  completed_races: number;
  entries_total: number;
  horses_total: number;
  predictions_total: number;
  coupons_total: number;
  post_mortems_total: number;
  active_learned_rules: number;
  min_date: string | null;
  max_date: string | null;
  sources: Record<string, number>;
  has_benchmark_data: boolean;
  champions: ChampionModel[];
  scraper_state: Record<string, string>;
  tjk_cooldown: {
    active: boolean;
    cooldown_until: string | null;
    remaining_seconds: number;
  };
  telegram_configured?: boolean;
  git_remote_configured?: boolean;
  git_remote_url?: string | null;
  recent_ledger?: LedgerEntry[];
  tracks: { sehir_id: number; name: string; city: string; region: string }[];
}

export interface LedgerEntry {
  id: number;
  race_date: string;
  task_key: string;
  actor: 'LOCAL_PRO_AGENT' | 'LOCAL_ENGINE' | 'CLOUD_ENGINE';
  completed_at: string;
  notes: string | null;
}

export interface AgentReport {
  id: number;
  race_date: string;
  track_id: number;
  race_number: number;
  actor: string;
  expert_md: string;
  created_at: string;
}

export interface DeltaEvent {
  type: string;
  label: string;
  race_number?: number;
  program_no?: number;
  severity?: 'high' | 'medium' | 'low';
  detail: string;
}

export interface AltiliLock {
  id: number;
  race_date: string;
  track_id: number;
  track_name: string;
  altili_no: number;
  first_leg_race_no: number;
  first_leg_post_time: string;
  phase: 'MORNING_DRAFT' | 'PRELOCK_T30' | 'MANUAL_LOCK';
  locked_at: string;
  changes_count: number;
  deltas: DeltaEvent[];
  delta_summary_md: string;
  notified_telegram: number;
}

export interface DateItem {
  race_date: string;
  tracks_count: number;
  races_count: number;
  completed_count: number;
  track_names: string;
  tracks: { track_id: number; sehir_id: number; track_name: string; races_count: number; completed_count: number }[];
}

export interface RunnerEntry {
  entry_id: number;
  program_no: number;
  start_gate: number | null;
  age_years: number | null;
  weight_kg: number | null;
  jockey_name: string | null;
  is_apprentice: number;
  trainer_name: string | null;
  owner_name: string | null;
  ekuri_group: string | null;
  hp: number | null;
  kgs: number | null;
  s20: number | null;
  eid_str: string | null;
  last_six_str: string | null;
  equipment: string | null;
  agf_pct_1: number | null;
  agf_rank_1: number | null;
  probable_odds: number | null;
  closing_ganyan: number | null;
  finish_position: number | null;
  finish_time_str: string | null;
  scratched: number;
  workout_score: number | null;
  workout_800_sec: number | null;
  workout_400_sec: number | null;
  horse_name: string;
  sire: string | null;
  dam_sire: string | null;
  breed: string;
  model_version: string | null;
  p_pure: number | null;
  p_agf: number | null;
  p_combined: number | null;
  fair_odds: number | null;
  edge_pct: number | null;
  is_value: number | null;
  running_style: string | null;
  speed_score: number | null;
  track_dist_score: number | null;
  human_score: number | null;
  pedigree_score: number | null;
  form_workout_score: number | null;
  pace_fit_score: number | null;
  analyst_note: string | null;
}

export interface ExoticPick {
  bet_type: string;
  combo: string;
  probability: number;
  fair_odds: number;
  value_score: number | null;
  rationale: string;
}

export interface RaceCard {
  id: number;
  race_date: string;
  track_id: number;
  track_name: string;
  race_number: number;
  post_time: string | null;
  breed: string;
  race_group: string | null;
  race_type: string | null;
  distance_m: number;
  surface: string;
  track_condition: string;
  first_prize_tl: number | null;
  status: string;
  source: string;
  entropy: number;
  difficulty_pct: number;
  pace_groups: Record<string, { program_no: number; horse_name: string; p_combined: number | null }[]>;
  pace_verdict: string;
  entries: RunnerEntry[];
  exotics: ExoticPick[];
}

export interface ProgramResponse {
  race_date: string | null;
  selected_track_id?: number;
  tracks: { track_id: number; sehir_id: number; track_name: string }[];
  races: RaceCard[];
  agent_reports?: AgentReport[];
}

export interface CouponRecord {
  id: number;
  race_date: string;
  track_id: number;
  track_name: string;
  altili_no: number;
  tier: 'EKONOMIK' | 'DENGELI' | 'GENIS' | 'VALUE_TEK' | 'VALUE_IKILI';
  model_version: string;
  unit_cost_tl: number;
  budget_cap_tl: number;
  total_combinations: number;
  total_cost_tl: number;
  hit_probability: number;
  expected_value_score: number | null;
  legs: any[];
  rationale_md: string | null;
  status: string;
  legs_won: number;
  actual_payout_tl: number;
  net_pnl_tl: number;
  lock_phase?: string;
  updated_at?: string | null;
}

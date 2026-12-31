"""SQLite schema definition and connection management (WAL mode)."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from backend.config import DB_PATH, DOMESTIC_TRACKS

SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

CREATE TABLE IF NOT EXISTS scraper_state (
    key TEXT PRIMARY KEY,
    value TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sehir_id INTEGER UNIQUE NOT NULL,
    name TEXT UNIQUE NOT NULL,
    city TEXT NOT NULL,
    region TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS horses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tjk_at_id INTEGER UNIQUE,
    name TEXT NOT NULL,
    breed TEXT NOT NULL CHECK(breed IN ('INGILIZ', 'ARAP')),
    sex TEXT,
    birth_year INTEGER,
    sire TEXT,
    dam TEXT,
    dam_sire TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_horses_name ON horses(name);
CREATE INDEX IF NOT EXISTS idx_horses_sire ON horses(sire);

CREATE TABLE IF NOT EXISTS races (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    race_date TEXT NOT NULL,
    track_id INTEGER NOT NULL REFERENCES tracks(id),
    race_number INTEGER NOT NULL,
    post_time TEXT,
    breed TEXT NOT NULL CHECK(breed IN ('INGILIZ', 'ARAP')),
    race_group TEXT,
    race_type TEXT,
    distance_m INTEGER NOT NULL,
    surface TEXT NOT NULL,
    track_condition TEXT DEFAULT 'Normal',
    temperature_c REAL,
    humidity_pct REAL,
    first_prize_tl REAL,
    son_800_str TEXT,
    son_800_sec REAL,
    altili_leg INTEGER,
    altili_no INTEGER,
    status TEXT NOT NULL DEFAULT 'scheduled',
    source TEXT NOT NULL DEFAULT 'tjk_live',
    raw_hash TEXT,
    UNIQUE(race_date, track_id, race_number)
);
CREATE INDEX IF NOT EXISTS idx_races_date ON races(race_date);
CREATE INDEX IF NOT EXISTS idx_races_track_date ON races(track_id, race_date);
CREATE INDEX IF NOT EXISTS idx_races_source ON races(source);

CREATE TABLE IF NOT EXISTS race_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    race_id INTEGER NOT NULL REFERENCES races(id) ON DELETE CASCADE,
    horse_id INTEGER NOT NULL REFERENCES horses(id),
    program_no INTEGER NOT NULL,
    start_gate INTEGER,
    age_years INTEGER,
    weight_kg REAL,
    jockey_name TEXT,
    is_apprentice INTEGER NOT NULL DEFAULT 0,
    trainer_name TEXT,
    owner_name TEXT,
    ekuri_group TEXT,
    hp REAL,
    kgs INTEGER,
    s20 INTEGER,
    eid_str TEXT,
    eid_sec REAL,
    last_six_str TEXT,
    equipment TEXT,
    agf_pct_1 REAL,
    agf_rank_1 INTEGER,
    agf_pct_2 REAL,
    agf_rank_2 INTEGER,
    probable_odds REAL,
    closing_ganyan REAL,
    plase_payout_tl REAL,
    finish_position INTEGER,
    finish_time_str TEXT,
    finish_time_sec REAL,
    margin_str TEXT,
    scratched INTEGER NOT NULL DEFAULT 0,
    workout_score REAL,
    workout_800_sec REAL,
    workout_400_sec REAL,
    UNIQUE(race_id, program_no)
);
CREATE INDEX IF NOT EXISTS idx_entries_race ON race_entries(race_id);
CREATE INDEX IF NOT EXISTS idx_entries_horse ON race_entries(horse_id);
CREATE INDEX IF NOT EXISTS idx_entries_jockey ON race_entries(jockey_name);
CREATE INDEX IF NOT EXISTS idx_entries_trainer ON race_entries(trainer_name);

CREATE TABLE IF NOT EXISTS agf_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    race_entry_id INTEGER NOT NULL REFERENCES race_entries(id) ON DELETE CASCADE,
    taken_at TEXT NOT NULL,
    agf_pct REAL,
    probable_odds REAL,
    jockey_name TEXT,
    equipment TEXT,
    scratched INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_agf_snapshots_entry ON agf_snapshots(race_entry_id);

CREATE TABLE IF NOT EXISTS race_payouts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    race_date TEXT NOT NULL,
    track_id INTEGER NOT NULL REFERENCES tracks(id),
    race_number INTEGER,
    pool_type TEXT NOT NULL,
    winning_combo TEXT NOT NULL,
    payout_tl REAL NOT NULL,
    UNIQUE(race_date, track_id, race_number, pool_type, winning_combo)
);
CREATE INDEX IF NOT EXISTS idx_payouts_date_track ON race_payouts(race_date, track_id);

CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    race_entry_id INTEGER NOT NULL REFERENCES race_entries(id) ON DELETE CASCADE,
    model_version TEXT NOT NULL,
    created_at TEXT NOT NULL,
    pure_score REAL,
    p_pure REAL NOT NULL,
    p_agf REAL,
    p_combined REAL NOT NULL,
    fair_odds REAL NOT NULL,
    edge_pct REAL,
    is_value INTEGER NOT NULL DEFAULT 0,
    running_style TEXT,
    speed_score REAL,
    track_dist_score REAL,
    human_score REAL,
    pedigree_score REAL,
    form_workout_score REAL,
    pace_fit_score REAL,
    analyst_note TEXT,
    UNIQUE(race_entry_id, model_version)
);
CREATE INDEX IF NOT EXISTS idx_predictions_entry ON predictions(race_entry_id);
CREATE INDEX IF NOT EXISTS idx_predictions_model ON predictions(model_version);

CREATE TABLE IF NOT EXISTS exotic_predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    race_id INTEGER NOT NULL REFERENCES races(id) ON DELETE CASCADE,
    model_version TEXT NOT NULL,
    bet_type TEXT NOT NULL,
    combo TEXT NOT NULL,
    probability REAL NOT NULL,
    fair_odds REAL NOT NULL,
    value_score REAL,
    rationale TEXT,
    UNIQUE(race_id, model_version, bet_type, combo)
);
CREATE INDEX IF NOT EXISTS idx_exotics_race ON exotic_predictions(race_id);

CREATE TABLE IF NOT EXISTS coupons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    race_date TEXT NOT NULL,
    track_id INTEGER NOT NULL REFERENCES tracks(id),
    altili_no INTEGER NOT NULL DEFAULT 1,
    tier TEXT NOT NULL CHECK(tier IN ('EKONOMIK', 'DENGELI', 'GENIS', 'VALUE_TEK', 'VALUE_IKILI')),
    model_version TEXT NOT NULL,
    unit_cost_tl REAL NOT NULL,
    budget_cap_tl REAL NOT NULL,
    total_combinations INTEGER NOT NULL,
    total_cost_tl REAL NOT NULL,
    hit_probability REAL NOT NULL,
    expected_value_score REAL,
    legs_json TEXT NOT NULL,
    rationale_md TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    legs_won INTEGER NOT NULL DEFAULT 0,
    actual_payout_tl REAL NOT NULL DEFAULT 0.0,
    net_pnl_tl REAL NOT NULL DEFAULT 0.0,
    lock_phase TEXT NOT NULL DEFAULT 'MORNING_DRAFT',
    updated_at TEXT,
    settled_at TEXT,
    UNIQUE(race_date, track_id, altili_no, tier, model_version)
);
CREATE INDEX IF NOT EXISTS idx_coupons_date ON coupons(race_date);

CREATE TABLE IF NOT EXISTS altili_locks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    race_date TEXT NOT NULL,
    track_id INTEGER NOT NULL REFERENCES tracks(id),
    altili_no INTEGER NOT NULL DEFAULT 1,
    first_leg_race_no INTEGER NOT NULL,
    first_leg_post_time TEXT NOT NULL,
    phase TEXT NOT NULL CHECK(phase IN ('MORNING_DRAFT', 'PRELOCK_T30', 'MANUAL_LOCK')),
    locked_at TEXT NOT NULL,
    changes_count INTEGER NOT NULL DEFAULT 0,
    deltas_json TEXT NOT NULL,
    delta_summary_md TEXT NOT NULL,
    notified_telegram INTEGER NOT NULL DEFAULT 0,
    UNIQUE(race_date, track_id, altili_no)
);
CREATE INDEX IF NOT EXISTS idx_altili_locks_date ON altili_locks(race_date);

CREATE TABLE IF NOT EXISTS run_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    race_date TEXT NOT NULL,
    task_key TEXT NOT NULL,
    actor TEXT NOT NULL CHECK(actor IN ('LOCAL_PRO_AGENT', 'LOCAL_ENGINE', 'CLOUD_ENGINE')),
    completed_at TEXT NOT NULL,
    notes TEXT,
    UNIQUE(race_date, task_key)
);
CREATE INDEX IF NOT EXISTS idx_run_ledger_date ON run_ledger(race_date);

CREATE TABLE IF NOT EXISTS agent_reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    race_date TEXT NOT NULL,
    track_id INTEGER NOT NULL REFERENCES tracks(id),
    race_number INTEGER NOT NULL DEFAULT 0,
    actor TEXT NOT NULL DEFAULT 'LOCAL_PRO_AGENT',
    research_json TEXT,
    expert_md TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(race_date, track_id, race_number)
);
CREATE INDEX IF NOT EXISTS idx_agent_reports_date ON agent_reports(race_date, track_id);

CREATE TABLE IF NOT EXISTS post_mortems (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    race_date TEXT NOT NULL,
    track_id INTEGER NOT NULL REFERENCES tracks(id),
    model_version TEXT NOT NULL,
    races_evaluated INTEGER NOT NULL DEFAULT 0,
    brier_score REAL,
    log_loss REAL,
    top1_hit_rate REAL,
    top3_hit_rate REAL,
    banko_total INTEGER NOT NULL DEFAULT 0,
    banko_hits INTEGER NOT NULL DEFAULT 0,
    total_staked_tl REAL NOT NULL DEFAULT 0.0,
    total_return_tl REAL NOT NULL DEFAULT 0.0,
    roi_pct REAL,
    error_breakdown_json TEXT,
    summary_md TEXT,
    lessons_candidates_json TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(race_date, track_id, model_version)
);
CREATE INDEX IF NOT EXISTS idx_pm_date ON post_mortems(race_date);

CREATE TABLE IF NOT EXISTS learned_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope_track TEXT,
    scope_surface TEXT,
    scope_breed TEXT,
    rule_key TEXT UNIQUE NOT NULL,
    sample_size INTEGER NOT NULL,
    observed_rate REAL,
    expected_rate REAL,
    effect_delta REAL,
    adjustment_weight REAL NOT NULL DEFAULT 0.0,
    description_tr TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_registry (
    version TEXT PRIMARY KEY,
    breed TEXT NOT NULL CHECK(breed IN ('INGILIZ', 'ARAP', 'COMBINED')),
    trained_at TEXT NOT NULL,
    train_races INTEGER NOT NULL,
    val_races INTEGER NOT NULL,
    val_log_loss REAL NOT NULL,
    val_brier REAL NOT NULL,
    val_top1 REAL NOT NULL,
    alpha REAL NOT NULL DEFAULT 0.65,
    beta REAL NOT NULL DEFAULT 0.35,
    stern_gamma REAL NOT NULL DEFAULT 0.85,
    is_champion INTEGER NOT NULL DEFAULT 0,
    artifact_path TEXT NOT NULL
);
"""


def get_connection(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open a SQLite connection configured with WAL mode and Row factory."""
    path = Path(db_path) if db_path is not None else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def db_session(db_path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    """Transactional SQLite context manager."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | str | None = None) -> Path:
    """Initialize all tables, apply safe schema migrations, and pre-seed the 10 domestic TJK hippodromes."""
    path = Path(db_path) if db_path is not None else DB_PATH
    with db_session(path) as conn:
        conn.executescript(SCHEMA_SQL)
        # Safe idempotent migration for pre-existing databases
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(coupons)").fetchall()}
        if "lock_phase" not in cols:
            conn.execute("ALTER TABLE coupons ADD COLUMN lock_phase TEXT NOT NULL DEFAULT 'MORNING_DRAFT'")
        if "updated_at" not in cols:
            conn.execute("ALTER TABLE coupons ADD COLUMN updated_at TEXT")
        for sehir_id, info in DOMESTIC_TRACKS.items():
            conn.execute(
                """
                INSERT INTO tracks (sehir_id, name, city, region)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(sehir_id) DO UPDATE SET
                    name = excluded.name,
                    city = excluded.city,
                    region = excluded.region
                """,
                (sehir_id, info["name"], info["city"], info["region"]),
            )
    return path

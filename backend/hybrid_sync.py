"""Conflict-free hybrid Local Pro-Agent <-> GitHub Cloud ledger and bidirectional sync."""

from __future__ import annotations

import base64
import json
import re
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from backend.cloud_state import pack_cloud_state, unpack_cloud_state
from backend.config import BASE_DIR, DB_PATH
from backend.db.analytics import refresh_analytics_parquet
from backend.db.repository import utcnow_iso
from backend.db.schema import db_session, init_db

ACTOR_PRIORITY: dict[str, int] = {
    "CLOUD_ENGINE": 1,
    "LOCAL_ENGINE": 2,
    "LOCAL_PRO_AGENT": 3,
}


def record_ledger(
    race_date: str,
    task_key: str,
    actor: str = "LOCAL_ENGINE",
    notes: str = "",
    *,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Record task completion in `run_ledger`, respecting actor priority (LOCAL_PRO_AGENT > LOCAL_ENGINE > CLOUD_ENGINE)."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    init_db(target_db)
    actor_norm = actor if actor in ACTOR_PRIORITY else "LOCAL_ENGINE"
    now = utcnow_iso()

    with db_session(target_db) as conn:
        existing = conn.execute(
            "SELECT actor FROM run_ledger WHERE race_date = ? AND task_key = ?",
            (race_date, task_key),
        ).fetchone()
        if existing and ACTOR_PRIORITY.get(existing["actor"], 0) > ACTOR_PRIORITY[actor_norm]:
            return {
                "updated": False,
                "preserved_actor": existing["actor"],
                "race_date": race_date,
                "task_key": task_key,
            }
        conn.execute(
            """
            INSERT INTO run_ledger (race_date, task_key, actor, completed_at, notes)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(race_date, task_key) DO UPDATE SET
                actor = excluded.actor,
                completed_at = excluded.completed_at,
                notes = excluded.notes
            """,
            (race_date, task_key, actor_norm, now, notes),
        )
    return {"updated": True, "actor": actor_norm, "race_date": race_date, "task_key": task_key, "completed_at": now}


def get_ledger_entry(
    race_date: str,
    task_key: str,
    *,
    db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    target_db = Path(db_path) if db_path is not None else DB_PATH
    with db_session(target_db) as conn:
        row = conn.execute(
            "SELECT * FROM run_ledger WHERE race_date = ? AND task_key = ?",
            (race_date, task_key),
        ).fetchone()
    return dict(row) if row else None


def is_protected_by_local_agent(
    race_date: str,
    task_key: str,
    *,
    incoming_actor: str = "CLOUD_ENGINE",
    db_path: Path | str | None = None,
) -> bool:
    """True when an incoming lower-priority actor (e.g. CLOUD_ENGINE) should not overwrite LOCAL_PRO_AGENT work."""
    entry = get_ledger_entry(race_date, task_key, db_path=db_path)
    if not entry:
        return False
    return ACTOR_PRIORITY.get(entry["actor"], 0) > ACTOR_PRIORITY.get(incoming_actor, 0)


def list_recent_ledger(limit: int = 30, *, db_path: Path | str | None = None) -> list[dict[str, Any]]:
    target_db = Path(db_path) if db_path is not None else DB_PATH
    with db_session(target_db) as conn:
        rows = conn.execute(
            "SELECT * FROM run_ledger ORDER BY completed_at DESC, id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    return [dict(r) for r in rows]


def has_git_remote(base_dir: Path | str = BASE_DIR) -> tuple[bool, str | None]:
    root = Path(base_dir)
    if not (root / ".git").exists():
        return False, None
    try:
        proc = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=8,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return True, proc.stdout.strip()
    except Exception:
        pass
    return False, None


def _merge_remote_db_into_local(remote_db: Path, local_db: Path) -> dict[str, int]:
    """Merge missing or newer cloud rows into local DB while protecting LOCAL_PRO_AGENT work."""
    init_db(local_db)
    merged_ledger = 0
    merged_locks = 0
    merged_reports = 0

    src = sqlite3.connect(str(remote_db))
    src.row_factory = sqlite3.Row
    try:
        with db_session(local_db) as dst:
            # 1. Merge run_ledger respecting actor priority
            src_tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "run_ledger" in src_tables:
                for row in src.execute("SELECT * FROM run_ledger").fetchall():
                    loc = dst.execute(
                        "SELECT actor, completed_at FROM run_ledger WHERE race_date = ? AND task_key = ?",
                        (row["race_date"], row["task_key"]),
                    ).fetchone()
                    if loc is None or (
                        ACTOR_PRIORITY.get(row["actor"], 0) >= ACTOR_PRIORITY.get(loc["actor"], 0)
                        and row["completed_at"] > loc["completed_at"]
                    ):
                        dst.execute(
                            """
                            INSERT INTO run_ledger (race_date, task_key, actor, completed_at, notes)
                            VALUES (?, ?, ?, ?, ?)
                            ON CONFLICT(race_date, task_key) DO UPDATE SET
                                actor = excluded.actor,
                                completed_at = excluded.completed_at,
                                notes = excluded.notes
                            """,
                            (row["race_date"], row["task_key"], row["actor"], row["completed_at"], row["notes"]),
                        )
                        merged_ledger += 1

            # 2. Merge altili_locks where local is not already PRELOCK_T30
            if "altili_locks" in src_tables:
                for row in src.execute("SELECT * FROM altili_locks").fetchall():
                    loc = dst.execute(
                        "SELECT phase, locked_at FROM altili_locks WHERE race_date = ? AND track_id = ? AND altili_no = ?",
                        (row["race_date"], row["track_id"], row["altili_no"]),
                    ).fetchone()
                    if loc is None or (loc["phase"] != "PRELOCK_T30" and row["phase"] == "PRELOCK_T30"):
                        dst.execute(
                            """
                            INSERT INTO altili_locks (
                                race_date, track_id, altili_no, first_leg_race_no, first_leg_post_time,
                                phase, locked_at, changes_count, deltas_json, delta_summary_md, notified_telegram
                            )
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(race_date, track_id, altili_no) DO UPDATE SET
                                phase = excluded.phase,
                                locked_at = excluded.locked_at,
                                changes_count = excluded.changes_count,
                                deltas_json = excluded.deltas_json,
                                delta_summary_md = excluded.delta_summary_md,
                                notified_telegram = MAX(altili_locks.notified_telegram, excluded.notified_telegram)
                            """,
                            (
                                row["race_date"], row["track_id"], row["altili_no"],
                                row["first_leg_race_no"], row["first_leg_post_time"],
                                row["phase"], row["locked_at"], row["changes_count"],
                                row["deltas_json"], row["delta_summary_md"], row["notified_telegram"],
                            ),
                        )
                        merged_locks += 1

            # 3. Merge agent_reports without clobbering LOCAL_PRO_AGENT
            if "agent_reports" in src_tables:
                for row in src.execute("SELECT * FROM agent_reports").fetchall():
                    loc = dst.execute(
                        "SELECT actor FROM agent_reports WHERE race_date = ? AND track_id = ? AND race_number = ?",
                        (row["race_date"], row["track_id"], row["race_number"]),
                    ).fetchone()
                    if loc is None or ACTOR_PRIORITY.get(row["actor"], 0) >= ACTOR_PRIORITY.get(loc["actor"], 0):
                        dst.execute(
                            """
                            INSERT INTO agent_reports (race_date, track_id, race_number, actor, research_json, expert_md, created_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(race_date, track_id, race_number) DO UPDATE SET
                                actor = excluded.actor,
                                research_json = excluded.research_json,
                                expert_md = excluded.expert_md,
                                created_at = excluded.created_at
                            """,
                            (
                                row["race_date"], row["track_id"], row["race_number"],
                                row["actor"], row["research_json"], row["expert_md"], row["created_at"],
                            ),
                        )
                        merged_reports += 1
    finally:
        src.close()

    return {
        "merged_ledger": merged_ledger,
        "merged_locks": merged_locks,
        "merged_reports": merged_reports,
    }


def hybrid_cloud_pull(
    *,
    base_dir: Path | str = BASE_DIR,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Fetch `origin/ganyan-state` if GitHub remote is configured and merge cloud updates safely."""
    root = Path(base_dir)
    target_db = Path(db_path) if db_path is not None else DB_PATH
    configured, remote_url = has_git_remote(root)
    if not configured:
        return {
            "configured": False,
            "synced": False,
            "reason": "GitHub uzak deposu (origin) henüz bağlı değil — yerel modda çalışılıyor.",
        }

    check = subprocess.run(
        ["git", "ls-remote", "--heads", "origin", "ganyan-state"],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=15,
    )
    if check.returncode != 0 or not check.stdout.strip():
        return {
            "configured": True,
            "remote_url": remote_url,
            "synced": False,
            "reason": "origin/ganyan-state dalı henüz oluşturulmamış.",
        }

    fetch = subprocess.run(
        ["git", "fetch", "origin", "ganyan-state", "--depth=1"],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=25,
    )
    if fetch.returncode != 0:
        return {"configured": True, "synced": False, "reason": fetch.stderr.strip()}

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        bundle = tmp_dir / "ganyan_state_bundle.tar.gz"
        show = subprocess.run(
            ["git", "show", "FETCH_HEAD:ganyan_state_bundle.tar.gz"],
            cwd=str(root),
            capture_output=True,
            timeout=25,
        )
        if show.returncode != 0:
            return {"configured": True, "synced": False, "reason": "State paketi okunamadı."}
        bundle.write_bytes(show.stdout)

        stage = tmp_dir / "stage"
        unpack_cloud_state(bundle, base_dir=stage)
        remote_db = stage / "data" / "ganyan.sqlite"
        if not remote_db.exists():
            return {"configured": True, "synced": False, "reason": "Bulut paketinde veritabanı yok."}

        # If local DB is empty/missing, copy whole bundle; otherwise smart-merge
        if not target_db.exists():
            unpack_cloud_state(bundle, base_dir=root)
            return {"configured": True, "synced": True, "mode": "full_restore"}

        merge_stats = _merge_remote_db_into_local(remote_db, target_db)
        refresh_analytics_parquet(db_path=target_db)
        return {"configured": True, "synced": True, "mode": "merged", **merge_stats}


def _find_gh_cmd() -> str | None:
    plugin_gh = Path.home() / ".gemini" / "config" / "plugins" / "github" / "skills" / "github" / "scripts" / "gh.cmd"
    if plugin_gh.exists():
        return str(plugin_gh)
    return shutil.which("gh")


def _extract_repo_slug(remote_url: str) -> str | None:
    m = re.search(r"github\.com[:/]([^/]+/[^/.]+?)(?:\.git)?$", remote_url.strip())
    return m.group(1) if m else None


def _gh_api_json(gh_bin: str, method: str, endpoint: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    cmd = [gh_bin, "api", "-X", method, endpoint]
    tmp_file: Path | None = None
    try:
        if payload is not None:
            fd, path_str = tempfile.mkstemp(suffix=".json")
            tmp_file = Path(path_str)
            with open(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            cmd.extend(["--input", str(tmp_file)])
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())
        return json.loads(proc.stdout) if proc.stdout.strip() else {}
    finally:
        if tmp_file and tmp_file.exists():
            tmp_file.unlink(missing_ok=True)


def _push_bundle_via_gh_api(bundle_path: Path, repo_slug: str, gh_bin: str) -> dict[str, Any]:
    b64 = base64.b64encode(bundle_path.read_bytes()).decode("ascii")
    blob = _gh_api_json(
        gh_bin,
        "POST",
        f"repos/{repo_slug}/git/blobs",
        {"content": b64, "encoding": "base64"},
    )
    tree = _gh_api_json(
        gh_bin,
        "POST",
        f"repos/{repo_slug}/git/trees",
        {
            "tree": [
                {
                    "path": "ganyan_state_bundle.tar.gz",
                    "mode": "100644",
                    "type": "blob",
                    "sha": blob["sha"],
                }
            ]
        },
    )
    commit = _gh_api_json(
        gh_bin,
        "POST",
        f"repos/{repo_slug}/git/commits",
        {
            "message": f"chore(state): local pro-agent sync {utcnow_iso()}",
            "tree": tree["sha"],
            "parents": [],
        },
    )
    try:
        _gh_api_json(
            gh_bin,
            "PATCH",
            f"repos/{repo_slug}/git/refs/heads/ganyan-state",
            {"sha": commit["sha"], "force": True},
        )
    except Exception:
        _gh_api_json(
            gh_bin,
            "POST",
            f"repos/{repo_slug}/git/refs",
            {"ref": "refs/heads/ganyan-state", "sha": commit["sha"]},
        )
    return {"method": "gh_api", "commit_sha": commit["sha"]}


def hybrid_cloud_push(
    *,
    base_dir: Path | str = BASE_DIR,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Export static mobile data and push local Pro-Agent state bundle to `origin/ganyan-state` if configured."""
    from backend.exporter.static_site import export_static_site

    root = Path(base_dir)
    target_db = Path(db_path) if db_path is not None else DB_PATH
    export_res = export_static_site(db_path=target_db)

    configured, remote_url = has_git_remote(root)
    if not configured or not remote_url:
        return {
            "configured": False,
            "pushed": False,
            "static_export": export_res,
            "reason": "GitHub origin bağlı değil; yerel statik mobil veri güncellendi (publish_to_github.bat ile bağlayabilirsiniz).",
        }

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        bundle = tmp_dir / "ganyan_state_bundle.tar.gz"
        pack_res = pack_cloud_state(bundle, db_path=target_db)

        gh_bin = _find_gh_cmd()
        slug = _extract_repo_slug(remote_url)
        if gh_bin and slug:
            try:
                api_res = _push_bundle_via_gh_api(bundle, slug, gh_bin)
                return {
                    "configured": True,
                    "pushed": True,
                    "remote_url": remote_url,
                    "bundle_kb": pack_res["size_kb"],
                    "static_export": export_res,
                    **api_res,
                }
            except Exception:
                pass

        repo_dir = tmp_dir / "state_repo"
        repo_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(bundle, repo_dir / "ganyan_state_bundle.tar.gz")

        cmds = [
            ["git", "init", "-b", "ganyan-state"],
            ["git", "config", "user.name", "ganyan-local-agent"],
            ["git", "config", "user.email", "ganyan-agent@users.noreply.github.com"],
            ["git", "add", "ganyan_state_bundle.tar.gz"],
            ["git", "commit", "-m", f"chore(state): local pro-agent sync {utcnow_iso()}"],
            ["git", "push", "--force", remote_url, "ganyan-state:ganyan-state"],
        ]
        for cmd in cmds:
            p = subprocess.run(cmd, cwd=str(repo_dir), capture_output=True, text=True, timeout=30)
            if p.returncode != 0:
                return {
                    "configured": True,
                    "pushed": False,
                    "static_export": export_res,
                    "error": p.stderr.strip(),
                }

    return {
        "configured": True,
        "pushed": True,
        "remote_url": remote_url,
        "bundle_kb": pack_res["size_kb"],
        "static_export": export_res,
    }

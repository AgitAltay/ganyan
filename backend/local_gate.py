"""Zero-token deterministic pre-gate watcher for local Antigravity hybrid automation.

Runs every 20 minutes while the PC is open:
1. Silently syncs newer cloud state (`origin/ganyan-state`) if GitHub remote is configured.
2. Checks Istanbul clock, `run_ledger`, and upcoming 6'lı Ganyan T-30m windows.
3. Exits 0 immediately (0 LLM tokens!) when no work is due.
4. Invokes `agentapi new-conversation --model=pro` ONLY when a real trigger opens
   (missed morning bulletin, T-30m pre-lock window, cloud draft awaiting local Pro-Agent
   enrichment, or evening/yesterday unsettled results).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

# Ensure absolute project root importability regardless of sidecar CWD
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.config import DB_PATH
from backend.db.schema import db_session, init_db
from backend.engine.prelock import find_due_altili_windows, istanbul_now
from backend.hybrid_sync import get_ledger_entry, hybrid_cloud_pull
from backend.scraper.tjk_client import check_cooldown

VENV_PYTHON = str(BASE_DIR / ".venv" / "Scripts" / "python.exe")


def evaluate_gate(
    *,
    now_ist: datetime | None = None,
    do_cloud_pull: bool = True,
    db_path: Path | str | None = None,
) -> dict[str, Any]:
    """Deterministically decide whether to wake the local Antigravity Pro Agent."""
    target_db = Path(db_path) if db_path is not None else DB_PATH
    init_db(target_db)
    now = now_ist or istanbul_now()
    today = now.date().isoformat()
    yesterday = (now.date() - timedelta(days=1)).isoformat()
    hour_float = now.hour + now.minute / 60.0

    pull_info: dict[str, Any] = {"skipped": True}
    if do_cloud_pull:
        try:
            pull_info = hybrid_cloud_pull(base_dir=BASE_DIR, db_path=target_db)
        except Exception as exc:
            pull_info = {"synced": False, "error": str(exc)}

    in_cd, cd_until, cd_rem = check_cooldown(target_db)
    with db_session(target_db) as conn:
        today_races_cnt = int(
            conn.execute("SELECT COUNT(*) FROM races WHERE race_date = ?", (today,)).fetchone()[0]
        )
        today_completed_cnt = int(
            conn.execute(
                "SELECT COUNT(*) FROM races WHERE race_date = ? AND status = 'completed'", (today,)
            ).fetchone()[0]
        )

    # 1. Check highest-priority trigger: Upcoming 6'lı Ganyan T-30m Pre-Lock Window
    due_prelocks = find_due_altili_windows(
        today,
        now_ist=now,
        min_lead_min=12,
        max_lead_min=55,
        force_all=False,
        db_path=target_db,
    )
    if due_prelocks:
        names = ", ".join(f"{w['track_name']} ({w['first_leg_post_time']})" for w in due_prelocks)
        prompt = (
            f"{BASE_DIR} çalışma alanında .agents/skills/ganyan-hybrid-pro-research/SKILL.md ve AGENTS.md kurallarını uygula. "
            f"ACİL SON 30 DK (T-30m) KİLİT PENCERESİ AÇILDI ({today} · {names}). "
            f"1) `{VENV_PYTHON} -m backend.cli prelock-check --date {today} --actor LOCAL_PRO_AGENT` komutunu çalıştırıp güncel çıkan atları (Koşmaz), jokey değişikliklerini, pist durumunu ve Akıllı Para AGF kaymalarını işle. "
            f"2) `{VENV_PYTHON} -m backend.cli dossier --date {today}` ile son dakika verisini okuyup her hipodrom için derin Türkçe taktik/tempo analizi yaz ve `save-report` ile kaydet. "
            f"3) `{VENV_PYTHON} -m backend.cli hybrid-push` ile statik mobil siteyi ve bulut durumunu güncelle."
        )
        return {
            "open": True,
            "reason": "PRELOCK_T30",
            "date": today,
            "details": due_prelocks,
            "cloud_pull": pull_info,
            "prompt": prompt,
        }

    # 2. Check Morning Catch-Up (PC turned on after 10:25 and today's morning bulletin not yet done)
    if today_races_cnt == 0 and in_cd:
        return {
            "open": False,
            "reason": "TJK_COOLDOWN_ACTIVE",
            "date": today,
            "cooldown_until": cd_until,
            "remaining_sec": cd_rem,
            "istanbul_time": now.isoformat(),
            "cloud_pull": pull_info,
        }

    morning_entry = get_ledger_entry(today, "MORNING_DRAFT", db_path=target_db)
    if hour_float >= 10.4 and hour_float < 21.5 and morning_entry is None:
        prompt = (
            f"{BASE_DIR} çalışma alanında .agents/skills/ganyan-hybrid-pro-research/SKILL.md ve AGENTS.md kurallarını uygula. "
            f"AÇILIŞ TELAFİSİ ({today}): Sabah bülteni henüz çekilmemiş. "
            f"1) `{VENV_PYTHON} -m backend.cli daily-run --date {today} --actor LOCAL_PRO_AGENT --telegram` çalıştır. "
            f"2) `{VENV_PYTHON} -m backend.cli dossier --date {today}` dosyasını inceleyip paralel `research` alt-ajanlarıyla hipodrom bazlı derin analiz yap ve `save-report` ile veritabanına kaydet. "
            f"3) `{VENV_PYTHON} -m backend.cli hybrid-push` ile mobil siteyi ve bulut durumunu güncelle."
        )
        return {
            "open": True,
            "reason": "MORNING_CATCHUP",
            "date": today,
            "cloud_pull": pull_info,
            "prompt": prompt,
        }

    # 3. Check Cloud-to-Local Pro-Agent Upgrade (Cloud ran while PC was off, PC is now ON before races end)
    if morning_entry and morning_entry["actor"] == "CLOUD_ENGINE" and hour_float < 21.5:
        with db_session(target_db) as conn:
            has_pro_rep = conn.execute(
                "SELECT 1 FROM agent_reports WHERE race_date = ? AND actor = 'LOCAL_PRO_AGENT' LIMIT 1",
                (today,),
            ).fetchone()
            has_sched = conn.execute(
                "SELECT 1 FROM races WHERE race_date = ? AND status = 'scheduled' LIMIT 1",
                (today,),
            ).fetchone()
        if not has_pro_rep and has_sched:
            prompt = (
                f"{BASE_DIR} çalışma alanında .agents/skills/ganyan-hybrid-pro-research/SKILL.md ve AGENTS.md kurallarını uygula. "
                f"BULUTTAN DEVRALMA ({today}): Bulut motoru bugünün matematiksel bültenini hazırlamış; şimdi yerel Pro Ajan derin araştırması ekle. "
                f"1) `{VENV_PYTHON} -m backend.cli dossier --date {today}` çıktısını incele, yüksek entropili ayaklar ve value fırsatları için paralel `research` alt-ajanları çalıştır. "
                f"2) `save-report` ile hipodrom ve koşu bazlı Türkçe Baş Analist raporlarını kaydet, ardından `{VENV_PYTHON} -m backend.cli hybrid-push` ile buluta ve mobil siteye senkronize et."
            )
            return {
                "open": True,
                "reason": "PRO_AGENT_UPGRADE",
                "date": today,
                "cloud_pull": pull_info,
                "prompt": prompt,
            }

    # 4. Check Evening Post-Mortem (Tonight >= 22:35 OR yesterday's live races unsettled)
    if in_cd and today_completed_cnt == 0:
        return {
            "open": False,
            "reason": "TJK_COOLDOWN_ACTIVE",
            "date": today,
            "cooldown_until": cd_until,
            "remaining_sec": cd_rem,
            "istanbul_time": now.isoformat(),
            "cloud_pull": pull_info,
        }

    eve_today = get_ledger_entry(today, "EVENING_POSTMORTEM", db_path=target_db)
    if hour_float >= 22.58 and eve_today is None:
        prompt = (
            f"{BASE_DIR} çalışma alanında .agents/skills/ganyan-post-mortem/SKILL.md ve AGENTS.md kurallarını uygula. "
            f"GECE SONUÇLANDIRMA VE ÖZ-ÖĞRENME ({today}): "
            f"1) `{VENV_PYTHON} -m backend.cli evening-settle --date {today} --actor LOCAL_PRO_AGENT --telegram` çalıştır. "
            f"2) Yatan ayakların kök nedenlerini ve n>=30 istatistiksel bulgularını analiz et. "
            f"3) `{VENV_PYTHON} -m backend.cli hybrid-push` ile güncel öğrenim hafızasını ve mobil siteyi senkronize et."
        )
        return {
            "open": True,
            "reason": "EVENING_POSTMORTEM",
            "date": today,
            "cloud_pull": pull_info,
            "prompt": prompt,
        }

    eve_yest = get_ledger_entry(yesterday, "EVENING_POSTMORTEM", db_path=target_db)
    if eve_yest is None:
        with db_session(target_db) as conn:
            has_yest_live = conn.execute(
                "SELECT 1 FROM races WHERE race_date = ? AND source = 'tjk_live' LIMIT 1",
                (yesterday,),
            ).fetchone()
        if has_yest_live:
            prompt = (
                f"{BASE_DIR} çalışma alanında .agents/skills/ganyan-post-mortem/SKILL.md kurallarını uygula. "
                f"DÜNÜN SONUÇ TELAFİSİ ({yesterday}): `{VENV_PYTHON} -m backend.cli evening-settle --date {yesterday} --actor LOCAL_PRO_AGENT` "
                f"çalıştır, ardından `{VENV_PYTHON} -m backend.cli hybrid-push` ile buluta senkronize et."
            )
            return {
                "open": True,
                "reason": "YESTERDAY_SETTLE_CATCHUP",
                "date": yesterday,
                "cloud_pull": pull_info,
                "prompt": prompt,
            }

    return {
        "open": False,
        "reason": "GATE_CLOSED",
        "date": today,
        "istanbul_time": now.isoformat(),
        "cloud_pull": pull_info,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Zero-token local hybrid pre-gate watcher")
    parser.add_argument("--dry-run", action="store_true", help="Print gate decision without launching agentapi")
    parser.add_argument("--no-pull", action="store_true", help="Skip git cloud pull check")
    args = parser.parse_args(argv)

    decision = evaluate_gate(do_cloud_pull=not args.no_pull)
    if args.dry_run or not decision["open"]:
        print(json.dumps({k: v for k, v in decision.items() if k != "prompt"}, ensure_ascii=False, indent=2))
        return 0

    agentapi_bin = shutil.which("agentapi") or "agentapi"
    cmd = [agentapi_bin, "new-conversation", "--model=pro", "--", decision["prompt"]]
    subprocess.run(cmd, check=True, env=os.environ.copy())
    print(f"GATE_OPENED: {decision['reason']} ({decision['date']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

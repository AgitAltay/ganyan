"""Compact cloud state pack/unpack helper for stateless GitHub Actions persistence."""

from __future__ import annotations

import sqlite3
import tarfile
import tempfile
from pathlib import Path
from typing import Any

from backend.config import BASE_DIR, DB_PATH, MEMORY_DIR, MODELS_DIR
from backend.db.analytics import refresh_analytics_parquet


def pack_cloud_state(
    bundle_path: Path | str,
    *,
    db_path: Path | str | None = None,
    models_dir: Path | str | None = None,
    memory_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Pack SQLite DB (clean online backup), Champion models, and memory MD files into a single tar.gz."""
    out_file = Path(bundle_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    src_db = Path(db_path) if db_path is not None else DB_PATH
    src_models = Path(models_dir) if models_dir is not None else MODELS_DIR
    src_memory = Path(memory_dir) if memory_dir is not None else MEMORY_DIR

    files_packed: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        with tarfile.open(out_file, "w:gz") as tar:
            if src_db.exists():
                clean_db = tmp_dir / "ganyan.sqlite"
                src_conn = sqlite3.connect(str(src_db))
                dst_conn = sqlite3.connect(str(clean_db))
                try:
                    src_conn.backup(dst_conn)
                finally:
                    dst_conn.close()
                    src_conn.close()
                tar.add(clean_db, arcname="data/ganyan.sqlite")
                files_packed.append("data/ganyan.sqlite")

            if src_models.exists():
                for mf in sorted(src_models.glob("*.pkl")):
                    tar.add(mf, arcname=f"data/models/{mf.name}")
                    files_packed.append(f"data/models/{mf.name}")

            if src_memory.exists():
                for md in sorted(src_memory.glob("*.md")):
                    tar.add(md, arcname=f"memory/{md.name}")
                    files_packed.append(f"memory/{md.name}")

    return {
        "bundle_path": str(out_file),
        "size_kb": round(out_file.stat().st_size / 1024.0, 1),
        "files": files_packed,
    }


def unpack_cloud_state(
    bundle_path: Path | str,
    *,
    base_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Safely extract packed cloud state bundle into workspace `data/` and `memory/`."""
    in_file = Path(bundle_path)
    root = Path(base_dir) if base_dir is not None else BASE_DIR
    if not in_file.exists():
        return {"restored": False, "reason": f"Bundle bulunamadı: {in_file}"}

    extracted: list[str] = []
    with tarfile.open(in_file, "r:gz") as tar:
        for member in tar.getmembers():
            # Path traversal guard
            if member.name.startswith("/") or ".." in Path(member.name).parts:
                continue
            if not (member.name.startswith("data/") or member.name.startswith("memory/")):
                continue
            target = root / member.name
            target.parent.mkdir(parents=True, exist_ok=True)
            if member.isfile():
                src_f = tar.extractfile(member)
                if src_f is not None:
                    target.write_bytes(src_f.read())
                    extracted.append(member.name)

    db_file = root / "data" / "ganyan.sqlite"
    if db_file.exists():
        # Update model_registry artifact paths to match current host path
        conn = sqlite3.connect(str(db_file))
        try:
            rows = conn.execute("SELECT version, artifact_path FROM model_registry").fetchall()
            for ver, old_p in rows:
                fname = Path(old_p.replace("\\", "/")).name
                new_p = str(root / "data" / "models" / fname)
                conn.execute("UPDATE model_registry SET artifact_path = ? WHERE version = ?", (new_p, ver))
            conn.commit()
        finally:
            conn.close()
        refresh_analytics_parquet(db_path=db_file)

    return {"restored": True, "files": extracted}

"""Independent PostgreSQL logical backup (`pg_dump`) + SHA-256 verification + test-restore CLI.

SECURITY:
- Reads DATABASE_URL and optional VERIFY_RESTORE_DATABASE_URL strictly from environment.
- NEVER prints passwords, tokens, hosts, or full connection URLs.
- Stores backups outside both Render and Aiven (local `backups/` or custom `--backup-dir`).

Usage:
  $env:DATABASE_URL="postgresql://..."
  python -m scripts.pg_backup_and_verify
  python -m scripts.pg_backup_and_verify --verify-restore-env TEST_DATABASE_URL
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from urllib.parse import urlparse


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_host_label(url: str) -> str:
    try:
        parsed = urlparse(url.replace("postgresql+psycopg://", "postgresql://"))
        return parsed.scheme or "postgresql"
    except Exception:
        return "postgresql"


def run_pg_dump_backup(
    database_url: str,
    backup_dir: Path | str = Path("backups/pg_dumps"),
    verify_restore_url: str | None = None,
) -> dict:
    pg_dump = shutil.which("pg_dump")
    if not pg_dump:
        raise RuntimeError(
            "pg_dump binary not found on PATH. Install PostgreSQL client tools "
            "(Windows: PostgreSQL installer / winget install PostgreSQL.PostgreSQL; Linux/Docker: postgresql-client)."
        )

    out_dir = Path(backup_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dump_path = out_dir / f"ai_algo_trading_{ts}.dump"
    meta_path = out_dir / f"ai_algo_trading_{ts}.meta.json"

    # Normalize SQLAlchemy dialect prefix for libpq tools.
    libpq_url = database_url.replace("postgresql+psycopg://", "postgresql://", 1)

    proc = subprocess.run(
        [
            pg_dump,
            "--format=custom",
            "--no-owner",
            "--no-privileges",
            "--file",
            str(dump_path),
            libpq_url,
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    if proc.returncode != 0 or not dump_path.exists() or dump_path.stat().st_size == 0:
        raise RuntimeError(f"pg_dump failed (exit {proc.returncode}).")

    digest = _sha256(dump_path)
    result = {
        "status": "BACKUP_OK",
        "file": dump_path.name,
        "size_bytes": dump_path.stat().st_size,
        "sha256": digest,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_scheme": _safe_host_label(database_url),
        "restore_verified": False,
    }

    if verify_restore_url:
        pg_restore = shutil.which("pg_restore")
        if not pg_restore:
            raise RuntimeError("pg_restore binary not found on PATH; cannot perform test restore.")
        restore_libpq = verify_restore_url.replace("postgresql+psycopg://", "postgresql://", 1)
        if restore_libpq == libpq_url:
            raise ValueError("Refusing to run test restore into the SAME database as source!")
        rproc = subprocess.run(
            [
                pg_restore,
                "--clean",
                "--if-exists",
                "--no-owner",
                "--no-privileges",
                "--dbname",
                restore_libpq,
                str(dump_path),
            ],
            capture_output=True,
            text=True,
            timeout=180,
        )
        if rproc.returncode != 0:
            raise RuntimeError(f"pg_restore verification failed (exit {rproc.returncode}).")
        result["restore_verified"] = True

    meta_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Independent PostgreSQL pg_dump backup & restore verifier")
    parser.add_argument("--source-env", default="DATABASE_URL")
    parser.add_argument("--verify-restore-env", default="")
    parser.add_argument("--backup-dir", default="backups/pg_dumps")
    args = parser.parse_args()

    url = os.getenv(args.source_env, "").strip()
    if not url:
        raise SystemExit(f"ERROR: Environment variable {args.source_env} is not set.")
    restore_url = os.getenv(args.verify_restore_env, "").strip() if args.verify_restore_env else None
    report = run_pg_dump_backup(url, backup_dir=args.backup_dir, verify_restore_url=restore_url)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()

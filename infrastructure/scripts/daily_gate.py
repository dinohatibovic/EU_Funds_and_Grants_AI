#!/usr/bin/env python3
"""Allow one successful scheduled job per Europe/Sarajevo calendar day."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from backend.app.services.harvest_store import sarajevo_today


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Provjeri je li dnevni posao već odrađen.")
    parser.add_argument("--job", required=True)
    parser.add_argument("--mark", action="store_true")
    parser.add_argument("--date", default="")
    parser.add_argument("--state-file", type=Path)
    return parser.parse_args(argv)


def _file_payload(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _file_ran(path: Path, job: str, day: str) -> bool:
    payload = _file_payload(path)
    jobs = payload.get("daily_jobs") if isinstance(payload.get("daily_jobs"), dict) else {}
    return str(jobs.get(job) or "") == day


def _file_mark(path: Path, job: str, day: str) -> None:
    payload = _file_payload(path)
    jobs = payload.get("daily_jobs") if isinstance(payload.get("daily_jobs"), dict) else {}
    jobs[job] = day
    payload["daily_jobs"] = jobs
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    day = args.date or sarajevo_today()
    use_db = bool((os.getenv("DATABASE_URL") or "").strip()) and args.state_file is None
    if use_db:
        from backend.app.db.migrate import migrate_catalog
        from backend.app.services.harvest_store import job_already_ran, mark_job_ran

        migrate_catalog()
        already = job_already_ran(args.job, day)
        if args.mark:
            mark_job_ran(args.job, day)
            print(f"marked {args.job} {day}")
            return 0
    else:
        state_file = args.state_file or Path("data/daily_job_runs.json")
        already = _file_ran(state_file, args.job, day)
        if args.mark:
            _file_mark(state_file, args.job, day)
            print(f"marked {args.job} {day}")
            return 0
    if already:
        print("skip=true")
        print(f"Preskačem {args.job}: već je odrađen {day}.")
        return 0
    print("skip=false")
    print(f"Pokrećem {args.job} za {day}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

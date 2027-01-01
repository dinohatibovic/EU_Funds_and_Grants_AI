#!/usr/bin/env python3
"""Decide whether a finished harvest run should dispatch the next chained run."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def pending_count(report: dict) -> int:
    queue = report.get("queue") if isinstance(report.get("queue"), dict) else {}
    try:
        return int(queue.get("pending") or 0)
    except (TypeError, ValueError):
        return 0


def next_chain_runs(chain_runs: int, pending: int) -> int | None:
    if chain_runs <= 0 or pending <= 0:
        return None
    return chain_runs - 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Odluči da li harvest treba novo lančano pokretanje.")
    parser.add_argument("--report-json", type=Path, required=True)
    parser.add_argument("--chain-runs", type=int, default=0)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = json.loads(args.report_json.read_text(encoding="utf-8"))
    pending = pending_count(report if isinstance(report, dict) else {})
    nxt = next_chain_runs(args.chain_runs, pending)
    print(f"pending={pending}")
    if nxt is None:
        print("chain=false")
        return 0
    print("chain=true")
    print(f"next_chain_runs={nxt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

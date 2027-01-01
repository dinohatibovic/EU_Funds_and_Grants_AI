"""Harvest workflow schedule, push trigger and bounded chaining."""

from __future__ import annotations

import json
from pathlib import Path

from infrastructure.scripts.harvest_chain import main as chain_main
from infrastructure.scripts.harvest_chain import next_chain_runs, pending_count

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "harvest-calls.yml"
TRIGGER = Path(__file__).resolve().parents[2] / "data" / "harvest_trigger.txt"


def test_harvest_workflow_runs_on_push_schedule_and_chains():
    source = WORKFLOW.read_text(encoding="utf-8")
    assert "data/harvest_trigger.txt" in source
    assert 'cron: "30 5 * * *"' in source
    assert "actions: write" in source
    assert "cancel-in-progress: false" in source
    assert "chain_runs" in source
    assert "gh workflow run harvest-calls.yml" in source
    assert "daily_gate.py --job harvest-calls" in source
    assert "max_listings=40" in source
    assert "max_pages=60" in source
    assert "max_ai_calls=60" in source
    assert TRIGGER.exists()


def test_chain_helper_continues_only_when_pending_and_budget_remain(tmp_path, capsys):
    report = tmp_path / "harvest-report.json"
    report.write_text(json.dumps({"queue": {"pending": 12, "done": 3}}), encoding="utf-8")
    assert pending_count({"queue": {"pending": 12}}) == 12
    assert next_chain_runs(5, 12) == 4
    assert next_chain_runs(0, 12) is None
    assert next_chain_runs(5, 0) is None
    assert chain_main(["--report-json", str(report), "--chain-runs", "5"]) == 0
    output = capsys.readouterr().out
    assert "chain=true" in output
    assert "next_chain_runs=4" in output
    assert chain_main(["--report-json", str(report), "--chain-runs", "0"]) == 0
    assert "chain=false" in capsys.readouterr().out

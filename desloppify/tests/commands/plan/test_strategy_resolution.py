"""Stored strategy findings resolve through the ordinary public command.

The persisted-resolution suite (upstream PR #879) exercises the canonical
state/plan path with evidence gates, missing-ID reporting, and mixed
workflow+strategy resolution; the first test pins the deep-equality contract
from PR #692.
"""

from __future__ import annotations

import argparse
from copy import deepcopy

import pytest

from desloppify import state as state_mod
from desloppify.app.commands.plan.override.resolve_cmd import cmd_plan_resolve
from desloppify.app.commands.plan.override.resolve_helpers import (
    split_synthetic_patterns,
)
from desloppify.app.commands.plan.triage.stages.strategize import (
    _create_strategic_work_items,
)
from desloppify.engine._plan.constants import is_synthetic_id
from desloppify.engine.plan_state import empty_plan, load_plan, save_plan
from desloppify.state_io import empty_state, load_state, save_state

NOTE = "Verified the synthetic strategy requirement against its completed work."
ATTEST = "I have actually verified this work and I am not gaming the score."


@pytest.fixture
def strategy_project(set_project_root, monkeypatch):
    """Only newly created synthetic data is written under pytest's temp root."""
    monkeypatch.chdir(set_project_root)
    state = empty_state()
    state["scan_count"] = 1
    state["last_scan"] = "2026-01-01T00:00:00+00:00"
    plan = empty_plan()
    _create_strategic_work_items(
        state,
        plan,
        [
            {
                "identifier": identifier,
                "priority": "high",
                "summary": f"Synthetic strategy {identifier}",
                "recommendation": "Verify this synthetic requirement.",
                "dimensions_affected": ["Test health"],
            }
            for identifier in ("first", "second")
        ],
    )
    state_file = set_project_root / ".desloppify" / "state-python.json"
    save_state(state, state_file)
    save_plan(plan)
    return state_file


def _args(state_file, patterns, **overrides):
    values = {
        "patterns": patterns,
        "attest": ATTEST,
        "note": NOTE,
        "confirm": False,
        # Exercise the real state/plan persistence path independently of queue
        # position and triage gates, which have their own integration tests.
        "force_resolve": True,
        "state": str(state_file),
        "lang": "python",
        "path": ".",
        "exclude": None,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


@pytest.mark.parametrize("pattern", ["strategy::first", "strategy::*"])
def test_created_strategies_persist_resolution(strategy_project, pattern):
    cmd_plan_resolve(_args(strategy_project, [pattern]))

    state = load_state(strategy_project)
    resolved = ["strategy::first"]
    if pattern == "strategy::*":
        resolved.append("strategy::second")
    for issue_id in resolved:
        issue = state["work_items"][issue_id]
        assert issue["status"] == "fixed"
        assert issue["resolved_at"]
        assert issue["note"] == NOTE
        assert issue["resolution_attestation"]["text"] == ATTEST
    if pattern == "strategy::first":
        assert state["work_items"]["strategy::second"]["status"] == "open"
        assert "strategy::second" in load_plan()["queue_order"]
    assert not set(resolved) & set(load_plan()["queue_order"])


@pytest.mark.parametrize("overrides", [{"note": "short"}, {"attest": None}])
def test_strategy_resolution_requires_normal_evidence(strategy_project, overrides):
    before = strategy_project.read_bytes()
    queue_before = list(load_plan()["queue_order"])

    cmd_plan_resolve(_args(strategy_project, ["strategy::first"], **overrides))

    assert strategy_project.read_bytes() == before
    assert load_plan()["queue_order"] == queue_before


def test_missing_strategy_is_not_reported_as_resolved(strategy_project, capsys):
    before = strategy_project.read_bytes()
    cmd_plan_resolve(_args(strategy_project, ["strategy::missing"]))

    assert strategy_project.read_bytes() == before
    output = capsys.readouterr().out
    assert "No open issues" in output
    assert "Resolved:" not in output


def test_mixed_workflow_and_strategy_resolution_preserves_both_paths(strategy_project):
    plan = load_plan()
    workflow_id = "workflow::communicate-score"
    plan["queue_order"].insert(0, workflow_id)
    save_plan(plan)

    cmd_plan_resolve(_args(strategy_project, [workflow_id, "strategy::first"]))

    assert (
        load_state(strategy_project)["work_items"]["strategy::first"]["status"]
        == "fixed"
    )
    assert workflow_id not in load_plan()["queue_order"]
    assert "strategy::first" not in load_plan()["queue_order"]
    assert "strategy::second" in load_plan()["queue_order"]


def test_only_resolution_routing_distinguishes_persisted_strategies():
    # Strategy remains synthetic for queue ordering and other plan consumers.
    assert is_synthetic_id("strategy::first")
    assert split_synthetic_patterns(
        [
            "workflow::communicate-score",
            "triage::observe",
            "subjective::naming",
            "strategy::first",
            "strategy::*",
        ]
    ) == (
        ["workflow::communicate-score", "triage::observe", "subjective::naming"],
        ["strategy::first", "strategy::*"],
    )

def test_plan_resolve_persists_a_strategy_finding_without_changing_other_work(
    set_project_root, monkeypatch
) -> None:
    monkeypatch.chdir(set_project_root)
    state_file = set_project_root / ".desloppify/state.json"
    plan_file = state_file.with_name("plan.json")
    state = state_mod.empty_state()
    state["scan_count"] = 3
    state["last_scan"] = "2026-03-01T00:00:00+00:00"
    other = state_mod.make_issue(
        "smells", "src/module.py", "retained", tier=2,
        confidence="high", summary="Separate pending work.",
    )
    state["work_items"][other["id"]] = other
    plan = empty_plan()
    plan["queue_order"] = [other["id"]]
    _create_strategic_work_items(state, plan, [{
        "identifier": "consolidate-boundary-refactors",
        "priority": "medium",
        "summary": "Group related changes around their workflow owner.",
        "recommendation": "Deliver a bounded batch with meaningful verification.",
        "dimensions_affected": ["Contracts"],
    }])
    issue_id = "strategy::consolidate-boundary-refactors"
    state_mod.save_state(state, state_file)
    save_plan(plan, plan_file)
    other_before = deepcopy(state_mod.load_state(state_file)["work_items"][other["id"]])

    cmd_plan_resolve(argparse.Namespace(
        patterns=[issue_id],
        note="Delivered the workflow-owned batch with verified native behavior.",
        confirm=True,
        state=str(state_file),
        lang=None,
        path=str(set_project_root),
    ))

    persisted = state_mod.load_state(state_file)
    assert persisted["work_items"][issue_id]["status"] == "fixed"
    assert persisted["work_items"][issue_id]["resolved_at"] is not None
    assert persisted["work_items"][other["id"]] == other_before
    assert persisted["scan_count"] == 3
    assert persisted["last_scan"] == "2026-03-01T00:00:00+00:00"
    assert load_plan(plan_file)["queue_order"] == [other["id"]]

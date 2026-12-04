import json

import pytest

from desloppify import cli
from desloppify.engine._plan.constants import WORKFLOW_CREATE_PLAN_ID
from desloppify.engine._plan.persistence import save_plan
from desloppify.engine._plan.schema import empty_plan
from desloppify.engine._state.filtering import make_issue
from desloppify.engine._state.schema import empty_state
from desloppify.engine._work_queue.core import QueueBuildOptions
from desloppify.engine.planning.queue_policy import build_execution_queue


def _mechanical_issue(state, name):
    issue = make_issue(
        "unused", f"src/{name}.py", "unused", tier=2,
        confidence="high", summary=f"Unused import in {name}", detail={},
    )
    state["work_items"][issue["id"]] = issue
    return issue["id"]


@pytest.mark.parametrize(
    "placeholder", ["strategy::stale", "triage::obsolete", "subjective::obsolete"]
)
def test_synthetic_only_queue_can_surface_unplanned_objective_work(placeholder):
    state = empty_state()
    objective = _mechanical_issue(state, "objective")
    skipped = _mechanical_issue(state, "skipped")
    clustered = _mechanical_issue(state, "clustered")
    plan = empty_plan()
    plan["queue_order"] = [placeholder]
    plan["skipped"][skipped] = {"kind": "permanent"}
    plan["clusters"]["other"] = {"issue_ids": [clustered], "execution_status": "done"}
    plan["refresh_state"]["postflight_scan_completed_at_scan_count"] = 0

    queue = build_execution_queue(state, options=QueueBuildOptions(plan=plan, count=None))

    assert [item["id"] for item in queue["items"]] == [objective]
    assert plan["queue_order"] == [placeholder]


def test_active_postflight_action_stays_ahead_of_unplanned_objective_work():
    state = empty_state()
    _mechanical_issue(state, "objective")
    plan = empty_plan()
    plan["queue_order"] = [WORKFLOW_CREATE_PLAN_ID]
    plan["refresh_state"]["lifecycle_phase"] = "plan"

    queue = build_execution_queue(state, options=QueueBuildOptions(plan=plan, count=None))

    assert [item["id"] for item in queue["items"]] == [WORKFLOW_CREATE_PLAN_ID]


def test_substantive_queue_still_excludes_unplanned_objective_work():
    state = empty_state()
    queued = _mechanical_issue(state, "queued")
    _mechanical_issue(state, "unplanned")
    plan = empty_plan()
    plan["queue_order"] = ["strategy::stale", queued]
    plan["refresh_state"]["lifecycle_phase"] = "execute"

    queue = build_execution_queue(state, options=QueueBuildOptions(plan=plan, count=None))

    assert [item["id"] for item in queue["items"]] == [queued]


def test_stale_substantive_queue_entry_does_not_make_queue_synthetic_only():
    state = empty_state()
    _mechanical_issue(state, "unplanned")
    plan = empty_plan()
    plan["queue_order"] = ["strategy::stale", "unused::removed.py::gone"]
    plan["refresh_state"]["postflight_scan_completed_at_scan_count"] = 0

    queue = build_execution_queue(state, options=QueueBuildOptions(plan=plan, count=None))

    assert queue["items"] == []


def test_next_can_resolve_recovered_objective_from_saved_plan(tmp_path, monkeypatch, capsys):
    directory = tmp_path / ".desloppify"
    directory.mkdir()
    state_path = directory / "state-python.json"
    state = empty_state()
    issue = _mechanical_issue(state, "objective")
    state["last_scan"] = "2026-03-01T12:00:00Z"
    state_path.write_text(json.dumps(state), encoding="utf-8")
    plan = empty_plan()
    plan["queue_order"] = ["strategy::stale"]
    plan["refresh_state"]["postflight_scan_completed_at_scan_count"] = 0
    save_plan(plan, directory / "plan.json")
    monkeypatch.chdir(tmp_path)

    monkeypatch.setattr("sys.argv", ["desloppify", "--lang", "python", "next"])
    cli.main()
    assert issue in capsys.readouterr().out

    monkeypatch.setattr(
        "sys.argv",
        [
            "desloppify", "--lang", "python", "plan", "resolve", issue,
                "--note", "Removed the obsolete import from objective.py after checking its callers.",
            "--attest", "I have actually removed the import and I am not gaming the score.",
        ],
    )
    cli.main()
    assert json.loads(state_path.read_text(encoding="utf-8"))["work_items"][issue]["status"] == "fixed"

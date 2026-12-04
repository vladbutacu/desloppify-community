"""Skipped subjective refreshes must not gate other execution phases."""

from __future__ import annotations

import json

from desloppify import cli
from desloppify.base.subjective_dimensions import DISPLAY_NAMES
from desloppify.engine._plan.constants import WORKFLOW_RUN_SCAN_ID
from desloppify.engine._plan.persistence import save_plan
from desloppify.engine._plan.schema import empty_plan
from desloppify.engine._work_queue.core import QueueBuildOptions
from desloppify.engine._work_queue.snapshot import build_queue_snapshot
from desloppify.engine.planning.queue_policy import build_execution_queue

DIMENSION_KEY = "design_coherence"
SUBJECTIVE_ID = f"subjective::{DIMENSION_KEY}"


def _stale_subjective_state(*, with_mechanical_issue: bool) -> dict:
    work_items: dict[str, dict] = {}
    if with_mechanical_issue:
        issue_id = "unused::src/a.py::obsolete-import"
        work_items[issue_id] = {
            "id": issue_id,
            "detector": "unused",
            "status": "open",
            "file": "src/a.py",
            "tier": 2,
            "confidence": "high",
            "summary": "Unused import",
            "detail": {},
        }

    display_name = DISPLAY_NAMES[DIMENSION_KEY]
    return {
        "work_items": work_items,
        "issues": work_items,
        "scan_count": 3,
        "config": {"target_strict_score": 95.0},
        "dimension_scores": {
            display_name: {
                "score": 79.0,
                "strict": 79.0,
                "failing": 1,
                "checks": 1,
                "detectors": {
                    "subjective_assessment": {
                        "placeholder": False,
                        "dimension_key": DIMENSION_KEY,
                    }
                },
            }
        },
        "subjective_assessments": {
            DIMENSION_KEY: {
                "score": 79.0,
                "needs_review_refresh": True,
                "refresh_reason": "review_issue_deferred",
            }
        },
    }


def _plan(*, with_mechanical_issue: bool) -> dict:
    queue_order = ["unused::src/a.py::obsolete-import"] if with_mechanical_issue else []
    return {
        "queue_order": queue_order,
        "skipped": {SUBJECTIVE_ID: {"kind": "temporary"}},
        "plan_start_scores": {"strict": 75.0},
        "refresh_state": {
            "lifecycle_phase": "plan",
            "postflight_scan_completed_at_scan_count": 3,
        },
    }


def test_skipped_stale_assessment_does_not_hide_planned_mechanical_work() -> None:
    state = _stale_subjective_state(with_mechanical_issue=True)
    plan = _plan(with_mechanical_issue=True)

    snapshot = build_queue_snapshot(state, plan=plan)
    queue = build_execution_queue(
        state,
        options=QueueBuildOptions(plan=plan, count=None),
    )

    assert snapshot.phase == "execute"
    assert [item["id"] for item in snapshot.execution_items] == [
        "unused::src/a.py::obsolete-import"
    ]
    assert [item["id"] for item in queue["items"]] == [
        "unused::src/a.py::obsolete-import"
    ]
    assert SUBJECTIVE_ID not in {item["id"] for item in queue["items"]}


def test_skipped_stale_assessment_does_not_hide_pending_scan() -> None:
    state = _stale_subjective_state(with_mechanical_issue=False)
    plan = _plan(with_mechanical_issue=False)
    plan["refresh_state"].pop("postflight_scan_completed_at_scan_count")

    snapshot = build_queue_snapshot(state, plan=plan)
    queue = build_execution_queue(
        state,
        options=QueueBuildOptions(plan=plan, count=None),
    )

    assert snapshot.phase == "scan"
    assert [item["id"] for item in snapshot.execution_items] == [WORKFLOW_RUN_SCAN_ID]
    assert [item["id"] for item in queue["items"]] == [WORKFLOW_RUN_SCAN_ID]


def test_skipped_stale_assessment_keeps_focused_review_finding_executable():
    state = _stale_subjective_state(with_mechanical_issue=False)
    review_id = "review::src/a.py::boundary"
    state["work_items"][review_id] = {
        "id": review_id, "detector": "review", "status": "open",
        "file": "src/a.py", "tier": 2, "confidence": "high",
        "summary": "Boundary defect", "detail": {"dimension": "logic_clarity"},
    }
    plan = _plan(with_mechanical_issue=False)
    plan["queue_order"] = [review_id]
    plan["clusters"] = {"current": {"issue_ids": [review_id], "execution_status": "active"}}
    plan["active_cluster"] = "current"
    plan["epic_triage_meta"] = {
        "triaged_ids": [review_id], "last_completed_at": "2026-03-01T12:00:00Z",
    }

    queue = build_execution_queue(state, options=QueueBuildOptions(plan=plan, count=None))

    assert [item["id"] for item in queue["items"]] == [review_id]


def test_next_and_plan_queue_surface_postflight_assessment_from_disk(tmp_path, monkeypatch, capsys):
    directory = tmp_path / ".desloppify"
    directory.mkdir()
    state_path = directory / "state-python.json"
    state = _stale_subjective_state(with_mechanical_issue=False)
    state["last_scan"] = "2026-03-01T12:00:00Z"
    state_path.write_text(json.dumps(state))
    plan = empty_plan()
    plan["plan_start_scores"] = {"strict": 75.0}
    plan["queue_order"] = [SUBJECTIVE_ID]
    plan["refresh_state"].update({
        "_subjective_migration_pruned": True,
        "lifecycle_phase": "plan",
        "subjective_review_completed_at_scan_count": 2,
        "postflight_scan_completed_at_scan_count": 3,
    })
    save_plan(plan, directory / "plan.json")
    monkeypatch.chdir(tmp_path)
    for command in (["next", "--state", str(state_path)], ["plan", "--state", str(state_path), "queue"]):
        monkeypatch.setattr("sys.argv", ["desloppify", "--lang", "python", *command])
        cli.main()
        output = capsys.readouterr().out
        assert "Design coherence" in output
        assert "Nothing to do" not in output

"""Canonical false-positive skips retain their accepted state across scans."""

from copy import deepcopy

from desloppify.engine._plan.scan_issue_reconcile import reconcile_plan_after_scan
from desloppify.engine._plan.schema import empty_plan
from desloppify.engine._state.filtering import make_issue
from desloppify.engine._state.merge import MergeScanOptions, merge_scan
from desloppify.engine._state.schema import empty_state


def test_scan_of_canonical_false_positive_skip_does_not_record_reopen():
    state = empty_state()
    issue = make_issue(
        "test_coverage",
        "src/module.py",
        "untested_module",
        tier=2,
        confidence="high",
        summary="Untested module",
        detail={"reason": "no tests"},
    )
    issue.update(
        status="false_positive",
        resolved_at="2026-01-01T09:00:00+00:00",
        reopen_count=3,
        note="Accepted: dynamic tests cover this module",
        resolution_attestation={
            "kind": "manual",
            "attestation": "Reviewed dynamic test coverage",
        },
    )
    state["work_items"][issue["id"]] = issue

    plan = empty_plan()
    skip = {
        "issue_id": issue["id"],
        "kind": "false_positive",
        "note": "accepted",
        "attestation": "reviewed",
        "created_at": "2026-01-01T09:00:00+00:00",
        "review_after": None,
        "skipped_at_scan": 1,
    }
    plan["skipped"][issue["id"]] = deepcopy(skip)

    diff = merge_scan(
        state,
        [deepcopy(issue)],
        MergeScanOptions(
            lang="python",
            potentials={"test_coverage": 20},
            canonical_false_positive_ids=frozenset({issue["id"]}),
        ),
    )
    reconcile_plan_after_scan(plan, state)

    row = state["work_items"][issue["id"]]
    assert diff["reopened"] == 0
    assert row["status"] == "false_positive"
    assert row["reopen_count"] == 3
    assert row["note"] == "Accepted: dynamic tests cover this module"
    assert row["resolved_at"] == "2026-01-01T09:00:00+00:00"
    assert row["resolution_attestation"] == {
        "kind": "manual",
        "attestation": "Reviewed dynamic test coverage",
    }
    assert plan["skipped"][issue["id"]] == skip

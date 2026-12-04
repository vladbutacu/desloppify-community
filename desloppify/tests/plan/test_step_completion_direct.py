"""Direct coverage tests for plan step auto-completion helpers."""

from __future__ import annotations

import pytest

from desloppify.engine._plan.schema import empty_plan
from desloppify.engine._plan.step_completion import auto_complete_steps
from desloppify.engine.plan_ops import purge_ids, skip_items


def test_auto_complete_steps_marks_done_when_all_refs_have_fixed_resolves() -> None:
    plan = {
        "execution_log": [
            {
                "action": "resolve",
                "issue_ids": ["review::done::gone1", "review::done::gone2"],
                "detail": {"status": "fixed"},
            }
        ],
        "clusters": {
            "epic/cleanup": {
                "action_steps": [
                    {"title": "Fix abc", "issue_refs": ["abc123"]},
                    {"title": "Fix stale refs", "issue_refs": ["gone1", "gone2"]},
                ]
            }
        },
    }

    messages = auto_complete_steps(plan)

    steps = plan["clusters"]["epic/cleanup"]["action_steps"]
    assert steps[0].get("done") is not True
    assert steps[1]["done"] is True
    assert messages == ["  Step 2 of 'epic/cleanup' auto-completed: Fix stale refs"]


def test_auto_complete_steps_matches_exact_fixed_issue_ids() -> None:
    plan = {
        "execution_log": [
            {
                "action": "resolve",
                "issue_ids": ["review::gone"],
                "detail": {"status": "fixed"},
            }
        ],
        "clusters": {
            "epic/exact": {
                "action_steps": [
                    {"title": "Exact open", "issue_refs": ["review::still-open"]},
                    {"title": "Exact gone", "issue_refs": ["review::gone"]},
                ]
            }
        },
    }

    messages = auto_complete_steps(plan)

    steps = plan["clusters"]["epic/exact"]["action_steps"]
    assert steps[0].get("done") is not True
    assert steps[1]["done"] is True
    assert "Step 2" in messages[0]


def test_auto_complete_steps_accepts_legacy_resolve_entries() -> None:
    plan = {
        "execution_log": [
            {
                "action": "resolve",
                "issue_ids": ["review::legacy::fixed"],
            }
        ],
        "clusters": {
            "legacy": {
                "action_steps": [
                    {"title": "Finish legacy work", "issue_refs": ["legacy::fixed"]}
                ]
            }
        },
    }

    messages = auto_complete_steps(plan)

    assert plan["clusters"]["legacy"]["action_steps"][0]["done"] is True
    assert messages == ["  Step 1 of 'legacy' auto-completed: Finish legacy work"]


def test_auto_complete_steps_ignores_done_steps_and_invalid_step_shapes() -> None:
    plan = {
        "queue_order": [],
        "clusters": {
            "epic/mixed": {
                "action_steps": [
                    {"title": "Already done", "issue_refs": ["gone"], "done": True},
                    {"title": "No refs"},
                    "not-a-dict",
                ]
            }
        },
    }

    messages = auto_complete_steps(plan)

    assert messages == []
    assert plan["clusters"]["epic/mixed"]["action_steps"][0]["done"] is True


@pytest.mark.parametrize("ref", ["pending123", "review::later.py::pending123"])
def test_resolving_other_work_keeps_temporarily_deferred_step_pending(ref: str) -> None:
    current_id = "review::current.py::current123"
    pending_id = "review::later.py::pending123"
    plan = empty_plan()
    plan["queue_order"] = [current_id, pending_id]
    plan["clusters"] = {
        "current": {
            "issue_ids": [current_id],
            "action_steps": [{"title": "Current work", "issue_refs": [current_id]}],
        },
        "later": {
            "issue_ids": [pending_id],
            "action_steps": [{"title": "Deferred work", "issue_refs": [ref]}],
        },
    }
    plan["execution_log"] = [
        {
            "action": "resolve",
            "issue_ids": [current_id],
            "detail": {"status": "fixed"},
        }
    ]

    skip_items(plan, [pending_id], kind="temporary")
    purge_ids(plan, [current_id])
    messages = auto_complete_steps(plan)

    assert plan["clusters"]["current"]["action_steps"][0]["done"] is True
    assert plan["clusters"]["later"]["action_steps"][0].get("done") is not True
    assert plan["skipped"][pending_id]["kind"] == "temporary"
    assert messages == ["  Step 1 of 'current' auto-completed: Current work"]


def test_auto_complete_steps_only_touches_steps_hit_by_this_resolution() -> None:
    plan = {
        "execution_log": [
            {
                "action": "resolve",
                "issue_ids": ["review::resolved"],
                "detail": {"status": "fixed"},
            }
        ],
        "clusters": {
            "resolved-cluster": {
                "action_steps": [{"title": "Resolved", "issue_refs": ["hash1111"]}]
            },
            "unrelated-cluster": {
                "action_steps": [{"title": "Still open", "issue_refs": ["hash2222"]}]
            },
        },
    }

    messages = auto_complete_steps(plan)

    assert plan["clusters"]["resolved-cluster"]["action_steps"][0].get("done") is not True
    assert plan["clusters"]["unrelated-cluster"]["action_steps"][0].get("done") is not True
    assert messages == []


def test_auto_complete_steps_keeps_temporary_skipped_refs_incomplete() -> None:
    blocked_id = "review::core::external_release_gate"
    resolved_elsewhere_id = "review::other::fixed_elsewhere"
    plan = {
        "queue_order": [blocked_id, resolved_elsewhere_id],
        "clusters": {
            "core": {
                "issue_ids": [blocked_id],
                "action_steps": [
                    {
                        "title": "Retire the external bridge",
                        "issue_refs": ["external_release_gate"],
                    }
                ],
            }
        },
    }

    skip_items(plan, [blocked_id], kind="temporary")
    purge_ids(plan, [resolved_elsewhere_id])
    plan["execution_log"] = [
        {
            "action": "resolve",
            "issue_ids": [resolved_elsewhere_id],
            "detail": {"status": "fixed"},
        }
    ]

    messages = auto_complete_steps(plan)

    step = plan["clusters"]["core"]["action_steps"][0]
    assert plan["skipped"][blocked_id]["kind"] == "temporary"
    assert step.get("done") is not True
    assert messages == []


def test_auto_complete_steps_waits_for_fixed_resolves_across_commands() -> None:
    plan = {
        "execution_log": [
            {
                "action": "resolve",
                "issue_ids": ["review::core::first"],
                "detail": {"status": "fixed"},
            },
            {
                "action": "resolve",
                "issue_ids": ["review::core::deferred"],
                "detail": {"status": "wontfix"},
            },
        ],
        "clusters": {
            "core": {
                "action_steps": [
                    {
                        "title": "Complete the two-part migration",
                        "issue_refs": ["first", "second"],
                    },
                    {
                        "title": "Do not infer completion from disposition",
                        "issue_refs": ["deferred"],
                    },
                ]
            }
        },
    }

    assert auto_complete_steps(plan) == []

    plan["execution_log"].append(
        {
            "action": "resolve",
            "issue_ids": ["review::core::second"],
            "detail": {"status": "fixed"},
        }
    )

    messages = auto_complete_steps(plan)

    steps = plan["clusters"]["core"]["action_steps"]
    assert steps[0]["done"] is True
    assert steps[1].get("done") is not True
    assert messages == [
        "  Step 1 of 'core' auto-completed: Complete the two-part migration"
    ]

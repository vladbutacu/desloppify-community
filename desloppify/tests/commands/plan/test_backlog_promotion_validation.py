import pytest

from desloppify.app.commands.plan.triage.validation.organize_policy import (
    validate_backlog_promotions_executed,
)
from desloppify.engine._plan.schema import empty_plan


@pytest.mark.parametrize(
    ("members", "queue_order", "skipped", "warns"),
    [
        (["a", "b"], ["a", "b"], {}, False),
        (["a", "b"], ["a"], {}, True),
        (["a", "b"], ["a", "b"], {"b": {"kind": "temporary"}}, True),
        ([], [], {}, True),
    ],
)
def test_organize_checks_promoted_members_of_inactive_cluster(
    members, queue_order, skipped, warns
):
    plan = empty_plan()
    plan["clusters"] = {
        "backlog": {"issue_ids": members, "execution_status": "deferred"}
    }
    plan["queue_order"] = queue_order
    plan["skipped"] = skipped
    stages = {
        "reflect": {"backlog_decisions": [{"cluster_name": "backlog", "decision": "promote"}]}
    }

    warnings = validate_backlog_promotions_executed(plan=plan, stages=stages)

    assert bool(warnings) is warns

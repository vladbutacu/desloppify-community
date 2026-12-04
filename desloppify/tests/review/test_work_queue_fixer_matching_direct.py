"""Direct tests for matching autofix hints to issue subtypes."""

from __future__ import annotations

import desloppify.app.commands.next.render as render_mod
from desloppify.engine._work_queue.helpers import primary_command_for_issue
from desloppify.engine._work_queue.plan_order import collapse_clusters
from desloppify.engine._work_queue.ranking import build_issue_items

_SUPPORTED_SMELL_FIXERS = {"dead-useeffect", "empty-if-chain"}


def test_smell_issue_only_suggests_its_matching_fixer() -> None:
    dead_effect = {
        "id": "smells::src/view.ts::dead_useeffect",
        "detector": "smells",
        "detail": {"smell_id": "dead_useeffect"},
    }
    hardcoded_url = {
        "id": "smells::src/assets.ts::hardcoded_url",
        "detector": "smells",
        "detail": {"smell_id": "hardcoded_url"},
    }

    assert primary_command_for_issue(
        dead_effect, supported_fixers=_SUPPORTED_SMELL_FIXERS
    ) == "desloppify autofix dead-useeffect --dry-run"
    assert primary_command_for_issue(
        hardcoded_url, supported_fixers=_SUPPORTED_SMELL_FIXERS
    ) == 'desloppify plan resolve "smells::src/assets.ts::hardcoded_url" --note "<what you did>" --confirm'
    assert not render_mod.fixer_matches_issue(
        {"detector": "unregistered_detector"}, "dead-useeffect"
    )


def test_readme_script_drift_has_no_react_effect_fixer(capsys):
    item_id = "smells::README.md::docs_scripts_drift"
    state = {"work_items": {item_id: {
        "id": item_id, "detector": "smells", "file": "README.md",
        "detail": {"smell_id": "docs_scripts_drift"}, "status": "open",
        "confidence": "high", "tier": 2, "lang": "typescript",
    }}, "lang_capabilities": {"typescript": {"fixers": sorted(_SUPPORTED_SMELL_FIXERS)}}}
    items = build_issue_items(state, scan_path=None, status_filter="open", scope=item_id, chronic=False)
    assert len(items) == 1
    assert items[0]["action_type"] == "manual_fix"
    assert "autofix" not in items[0]["primary_command"]
    render_mod._render_auto_fix_batch_hint(items[0], state["work_items"])
    assert "dead-useeffect" not in capsys.readouterr().out


def test_cluster_with_documentation_and_effect_uses_no_cluster_wide_fixer():
    command = "desloppify autofix dead-useeffect --dry-run"
    members = [
        {"id": "effect", "detector": "smells", "action_type": "auto_fix",
         "detail": {"smell_id": "dead_useeffect"}, "primary_command": command},
        {"id": "docs", "detector": "smells", "action_type": "manual_fix",
         "detail": {"smell_id": "docs_scripts_drift"}},
    ]
    plan = {"clusters": {"smell-cleanup": {"issue_ids": ["effect", "docs"], "action": command}}}
    cluster, = collapse_clusters(members, plan)
    assert cluster["action_type"] == "manual_fix"
    assert cluster["autofix_hint"] is None
    assert cluster["primary_command"] == "desloppify next --cluster smell-cleanup --count 10"


def test_mixed_language_cluster_requires_same_validated_fixer_for_every_member():
    command = "desloppify autofix unused-imports --dry-run"
    members = [
        {"id": "py-import", "detector": "unused", "lang": "python",
         "action_type": "auto_fix", "primary_command": command},
        {"id": "kt-import", "detector": "unused", "lang": "kotlin",
         "action_type": "manual_fix", "primary_command": 'desloppify plan resolve "kt-import" --note "<what you did>" --confirm'},
    ]
    plan = {
        "clusters": {
            "auto/unused": {
                "issue_ids": ["py-import", "kt-import"],
                "action": command,
            }
        }
    }

    cluster, = collapse_clusters(members, plan)

    assert cluster["action_type"] == "manual_fix"
    assert cluster["autofix_hint"] is None
    assert cluster["primary_command"] == "desloppify next --cluster auto/unused --count 10"


def test_queue_marks_unmatched_smell_manual_and_keeps_matching_fixer() -> None:
    issues = {
        "smells::src/assets.ts::hardcoded_url": {
            "id": "smells::src/assets.ts::hardcoded_url",
            "detector": "smells",
            "file": "src/assets.ts",
            "detail": {"smell_id": "hardcoded_url"},
            "status": "open",
            "confidence": "medium",
            "tier": 2,
            "lang": "typescript",
        },
        "smells::src/view.ts::dead_useeffect": {
            "id": "smells::src/view.ts::dead_useeffect",
            "detector": "smells",
            "file": "src/view.ts",
            "detail": {"smell_id": "dead_useeffect"},
            "status": "open",
            "confidence": "medium",
            "tier": 2,
            "lang": "typescript",
        },
    }
    items = build_issue_items(
        {
            "work_items": issues,
            "lang_capabilities": {
                "typescript": {"fixers": sorted(_SUPPORTED_SMELL_FIXERS)}
            },
        },
        scan_path=None,
        status_filter="open",
        scope=None,
        chronic=False,
    )

    by_id = {item["id"]: item for item in items}
    url_item = by_id["smells::src/assets.ts::hardcoded_url"]
    effect_item = by_id["smells::src/view.ts::dead_useeffect"]
    assert url_item["action_type"] == "manual_fix"
    assert "autofix" not in url_item["primary_command"]
    assert effect_item["action_type"] == "auto_fix"
    assert effect_item["primary_command"] == "desloppify autofix dead-useeffect --dry-run"


def test_batch_hint_counts_only_the_matched_smell_subtype(capsys) -> None:
    item = {
        "detector": "smells",
        "detail": {"smell_id": "dead_useeffect"},
        "action_type": "auto_fix",
        "primary_command": "desloppify autofix dead-useeffect --dry-run",
    }
    issues = {
        "smells::a::effect": {
            "detector": "smells",
            "detail": {"smell_id": "dead_useeffect"},
            "status": "open",
        },
        "smells::b::effect": {
            "detector": "smells",
            "detail": {"smell_id": "dead_useeffect"},
            "status": "open",
        },
        "smells::c::url": {
            "detector": "smells",
            "detail": {"smell_id": "hardcoded_url"},
            "status": "open",
        },
    }

    render_mod._render_auto_fix_batch_hint(item, issues)

    assert "Auto-fixable: 2 similar issues" in capsys.readouterr().out

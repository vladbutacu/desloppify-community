"""Plan files remain independent when commands switch language states."""

import json
from types import SimpleNamespace

import pytest

from desloppify.base.runtime_state import RuntimeContext, runtime_scope
from desloppify.engine._plan.persistence import (
    load_plan,
    plan_path_for_state,
    save_plan,
)
from desloppify.engine._plan.schema import empty_plan


def _write_state(directory, language: str, issue_id: str) -> None:
    state = {
        "work_items": {
            issue_id: {
                "id": issue_id,
                "status": "open",
                "lang": language,
            }
        }
    }
    (directory / f"state-{language}.json").write_text(json.dumps(state))


def test_existing_single_language_plan_stays_with_its_state(tmp_path):
    state_dir = tmp_path / ".desloppify"
    state_dir.mkdir()
    swift_id = "review::Sources/App.swift::swift-review"
    swift_state = state_dir / "state-swift.json"
    _write_state(state_dir, "swift", swift_id)
    legacy_plan = state_dir / "plan.json"
    plan = empty_plan()
    plan["queue_order"] = [swift_id]
    with runtime_scope(RuntimeContext(state_file=swift_state)):
        save_plan(plan, legacy_plan)

    javascript_state = state_dir / "state-javascript.json"
    _write_state(state_dir, "javascript", "review::src/app.js::js-review")

    assert plan_path_for_state(swift_state) == legacy_plan
    assert plan_path_for_state(javascript_state) == state_dir / "plan-javascript.json"


def test_legacy_plan_owner_survives_queue_drain_and_new_language(tmp_path):
    state_dir = tmp_path / ".desloppify"
    state_dir.mkdir()
    swift_id = "review::Sources/App.swift::swift-review"
    swift_state = state_dir / "state-swift.json"
    _write_state(state_dir, "swift", swift_id)
    legacy_plan = state_dir / "plan.json"
    plan = empty_plan()
    plan["queue_order"] = [swift_id]
    plan["execution_log"] = [{"issue_id": swift_id, "action": "committed"}]
    with runtime_scope(RuntimeContext(state_file=swift_state)):
        save_plan(plan, legacy_plan)

    assert plan_path_for_state(swift_state) == legacy_plan
    drained_plan = load_plan(legacy_plan)
    drained_plan["queue_order"] = []
    with runtime_scope(RuntimeContext(state_file=swift_state)):
        save_plan(drained_plan, legacy_plan)

    javascript_state = state_dir / "state-javascript.json"
    _write_state(state_dir, "javascript", "review::src/app.js::js-review")

    assert plan_path_for_state(swift_state) == legacy_plan
    assert plan_path_for_state(javascript_state) == state_dir / "plan-javascript.json"
    stored_owner_plan = load_plan(plan_path_for_state(swift_state))
    assert stored_owner_plan["plan_owner_language"] == "swift"
    assert stored_owner_plan["execution_log"] == [
        {"issue_id": swift_id, "action": "committed"}
    ]


@pytest.mark.parametrize(
    "field,value",
    [
        ("clusters", {"manual": {"name": "manual", "issue_ids": ["swift"]}}),
        ("skipped", {"swift": {"issue_id": "swift", "kind": "false_positive"}}),
        ("execution_log", [{"issue_ids": ["swift"], "action": "done"}]),
        ("commit_log", [{"issue_ids": ["swift"]}]),
    ],
)
def test_unpinned_drained_legacy_plan_uses_unique_retained_issue_evidence(
    tmp_path, field, value
):
    state_dir = tmp_path / ".desloppify"
    state_dir.mkdir()
    swift_id = "review::Sources/App.swift::swift-review"
    swift_state = state_dir / "state-swift.json"
    javascript_state = state_dir / "state-javascript.json"
    _write_state(state_dir, "swift", swift_id)
    _write_state(state_dir, "javascript", "review::src/app.js::js-review")
    legacy_plan = state_dir / "plan.json"
    plan = empty_plan()
    plan["queue_order"] = []
    if field == "clusters":
        value["manual"]["issue_ids"] = [swift_id]
    elif field == "skipped":
        plan[field] = {swift_id: {"issue_id": swift_id, "kind": "false_positive"}}
    else:
        value[0]["issue_ids"] = [swift_id]
    if field != "skipped":
        plan[field] = value
    save_plan(plan, legacy_plan)

    assert plan_path_for_state(swift_state) == legacy_plan
    assert plan_path_for_state(javascript_state) == state_dir / "plan-javascript.json"


def test_unpinned_legacy_plan_with_mixed_retained_evidence_stays_ambiguous(tmp_path):
    state_dir = tmp_path / ".desloppify"
    state_dir.mkdir()
    swift_id = "review::Sources/App.swift::swift-review"
    swift_second_id = "review::Sources/Other.swift::swift-review"
    javascript_id = "review::src/app.js::js-review"
    swift_state = state_dir / "state-swift.json"
    javascript_state = state_dir / "state-javascript.json"
    _write_state(state_dir, "swift", swift_id)
    swift_data = json.loads(swift_state.read_text())
    swift_data["work_items"][swift_second_id] = {
        "id": swift_second_id,
        "status": "open",
        "lang": "swift",
    }
    swift_state.write_text(json.dumps(swift_data))
    _write_state(state_dir, "javascript", javascript_id)
    legacy_plan = state_dir / "plan.json"
    plan = empty_plan()
    plan["queue_order"] = []
    plan["clusters"] = {
        "swift-work": {
            "name": "swift-work",
            "issue_ids": [swift_id, swift_second_id],
        }
    }
    plan["skipped"] = {
        javascript_id: {"issue_id": javascript_id, "kind": "false_positive"}
    }
    save_plan(plan, legacy_plan)

    assert plan_path_for_state(swift_state) == state_dir / "plan-swift.json"
    assert plan_path_for_state(javascript_state) == state_dir / "plan-javascript.json"


def test_unpinned_mixed_legacy_plan_does_not_invent_an_owner(tmp_path):
    state_dir = tmp_path / ".desloppify"
    state_dir.mkdir()
    swift_id = "review::Sources/App.swift::swift-review"
    javascript_id = "review::src/app.js::js-review"
    swift_state = state_dir / "state-swift.json"
    javascript_state = state_dir / "state-javascript.json"
    _write_state(state_dir, "swift", swift_id)
    _write_state(state_dir, "javascript", javascript_id)
    legacy_plan = state_dir / "plan.json"
    plan = empty_plan()
    plan["queue_order"] = [swift_id, javascript_id]
    save_plan(plan, legacy_plan)

    assert plan_path_for_state(swift_state) == state_dir / "plan-swift.json"
    assert plan_path_for_state(javascript_state) == state_dir / "plan-javascript.json"


def test_two_language_plan_roundtrip_keeps_other_language_queue(tmp_path):
    state_dir = tmp_path / ".desloppify"
    state_dir.mkdir()
    swift_id = "review::Sources/App.swift::swift-review"
    javascript_id = "review::src/app.js::js-review"
    javascript_state = state_dir / "state-javascript.json"
    _write_state(state_dir, "swift", swift_id)
    _write_state(state_dir, "javascript", javascript_id)

    legacy_plan = state_dir / "plan.json"
    swift_plan = empty_plan()
    swift_plan["queue_order"] = [swift_id]
    save_plan(swift_plan, legacy_plan)
    javascript_plan_path = plan_path_for_state(javascript_state)
    javascript_plan = empty_plan()
    javascript_plan["queue_order"] = [javascript_id]
    save_plan(javascript_plan, javascript_plan_path)

    imported_plan = load_plan(plan_path_for_state(javascript_state))
    imported_plan["queue_order"].append("subjective::design_coherence")
    save_plan(imported_plan, plan_path_for_state(javascript_state))

    assert load_plan(legacy_plan)["queue_order"] == [swift_id]
    assert load_plan(plan_path_for_state(javascript_state))["queue_order"] == [
        javascript_id,
        "subjective::design_coherence",
    ]


def test_two_language_review_imports_update_only_the_matching_plan(tmp_path, monkeypatch):
    import desloppify.app.commands.review.importing.plan_sync as plan_sync
    from desloppify.engine._plan.sync.review_import import ReviewImportSyncResult

    state_dir = tmp_path / ".desloppify"
    state_dir.mkdir()
    swift_state = state_dir / "state-swift.json"
    javascript_state = state_dir / "state-javascript.json"
    _write_state(state_dir, "swift", "review::Sources/App.swift::swift-review")
    _write_state(state_dir, "javascript", "review::src/app.js::js-review")

    swift_id = "review::swift-import::new"
    javascript_id = "review::javascript-import::new"
    swift_plan = empty_plan()
    swift_plan["queue_order"] = ["review::swift-existing"]
    javascript_plan = empty_plan()
    javascript_plan["queue_order"] = ["review::javascript-existing"]
    save_plan(swift_plan, plan_path_for_state(swift_state))
    save_plan(javascript_plan, plan_path_for_state(javascript_state))

    def apply_import(plan, state, **_kwargs):
        imported_id = state["imported_id"]
        plan["queue_order"].append(imported_id)
        return SimpleNamespace(
            import_result=ReviewImportSyncResult(
                new_ids={imported_id},
                added_to_queue=[imported_id],
                triage_injected=False,
            ),
            covered_pruned=[],
            import_scores_result=SimpleNamespace(changes=False),
            reconcile_result=plan_sync.ReconcileResult(),
                subjective_review_marked=False,
                transition_phase=None,
        )

    monkeypatch.setattr(plan_sync, "_apply_import_plan_transitions", apply_import)
    monkeypatch.setattr(plan_sync, "_append_review_import_sync_log", lambda *_a, **_k: None)
    monkeypatch.setattr(plan_sync, "_print_review_import_sync", lambda *_a, **_k: None)

    for state_path, imported_id in (
        (swift_state, swift_id),
        (javascript_state, javascript_id),
    ):
        plan_sync.sync_plan_after_import(
            state={"imported_id": imported_id},
            diff={"new": 1, "reopened": 0},
            assessment_mode="issues_only",
            request=plan_sync.PlanImportSyncRequest(state_file=state_path),
        )

    assert load_plan(plan_path_for_state(swift_state))["queue_order"] == [
        "review::swift-existing",
        swift_id,
    ]
    assert load_plan(plan_path_for_state(javascript_state))["queue_order"] == [
        "review::javascript-existing",
        javascript_id,
    ]


def test_custom_state_keeps_its_sibling_plan_path(tmp_path):
    state_path = tmp_path / "custom-state.json"

    assert plan_path_for_state(state_path) == tmp_path / "plan.json"

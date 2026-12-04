"""Explicit state selections keep queue reads and plan mutations together."""

from __future__ import annotations

import json

import pytest

from desloppify import cli
from desloppify.base.runtime_state import RuntimeContext, runtime_scope
from desloppify.engine._plan.persistence import load_plan, plan_lock, save_plan
from desloppify.engine._plan.schema import empty_plan
from desloppify.engine._state.filtering import make_issue
from desloppify.engine._state.schema import empty_state


def _write_queue(directory, label):
    directory.mkdir(parents=True, exist_ok=True)
    issue_id = f"review::src/{label}.rs::ownership"
    state = empty_state()
    state["last_scan"] = "2026-01-01T00:00:00+00:00"
    state["work_items"][issue_id] = {
        "id": issue_id,
        "status": "open",
        "detector": "review",
        "file": f"src/{label}.rs",
        "summary": f"{label} ownership defect",
        "confidence": "high",
        "tier": 3,
        "detail": {"dimension": "design_coherence"},
    }
    state_file = directory / "state-rust.json"
    state_file.write_text(json.dumps(state))
    plan = empty_plan()
    plan["queue_order"] = [issue_id]
    plan["refresh_state"]["lifecycle_phase"] = "execute"
    save_plan(plan, directory / "plan.json")
    return state_file


@pytest.mark.parametrize("command", ["next", "queue"])
def test_cli_reads_plan_beside_explicit_state(monkeypatch, tmp_path, capsys, command):
    _write_queue(tmp_path / ".desloppify", "frontend")
    selected = _write_queue(tmp_path / ".desloppify" / "rust", "backend")
    monkeypatch.chdir(tmp_path)
    args = (
        ["next", "--state", str(selected)]
        if command == "next"
        else ["plan", "--state", str(selected), "queue"]
    )
    monkeypatch.setattr("sys.argv", ["desloppify", "--lang", "rust", *args])

    cli.main()

    output = capsys.readouterr().out
    assert "backend ownership defect" in output
    assert "frontend ownership defect" not in output


def test_cli_mutates_only_selected_plan_and_restores_default(monkeypatch, tmp_path):
    root_state = _write_queue(tmp_path / ".desloppify", "frontend")
    selected = _write_queue(tmp_path / ".desloppify" / "rust", "backend")
    root_plan = root_state.with_name("plan.json")
    original = root_plan.read_bytes()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "sys.argv",
        [
            "desloppify",
            "--lang",
            "rust",
            "plan",
            "--state",
            str(selected),
            "cluster",
            "create",
            "backend-fixes",
        ],
    )

    with runtime_scope(RuntimeContext(project_root=tmp_path)):
        cli.main()
        assert load_plan()["queue_order"] == ["review::src/frontend.rs::ownership"]

    assert root_plan.read_bytes() == original
    assert "backend-fixes" in load_plan(selected.with_name("plan.json"))["clusters"]


def test_plan_resolve_exits_nonzero_for_queue_order_violation(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    directory = tmp_path / ".desloppify"
    directory.mkdir()
    state_path = directory / "state-python.json"
    plan_path = directory / "plan.json"
    state = empty_state()
    state["last_scan"] = "2026-01-01T00:00:00+00:00"
    plan = empty_plan()
    plan["refresh_state"]["lifecycle_phase"] = "execute"
    for filename in ("first.py", "second.py"):
        issue = make_issue(
            "unused", filename, "var", tier=1, confidence="high", summary="Unused variable"
        )
        state["work_items"][issue["id"]] = issue
        plan["queue_order"].append(issue["id"])
    state_path.write_text(json.dumps(state))
    save_plan(plan, plan_path)
    original_state, original_plan = state_path.read_bytes(), plan_path.read_bytes()
    monkeypatch.setattr(
        "sys.argv",
        [
            "desloppify",
            "--lang", "python",
            "plan", "--state", str(state_path), "resolve", "unused::second.py::var",
            "--note", "Removed the variable and verified that the application still works.",
            "--attest", "I have actually fixed the issue and I am not gaming the score.",
        ],
    )

    with pytest.raises(SystemExit) as exc_info:
        cli.main()

    assert exc_info.value.code == 1
    output = capsys.readouterr().out
    assert "Queue order violation" in output
    assert "The current next item is: unused::first.py::var" in output
    assert "desloppify plan reorder <pattern> top" in output
    assert state_path.read_bytes() == original_state
    assert plan_path.read_bytes() == original_plan


def test_symlinked_state_uses_plan_beside_selected_path(monkeypatch, tmp_path, capsys):
    selected = _write_queue(tmp_path / ".desloppify" / "rust", "backend")
    target = _write_queue(tmp_path / "stored-state", "unrelated")
    target.write_bytes(selected.read_bytes())
    selected.unlink()
    selected.symlink_to(target)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "sys.argv", ["desloppify", "--lang", "rust", "next", "--state", str(selected)]
    )

    cli.main()

    assert "backend ownership defect" in capsys.readouterr().out


def test_plan_skip_exits_nonzero_for_unmatched_pattern(monkeypatch, tmp_path, capsys):
    selected = _write_queue(tmp_path / ".desloppify", "backend")
    plan_path = selected.with_name("plan.json")
    original_state, original_plan = selected.read_bytes(), plan_path.read_bytes()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "sys.argv",
        [
            "desloppify", "--lang", "rust", "plan", "--state", str(selected),
            "skip", "missing-member", "--permanent",
            "--note", "Reviewed and intentionally accepted for now.",
            "--attest", "I have actually reviewed this and I am not gaming the score.",
        ],
    )

    with pytest.raises(SystemExit) as exc_info:
        cli.main()

    assert exc_info.value.code == 1
    assert "No matching issues found" in capsys.readouterr().err
    assert selected.read_bytes() == original_state
    assert plan_path.read_bytes() == original_plan


def test_cluster_update_accumulates_dependencies(monkeypatch, tmp_path):
    selected = _write_queue(tmp_path / ".desloppify", "backend")
    plan_path = selected.with_name("plan.json")
    monkeypatch.chdir(tmp_path)
    command = [
        "desloppify", "--lang", "rust", "plan", "--state", str(selected), "cluster",
    ]
    for name in ("target", "first", "second"):
        monkeypatch.setattr("sys.argv", [*command, "create", name])
        cli.main()
    for dependency in ("first", "second", "first"):
        monkeypatch.setattr(
            "sys.argv", [*command, "update", "target", "--depends-on", dependency],
        )
        cli.main()

    assert load_plan(plan_path)["clusters"]["target"]["depends_on_clusters"] == [
        "first", "second",
    ]


def test_cluster_show_prints_id_that_show_accepts(monkeypatch, tmp_path, capsys):
    selected = _write_queue(tmp_path / ".desloppify", "backend")
    plan_path = selected.with_name("plan.json")
    issue_id = "review::src/backend.rs::ownership"
    plan = load_plan(plan_path)
    plan["clusters"]["backend"] = {
        "issue_ids": [issue_id],
        "action_steps": [{"title": "Check ownership"}],
    }
    save_plan(plan, plan_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "sys.argv",
        [
            "desloppify", "--lang", "rust", "plan", "--state", str(selected),
            "cluster", "show", "backend",
        ],
    )
    cli.main()
    assert issue_id in capsys.readouterr().out

    monkeypatch.setattr(
        "sys.argv", ["desloppify", "--lang", "rust", "show", "--state", str(selected), issue_id],
    )
    cli.main()
    assert "backend ownership defect" in capsys.readouterr().out


def test_findings_only_show_omits_score_derived_guidance(monkeypatch, tmp_path, capsys):
    selected = _write_queue(tmp_path / ".desloppify", "backend")
    state = json.loads(selected.read_text())
    state["dimension_scores"] = {
        "Naming quality": {
            "score": 82.0, "strict": 80.0, "failing": 2,
            "detectors": {"subjective_assessment": {}},
        },
    }
    selected.write_text(json.dumps(state))
    monkeypatch.chdir(tmp_path)
    command = [
        "desloppify", "--lang", "rust", "show", "--state", str(selected),
        "review", "--no-budget",
    ]
    monkeypatch.setattr("sys.argv", command)
    cli.main()
    assert "Subjective quality" in capsys.readouterr().out
    monkeypatch.setattr("sys.argv", [*command, "--findings-only"])
    cli.main()
    output = capsys.readouterr().out
    assert "backend ownership defect" in output
    assert "AGENT PLAN" not in output
    assert "Subjective quality" not in output


def test_runtime_plan_override_applies_to_locks_and_explicit_paths_win(tmp_path):
    selected = tmp_path / "rust" / "plan.json"
    explicit = tmp_path / "explicit.json"
    with runtime_scope(RuntimeContext(project_root=tmp_path, plan_file=selected)):
        with plan_lock():
            save_plan(empty_plan())
        save_plan(empty_plan(), explicit)

    assert selected.exists()
    assert selected.with_suffix(".lock").exists()
    assert explicit.exists()
    assert not (tmp_path / ".desloppify" / "plan.json").exists()

"""Reflect runner rejection behavior for previously recorded reports."""

from __future__ import annotations

import argparse
from pathlib import Path
from types import SimpleNamespace

import desloppify.app.commands.plan.triage.runner.orchestrator_codex_pipeline_execution as execution_mod
from desloppify.app.commands.plan.triage.runner.orchestrator_codex_pipeline_execution import (
    DEFAULT_STAGE_HANDLERS,
    StageExecutionDependencies,
    _record_stage_report_if_needed,
)
from desloppify.app.commands.plan.triage.runner.orchestrator_codex_pipeline_context import (
    StageRunContext,
)
from desloppify.engine._plan.constants import TRIAGE_STAGE_IDS
from desloppify.engine._plan.schema import empty_plan


def test_rejected_reflect_replacement_does_not_reuse_prior_report_as_success(
    tmp_path: Path,
    monkeypatch,
) -> None:
    old_report = "Previously accepted reflect report"
    plan = empty_plan()
    plan["queue_order"] = list(TRIAGE_STAGE_IDS)
    plan["epic_triage_meta"]["triage_stages"] = {
        "observe": {"report": "Prior observe report", "confirmed_at": "earlier"},
        "reflect": {"report": old_report},
    }
    state = {"work_items": {}}
    services = SimpleNamespace(
        command_runtime=lambda _args: SimpleNamespace(state=state),
        load_plan=lambda: plan,
        collect_triage_input=lambda *_args: SimpleNamespace(
            review_issues={}, resolved_issues={}
        ),
        detect_recurring_patterns=lambda *_args: {},
        save_plan=lambda _plan: None,
        append_log_entry=lambda *_args, **_kwargs: None,
    )
    logs: list[str] = []
    context = StageRunContext(
        stage="reflect",
        stage_start=0.0,
        args=argparse.Namespace(),
        services=services,
        plan=plan,
        triage_input=None,
        prior_reports={},
        repo_root=tmp_path,
        prompts_dir=tmp_path,
        output_dir=tmp_path,
        logs_dir=tmp_path,
        cli_command="desloppify",
        timeout_seconds=1,
        dry_run=False,
        append_run_log=logs.append,
        state=state,
    )
    dependencies = StageExecutionDependencies(
        build_stage_prompt=lambda *_args, **_kwargs: "",
        run_triage_stage=lambda *_args, **_kwargs: None,
        read_stage_output=lambda _path: "Invalid replacement",
        analyze_reflect_issue_accounting=lambda *_args, **_kwargs: (set(), [], []),
        validate_reflect_issue_accounting=lambda *_args, **_kwargs: (True, set(), [], []),
    )
    monkeypatch.setattr(
        execution_mod,
        "repair_reflect_report_if_needed",
        lambda **_kwargs: ("Invalid replacement", None),
    )

    result = _record_stage_report_if_needed(
        context=context,
        stage="reflect",
        handler=DEFAULT_STAGE_HANDLERS["reflect"],
        dependencies=dependencies,
        output_file=tmp_path / "reflect.raw.txt",
        elapsed=1,
        stages_data={},
    )

    assert result.status == "failed"
    assert result.payload["error"] == "reflect_report_rejected"
    assert plan["epic_triage_meta"]["triage_stages"]["reflect"]["report"] == old_report
    assert not any(line.startswith("stage-recorded stage=reflect") for line in logs)

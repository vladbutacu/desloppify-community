"""Recover valid Codex JSON when stdout ends with a token-usage footer."""

from __future__ import annotations

import json
from pathlib import Path

from desloppify.app.commands.review.runner_process_impl.attempt_success import (
    handle_successful_attempt_core,
)
from desloppify.app.commands.review.runner_process_impl.types import (
    CodexBatchRunnerDeps,
    _ExecutionResult,
)
from desloppify.app.commands.review.runner_process_impl.io import (
    _output_file_has_json_payload,
)


def test_successful_runner_recovers_json_before_tokens_footer(tmp_path):
    output_file = tmp_path / "batch.json"
    log_file = tmp_path / "runner.log"
    payload = {
        "assessments": {"logic_clarity": 88.0},
        "dimension_notes": {"logic_clarity": {"evidence": ["sound structure"]}},
        "issues": [],
    }
    stdout = json.dumps(payload) + "\n\nTokens used: 12345\n"
    deps = CodexBatchRunnerDeps(
        timeout_seconds=30,
        subprocess_run=object(),
        timeout_error=TimeoutError,
        safe_write_text_fn=lambda path, text: Path(path).write_text(
            text, encoding="utf-8"
        ),
        output_validation_grace_seconds=0.0,
    )

    result = handle_successful_attempt_core(
        result=_ExecutionResult(code=0, stdout_text=stdout, stderr_text=""),
        output_file=output_file,
        log_file=log_file,
        deps=deps,
        log_sections=["header"],
        default_validate_fn=_output_file_has_json_payload,
        monotonic_fn=lambda: 100.0,
    )

    assert result == 0
    assert json.loads(output_file.read_text(encoding="utf-8")) == payload
    assert "recovered" in log_file.read_text(encoding="utf-8").lower()

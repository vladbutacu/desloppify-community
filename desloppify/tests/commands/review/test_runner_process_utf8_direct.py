"""Windows text-pipe encoding contracts for Codex review runners."""

from __future__ import annotations

import subprocess
from pathlib import Path

from desloppify.app.commands.review.runner_process_impl.attempts import (
    _run_via_subprocess,
    _start_runner_process,
)
from desloppify.app.commands.review.runner_process_impl.types import (
    CodexBatchRunnerDeps,
    _AttemptContext,
    _RunnerState,
)


def _context(tmp_path: Path) -> _AttemptContext:
    return _AttemptContext(
        header="runner",
        started_at_iso="now",
        started_monotonic=0.0,
        output_file=tmp_path / "out.json",
        log_file=tmp_path / "run.log",
        log_sections=[],
        safe_write_text_fn=lambda *_args: None,
    )


def test_popen_runner_uses_utf8_for_prompt_and_output_pipes(tmp_path):
    captured = {}
    process = object()

    def fake_popen(_cmd, **kwargs):
        captured.update(kwargs)
        return process

    deps = CodexBatchRunnerDeps(
        timeout_seconds=1,
        subprocess_run=subprocess.run,
        timeout_error=subprocess.TimeoutExpired,
        safe_write_text_fn=lambda *_args: None,
        subprocess_popen=fake_popen,
    )

    assert _start_runner_process(
        ["codex"], deps, _context(tmp_path), stdin_pipe=True
    ) is process
    assert captured["text"] is True
    assert captured["encoding"] == "utf-8"
    assert captured["errors"] == "replace"


def test_subprocess_runner_uses_utf8_and_preserves_non_ascii_prompt(tmp_path):
    captured = {}

    def fake_run(_cmd, **kwargs):
        captured.update(kwargs)
        return subprocess.CompletedProcess(
            ["codex"], 0, stdout="ok", stderr=""
        )

    deps = CodexBatchRunnerDeps(
        timeout_seconds=1,
        subprocess_run=fake_run,
        timeout_error=subprocess.TimeoutExpired,
        safe_write_text_fn=lambda *_args: None,
        output_validation_grace_seconds=0,
    )
    result = _run_via_subprocess(
        ["codex"],
        deps,
        _RunnerState(),
        _context(tmp_path),
        interval=10,
        stdin_text="naïve café",
    )

    assert result.stdout_text == "ok"
    assert captured["input"] == "naïve café"
    assert captured["encoding"] == "utf-8"
    assert captured["errors"] == "replace"

"""Verify guidance when Claude is requested as a batch subprocess runner."""

import pytest

from desloppify import cli


def test_review_claude_explains_manual_batch_workflow(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "sys.argv",
        ["desloppify", "--lang", "python", "review", "--run-batches", "--runner", "claude"],
    )
    with pytest.raises(SystemExit) as exc_info:
        cli.main()
    assert exc_info.value.code == 1
    error = capsys.readouterr().err
    assert "Claude batches run in your Claude Code session" in error
    assert "--run-batches --dry-run" in error
    assert "--import-run <run-dir>" in error

"""Platform-specific CLI helper tests for triage stage commands."""

from __future__ import annotations

import subprocess

import desloppify.app.commands.plan.triage.runner.orchestrator_codex_pipeline as pipeline


def test_posix_helper_pins_language_and_state_for_each_command(monkeypatch, tmp_path):
    recorded_args = tmp_path / "recorded-args.txt"
    python = tmp_path / "record-python"
    python.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$@" > {recorded_args}\n',
        encoding="utf-8",
    )
    python.chmod(0o700)
    monkeypatch.setattr(pipeline.sys, "platform", "linux")
    monkeypatch.setattr(pipeline.sys, "executable", str(python))

    state_path = tmp_path / "named state" / "state-rust.json"
    helper = pipeline._write_desloppify_cli_helper(
        tmp_path, state_path=state_path, lang_name="rust"
    )
    subprocess.run([str(helper), "plan", "cluster", "list"], check=True)

    assert recorded_args.read_text(encoding="utf-8").splitlines() == [
        "-m",
        "desloppify.cli",
        "--lang",
        "rust",
        "plan",
        "--state",
        str(state_path.resolve()),
        "cluster",
        "list",
    ]


def test_windows_helper_uses_powershell_and_forwards_pinned_options(monkeypatch, tmp_path):
    monkeypatch.setattr(pipeline.sys, "platform", "win32")
    monkeypatch.setattr(pipeline.sys, "executable", r"C:\Python\python.exe")

    helper = pipeline._write_desloppify_cli_helper(
        tmp_path,
        state_path=tmp_path / "state rust.json",
        lang_name="rust",
    )

    assert helper.suffix == ".ps1"
    script = helper.read_text(encoding="utf-8")
    assert "$CliArgs" in script
    assert "--lang" in script and "rust" in script
    assert "--state" in script and str((tmp_path / "state rust.json").resolve()) in script
    assert "-m desloppify.cli" in script
    assert pipeline._cli_helper_command(helper).startswith("pwsh -NoLogo -NoProfile -File ")

"""Native Cargo scope and partial-coverage regressions using synthetic workspaces."""

import json
import subprocess
from types import SimpleNamespace

import pytest

from desloppify.engine._state.filtering import make_issue
from desloppify.engine._state.merge import MergeScanOptions, merge_scan
from desloppify.engine._state.schema import empty_state
from desloppify.languages.rust.commands import cmd_clippy_warning
from desloppify.languages.rust.phases import tool_phase_clippy
from desloppify.languages.rust.support import build_workspace_package_index
from desloppify.languages.rust.tools import (
    CLIPPY_WARNING_CMD,
    parse_cargo_errors,
    parse_clippy_messages,
    parse_rustdoc_messages,
    run_cargo_result,
)


@pytest.fixture
def workspace(tmp_path):
    (tmp_path / "Cargo.toml").write_text('[workspace]\nmembers = ["a", "b"]\n')
    for name in ("a", "b"):
        member = tmp_path / name
        (member / "src").mkdir(parents=True)
        (member / "Cargo.toml").write_text(
            f'[package]\nname = "{name}"\nversion = "0.1.0"\n'
        )
        (member / "src/lib.rs").write_text("pub fn value() {}\n")
    return tmp_path


def diagnostic(
    filename, *, level="warning", line=1, column=None, message="example diagnostic", source=None,
):
    span = {"file_name": str(filename), "line_start": line, "is_primary": True}
    if column is not None:
        span["column_start"] = column
    if source is not None:
        span["text"] = [{"text": source}]
    return json.dumps({
        "reason": "compiler-message",
        "message": {
            "level": level,
            "message": message,
            "spans": [span],
        },
    })


@pytest.mark.parametrize("parser", [
    parse_clippy_messages, parse_cargo_errors, parse_rustdoc_messages,
])
def test_native_paths_are_workspace_based_but_scan_relative(workspace, parser):
    output = "\n".join(diagnostic(name, level="error") for name in (
        "a/src/lib.rs", "b/src/lib.rs", "external/dependency/src/lib.rs",
        workspace / "a/src/other.rs", workspace.parent / "outside.rs",
        "a/../b/src/lib.rs",
    ))
    assert [entry["file"] for entry in parser(output, workspace / "a")] == [
        "src/lib.rs", "src/other.rs",
    ]
    assert [entry["file"] for entry in parser(output, workspace / "a/src")] == [
        "lib.rs", "other.rs",
    ]


def test_inline_test_filter_uses_normalized_member_path(workspace):
    (workspace / "a/src/lib.rs").write_text(
        "pub fn value() {}\n#[cfg(test)]\nmod tests {\n fn works() {}\n}\n"
    )
    output = diagnostic("a/src/lib.rs", line=1) + "\n" + diagnostic("a/src/lib.rs", line=4)
    assert [entry["line"] for entry in parse_clippy_messages(output, workspace / "a")] == [1]


@pytest.mark.parametrize("timeout", [False, True])
def test_partial_diagnostics_survive_failed_or_timed_out_cargo(workspace, timeout):
    output = diagnostic("a/src/lib.rs") + "\n" + diagnostic("b/src/lib.rs")

    def runner(args, **kwargs):
        assert args[:2] == ["cargo", "clippy"]
        assert "--workspace" not in args
        assert "--no-deps" in args
        assert "-D" not in args
        assert args[args.index("--manifest-path") + 1] == str(workspace / "a/Cargo.toml")
        assert kwargs["cwd"] == str(workspace)
        assert kwargs["timeout"] == 120
        if timeout:
            raise subprocess.TimeoutExpired(args, 120, output=output.encode())
        return subprocess.CompletedProcess(args, 101, output, "build failed")

    result = run_cargo_result(
        CLIPPY_WARNING_CMD, workspace / "a", parse_clippy_messages, run_subprocess=runner,
    )
    assert result.status == "error"
    assert result.error_kind == ("tool_timeout" if timeout else "tool_failed")
    assert [entry["file"] for entry in result.entries] == ["src/lib.rs"]


def test_dependency_failure_is_not_empty_success(workspace):
    def runner(args, **kwargs):
        return subprocess.CompletedProcess(
            args, 101, diagnostic("b/src/lib.rs", level="error"), "",
        )

    result = run_cargo_result(
        CLIPPY_WARNING_CMD, workspace / "a", parse_clippy_messages, run_subprocess=runner,
    )
    assert result.status == "error"
    assert result.entries == []


def test_phase_and_direct_command_keep_partial_findings(workspace, monkeypatch, capsys):
    def runner(args, **kwargs):
        return subprocess.CompletedProcess(args, 101, diagnostic("a/src/lib.rs"), "")

    monkeypatch.setattr("desloppify.languages.rust.tools.subprocess.run", runner)
    lang = SimpleNamespace(detector_coverage={}, coverage_warnings=[])
    issues, potentials = tool_phase_clippy().run(workspace / "a", lang)
    assert len(issues) == 1
    assert potentials == {"clippy_warning": 1}
    assert lang.detector_coverage["clippy_warning"]["status"] == "reduced"
    cmd_clippy_warning(SimpleNamespace(path=str(workspace / "a"), json=True))
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "error"
    assert result["count"] == 1
    assert result["entries"][0]["file"] == "src/lib.rs"


def _clippy_phase_entries(workspace, monkeypatch, entries):
    def runner(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, "\n".join(entries), "")

    monkeypatch.setattr("desloppify.languages.rust.tools.subprocess.run", runner)
    lang = SimpleNamespace(detector_coverage={}, coverage_warnings=[])
    return tool_phase_clippy().run(workspace / "a", lang)


def _legacy_clippy_warning(line):
    return make_issue(
        "clippy_warning",
        "src/lib.rs",
        f"clippy_warning::{line}",
        tier=2,
        confidence="medium",
        summary="example diagnostic",
    )


def test_clippy_scan_keeps_saved_identity_and_strict_score_across_line_shifts(workspace, monkeypatch):
    state = empty_state()
    options = MergeScanOptions(lang="rust", potentials={"clippy_warning": 1})
    original = _legacy_clippy_warning(3)
    original_id = original["id"]
    merge_scan(state, [original], options)
    state["work_items"][original_id]["note"] = "Keep this finding's history"
    previous_strict = state["strict_score"]

    for line in (4, 8):
        issues, _ = _clippy_phase_entries(
            workspace, monkeypatch, [diagnostic("a/src/lib.rs", line=line, column=7)],
        )
        merge_scan(state, issues, options)

        assert list(state["work_items"]) == [original_id]
        saved = state["work_items"][original_id]
        assert saved["status"] == "open"
        assert saved["note"] == "Keep this finding's history"
        assert saved["detail"]["line"] == line
        assert saved["detail"]["column"] == 7
        assert state["strict_score"] == previous_strict


def test_clippy_phase_keeps_distinct_and_repeated_diagnostics_across_line_shifts(workspace, monkeypatch):
    def issue_ids_by_location(line_shift, column_shift):
        source = " " * column_shift + "same.unwrap(); also.unwrap();"
        first = diagnostic("a/src/lib.rs", line=3 + line_shift, column=7 + column_shift, source=source)
        entries = [
            first,
            # Cargo may report the same source warning for more than one target.
            first,
            diagnostic("a/src/lib.rs", line=3 + line_shift, column=7 + column_shift),
            diagnostic(
                "a/src/lib.rs", line=3 + line_shift, column=7 + column_shift,
                message="second diagnostic", source=source,
            ),
            diagnostic("a/src/lib.rs", line=3 + line_shift, column=15 + column_shift, source=source),
            diagnostic("a/src/lib.rs", line=6 + line_shift, column=7 + column_shift, source=source),
        ]
        if line_shift:
            entries.reverse()
        issues, potentials = _clippy_phase_entries(workspace, monkeypatch, entries)
        assert len(issues) == len({issue["id"] for issue in issues}) == 4
        assert potentials == {"clippy_warning": 6}
        return {
            (
                issue["detail"]["line"] - line_shift,
                issue["detail"]["column"] - column_shift,
                issue["summary"],
            ): issue["id"]
            for issue in issues
        }

    assert issue_ids_by_location(0, 0) == issue_ids_by_location(1, 4)


def test_clippy_does_not_reuse_ambiguous_ordinals_when_warning_count_changes(workspace, monkeypatch):
    def warning_ids(lines):
        issues, _ = _clippy_phase_entries(
            workspace,
            monkeypatch,
            [diagnostic("a/src/lib.rs", line=line, column=7) for line in lines],
        )
        return {issue["id"] for issue in issues}

    before = warning_ids((6, 9))
    after = warning_ids((4, 7, 10))
    assert before.isdisjoint(after)


def test_clippy_scan_reserves_saved_id_for_same_location_when_a_warning_is_added(workspace, monkeypatch):
    state = empty_state()
    original = _legacy_clippy_warning(6)
    original_id = original["id"]
    merge_scan(state, [original], MergeScanOptions(lang="rust", potentials={"clippy_warning": 1}))
    options = MergeScanOptions(lang="rust", potentials={"clippy_warning": 2})

    for shift in (0, 1):
        issues, _ = _clippy_phase_entries(
            workspace,
            monkeypatch,
            [
                diagnostic("a/src/lib.rs", line=5 + shift, column=7),
                diagnostic("a/src/lib.rs", line=6 + shift, column=7),
            ],
        )
        merge_scan(state, issues, options)
        assert len(state["work_items"]) == 2
        assert state["work_items"][original_id]["detail"]["line"] == 6 + shift


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "invalid"])
def test_invalid_scoped_timeout_is_reported(workspace, monkeypatch, value):
    monkeypatch.setenv("DESLOPPIFY_RUST_TOOL_TIMEOUT", value)
    result = run_cargo_result(CLIPPY_WARNING_CMD, workspace / "a", parse_clippy_messages)
    assert result.error_kind == "tool_configuration"


def test_scoped_timeout_overrides_only_rust_runner(workspace, monkeypatch):
    monkeypatch.setenv("DESLOPPIFY_RUST_TOOL_TIMEOUT", "180")

    def runner(args, **kwargs):
        assert kwargs["timeout"] == 180
        return subprocess.CompletedProcess(args, 0, "", "")

    result = run_cargo_result(
        CLIPPY_WARNING_CMD, workspace / "a", parse_clippy_messages, run_subprocess=runner,
    )
    assert result.status == "empty"


def test_package_index_prunes_build_vendor_and_nested_repository_trees(workspace):
    for name in ("target", "vendor", ".worktrees/other"):
        directory = workspace / name
        directory.mkdir(parents=True)
        (directory / "Cargo.toml").write_text('[package]\nname = "a"\n')
    (workspace / ".worktrees/other/.git").write_text("gitdir: unused\n")

    # On backlog-landing the index is built through the exclusion-aware source
    # walker (#722) plus a nested-repository post-filter, so the contract is
    # asserted on the resulting index rather than on os.walk traversal.
    packages = build_workspace_package_index(workspace)
    assert packages == {"a": workspace / "a", "b": workspace / "b"}

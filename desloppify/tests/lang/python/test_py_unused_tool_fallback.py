"""Verify Python unused diagnostics when optional lint tools are missing."""

import subprocess
from types import SimpleNamespace

from desloppify.languages.python import phases
from desloppify.languages.python.detectors import unused


def _wire_runner(monkeypatch, tmp_path, *, pyflakes):
    source = tmp_path / "example.py"
    source.write_text("import json\n")
    monkeypatch.setattr(unused.shutil, "which", lambda _name: None)
    monkeypatch.setattr(unused, "find_py_files", lambda _path: [str(source)])

    def run(command, **_kwargs):
        match command[2]:
            case "pyflakes" if pyflakes:
                return subprocess.CompletedProcess(command, 1, f"{source}:1:1: 'json' imported but unused\n", "")
            case module:
                return subprocess.CompletedProcess(command, 1, "", f"No module named {module}\n")

    monkeypatch.setattr(unused.subprocess, "run", run)


def test_missing_ruff_uses_pyflakes(monkeypatch, tmp_path):
    _wire_runner(monkeypatch, tmp_path, pyflakes=True)
    entries, checked = unused.detect_unused(tmp_path)
    assert checked == 1
    assert [entry["name"] for entry in entries] == ["json"]


def test_missing_both_tools_records_reduced_coverage(monkeypatch, tmp_path):
    _wire_runner(monkeypatch, tmp_path, pyflakes=False)
    runtime = SimpleNamespace(zone_map=None, detector_coverage={}, coverage_warnings=[])
    assert phases.phase_unused(tmp_path, runtime) == ([], {})
    assert runtime.detector_coverage["unused"]["status"] == "reduced"
    assert "Pyflakes" in runtime.coverage_warnings[0]["summary"]

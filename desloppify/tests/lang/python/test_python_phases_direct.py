"""Direct tests for Python phase module exports/constants."""

from __future__ import annotations

import warnings
from pathlib import Path

import desloppify.languages.python.phases as phases
from desloppify.base.discovery.source import set_exclusions
from desloppify.base.runtime_state import RuntimeContext, runtime_scope
from desloppify.engine.detectors.orphaned import (
    OrphanedDetectionOptions,
    detect_orphaned_files,
)
from desloppify.languages import get_lang
from desloppify.languages._framework.runtime_support.runtime import make_lang_run
from desloppify.languages.python.orphaned_config import PY_ORPHAN_EXTRA_BASENAMES


def test_python_phase_constant_shapes():
    assert isinstance(phases.PY_COMPLEXITY_SIGNALS, list)
    assert isinstance(phases.PY_GOD_RULES, list)
    assert "cli.py" in phases.PY_ENTRY_PATTERNS
    assert "__init__.py" in phases.PY_SKIP_NAMES


def test_python_phase_functions_are_callable():
    phase_funcs = [
        phases.phase_unused,
        phases.phase_structural,
        phases.phase_responsibility_cohesion,
        phases.phase_coupling,
        phases.phase_smells,
        phases.phase_mutable_state,
        phases.phase_layer_violation,
        phases.phase_dict_keys,
    ]
    for fn in phase_funcs:
        assert callable(fn)
    assert isinstance(Path("."), Path)


def test_sphinx_conf_is_excluded_from_python_orphan_findings(tmp_path, monkeypatch):
    conf = tmp_path / "docs" / "conf.py"
    conf.parent.mkdir()
    conf.write_text("\n".join(f"setting_{i} = {i}" for i in range(20)))
    unrelated = tmp_path / "docs" / "myconf.py"
    unrelated.write_text("\n".join(f"value_{i} = {i}" for i in range(20)))
    orphan = tmp_path / "dead.py"
    orphan.write_text("\n".join(f"value_{i} = {i}" for i in range(20)))
    graph = {
        str(conf): {"importer_count": 0, "importers": []},
        str(unrelated): {"importer_count": 0, "importers": []},
        str(orphan): {"importer_count": 0, "importers": []},
    }
    monkeypatch.setattr(
        "desloppify.engine.detectors.orphaned.rel",
        lambda path: str(Path(path).relative_to(tmp_path)),
    )

    entries, _ = detect_orphaned_files(
        tmp_path,
        graph,
        [".py"],
        options=OrphanedDetectionOptions(
            extra_entry_patterns=phases.PY_ENTRY_PATTERNS,
            extra_barrel_names={"__init__.py"} | PY_ORPHAN_EXTRA_BASENAMES,
        ),
    )

    assert [entry["file"] for entry in entries] == [str(unrelated), str(orphan)]


def test_python_coupling_does_not_parse_excluded_sources(tmp_path):
    (tmp_path / "main.py").write_text("value = 1\n")
    for directory in (".venv", "generated"):
        excluded = tmp_path / directory
        excluded.mkdir()
        (excluded / "bad_escape.py").write_text('value = "\\z"\n')
    with runtime_scope(RuntimeContext(project_root=tmp_path)):
        set_exclusions(["generated"])
        runtime = make_lang_run(get_lang("python"))
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", (SyntaxWarning, DeprecationWarning))
            _, potentials = phases.phase_coupling(tmp_path, runtime)
    assert not [warning for warning in caught if str(warning.filename).endswith("bad_escape.py")]
    assert potentials["orphaned"] == 1

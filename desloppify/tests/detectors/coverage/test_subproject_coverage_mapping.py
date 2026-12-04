"""Verify common subproject and header-based coverage layouts."""

import pytest

from desloppify.engine.detectors.coverage.mapping import import_based_mapping
from desloppify.engine.detectors.coverage.mapping_analysis import _build_prod_by_module


def _write(root, relative, content):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return str(path)


def test_nested_python_src_layout_has_canonical_module_alias():
    first = "backend/src/demo/logic.py"
    second = "worker/src/demo/logic.py"
    assert _build_prod_by_module({first}, project_root="/example")["demo.logic"] == first
    ambiguous = _build_prod_by_module({first, second}, project_root="/example")
    assert "demo.logic" not in ambiguous
    assert ambiguous["backend.src.demo.logic"] == first


@pytest.mark.parametrize("source_root", ["service", "backend/src"])
def test_external_python_tests_resolve_single_service_but_not_ambiguous_services(tmp_path, source_root):
    production_file = f"{source_root}/routes/math_ops.py"
    _write(tmp_path, production_file, "def add(a, b): return a + b\n")
    test = _write(tmp_path, "tests/test_behavior.py", (
        "from routes.math_ops import add\n"
        "def test_route(): assert add(1, 2) == 3\n"
    ))

    assert import_based_mapping({}, {test}, {production_file}, "python") == {production_file}
    other = "another_service/routes/math_ops.py"
    _write(tmp_path, other, "def add(a, b): return a + b\n")
    assert import_based_mapping({}, {test}, {production_file, other}, "python") == set()


@pytest.mark.parametrize("calls_symbol", [True, False])
def test_cpp_test_maps_to_implementation_only_when_using_header_symbol(tmp_path, calls_symbol, monkeypatch):
    monkeypatch.chdir(tmp_path)
    header = _write(tmp_path, "widget.h", "int widget();\n")
    implementation = _write(tmp_path, "widget.cpp", '#include "widget.h"\nint widget() { return 42; }\n')
    expression = "widget()" if calls_symbol else "other()"
    test = _write(tmp_path, "behavior_test.cpp", (
        '#include "widget.h"\n'
        f"TEST(Behavior, Result) {{ EXPECT_EQ({expression}, 42); }}\n"
    ))
    graph = {test: {"imports": {header}}, implementation: {"imports": {header}}}
    expected = {header, implementation} if calls_symbol else {header}
    assert import_based_mapping(graph, {test}, {header, implementation}, "cxx") == expected

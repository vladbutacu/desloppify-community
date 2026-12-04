"""Direct tests for DictKeyVisitor internals."""

from __future__ import annotations

import ast
from textwrap import dedent

import pytest

from desloppify.languages.python.detectors.dict_keys.visitor import DictKeyVisitor


def test_dict_key_visitor_captures_dict_literals_for_schema_drift():
    source = """
def build_payload():
    return {"a": 1, "b": 2, "c": 3}
"""
    visitor = DictKeyVisitor("sample.py")
    visitor.visit(ast.parse(source))

    assert len(visitor._dict_literals) == 1
    literal = visitor._dict_literals[0]
    assert literal["file"] == "sample.py"
    assert literal["keys"] == frozenset({"a", "b", "c"})


def test_dict_key_visitor_handles_basic_writes_and_reads_without_crashing():
    source = """
def update():
    state = {}
    state["x"] = 1
    return state.get("x")
"""
    visitor = DictKeyVisitor("sample.py")
    visitor.visit(ast.parse(source))

    assert isinstance(visitor._issues, list)
    assert isinstance(visitor._dict_literals, list)


@pytest.mark.parametrize("source", [
    """
    class Reporter:
        def collect(self):
            self.evidence = {"count": 1, "source": "fixture", "valid": True}
        def publish(self):
            return self.evidence
    """,
    """
    def select(enabled):
        record = {"mode": "default", "a": 0, "b": 0}
        if enabled:
            record["mode"] = "selected"
        else:
            record["mode"] = "secondary"
        return record
    """,
    """
    def fill(record):
        record["value"] = 2
    def create():
        record = {"id": 1}
        fill(record)
        return record["value"]
    """,
    """
    def read(raw):
        nested = raw.get("nested", {})
        if not isinstance(nested, dict):
            nested = {}
        return nested.get("provider_field")
    """,
    """
    def normalize():
        limitation_keys = {"users": "users", "groups": "groups", "segments": "segments"}
        for _name, allowed in (("limitations", limitation_keys),):
            consume_scope(allowed=allowed)
    """,
])
def test_dict_key_flow_respects_conditional_and_external_consumers(source):
    visitor = DictKeyVisitor("fixture.py")
    visitor.visit(ast.parse(dedent(source)))
    assert visitor._issues == []


def test_dict_key_flow_still_reports_typo_before_escape_and_definite_overwrite():
    visitor = DictKeyVisitor("fixture.py")
    visitor.visit(ast.parse(dedent("""
        def examine():
            record = {"mode": "default", "groups": 0, "count": 0}
            record["mode"] = "unconditional"
            previous = record["group"]
            fill(record)
            return previous, record["different"]
    """)))
    assert {(item["kind"], item["key"]) for item in visitor._issues} == {
        ("phantom_read", "group"), ("near_miss", "groups~group"), ("overwritten_key", "mode"),
    }

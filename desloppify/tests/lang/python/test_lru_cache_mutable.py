"""Direct regression coverage for mutable globals read by cached functions."""

from __future__ import annotations

import ast

from desloppify.languages.python.detectors.smells_ast._node_detectors_complexity import (
    _detect_lru_cache_mutable,
)


def test_cache_globals_only_flag_values_that_can_mutate():
    tree = ast.parse(
        """
import re
from functools import lru_cache
from types import MappingProxyType

_PATTERN = re.compile(r"[A-Z]+")
_TABLE = MappingProxyType({"admin": ("administrator",)})
_MUTABLE = {"admin": ["administrator"]}
_VIEW = MappingProxyType(_MUTABLE)

@lru_cache
def uses_pattern(value):
    return _PATTERN.sub("", value)

@lru_cache
def uses_table(value):
    return _TABLE.get(value, ())

@lru_cache
def uses_mutable(value):
    return _MUTABLE.get(value, ())

@lru_cache
def uses_proxy_alias(value):
    return _VIEW.get(value, ())
"""
    )
    cached_functions = {
        node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)
    }

    findings = {
        name: _detect_lru_cache_mutable("sample.py", node, tree)
        for name, node in cached_functions.items()
    }

    assert findings["uses_pattern"] == []
    assert findings["uses_table"] == []
    assert findings["uses_mutable"]
    assert findings["uses_proxy_alias"]

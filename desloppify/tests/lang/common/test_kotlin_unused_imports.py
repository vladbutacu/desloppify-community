"""Kotlin-specific behaviour of the tree-sitter unused import detector."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

pytest.importorskip("tree_sitter_language_pack")

from desloppify.languages._framework.treesitter.analysis.unused_imports import (  # noqa: E402
    detect_unused_imports,
)
from desloppify.languages._framework.treesitter.specs.compiled import KOTLIN_SPEC  # noqa: E402


def _unused(tmp_path: Path, source: str) -> list[str]:
    path = tmp_path / "Sample.kt"
    path.write_text(source, encoding="utf-8")
    return sorted(entry["name"] for entry in detect_unused_imports([str(path)], KOTLIN_SPEC))


def test_operator_convention_imports_count_as_used(tmp_path: Path) -> None:
    source = """package p

import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.runtime.mutableStateOf
import com.acme.contains
import com.acme.component1
import com.acme.component2
import com.acme.plus

fun f(items: Set<Int>) {
    var count by mutableStateOf(0)
    val (a, b) = Pair(1, 2)
    if (count in items) count = a + b
}
"""
    assert _unused(tmp_path, source) == []


def test_operator_imports_without_matching_syntax_are_unused(tmp_path: Path) -> None:
    source = """package p

import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue

fun f() {
    val count = 1
}
"""
    assert _unused(tmp_path, source) == ["getValue", "setValue"]


def test_set_value_needs_a_var_delegate(tmp_path: Path) -> None:
    source = """package p

import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue

fun f(state: State<Int>) {
    val count by state
}
"""
    assert _unused(tmp_path, source) == ["setValue"]


def test_backticked_alias_and_wildcard_imports(tmp_path: Path) -> None:
    source = """package p

import org.mockito.Mockito.`when`
import com.acme.LongName as Short
import com.acme.Unused as AlsoUnused
import com.acme.model.*

fun f() {
    `when`(Short.make()).thenReturn(null)
}
"""
    assert _unused(tmp_path, source) == ["AlsoUnused"]


def test_plain_unused_import_is_still_reported(tmp_path: Path) -> None:
    source = """package p

import com.acme.BuriedGem
import com.acme.Used

fun f(u: Used) = u
"""
    assert _unused(tmp_path, source) == ["BuriedGem"]


"""Regression tests for Kotlin unused import detection.

Kotlin resolves some imports by convention rather than by name, so the imported
symbol never appears in the file body. Flagging those as unused is actively
harmful: removing them breaks compilation.
"""


def _detect(tmp_path, contents: str, name: str = "Screen.kt"):
    from desloppify.languages._framework.treesitter.analysis.unused_imports import (
        detect_unused_imports,
    )
    from desloppify.languages._framework.treesitter.specs.compiled import KOTLIN_SPEC

    source = tmp_path / name
    source.write_text(textwrap.dedent(contents).lstrip())
    return detect_unused_imports([str(source)], KOTLIN_SPEC)


def _names(findings) -> set[str]:
    return {f["name"] for f in findings}

def test_delegation_imports_are_not_flagged_when_by_is_used(tmp_path):
    """`var x by remember { ... }` needs getValue/setValue even though it never names them."""
    findings = _detect(
        tmp_path,
        """
        package com.example

        import androidx.compose.runtime.Composable
        import androidx.compose.runtime.getValue
        import androidx.compose.runtime.mutableStateOf
        import androidx.compose.runtime.remember
        import androidx.compose.runtime.setValue

        @Composable
        fun Screen() {
            var expanded by remember { mutableStateOf(false) }
            if (expanded) {
                expanded = false
            }
        }
        """,
    )

    assert _names(findings) == set()


def test_delegation_imports_are_flagged_without_by(tmp_path):
    """No delegation in the file means the operator imports really are dead."""
    findings = _detect(
        tmp_path,
        """
        package com.example

        import androidx.compose.runtime.Composable
        import androidx.compose.runtime.getValue
        import androidx.compose.runtime.setValue

        @Composable
        fun Screen() {
            Text("static")
        }
        """,
    )

    assert _names(findings) == {"getValue", "setValue"}


def test_identifier_ending_in_by_does_not_mask_dead_delegation_imports(tmp_path):
    """`nearby` / `standby.set(...)` must not be mistaken for the `by` keyword."""
    findings = _detect(
        tmp_path,
        """
        package com.example

        import androidx.compose.runtime.getValue

        fun render(nearby: String) {
            println(nearby)
        }
        """,
    )

    assert _names(findings) == {"getValue"}


def test_component_imports_are_not_flagged_with_destructuring(tmp_path):
    findings = _detect(
        tmp_path,
        """
        package com.example

        import com.example.geo.component1
        import com.example.geo.component2

        fun render(point: GeoPoint) {
            val (lat, lon) = point
            println("$lat $lon")
        }
        """,
    )

    assert _names(findings) == set()


def test_genuinely_unused_import_is_still_flagged(tmp_path):
    findings = _detect(
        tmp_path,
        """
        package com.example

        import androidx.compose.foundation.background
        import androidx.compose.runtime.Composable

        @Composable
        fun Screen() {
            Text("hello")
        }
        """,
    )

    assert _names(findings) == {"background"}

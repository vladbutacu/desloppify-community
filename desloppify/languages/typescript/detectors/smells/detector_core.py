"""Shared helpers and constants for TypeScript smell detectors."""

from __future__ import annotations

import re

from desloppify.languages.typescript.syntax.scanner import scan_code

from .helpers import (
    _code_text,
    _strip_ts_comments,
    _track_brace_body,
)

_MONSTER_FUNCTION_LOC = 150
_HIGH_CYCLOMATIC_THRESHOLD = 15
_NESTED_CLOSURE_THRESHOLD = 3
_CATCH_DEFAULT_FIELD_THRESHOLD = 2
_SWITCH_CASE_MINIMUM = 2

_MAX_CATCH_BODY = 1000
_MAX_SWITCH_BODY_SCAN = 5000

_ERROR_HANDLER_BASENAMES = ("logger", "errorpresentation", "errorhandler", "errorreporting")
_PRECEDING_SKIP_PATTERNS = re.compile(
    r"componentDidCatch|import\.meta\.env\.DEV|process\.env\.NODE_ENV"
)
_HANDLED_RE = re.compile(
    r"\b(?:throw|return)\b|toast\(|normalizeAndPresentError\(|presentError\(|rethrow"
)

_FUNC_RE = re.compile(r"\bfunction(?:\s+[A-Za-z_$][\w$]*)?\s*\(")
_ARROW_RE = re.compile(r"=>\s*\{")

_TS_BRANCH_PATTERNS = (
    re.compile(r"\bif\s*\("),
    re.compile(r"\belse\s+if\s*\("),
    re.compile(r"\bcase\s+"),
    re.compile(r"\bcatch\s*\("),
    re.compile(r"\bfor\s*\("),
    re.compile(r"\bwhile\s*\("),
)

_OPERATOR_BRANCH_RE = re.compile(r"&&|\|\||\?(?!=)")

_IF_START = re.compile(r"(?:else\s+)?if\s*\(")
_SINGLE_EMPTY_IF = re.compile(r"(?:else\s+)?if\s*\([^)]*\)\s*\{\s*\}\s*$")
_SINGLE_EMPTY_ELSE_IF = re.compile(r"else\s+if\s*\([^)]*\)\s*\{\s*\}\s*$")
_SINGLE_EMPTY_ELSE = re.compile(r"(?:\}\s*)?else\s*\{\s*\}\s*$")
_MULTI_IF_OPEN = re.compile(r"(?:else\s+)?if\s*\([^)]*\)\s*\{\s*$")
_MULTI_ELSE_IF_OPEN = re.compile(r"\}\s*else\s+if\s*\([^)]*\)\s*\{\s*$")
_MULTI_ELSE_OPEN = re.compile(r"\}\s*else\s*\{\s*$")
_ELSE_CONT = re.compile(r"else\s")


def _emit(
    smell_counts: dict[str, list[dict]],
    key: str,
    ctx,
    line: int,
    content: str,
) -> None:
    """Append a smell issue."""
    smell_counts[key].append({"file": ctx.filepath, "line": line, "content": content})


def _find_function_start(line: str, next_lines: list[str]) -> str | None:
    """Return function name for declarations/assignments, else None."""
    stripped = line.strip()
    if not stripped:
        return None
    if stripped.startswith(("interface ", "type ", "enum ", "class ")):
        return None

    declaration_match = re.match(
        r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+([A-Za-z_]\w*)\s*\(",
        stripped,
    )
    if declaration_match:
        return declaration_match.group(1)

    assignment_match = re.match(
        r"^(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\b",
        stripped,
    )
    if not assignment_match:
        return None

    combined = "\n".join([stripped] + [next_line.strip() for next_line in next_lines[:2]])
    eq_pos = combined.find("=", assignment_match.end())
    if eq_pos == -1:
        return None
    after_eq = combined[eq_pos + 1 :].lstrip()
    if re.match(r"(?:async\s+)?\([^)]*\)\s*=>", after_eq):
        return assignment_match.group(1)
    if re.match(r"function\b", after_eq):
        return assignment_match.group(1)
    return None


def _find_opening_brace_line(lines: list[str], start: int, *, window: int = 5) -> int | None:
    for idx in range(start, min(start + window, len(lines))):
        if "{" in lines[idx]:
            return idx
    return None


def _find_signature_aware_brace(
    lines: list[str], start: int, *, max_scan: int = 200,
) -> tuple[int, int] | None:
    """Position (line, column) of a function's body brace, skipping signature braces.

    The first ``{`` after a declaration may belong to a multi-line parameter
    type annotation (``input: { ... }``) or a generic return type
    (``): Promise<{ ... }> {``). Those braces never contain ``await``, so
    treating them as the body produced async_no_await false positives. Skip
    braces nested in (), [], or <> and return the first brace at depth zero.
    """
    paren = bracket = angle = brace = 0
    for line_idx in range(start, min(start + max_scan, len(lines))):
        prev_ch = ""
        for col, ch, in_string in scan_code(lines[line_idx]):
            if in_string:
                prev_ch = ch
                continue
            if ch == "(":
                paren += 1
            elif ch == ")":
                paren -= 1
            elif ch == "[":
                bracket += 1
            elif ch == "]":
                bracket -= 1
            elif ch == "<" and paren == 0 and prev_ch not in ("=", "!", "<", ">"):
                # "<" as a generic opener; comparisons in signatures are rare.
                angle += 1
            elif ch == ">" and paren == 0 and prev_ch not in ("=", "!", "<", "-"):
                if angle > 0:
                    angle -= 1
            elif ch == "{":
                if paren == 0 and bracket == 0 and angle == 0 and brace == 0:
                    return line_idx, col
                brace += 1
            elif ch == "}":
                brace -= 1
            prev_ch = ch
    return None


def _extract_function_body(
    lines: list[str], start_line: int, *, max_scan: int = 2000,
) -> str | None:
    """Extract the inner body text of a function starting at start_line."""
    body_brace = _find_signature_aware_brace(lines, start_line)
    if body_brace is None:
        return None
    brace_line, brace_col = body_brace
    body_lines = [lines[brace_line][brace_col:], *lines[brace_line + 1 :]]
    end_line = _track_brace_body(body_lines, 0, max_scan=max_scan)
    if end_line is None:
        return None
    body_text = "\n".join(body_lines[: end_line + 1])
    first_brace = body_text.find("{")
    last_brace = body_text.rfind("}")
    if first_brace == -1 or last_brace == -1 or first_brace >= last_brace:
        return None
    return body_text[first_brace + 1 : last_brace]


def _count_pattern_in_body(body: str, pattern: re.Pattern[str]) -> int:
    """Count regex matches in body that are not inside string literals."""
    return len(pattern.findall(_code_text(body)))


def _compute_ts_cyclomatic_complexity(body: str) -> int:
    """Compute cyclomatic complexity for a TypeScript function body string."""
    stripped = _strip_ts_comments(body)
    stripped = _mask_regex_literals(_mask_nested_function_bodies(stripped))
    complexity = 1
    for pattern in _TS_BRANCH_PATTERNS:
        complexity += len(pattern.findall(stripped))
    complexity += len(_OPERATOR_BRANCH_RE.findall(stripped))
    return complexity


def _mask_nested_function_bodies(body: str) -> str:
    """Blank nested block-bodied functions so their branches belong to them."""
    projected = _code_text(body)
    masked = list(projected)
    nested_heads = re.compile(
        r"=>\s*\{"
        r"|\bfunction(?:\s+[A-Za-z_$][\w$]*)?\s*\([^)]*\)\s*\{"
    )
    for match in nested_heads.finditer(projected):
        opening = match.end() - 1
        depth = 0
        closing = None
        for index in range(opening, len(projected)):
            if projected[index] == "{":
                depth += 1
            elif projected[index] == "}":
                depth -= 1
                if depth == 0:
                    closing = index
                    break
        if closing is None:
            continue
        for index in range(opening, closing + 1):
            if masked[index] != "\n":
                masked[index] = " "
    return "".join(masked)


def _mask_regex_literals(text: str) -> str:
    """Blank regex literal contents before counting conditional operators."""
    projected = _code_text(text)
    masked = list(projected)
    index = 0
    while index < len(projected):
        if projected[index] != "/":
            index += 1
            continue
        previous = projected[:index].rstrip()
        previous_word = re.search(r"([A-Za-z_$][\w$]*)$", previous)
        starts_expression = (
            not previous
            or previous[-1] in "=(:,[!&|?{};"
            or previous.endswith("=>")
            or bool(previous_word and previous_word.group(1) in {"return", "case", "throw", "yield"})
        )
        if not starts_expression:
            index += 1
            continue
        cursor = index + 1
        in_class = False
        escaped = False
        while cursor < len(projected):
            char = projected[cursor]
            if char == "\n":
                break
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == "[":
                in_class = True
            elif char == "]":
                in_class = False
            elif char == "/" and not in_class:
                cursor += 1
                while cursor < len(projected) and projected[cursor].isalpha():
                    cursor += 1
                for offset in range(index, cursor):
                    if masked[offset] != "\n":
                        masked[offset] = " "
                index = cursor
                break
            cursor += 1
        else:
            index += 1
            continue
        if cursor >= len(projected) or projected[cursor - 1] != "/":
            index += 1
    return "".join(masked)


__all__ = [
    "_ARROW_RE",
    "_CATCH_DEFAULT_FIELD_THRESHOLD",
    "_ELSE_CONT",
    "_ERROR_HANDLER_BASENAMES",
    "_FUNC_RE",
    "_HANDLED_RE",
    "_HIGH_CYCLOMATIC_THRESHOLD",
    "_IF_START",
    "_MAX_CATCH_BODY",
    "_MAX_SWITCH_BODY_SCAN",
    "_MONSTER_FUNCTION_LOC",
    "_MULTI_ELSE_IF_OPEN",
    "_MULTI_ELSE_OPEN",
    "_MULTI_IF_OPEN",
    "_NESTED_CLOSURE_THRESHOLD",
    "_PRECEDING_SKIP_PATTERNS",
    "_SINGLE_EMPTY_ELSE",
    "_SINGLE_EMPTY_ELSE_IF",
    "_SINGLE_EMPTY_IF",
    "_SWITCH_CASE_MINIMUM",
    "_count_pattern_in_body",
    "_compute_ts_cyclomatic_complexity",
    "_emit",
    "_extract_function_body",
    "_find_function_start",
    "_find_opening_brace_line",
    "_mask_nested_function_bodies",
    "_mask_regex_literals",
]

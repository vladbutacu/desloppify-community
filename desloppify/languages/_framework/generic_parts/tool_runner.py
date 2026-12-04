"""External command execution helpers for generic language plugins."""

from __future__ import annotations

import logging
import os
import re
import shlex
import shutil
import subprocess  # nosec B404
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from desloppify.languages._framework.generic_parts.parsers import ToolParserError

SubprocessRun = Callable[..., subprocess.CompletedProcess[str]]
ToolParser = Callable[[str, Path], list[dict] | tuple[list[dict], dict]]

_SHELL_META_CHARS = re.compile(r"[|&;<>()$`\n]")
_BATCH_EXPANSION_CHARS = re.compile(r'[%!^"\r\n\x00]')
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ToolRunResult:
    """Structured execution result for generic-tool detector commands."""

    entries: list[dict]
    status: Literal["ok", "empty", "error"]
    meta: dict | None = None
    error_kind: str | None = None
    message: str | None = None
    returncode: int | None = None


def _shell_argv(cmd: str) -> list[str]:
    """Return a platform-appropriate shell argv for shell-meta commands."""
    if os.name == "nt":
        return ["cmd.exe", "/d", "/s", "/c", cmd]
    return ["/bin/sh", "-c", cmd]


def _is_powershell_command(argv: list[str]) -> bool:
    executable = argv[0].strip('"').replace("\\", "/").rsplit("/", 1)[-1].lower()
    return executable in {"pwsh", "pwsh.exe", "powershell", "powershell.exe"}


def _resolve_windows_executable(argv: list[str]) -> list[str] | str:
    """Resolve Windows executables and run npm batch shims through cmd.exe."""
    if not argv:
        return argv
    resolved = shutil.which(argv[0])
    if not resolved:
        return argv
    if resolved.lower().endswith((".cmd", ".bat")):
        if any(_BATCH_EXPANSION_CHARS.search(arg) for arg in (resolved, *argv[1:])):
            raise ValueError("Windows batch command contains an argument cmd.exe can reinterpret")
        arguments = subprocess.list2cmdline(argv[1:])
        command = f'"{resolved}"' + (f" {arguments}" if arguments else "")
        # Send cmd's outer quotes verbatim through CreateProcess.
        return f'cmd.exe /d /s /v:off /c "{command}"'
    return [resolved, *argv[1:]]


def resolve_command_argv(cmd: str) -> list[str] | str:
    """Return process arguments or a raw Windows batch command line."""
    try:
        argv = shlex.split(cmd, posix=os.name != "nt")
    except ValueError:
        return _shell_argv(cmd)
    if not argv:
        return _shell_argv(cmd)
    if os.name == "nt":
        argv = [arg[1:-1] if len(arg) >= 2 and arg[0] == arg[-1] == '"' else arg for arg in argv]
        if argv and _is_powershell_command(argv):
            return _resolve_windows_executable(argv)
    if _SHELL_META_CHARS.search(cmd):
        return _shell_argv(cmd)
    if os.name == "nt":
        return _resolve_windows_executable(argv)
    return argv


def _output_preview(output: str, *, limit: int = 160) -> str:
    """Return a compact one-line preview of tool output for diagnostics."""
    text = " ".join(output.split())
    if len(text) <= limit:
        return text
    return f"{text[:limit].rstrip()}..."


def run_tool_result(
    cmd: str,
    path: Path,
    parser: ToolParser,
    *,
    run_subprocess: SubprocessRun | None = None,
) -> ToolRunResult:
    """Run an external tool and parse its output with explicit failure status."""
    runner = run_subprocess or subprocess.run
    try:
        result = runner(
            resolve_command_argv(cmd),
            shell=False,
            cwd=str(path),
            capture_output=True,
            text=True,
            # Linters emit UTF-8 regardless of platform. Without an explicit
            # encoding, text mode decodes with the locale codec, which raises
            # UnicodeDecodeError on a non-ASCII byte (cp1252 on Windows) and
            # kills the reader thread mid-scan.
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except FileNotFoundError as exc:
        return ToolRunResult(
            entries=[],
            status="error",
            error_kind="tool_not_found",
            message=str(exc),
        )
    except ValueError as exc:
        return ToolRunResult(
            entries=[],
            status="error",
            error_kind="invalid_command",
            message=str(exc),
        )
    except subprocess.TimeoutExpired as exc:
        return ToolRunResult(
            entries=[],
            status="error",
            error_kind="tool_timeout",
            message=str(exc),
        )
    stdout = result.stdout or ""
    stderr = result.stderr or ""
    # Parse stdout when it has content (structured JSON tools always write
    # there).  Fall back to combined stdout+stderr only when stdout is empty,
    # so that tools which emit diagnostics to stderr don't corrupt the JSON
    # parse input while still being treated as "no output" when truly silent.
    parse_input = stdout if stdout.strip() else (stdout + stderr)
    combined = stdout + stderr
    if not combined.strip():
        if result.returncode not in (0, None):
            return ToolRunResult(
                entries=[],
                status="error",
                error_kind="tool_failed_no_output",
                message=f"tool exited with code {result.returncode} and produced no output",
                returncode=result.returncode,
            )
        return ToolRunResult(
            entries=[],
            status="empty",
            returncode=result.returncode,
        )
    try:
        parsed = parser(parse_input, path)
    except ToolParserError as exc:
        logger.debug("Parser decode error for tool output: %s", exc)
        return ToolRunResult(
            entries=[],
            status="error",
            error_kind="parser_error",
            message=str(exc),
            returncode=result.returncode,
        )
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        logger.debug("Skipping tool output due to parser exception: %s", exc)
        return ToolRunResult(
            entries=[],
            status="error",
            error_kind="parser_exception",
            message=str(exc),
            returncode=result.returncode,
        )
    meta: dict | None = None
    parsed_entries = parsed
    if isinstance(parsed, tuple):
        if (
            len(parsed) != 2
            or not isinstance(parsed[0], list)
            or not isinstance(parsed[1], dict)
        ):
            return ToolRunResult(
                entries=[],
                status="error",
                error_kind="parser_shape_error",
                message="parser returned invalid (entries, meta) tuple",
                returncode=result.returncode,
            )
        parsed_entries = parsed[0]
        meta = dict(parsed[1])

    if not isinstance(parsed_entries, list):
        return ToolRunResult(
            entries=[],
            status="error",
            error_kind="parser_shape_error",
            message="parser returned non-list output",
            returncode=result.returncode,
        )
    if not parsed_entries:
        if result.returncode not in (0, None):
            preview = _output_preview(combined)
            return ToolRunResult(
                entries=[],
                status="error",
                error_kind="tool_failed_unparsed_output",
                message=(
                    f"tool exited with code {result.returncode} and produced no parseable entries"
                    + (f": {preview}" if preview else "")
                ),
                returncode=result.returncode,
            )
        return ToolRunResult(
            entries=[],
            status="empty",
            meta=meta,
            returncode=result.returncode,
        )
    return ToolRunResult(
        entries=parsed_entries,
        status="ok",
        meta=meta,
        returncode=result.returncode,
    )


__all__ = [
    "SubprocessRun",
    "ToolRunResult",
    "resolve_command_argv",
    "run_tool_result",
]

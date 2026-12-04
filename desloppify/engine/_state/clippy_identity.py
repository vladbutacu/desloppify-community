"""Preserve persisted Clippy IDs while adopting location-independent keys."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from typing import Any


def _diagnostic_key(issue: Mapping[str, Any]) -> str | None:
    if issue.get("detector") != "clippy_warning":
        return None
    detail = issue.get("detail")
    key = detail.get("diagnostic_key") if isinstance(detail, Mapping) else None
    return key if isinstance(key, str) and key else None


def _retired_legacy_issue(issue: Mapping[str, Any]) -> bool:
    evidence = issue.get("resolution_attestation")
    return issue.get("status") == "auto_resolved" or (
        isinstance(evidence, Mapping) and bool(evidence.get("scan_verified"))
    )


def reuse_legacy_clippy_ids(existing: dict, current_issues: list[dict]) -> None:
    """Keep live legacy IDs so plan references and explicit suppressions still apply."""
    incoming = [issue for issue in current_issues if _diagnostic_key(issue)]
    if not incoming:
        return

    reported_ids = {issue["id"] for issue in current_issues}
    aliases: dict[tuple[str, str], list[str]] = defaultdict(list)
    legacy: dict[tuple[str, str], list[tuple[int, str]]] = defaultdict(list)
    for issue_id, issue in existing.items():
        if issue.get("detector") != "clippy_warning" or issue_id in reported_ids:
            continue
        file = issue["file"]
        prefix = f"clippy_warning::{file}::clippy_warning::"
        line = issue_id.removeprefix(prefix)
        if not issue_id.startswith(prefix) or not line.isdecimal():
            continue
        key = _diagnostic_key(issue)
        if key:
            aliases[(file, key)].append(issue_id)
        elif not _retired_legacy_issue(issue):
            legacy[(file, issue["summary"])].append((int(line), issue_id))

    unmatched: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for issue in incoming:
        if issue["id"] in existing:
            continue
        known_ids = aliases.get((issue["file"], issue["detail"]["diagnostic_key"]), [])
        if len(known_ids) == 1:
            issue["id"] = known_ids[0]
        elif not known_ids:
            unmatched[(issue["file"], issue["summary"])].append(issue)

    for group, issues in unmatched.items():
        saved = legacy.get(group, [])
        if len(saved) == len(issues) == 1:
            issues[0]["id"] = saved[0][1]
            continue
        # A legacy row has no source evidence. When warnings repeat, only a
        # unique warning at its recorded line can claim that row.
        by_line: dict[int, list[dict]] = defaultdict(list)
        for issue in issues:
            by_line[issue["detail"]["line"]].append(issue)
        for line, issue_id in saved:
            located = by_line.get(line, [])
            if len(located) == 1:
                located[0]["id"] = issue_id

"""Plan persistence — load/save with atomic writes."""

from __future__ import annotations

import json
import logging
import os
import shutil
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from desloppify.base.discovery.file_paths import safe_write_text
from desloppify.base.exception_sets import PLAN_LOAD_EXCEPTIONS
from desloppify.base.output.fallbacks import log_best_effort_failure
from desloppify.base.runtime_state import current_runtime_context
from desloppify.engine._plan.refresh_lifecycle import migrate_legacy_phase
from desloppify.engine._plan.schema import (
    PLAN_VERSION,
    PlanModel,
    empty_plan,
    ensure_plan_defaults,
    validate_plan,
)
from desloppify.engine._state.schema import (
    get_state_dir,
    json_default,
    utc_now,
)

logger = logging.getLogger(__name__)

_PLAN_FILE_SENTINEL = object()
PLAN_FILE = _PLAN_FILE_SENTINEL
_INITIAL_PLAN_FILE = _PLAN_FILE_SENTINEL


@dataclass(frozen=True)
class PlanLoadStatus:
    """Resolved plan load result with degraded-mode signaling."""

    plan: PlanModel | None
    degraded: bool
    error_kind: str | None = None
    recovery: str | None = None


def get_plan_file() -> Path:
    """Return the default plan file for the current runtime context."""
    return current_runtime_context().plan_file or get_state_dir() / "plan.json"


def _default_plan_file() -> Path:
    """Resolve the effective default plan path.

    If tests monkeypatch ``PLAN_FILE`` in this module, use the patched value.
    """
    if PLAN_FILE != _INITIAL_PLAN_FILE:
        return Path(PLAN_FILE)
    return get_plan_file()


@contextmanager
def plan_lock(path: Path | None = None) -> Iterator[None]:
    """Acquire exclusive lock on plan file for read-modify-write safety."""
    plan_path = path or _default_plan_file()
    lock_path = plan_path.with_suffix(".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_CREAT | os.O_WRONLY)
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _load_validated_plan(plan_path: Path) -> PlanModel:
    """Load, normalize, and validate one plan payload from disk."""
    data = json.loads(plan_path.read_text())
    if not isinstance(data, dict):
        raise ValueError("Plan file root must be a JSON object.")

    version = data.get("version", 1)
    if version > PLAN_VERSION:
        logger.warning("Plan file version %d > supported %d.", version, PLAN_VERSION)
        print(
            f"  Warning: Plan file version {version} is newer than supported "
            f"({PLAN_VERSION}). Some features may not work correctly.",
            file=sys.stderr,
        )

    ensure_plan_defaults(data)
    migrate_legacy_phase(data)
    validate_plan(data)
    return cast(PlanModel, data)


def resolve_plan_load_status(path: Path | None = None) -> PlanLoadStatus:
    """Load a plan with explicit degraded-mode metadata."""
    plan_path = path or _default_plan_file()
    if not plan_path.exists():
        return PlanLoadStatus(plan=None, degraded=False, error_kind=None, recovery=None)
    try:
        return PlanLoadStatus(
            plan=_load_validated_plan(plan_path),
            degraded=False,
            error_kind=None,
            recovery=None,
        )
    except PLAN_LOAD_EXCEPTIONS as exc:
        backup = plan_path.with_suffix(".json.bak")
        if backup.exists():
            try:
                plan = _load_validated_plan(backup)
                logger.warning(
                    "Plan file load degraded for %s (%s); recovered from backup %s.",
                    plan_path,
                    exc,
                    backup,
                )
                print(
                    f"  Warning: Plan file load degraded ({exc}); recovered from backup.",
                    file=sys.stderr,
                )
                return PlanLoadStatus(
                    plan=plan,
                    degraded=True,
                    error_kind=exc.__class__.__name__,
                    recovery="backup",
                )
            except PLAN_LOAD_EXCEPTIONS as backup_exc:
                logger.warning(
                    "Plan file and backup both failed for %s: %s / %s",
                    plan_path,
                    exc,
                    backup_exc,
                )

        logger.warning("Plan file load degraded for %s (%s); starting fresh.", plan_path, exc)
        print(f"  Warning: Plan file load degraded ({exc}); starting fresh.", file=sys.stderr)
        return PlanLoadStatus(
            plan=empty_plan(),
            degraded=True,
            error_kind=exc.__class__.__name__,
            recovery="fresh_start",
        )


def load_plan(path: Path | None = None) -> PlanModel:
    """Load plan from disk, or return empty plan on missing/corruption."""
    status = resolve_plan_load_status(path)
    return status.plan or empty_plan()


def save_plan(plan: PlanModel | dict, path: Path | None = None) -> None:
    """Validate and save plan to disk atomically."""
    ensure_plan_defaults(plan)
    plan["updated"] = utc_now()
    plan_path = path or _default_plan_file()
    runtime_state = current_runtime_context().state_file
    owner_language = (
        _language_from_state_path(runtime_state)
        if runtime_state is not None and runtime_state.parent == plan_path.parent
        else None
    )
    if plan_path.name == "plan.json" and owner_language is not None:
        plan.setdefault("plan_owner_language", owner_language)
    validate_plan(plan)
    plan_path.parent.mkdir(parents=True, exist_ok=True)

    content = json.dumps(plan, indent=2, default=json_default) + "\n"

    if plan_path.exists():
        backup = plan_path.with_suffix(".json.bak")
        try:
            shutil.copy2(str(plan_path), str(backup))
        except OSError as backup_ex:
            log_best_effort_failure(logger, "create plan backup", backup_ex)

    try:
        safe_write_text(plan_path, content)
    except OSError as ex:
        print(f"  Warning: Could not save plan: {ex}", file=sys.stderr)
        raise


def plan_path_for_state(state_path: Path) -> Path:
    """Resolve the plan paired with a state, retaining a uniquely owned legacy plan."""
    language = _language_from_state_path(state_path)
    if language is None:
        return state_path.parent / "plan.json"

    language_plan = state_path.parent / f"plan-{language}.json"
    if language_plan.exists():
        return language_plan

    legacy_plan = state_path.parent / "plan.json"
    if not legacy_plan.exists():
        return language_plan

    state_files = sorted(state_path.parent.glob("state-*.json"))
    owner = _legacy_plan_language(legacy_plan, state_files)
    if owner is not None:
        return legacy_plan if owner == language else language_plan
    if not state_files:
        return legacy_plan

    if len(state_files) == 1:
        owner = _language_from_state_path(state_files[0])
        return legacy_plan if owner == language else language_plan
    return language_plan


def _language_from_state_path(state_path: Path) -> str | None:
    name = state_path.name
    if not name.startswith("state-") or state_path.suffix != ".json":
        return None
    language = state_path.stem.removeprefix("state-")
    return language or None


def _legacy_plan_language(plan_path: Path, state_files: list[Path]) -> str | None:
    """Infer a legacy plan's language only from uniquely attributable issue IDs."""
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(plan, dict):
        return None
    pinned_owner = plan.get("plan_owner_language")
    if isinstance(pinned_owner, str) and pinned_owner:
        return pinned_owner
    evidence_ids = _legacy_plan_issue_ids(plan)
    if not evidence_ids:
        return None

    owners: set[str] = set()
    for state_file in state_files:
        language = _language_from_state_path(state_file)
        if language is None:
            continue
        try:
            state = json.loads(state_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if not isinstance(state, dict):
            continue
        items = state.get("work_items") or state.get("issues")
        if not isinstance(items, dict):
            continue
        if evidence_ids.intersection(items):
            owners.add(language)

    return next(iter(owners)) if len(owners) == 1 else None


def _legacy_plan_issue_ids(plan: dict) -> set[str]:
    """Collect issue IDs retained in queue, clustering, skip, and execution data."""
    issue_ids: set[str] = set()

    def add_values(value: object) -> None:
        if isinstance(value, str) and value:
            issue_ids.add(value)
        elif isinstance(value, list):
            issue_ids.update(item for item in value if isinstance(item, str) and item)

    add_values(plan.get("queue_order"))
    add_values(plan.get("uncommitted_issues"))

    clusters = plan.get("clusters")
    if isinstance(clusters, dict):
        for cluster in clusters.values():
            if isinstance(cluster, dict):
                add_values(cluster.get("issue_ids"))

    skipped = plan.get("skipped")
    if isinstance(skipped, dict):
        add_values(list(skipped))
        for entry in skipped.values():
            if isinstance(entry, dict):
                add_values(entry.get("issue_id"))

    for key in ("execution_log", "commit_log"):
        records = plan.get(key)
        if isinstance(records, list):
            for record in records:
                if isinstance(record, dict):
                    add_values(record.get("issue_id"))
                    add_values(record.get("issue_ids"))

    return issue_ids


def has_living_plan(path: Path | None = None) -> bool:
    """Return True if a plan.json exists and has user intent."""
    plan_path = path or _default_plan_file()
    if not plan_path.exists():
        return False
    plan = load_plan(plan_path)
    return bool(
        plan.get("queue_order")
        or plan.get("overrides")
        or plan.get("clusters")
    )


__all__ = [
    "PLAN_FILE",
    "PlanLoadStatus",
    "get_plan_file",
    "has_living_plan",
    "load_plan",
    "plan_lock",
    "plan_path_for_state",
    "resolve_plan_load_status",
    "save_plan",
]

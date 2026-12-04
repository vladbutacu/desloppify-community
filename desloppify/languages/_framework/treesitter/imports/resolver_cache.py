"""Cache primitives for tree-sitter import resolution."""

from __future__ import annotations

import logging
import os
from functools import lru_cache

from desloppify.base.output.fallbacks import log_best_effort_failure


def reset_import_cache() -> None:
    """Reset cached resolver state used by import helpers."""
    read_go_module_path.cache_clear()
    read_jvm_module_source_roots.cache_clear()


@lru_cache(maxsize=512)
def read_go_module_path(go_mod_path: str) -> str:
    """Read module path from go.mod with memoization by absolute path."""
    logger = logging.getLogger(__name__)
    module_path = ""
    try:
        with open(go_mod_path) as f:
            for line in f:
                line = line.strip()
                if line.startswith("module "):
                    module_path = line.split(None, 1)[1].strip()
                    break
    except OSError as exc:
        log_best_effort_failure(logger, f"read go.mod at {go_mod_path}", exc)
    return module_path


@lru_cache(maxsize=64)
def read_jvm_module_source_roots(scan_path: str) -> tuple[str, ...]:
    """Find both Java and Kotlin source roots beneath Maven/Gradle modules."""
    build_files = {"pom.xml", "build.gradle", "build.gradle.kts"}
    source_dirs = (
        "src/main/java",
        "src/main/kotlin",
        "src/test/java",
        "src/test/kotlin",
    )
    pruned_dirs = {".git", ".gradle", "build", "target", "node_modules"}
    roots: list[str] = []
    for module_dir, dirs, files in os.walk(scan_path):
        dirs[:] = [name for name in dirs if name not in pruned_dirs]
        if build_files.intersection(files):
            roots.extend(
                os.path.join(module_dir, source_dir) for source_dir in source_dirs
            )
    return tuple(dict.fromkeys(os.path.normpath(root) for root in roots))


__all__ = ["read_go_module_path", "read_jvm_module_source_roots", "reset_import_cache"]

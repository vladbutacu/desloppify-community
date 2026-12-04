"""Rust dependency graph builder."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from desloppify.engine.detectors.graph import finalize_graph
from desloppify.languages.rust.cargo_targets import CargoTargetRoots, cargo_target_roots
from desloppify.languages.rust.support import (
    build_production_file_index,
    build_workspace_package_index,
    describe_rust_file,
    find_rust_files,
    iter_mod_targets,
    iter_use_specs,
    read_text_or_none,
    resolve_mod_declaration,
    resolve_use_spec,
)


def build_dep_graph(
    path: Path,
    roslyn_cmd: str | None = None,
    *,
    include_mod_declarations: bool = True,
) -> dict[str, dict[str, Any]]:
    """Build a Rust dependency graph from `mod` and `use` declarations."""
    del roslyn_cmd
    files = find_rust_files(path)
    graph = {filepath: {"imports": set(), "importers": set()} for filepath in files}
    if not graph:
        return {}

    file_set = set(graph.keys())
    production_index = build_production_file_index(file_set)
    package_index = build_workspace_package_index(path)
    targets_by_package: dict[Path, CargoTargetRoots] = {}
    for filepath in files:
        context = describe_rust_file(filepath)
        if context.manifest_dir not in targets_by_package:
            targets_by_package[context.manifest_dir] = cargo_target_roots(context.manifest_dir)
        targets = targets_by_package[context.manifest_dir]
        is_target_root = context.source_file == targets.library or context.source_file in targets.other
        if is_target_root:
            graph[filepath]["is_entry_point"] = True
        content = read_text_or_none(filepath)
        if content is None:
            continue

        if include_mod_declarations:
            for module_name, declared_path in iter_mod_targets(content):
                resolved = resolve_mod_declaration(
                    module_name,
                    filepath,
                    file_set,
                    declared_path=declared_path,
                    production_index=production_index,
                    crate_root=is_target_root,
                )
                if resolved and resolved != filepath:
                    graph[filepath]["imports"].add(resolved)
                    graph[resolved]["importers"].add(filepath)

        for spec in iter_use_specs(content):
            resolved = resolve_use_spec(
                spec,
                filepath,
                file_set,
                package_index,
                allow_crate_root_fallback=False,
                production_index=production_index,
            )
            if resolved and resolved != filepath:
                graph[filepath]["imports"].add(resolved)
                graph[resolved]["importers"].add(filepath)

    return finalize_graph(graph)


__all__ = ["build_dep_graph"]

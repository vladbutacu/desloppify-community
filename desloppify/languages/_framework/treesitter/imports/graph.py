"""Shared import graph construction utilities for tree-sitter backends."""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from desloppify.base.discovery.file_paths import resolve_path
from desloppify.base.discovery.source import find_source_files
from desloppify.base.search.grep import grep_files

from ..analysis.extractors import _get_parser, _make_query, _run_query, _unwrap_node
from .cache import get_or_parse_tree
from .php_references import (
    PhpClassSymbols,
    add_php_class_reference_edges,
    collect_php_class_symbols,
)

if TYPE_CHECKING:
    from desloppify.languages._framework.treesitter import TreeSitterLangSpec


_FRAMEWORK_IMPORT_RE = re.compile(
    r"""(?:from\s+|import\s+)(?:type\s+)?['"]([^'"]+)['"]"""
)
"""Import-specifier extractor for framework files (.astro/.svelte/.vue).

These files mix JS/TS imports with framework-specific syntax that the host
language's tree-sitter grammar can't parse cleanly, so we fall back to a
regex over the raw source. Matches both ``import x from 'y'`` and
``import 'y'`` (with optional ``type`` qualifier)."""


_INLINE_COMMENT_RE = re.compile(r"//[^\n]*|/\*.*?\*/|<!--.*?-->")


def _strip_inline_comments(line: str) -> str:
    """Remove single-line JS/HTML comment regions from a source line.

    Applied before regex import extraction so commented-out imports
    (``// import './foo'``, ``/* import 'x' */``, ``<!-- import 'y' -->``)
    don't produce false-positive importer edges and mask genuine orphans.
    Multi-line block comments aren't detected — grep_files yields one row
    per matched line, so mid-block context isn't reconstructable here.
    """
    return _INLINE_COMMENT_RE.sub("", line)


def ts_build_dep_graph(
    path: Path,
    spec: TreeSitterLangSpec,
    file_list: list[str],
    *,
    framework_extensions: tuple[str, ...] | None = None,
    framework_file_finder: Callable[[Path], list[str]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Build a dependency graph from imports and native PHP class references.

    Returns the same shape as Python/TS dep graphs:
    {file: {"imports": set[str], "importers": set[str], "import_count": int, "importer_count": int}}

    When ``framework_extensions`` is provided (e.g. ``(".astro", ".svelte",
    ".vue")``), files under ``path`` with those extensions are also scanned
    via a regex-based import extractor, and their imports are recorded as
    importer edges on matching entries in ``file_list``. The framework files
    themselves are intentionally not added as graph nodes — they don't belong
    to the host language's extension set, so we never want them to surface in
    orphan or coupling reports.

    When ``framework_file_finder`` is provided, it's used to enumerate
    framework files (so callers can supply an exclude-aware finder built via
    ``make_file_finder``). When omitted, a plain ``find_source_files`` scan
    is used — convenient for unit tests but doesn't honor user-configured
    exclusions; production callers should pass a finder.
    """
    if not spec.import_query or not spec.resolve_import:
        return {}

    if spec.grammar == "java":
        from .resolver_cache import read_jvm_module_source_roots

        read_jvm_module_source_roots.cache_clear()

    parser, language = _get_parser(spec.grammar)
    if spec.grammar == "kotlin":
        from .kotlin import build_kotlin_graph

        return build_kotlin_graph(file_list, parser)

    query = _make_query(language, spec.import_query)

    scan_path = str(path.resolve())
    # Absolutize input paths so the graph keys, tree-sitter file reads, and
    # import-resolver outputs all use the same coordinate system. Callers may
    # pass either absolute paths (explicit unit-test lists) or paths relative
    # to PROJECT_ROOT (production `find_source_files` output) — both worked
    # historically only when CWD happened to equal PROJECT_ROOT, which masked
    # missing edges in environments where CWD is anywhere else.
    absolute_file_list = [resolve_path(f) for f in file_list]
    file_set = set(absolute_file_list)
    resolve_import = spec.resolve_import
    if spec.grammar == "java":
        from .resolvers_backend import resolve_java_import

        if resolve_import is resolve_java_import:
            resolve_import = partial(resolve_import, allowed_files=file_set)
    graph: dict[str, dict[str, Any]] = {}
    php_symbols: dict[str, PhpClassSymbols] = {}

    # Initialize all files in the graph.
    for f in absolute_file_list:
        graph[f] = {"imports": set(), "importers": set()}

    for filepath in absolute_file_list:
        cached = get_or_parse_tree(filepath, parser, spec.grammar)
        if cached is None:
            continue
        _source, tree = cached
        if spec.grammar == "php":
            php_symbols[filepath] = collect_php_class_symbols(tree.root_node)
            # PHP names require namespace/alias binding, not basename guesses.
            continue
        matches = _run_query(query, tree.root_node)

        for _pattern_idx, captures in matches:
            path_node = _unwrap_node(captures.get("path"))
            if not path_node:
                continue

            raw_text = path_node.text
            import_text = (
                raw_text.decode("utf-8", errors="replace")
                if isinstance(raw_text, bytes)
                else str(raw_text)
            )

            # Strip surrounding quotes if present.
            import_text = import_text.strip("\"'`")

            # Prepend group-use prefix when present (PHP ``use A\B\{C, D}``).
            prefix_node = _unwrap_node(captures.get("prefix"))
            if prefix_node is not None:
                prefix_raw = prefix_node.text
                prefix_text = (
                    prefix_raw.decode("utf-8", errors="replace")
                    if isinstance(prefix_raw, bytes)
                    else str(prefix_raw)
                ).strip("\"'`")
                import_text = f"{prefix_text}\\{import_text}"

            resolved = resolve_import(import_text, filepath, scan_path)
            if resolved is None:
                continue

            # Normalize to absolute path.
            if not os.path.isabs(resolved):
                resolved = os.path.normpath(os.path.join(scan_path, resolved))

            # Only track edges within the scanned file set. All paths in
            # file_set are absolute (absolutized at function entry) and
            # `resolved` is absolutized above.
            resolved_key = str(Path(resolved).resolve())
            if resolved_key not in file_set:
                continue
            # A file that resolves to itself is not its own importer.
            if resolved_key == filepath:
                continue

            graph[filepath]["imports"].add(resolved_key)
            graph[resolved_key]["importers"].add(filepath)

    if php_symbols:
        add_php_class_reference_edges(graph, php_symbols)

    if framework_extensions:
        _add_framework_importers(
            graph=graph,
            file_set=file_set,
            framework_extensions=framework_extensions,
            framework_file_finder=framework_file_finder,
            spec=spec,
            scan_path=scan_path,
            path=path,
        )

    # Finalize: add counts.
    for data in graph.values():
        data["import_count"] = len(data["imports"])
        data["importer_count"] = len(data["importers"])

    # Relabel back into the caller's coordinate system. Discovery supplies
    # the keys and downstream reports (orphan/coupling) join on them, so the
    # graph must be keyed exactly by the file_list entries even though all
    # internal work above ran on absolute paths.
    key_map = dict(zip(absolute_file_list, file_list))
    if any(key != original for key, original in key_map.items()):
        def relabel(key: str) -> str:
            return key_map.get(key, key)

        graph = {
            relabel(node): {
                "imports": {relabel(dep) for dep in data["imports"]},
                "importers": {relabel(src) for src in data["importers"]},
                "import_count": data["import_count"],
                "importer_count": data["importer_count"],
            }
            for node, data in graph.items()
        }

    return graph


def _add_framework_importers(
    *,
    graph: dict[str, dict[str, Any]],
    file_set: set[str],
    framework_extensions: tuple[str, ...],
    framework_file_finder: Callable[[Path], list[str]] | None,
    spec: TreeSitterLangSpec,
    scan_path: str,
    path: Path,
) -> None:
    """Add framework files (.astro/.svelte/.vue) as importer edges on graph nodes.

    Framework files carry their imports in fenced or top-level sections that
    the host language's tree-sitter grammar can't parse cleanly. We extract
    import specifiers with a regex and resolve them via the spec's own
    ``resolve_import`` so framework-file imports behave exactly like
    host-language imports — only edges into ``file_set`` are kept, and the
    framework files themselves are not added as graph nodes.
    """
    if framework_file_finder is not None:
        fw_files = framework_file_finder(path)
    else:
        fw_files = find_source_files(path, list(framework_extensions))
    if not fw_files:
        return

    # grep_files yields one row per matched line, so resolving each filepath
    # to absolute inside the loop would re-do the work N times per file.
    # Build the abs-path map once up front.
    fw_abs = {f: resolve_path(f) for f in fw_files}

    for filepath, _lineno, line in grep_files(
        r"""(?:\bfrom\s+['"]|\bimport\s+['"])""", fw_files
    ):
        importer_abs = fw_abs[filepath]
        cleaned_line = _strip_inline_comments(line)
        for match in _FRAMEWORK_IMPORT_RE.finditer(cleaned_line):
            import_text = match.group(1)
            resolved = spec.resolve_import(import_text, importer_abs, scan_path)
            if resolved is None:
                continue
            if not os.path.isabs(resolved):
                resolved = os.path.normpath(os.path.join(scan_path, resolved))
            if resolved not in file_set:
                continue
            # Keep the importer id in the finder's frame so it relabels
            # consistently with the graph keys; only resolution needs the
            # absolute path.
            graph[resolved]["importers"].add(filepath)


def make_ts_dep_builder(
    spec: TreeSitterLangSpec,
    file_finder: Callable[[Path], list[str]],
    *,
    framework_extensions: tuple[str, ...] | None = None,
    framework_file_finder: Callable[[Path], list[str]] | None = None,
) -> Callable[[Path], dict[str, dict[str, Any]]]:
    """Create a dep graph builder bound to a TreeSitterLangSpec + file finder.

    Returns a callable with signature (path: Path) -> dict,
    matching the contract expected by LangConfig.build_dep_graph.

    When ``framework_extensions`` is provided, framework files under the
    scanned path also contribute importer edges (see ``ts_build_dep_graph``).
    ``framework_file_finder`` lets callers thread the same exclude set used
    for the host language; when omitted, the framework scan honors only
    default exclusions.
    """

    def build(path: Path) -> dict[str, dict[str, Any]]:
        file_list = file_finder(path)
        return ts_build_dep_graph(
            path,
            spec,
            file_list,
            framework_extensions=framework_extensions,
            framework_file_finder=framework_file_finder,
        )

    return build


__all__ = ["make_ts_dep_builder", "ts_build_dep_graph"]

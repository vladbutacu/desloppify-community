"""Implicit mixin self-contract coupling detector."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

from desloppify.base.discovery.source import find_py_files
from desloppify.base.discovery.paths import get_project_root
from desloppify.languages.python.detectors.deps_resolution import resolve_python_import
from desloppify.languages.python.extractors_shared import is_type_checking_guard

_IGNORED_SELF_ATTRS = {"logger"}


def _base_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        return _base_name(node.value)
    return ""


def _is_mixin_candidate(filepath: str, class_name: str) -> bool:
    if class_name.endswith("Mixin"):
        return True
    normalized = filepath.replace("\\", "/")
    return "/phases/" in normalized


def _class_declared_contract_attrs(node: ast.ClassDef) -> set[str]:
    declared: set[str] = set()
    for stmt in node.body:
        statements = stmt.body if isinstance(stmt, ast.If) and is_type_checking_guard(stmt) else [stmt]
        for declaration in statements:
            if isinstance(declaration, ast.AnnAssign) and isinstance(declaration.target, ast.Name):
                declared.add(declaration.target.id)
            elif isinstance(declaration, (ast.FunctionDef, ast.AsyncFunctionDef)):
                declared.add(declaration.name)
    return declared


def _class_has_explicit_protocol(node: ast.ClassDef) -> bool:
    return any(_base_name(base).endswith("Protocol") for base in node.bases)


def _collect_self_attrs(node: ast.ClassDef) -> tuple[set[str], set[str]]:
    reads: set[str] = set()
    writes: set[str] = set()
    for stmt in node.body:
        if not isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for child in ast.walk(stmt):
            if isinstance(child, ast.Attribute):
                if isinstance(child.value, ast.Name) and child.value.id == "self":
                    if isinstance(child.ctx, ast.Load):
                        reads.add(child.attr)
                    elif isinstance(child.ctx, ast.Store | ast.Del):
                        writes.add(child.attr)
            elif isinstance(child, ast.Call):
                # setattr(self, "name", value) defines contract attributes too.
                if (
                    isinstance(child.func, ast.Name)
                    and child.func.id == "setattr"
                    and len(child.args) >= 2
                    and isinstance(child.args[0], ast.Name)
                    and child.args[0].id == "self"
                    and isinstance(child.args[1], ast.Constant)
                    and isinstance(child.args[1].value, str)
                ):
                    writes.add(child.args[1].value)
    return reads, writes


@dataclass
class _Module:
    filepath: str
    classes: dict[str, ast.ClassDef]
    imports: dict[str, str]


def _read_module(filepath: str) -> tuple[str, _Module] | None:
    full = Path(filepath) if Path(filepath).is_absolute() else get_project_root() / filepath
    try:
        tree = ast.parse(full.read_text(), filename=str(full))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return None

    classes = {}
    imports = {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            classes[node.name] = node
        elif isinstance(node, ast.ImportFrom):
            prefix = "." * node.level + (f"{node.module}." if node.module else "")
            imports.update({alias.asname or alias.name: prefix + alias.name for alias in node.names})
        elif isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                imports[alias.asname or root] = alias.name if alias.asname else root
    return str(full.resolve()), _Module(filepath, classes, imports)


def _resolve_base(
    base: ast.expr, *, source: str, modules: dict[str, _Module], root: Path,
) -> tuple[str, str] | None:
    if isinstance(base, ast.Subscript):
        base = base.value
    if not isinstance(base, (ast.Name, ast.Attribute)):
        return None
    module = modules[source]
    expression = ast.unparse(base)
    if expression in module.classes:
        return source, expression
    imported, dot, members = expression.partition(".")
    binding = module.imports.get(imported)
    if binding is None:
        return None
    qualified = binding + dot + members
    package, _, name = qualified.rpartition(".")
    if not package and not qualified.startswith("."):
        return None
    module_name = package if package.strip(".") else package + "."
    imported_source = resolve_python_import(module_name, source, root)
    if imported_source is not None and imported_source in modules:
        if name in modules[imported_source].classes:
            return imported_source, name
    return None


def _known_contract(
    source: str, name: str, modules: dict[str, _Module], root: Path,
) -> set[str]:
    members: set[str] = set()
    seen: set[tuple[str, str]] = set()
    pending = [(source, name)]
    while pending:
        identity = path, class_name = pending.pop()
        if identity in seen:
            continue
        seen.add(identity)
        node = modules[path].classes[class_name]
        members.update(_class_declared_contract_attrs(node))
        pending.extend(
            resolved for base in node.bases
            if (resolved := _resolve_base(base, source=path, modules=modules, root=root)) is not None
        )
    return members


def detect_implicit_mixin_contracts(
    path: Path, *, min_required_attrs: int = 3
) -> tuple[list[dict], int]:
    """Detect mixin-like classes that rely on undeclared host self-attributes."""
    entries: list[dict] = []
    candidates = 0

    modules = dict(
        parsed for filepath in find_py_files(path) if (parsed := _read_module(filepath)) is not None
    )
    for source, module in modules.items():
        filepath = module.filepath
        for node in module.classes.values():
            if not _is_mixin_candidate(filepath, node.name):
                continue
            candidates += 1

            declared = _known_contract(source, node.name, modules, path)
            reads, writes = _collect_self_attrs(node)
            required = {
                name
                for name in (reads - writes - declared)
                if name and not name.startswith("__") and name not in _IGNORED_SELF_ATTRS
            }
            if len(required) < min_required_attrs:
                continue

            if _class_has_explicit_protocol(node):
                continue

            entries.append(
                {
                    "file": filepath,
                    "class": node.name,
                    "line": node.lineno,
                    "required_attrs": sorted(required),
                    "required_count": len(required),
                }
            )

    entries.sort(key=lambda item: (-item["required_count"], item["file"], item["class"]))
    return entries, candidates


__all__ = ["detect_implicit_mixin_contracts"]

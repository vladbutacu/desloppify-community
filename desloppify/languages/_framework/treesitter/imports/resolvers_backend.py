"""Import resolvers for compiled/backend-oriented languages."""

from __future__ import annotations

import os
from collections.abc import Collection
from pathlib import Path

from .resolver_cache import read_go_module_path, read_jvm_module_source_roots


def _owning_jvm_module(source_file: str, scan_path: str) -> str | None:
    """Return the closest Maven/Gradle module root containing a source file."""
    directory = Path(source_file).resolve().parent
    scan_root = Path(scan_path).resolve()
    try:
        directory.relative_to(scan_root)
    except ValueError:
        return None
    while True:
        if any(
            (directory / name).is_file()
            for name in ("pom.xml", "build.gradle", "build.gradle.kts")
        ):
            return str(directory)
        if directory == scan_root:
            break
        directory = directory.parent
    return None


def _resolve_jvm_import(
    import_text: str,
    source_file: str,
    scan_path: str,
    *,
    extension: str,
    fallbacks: tuple[str, ...],
    allowed_files: Collection[str] | None = None,
) -> str | None:
    parts = import_text.split(".")
    if len(parts) < 2:
        return None
    rel_path = os.path.join(*parts[:-1], parts[-1] + extension)

    # Keep the original root precedence and check it fresh for each lookup.
    for fallback in fallbacks:
        candidate = os.path.join(scan_path, fallback, rel_path)
        if os.path.isfile(candidate) and _is_allowed_jvm_candidate(
            candidate, allowed_files
        ):
            return candidate

    candidates = [
        candidate
        for root in read_jvm_module_source_roots(os.path.abspath(scan_path))
        if os.path.isfile(candidate := os.path.join(root, rel_path))
        and _is_allowed_jvm_candidate(candidate, allowed_files)
    ]
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        module = _owning_jvm_module(source_file, scan_path)
        if module is not None:
            local = [
                candidate
                for candidate in candidates
                if _owning_jvm_module(candidate, scan_path) == module
            ]
            if len(local) == 1:
                return local[0]
    return None


def _is_allowed_jvm_candidate(
    candidate: str, allowed_files: Collection[str] | None
) -> bool:
    return allowed_files is None or str(Path(candidate).resolve()) in allowed_files


def resolve_go_import(import_text: str, source_file: str, scan_path: str) -> str | None:
    """Resolve Go imports to local files."""
    del source_file
    if not import_text or "/" not in import_text:
        return None

    go_mod = os.path.join(scan_path, "go.mod")
    module_path = read_go_module_path(go_mod)
    if not module_path or not import_text.startswith(module_path):
        return None

    rel_path = import_text[len(module_path) :].lstrip("/")
    candidate_dir = os.path.join(scan_path, rel_path)
    if os.path.isdir(candidate_dir):
        for filename in sorted(os.listdir(candidate_dir)):
            if filename.endswith(".go") and not filename.endswith("_test.go"):
                return os.path.join(candidate_dir, filename)
    return None


def resolve_rust_import(import_text: str, source_file: str, scan_path: str) -> str | None:
    """Resolve Rust use declarations to local files."""
    del source_file
    if not import_text.startswith("crate::"):
        return None

    parts = import_text[len("crate::") :].split("::")
    if not parts:
        return None

    src_dir = os.path.join(scan_path, "src")
    if not os.path.isdir(src_dir):
        src_dir = scan_path

    path_parts = parts[:-1] if len(parts) > 1 else parts
    candidate = os.path.join(src_dir, *path_parts) + ".rs"
    if os.path.isfile(candidate):
        return candidate

    candidate = os.path.join(src_dir, *path_parts, "mod.rs")
    if os.path.isfile(candidate):
        return candidate

    candidate = os.path.join(src_dir, *parts) + ".rs"
    if os.path.isfile(candidate):
        return candidate
    return None


def resolve_java_import(
    import_text: str,
    source_file: str,
    scan_path: str,
    *,
    allowed_files: Collection[str] | None = None,
) -> str | None:
    """Resolve Java imports to local files."""
    if import_text.endswith(".*"):
        return None

    return _resolve_jvm_import(
        import_text,
        source_file,
        scan_path,
        extension=".java",
        fallbacks=("src/main/java", "src", "app/src/main/java", "."),
        allowed_files=allowed_files,
    )


def resolve_kotlin_import(
    import_text: str, source_file: str, scan_path: str
) -> str | None:
    """Resolve Kotlin imports (same structure as Java)."""
    if import_text.endswith(".*"):
        return None

    for ext in (".kt", ".kts"):
        resolved = _resolve_jvm_import(
            import_text,
            source_file,
            scan_path,
            extension=ext,
            fallbacks=(
                "src/main/kotlin",
                "src/main/java",
                "src",
                "app/src/main/kotlin",
                ".",
            ),
        )
        if resolved is not None:
            return resolved
    return None


def resolve_cxx_include(import_text: str, source_file: str, scan_path: str) -> str | None:
    """Resolve C/C++ quoted includes to local files."""
    if not import_text:
        return None

    base = os.path.dirname(source_file)
    candidate = os.path.normpath(os.path.join(base, import_text))
    if os.path.isfile(candidate):
        return candidate

    for inc_dir in ["include", "src", "."]:
        candidate = os.path.join(scan_path, inc_dir, import_text)
        if os.path.isfile(candidate):
            return candidate
    return None


def resolve_csharp_import(import_text: str, source_file: str, scan_path: str) -> str | None:
    """Resolve C# using statements to local files."""
    del source_file
    parts = import_text.split(".")
    if len(parts) < 2:
        return None

    filename = parts[-1] + ".cs"
    for src_root in ["src", ".", "lib"]:
        rel_path = os.path.join(*parts[:-1], filename)
        candidate = os.path.join(scan_path, src_root, rel_path)
        if os.path.isfile(candidate):
            return candidate
        candidate = os.path.join(scan_path, src_root, filename)
        if os.path.isfile(candidate):
            return candidate
    return None


def resolve_dart_import(import_text: str, source_file: str, scan_path: str) -> str | None:
    """Resolve Dart imports to local files."""
    if import_text.startswith("dart:"):
        return None
    if import_text.startswith("package:"):
        parts = import_text[len("package:") :].split("/", 1)
        if len(parts) < 2:
            return None
        candidate = os.path.join(scan_path, "lib", parts[1])
        return candidate if os.path.isfile(candidate) else None

    base = os.path.dirname(source_file)
    candidate = os.path.normpath(os.path.join(base, import_text))
    return candidate if os.path.isfile(candidate) else None


def resolve_scala_import(import_text: str, source_file: str, scan_path: str) -> str | None:
    """Resolve Scala imports to local files."""
    del source_file
    if import_text.endswith("._") or import_text.endswith(".{"):
        return None

    parts = import_text.split(".")
    if len(parts) < 2:
        return None

    rel_path = os.path.join(*parts[:-1], parts[-1] + ".scala")
    for src_root in ["src/main/scala", "src", "."]:
        candidate = os.path.join(scan_path, src_root, rel_path)
        if os.path.isfile(candidate):
            return candidate
    return None


def resolve_swift_import(import_text: str, source_file: str, scan_path: str) -> str | None:
    """Best-effort local Swift import resolution."""
    text = import_text.strip()
    if not text:
        return None

    module_path = text.replace(".", os.sep)
    leaf = module_path.split(os.sep)[-1]
    source_dir = os.path.dirname(source_file)
    candidates = [
        os.path.join(source_dir, module_path + ".swift"),
        os.path.join(scan_path, module_path + ".swift"),
        os.path.join(scan_path, "Sources", module_path + ".swift"),
        os.path.join(scan_path, "Sources", module_path, f"{leaf}.swift"),
        os.path.join(scan_path, module_path, f"{leaf}.swift"),
    ]
    seen: set[str] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        if os.path.isfile(candidate):
            return candidate
    return None

"""Cargo target entry points and statically attributable library modules."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from desloppify.languages.rust.support import (
    _read_manifest_data,
    build_production_file_index,
    find_rust_files,
    iter_mod_targets,
    read_text_or_none,
    resolve_mod_declaration,
)


@dataclass(frozen=True)
class CargoTargetRoots:
    library: Path | None
    other: frozenset[Path]


def cargo_target_roots(manifest_dir: Path) -> CargoTargetRoots:
    """Find existing explicit and conventional entry points in a package."""
    manifest = _read_manifest_data(manifest_dir)
    package = manifest.get("package")
    if not isinstance(package, dict):
        return CargoTargetRoots(None, frozenset())

    lib = manifest.get("lib")
    lib_path = lib.get("path") if isinstance(lib, dict) else None
    library_path = (manifest_dir / (lib_path if isinstance(lib_path, str) else "src/lib.rs")).resolve()
    library = library_path if library_path.is_file() else None
    if lib is None and package.get("autolib") is False:
        library = None

    other: set[Path] = set()
    for kind, directory in (("bin", "src/bin"), ("example", "examples"), ("test", "tests"), ("bench", "benches")):
        explicit = manifest.get(kind)
        if isinstance(explicit, list):
            for target in explicit:
                if isinstance(target, dict) and isinstance(target.get("path"), str):
                    other.add((manifest_dir / target["path"]).resolve())
        if package.get(f"auto{kind}s") is not False:
            target_dir = manifest_dir / directory
            other.update(item.resolve() for item in target_dir.glob("*.rs"))
            other.update(item.resolve() for item in target_dir.glob("*/main.rs"))
            if kind == "bin":
                other.add((manifest_dir / "src/main.rs").resolve())
    build = package.get("build", "build.rs")
    if isinstance(build, str):
        other.add((manifest_dir / build).resolve())
    return CargoTargetRoots(library, frozenset(path for path in other if path.is_file()))


def exclusive_library_modules(manifest_dir: Path) -> set[Path]:
    """Resolve static mod declarations and exclude files shared with other targets."""
    roots = cargo_target_roots(manifest_dir)
    if roots.library is None:
        return set()
    files = set(find_rust_files(manifest_dir))
    index = build_production_file_index(files)

    def reachable(starting_points: set[Path]) -> set[Path]:
        seen: set[Path] = set()
        pending = [(path, True) for path in starting_points]
        while pending:
            source, is_root = pending.pop()
            if source in seen:
                continue
            seen.add(source)
            content = read_text_or_none(source)
            if content is None:
                continue
            for name, declared_path in iter_mod_targets(content):
                resolved = resolve_mod_declaration(
                    name, source, files, declared_path=declared_path,
                    production_index=index, crate_root=is_root,
                )
                if resolved:
                    candidate = Path(resolved)
                    pending.append(((index.project_root / candidate).resolve(), False))
        return seen

    return reachable({roots.library}) - reachable(set(roots.other))

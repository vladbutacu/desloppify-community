"""Tests for TypeScript move helpers."""

from __future__ import annotations

import desloppify.languages.typescript.move as ts_move


def test_move_ts_module_imports():
    assert callable(ts_move.find_replacements)
    assert callable(ts_move.find_self_replacements)


class TestMoveTsHelpers:
    def test_strip_ts_ext(self):
        assert ts_move._strip_ts_ext("foo.ts") == "foo"
        assert ts_move._strip_ts_ext("foo.tsx") == "foo"
        assert ts_move._strip_ts_ext("foo.js") == "foo"
        assert ts_move._strip_ts_ext("foo.jsx") == "foo"
        assert ts_move._strip_ts_ext("foo") == "foo"
        assert ts_move._strip_ts_ext("foo.css") == "foo.css"

    def test_compute_ts_specifiers_relative(self):
        alias, relative = ts_move._compute_ts_specifiers(
            "/project/src/a.ts", "/project/src/b.ts"
        )
        assert relative == "./b"
        assert alias is None

    def test_compute_ts_specifiers_parent(self):
        alias, relative = ts_move._compute_ts_specifiers(
            "/project/src/sub/a.ts", "/project/src/b.ts"
        )
        assert relative == "../b"
        assert alias is None

    def test_strip_index_from_relative(self):
        alias, relative = ts_move._compute_ts_specifiers(
            "/project/src/a.ts",
            "/project/src/utils/index.ts",
        )
        assert relative == "./utils"
        assert not relative.endswith("/index")
        assert alias is None

    def test_move_rewrites_import_with_explicit_typescript_extension(self, tmp_path):
        source = tmp_path / "src" / "types.ts"
        importer = tmp_path / "src" / "consumer.ts"
        source.parent.mkdir(parents=True)
        source.write_text("export interface Value {}\n")
        importer.write_text("import type { Value } from './types.ts';\n")
        graph = {str(source): {"importers": {str(importer)}}}

        changes = ts_move.find_replacements(
            str(source), str(tmp_path / "src" / "group" / "types.ts"), graph
        )

        assert changes == {str(importer): [("'./types.ts'", "'./group/types.ts'")]}

    def test_move_rewrites_self_import_with_explicit_extension(self, tmp_path):
        source = tmp_path / "src" / "feature.ts"
        dependency = tmp_path / "src" / "types.ts"
        source.parent.mkdir(parents=True)
        source.write_text("import type { Value } from './types.js';\n")
        dependency.write_text("export interface Value {}\n")
        graph = {str(source): {"imports": {str(dependency)}}}

        replacements = ts_move.find_self_replacements(
            str(source), str(tmp_path / "src" / "group" / "feature.ts"), graph
        )

        assert replacements == [("'./types.js'", "'../types.js'")]

    def test_move_preserves_emitted_extensions_and_explicit_index_paths(self, tmp_path):
        cases = (
            ("./types.js", "./group/types.js"),
            ("./utils/index.ts", "./group/index.ts"),
            ("./button.tsx", "./group/button.tsx"),
        )
        moved_files = ("types.ts", "utils/index.ts", "button.tsx")
        for index, (moved_file, case) in enumerate(zip(moved_files, cases, strict=True)):
            import_spec, new_spec = case
            source = tmp_path / str(index) / "src" / moved_file
            importer = tmp_path / str(index) / "src" / "consumer.ts"
            source.parent.mkdir(parents=True)
            importer.parent.mkdir(parents=True, exist_ok=True)
            source.write_text("export const value = 1;\n")
            importer.write_text(f"import value from '{import_spec}';\n")
            graph = {str(source): {"importers": {str(importer)}}}
            source_root = (
                source.parent.parent if moved_file == "utils/index.ts" else source.parent
            )

            changes = ts_move.find_replacements(
                str(source), str(source_root / "group" / source.name), graph
            )

            assert changes == {str(importer): [(f"'{import_spec}'", f"'{new_spec}'")]}

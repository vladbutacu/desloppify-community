"""Lua unused-import detection only treats require calls as imports."""

from __future__ import annotations

import pytest

from desloppify.languages._framework.treesitter import is_available

pytestmark = pytest.mark.skipif(
    not is_available(), reason="tree-sitter-language-pack not installed"
)


def test_lua_string_arguments_are_not_treated_as_imports(tmp_path):
    from desloppify.languages._framework.treesitter.analysis.unused_imports import (
        detect_unused_imports,
    )
    from desloppify.languages._framework.treesitter.specs.scripting import LUA_SPEC

    source = tmp_path / "sample.lua"
    source.write_text(
        'local result = assert(load(src, "=" .. path, "t"), '
        '"cannot load module")\n'
        'local packed = string.pack("<f", value)\n'
        'local charsets = {name = "UTF-16BE"}\n'
    )

    assert detect_unused_imports([str(source)], LUA_SPEC) == []

"""Verify tree-sitter handling of Ruby rescue bodies."""

import pytest

from desloppify.languages._framework.treesitter import RUBY_SPEC, is_available
from desloppify.languages._framework.treesitter.analysis.smells import detect_empty_catches

pytestmark = pytest.mark.skipif(
    not is_available(), reason="tree-sitter-language-pack not installed"
)


def test_empty_rescue_ignores_handlers_that_log_or_raise(tmp_path):
    source = tmp_path / "example.rb"
    source.write_text(
        'def recover\n  request\nrescue StandardError => e\n  warn(e.message)\nend\n'
        'def translate\n  request\nrescue StandardError\n  raise "failure"\nend\n'
        'def empty\n  request\nrescue StandardError\n  # intention\nend\n'
    )
    entries = detect_empty_catches([str(source)], RUBY_SPEC)
    assert [entry["line"] for entry in entries] == [13]

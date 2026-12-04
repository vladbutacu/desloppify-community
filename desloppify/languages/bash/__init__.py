"""Bash/Shell language plugin — shellcheck."""

from desloppify.languages._framework.generic_support.core import generic_lang
from desloppify.languages._framework.treesitter import BASH_SPEC

SHELLCHECK_COMMAND = (
    "find . -type f \\( -name '*.sh' -o -name '*.bash' \\) "
    "-print0 | xargs -0 -n 1 shellcheck -f json 2>/dev/null"
)

generic_lang(
    name="bash",
    extensions=[".sh", ".bash"],
    tools=[
        {
            "label": "shellcheck",
            "cmd": SHELLCHECK_COMMAND,
            "fmt": "shellcheck",
            "id": "shellcheck_warning",
            "tier": 2,
            "fix_cmd": None,
        },
    ],
    depth="shallow",
    treesitter_spec=BASH_SPEC,
)

__all__ = [
    "generic_lang",
    "BASH_SPEC",
    "SHELLCHECK_COMMAND",
]

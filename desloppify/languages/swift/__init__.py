"""Swift language plugin — swiftlint."""

from desloppify.engine.policy.zones import Zone, ZoneRule
from desloppify.languages._framework.generic_support.core import (
    generic_lang,
    generic_zone_rules,
)
from desloppify.languages._framework.treesitter import SWIFT_SPEC

generic_lang(
    name="swift",
    extensions=[".swift"],
    tools=[
        {
            "label": "swiftlint",
            "cmd": "swiftlint lint --reporter json",
            "fmt": "json",
            "id": "swiftlint_violation",
            "tier": 2,
            "fix_cmd": "swiftlint --fix",
        },
    ],
    depth="shallow",
    detect_markers=["Package.swift", "*.xcodeproj", "*.xcworkspace"],
    treesitter_spec=SWIFT_SPEC,
    zone_rules=[ZoneRule(Zone.TEST, ["/Tests/"]), *generic_zone_rules([".swift"])],
)

__all__ = [
    "generic_lang",
    "SWIFT_SPEC",
]

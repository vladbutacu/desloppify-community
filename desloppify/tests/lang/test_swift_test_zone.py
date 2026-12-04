"""SwiftPM test target paths must resolve to the test zone."""

from desloppify.engine.policy.zones import FileZoneMap, Zone
from desloppify.languages import get_lang


def test_swiftpm_tests_directories_are_test_zone_in_nested_packages():
    files = [
        "Tests/AppTests/AppTests.swift",
        "Packages/Feature/Tests/FeatureTests/FeatureTests.swift",
        "Sources/App/App.swift",
    ]
    zones = FileZoneMap(files, get_lang("swift").zone_rules)

    assert zones.get(files[0]) == Zone.TEST
    assert zones.get(files[1]) == Zone.TEST
    assert zones.get(files[2]) == Zone.PRODUCTION

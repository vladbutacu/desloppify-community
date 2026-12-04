"""Verify classification of standard C# test layouts."""

import pytest

from desloppify.engine.policy.zones import Zone, classify_file
from desloppify.languages.csharp._zones import CSHARP_ZONE_RULES


@pytest.mark.parametrize(
    ("path", "zone"),
    [
        ("src/OrderServiceTests.cs", Zone.TEST),
        ("src/OrderServiceTest.cs", Zone.TEST),
        ("MyApp.Tests/TestData.cs", Zone.TEST),
        ("src/MyApp.uniTTesTs/Fixtures/TestData.cs", Zone.TEST),
        ("src/MyApp.integrationtests/TestData.cs", Zone.TEST),
        ("src/MyApp.Test/TestData.cs", Zone.TEST),
        ("src/MyApp.Tests/obj/Generated.g.cs", Zone.GENERATED),
        ("src/MyApp/Contest.cs", Zone.PRODUCTION),
        ("src/MyApp.TestsHelpers/TestData.cs", Zone.PRODUCTION),
    ],
)
def test_csharp_test_paths(path, zone):
    assert classify_file(path, CSHARP_ZONE_RULES) == zone

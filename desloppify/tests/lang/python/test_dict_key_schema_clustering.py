"""Verify the comparison bound and greedy ordering for dict-key clustering."""

from itertools import combinations

import pytest

from desloppify.languages.python.detectors.dict_keys import schema


def test_chained_schemas_do_not_compare_every_cluster_member(monkeypatch):
    literals = [
        {"keys": frozenset(f"key_{key}" for key in range(index, index + 9))}
        for index in range(500)
    ]
    jaccard = schema._jaccard
    comparisons = 0

    def counted(left, right):
        nonlocal comparisons
        comparisons += 1
        return jaccard(left, right)

    monkeypatch.setattr(schema, "_jaccard", counted)
    assert schema._cluster_by_jaccard(literals) == [literals]
    assert comparisons <= 5 * len(literals)


@pytest.mark.parametrize("threshold", [0.0, 0.3, 0.5, 0.8, 1.0, 1.1])
@pytest.mark.parametrize("respect_scope", [False, True])
def test_schema_clusters_preserve_original_greedy_membership(threshold, respect_scope):
    keys = [frozenset(group) for width in range(4) for group in combinations("abcd", width)]
    literals = [
        {"id": index, "keys": group, "comparison_scope": str(index % 3)}
        for index, group in enumerate([*keys[::2], *keys, *keys[1::2], *reversed(keys)])
    ]
    expected = []
    remaining = list(literals)
    while remaining:
        first, *candidates = remaining
        cluster = [first]
        remaining = []
        for candidate in candidates:
            same_scope = candidate["comparison_scope"] == first["comparison_scope"]
            if (not respect_scope or same_scope) and any(
                schema._jaccard(member["keys"], candidate["keys"]) >= threshold
                for member in cluster
            ):
                cluster.append(candidate)
            else:
                remaining.append(candidate)
        expected.append(cluster)

    assert schema._cluster_by_jaccard(
        literals, threshold=threshold, respect_comparison_scope=respect_scope,
    ) == expected

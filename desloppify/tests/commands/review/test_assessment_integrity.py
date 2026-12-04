"""Review integrity reporting follows the active policy and raw assessments."""

from desloppify.app.commands.review.assessment_integrity import (
    bind_scorecard_subjective_at_target,
)
from desloppify.app.commands.review.importing.output import (
    print_review_import_scores_and_integrity,
)
from desloppify.app.commands.scan.reporting.subjective import (
    subjective_integrity_followup,
)
from desloppify.app.commands.scan.reporting import dimensions as reporting_dimensions
from desloppify.intelligence import integrity as subjective_integrity


def _elegance_state() -> dict:
    return {
        "dimension_scores": {
            "High elegance": {
                "score": 93.0,
                "strict": 93.0,
                "checks": 10,
                "failing": 0,
                "detectors": {
                    "subjective_assessment": {
                        "dimension_key": "high_level_elegance"
                    }
                },
            },
            "Mid elegance": {
                "score": 89.0,
                "strict": 89.0,
                "checks": 10,
                "failing": 0,
                "detectors": {
                    "subjective_assessment": {
                        "dimension_key": "mid_level_elegance"
                    }
                },
            },
            "Low elegance": {
                "score": 88.0,
                "strict": 88.0,
                "checks": 10,
                "failing": 0,
                "detectors": {
                    "subjective_assessment": {
                        "dimension_key": "low_level_elegance"
                    }
                },
            },
        }
    }


def test_target_matches_are_based_on_individual_assessments_not_folded_average():
    state = _elegance_state()

    matched = bind_scorecard_subjective_at_target(
        reporting_dimensions_mod=reporting_dimensions,
        subjective_integrity_mod=subjective_integrity,
    )(
        state,
        state["dimension_scores"],
        target=90.0,
    )

    assert matched == []


def test_scan_followup_suppresses_disabled_target_integrity_policy():
    state = _elegance_state() | {"subjective_integrity": {"status": "disabled"}}
    entries = [
        {"name": "Elegance", "strict": 90.0, "score": 90.0, "cli_keys": ["high_level_elegance"]}
    ]

    assert subjective_integrity_followup(state, entries, threshold=90.0) is None


def test_review_import_suppresses_disabled_target_integrity_policy(capsys):
    result = print_review_import_scores_and_integrity(
        _elegance_state() | {"subjective_integrity": {"status": "disabled"}},
        {"target_strict_score": 90.0},
        target_strict_score_from_config_fn=lambda config: config["target_strict_score"],
        subjective_at_target_fn=lambda *_args, **_kwargs: [{"name": "Elegance", "score": 90.0}],
        subjective_rerun_command_fn=lambda *_args, **_kwargs: "desloppify review --prepare",
        colorize_fn=lambda message, *_args: message,
    )

    assert result == []
    assert capsys.readouterr().out == ""

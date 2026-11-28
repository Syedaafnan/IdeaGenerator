import pytest
from idea_schemas import Dimension, DimensionScore, Goal, VerdictConfig
from pydantic import ValidationError


def test_score_needs_evidence_or_abstain():
    with pytest.raises(ValidationError):
        DimensionScore(dimension=Dimension.DEMAND, score=3.0, confidence=0.8, rubric_version="v1")


def test_abstain_has_no_score():
    ok = DimensionScore(dimension=Dimension.RISK, abstained=True, rubric_version="v1")
    assert ok.score is None
    with pytest.raises(ValidationError):
        DimensionScore(dimension=Dimension.RISK, abstained=True, score=2.0, rubric_version="v1")


def test_score_range():
    with pytest.raises(ValidationError):
        DimensionScore(
            dimension=Dimension.DEMAND,
            score=5.5,
            confidence=0.5,
            evidence_ids=["e1"],
            rubric_version="v1",
        )


def test_extra_fields_rejected():
    with pytest.raises(ValidationError):
        DimensionScore(
            dimension=Dimension.DEMAND,
            score=3.0,
            confidence=0.5,
            evidence_ids=["e1"],
            rubric_version="v1",
            surprise=1,
        )


def test_default_weights_add_to_100():
    cfg = VerdictConfig(version="v1")
    for goal in Goal:
        assert sum(cfg.weights[goal].values()) == 100


def test_bad_weights_rejected():
    bad = {g: {d: 10.0 for d in Dimension} for g in Goal}
    with pytest.raises(ValidationError):
        VerdictConfig(version="v1", weights=bad)

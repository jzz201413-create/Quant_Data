import pytest

from execution.models import (
    RunStatus, StageStatus, StatusCategory, StatusTransition,
)


def test_status_enums_are_string_compatible():
    assert RunStatus.RUNNING == "RUNNING"
    assert StageStatus.PENDING == "PENDING"
    assert StatusCategory.SUCCESS == "SUCCESS"


def test_transition_is_immutable_and_serializable():
    event = StatusTransition.now("RUNNING", "SUCCESS", "finished")
    payload = event.to_dict()
    assert payload["from_status"] == "RUNNING"
    assert payload["to_status"] == "SUCCESS"
    assert payload["reason"] == "finished"
    with pytest.raises((AttributeError, TypeError)):
        event.to_status = "FAILED"


def test_transition_rejects_naive_timestamp():
    with pytest.raises(ValueError):
        StatusTransition("RUNNING", "SUCCESS", "2026-12-20T10:00:00")

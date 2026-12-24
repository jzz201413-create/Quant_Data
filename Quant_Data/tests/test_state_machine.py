import pytest

from execution.state_machine import (
    InvalidStateTransitionError,
    category_for_legacy_status,
    transition_run,
    transition_stage,
)
from execution.models import StatusCategory


@pytest.mark.parametrize("target", ["SUCCESS", "WARNING", "BLOCKED", "FAILED", "INTERRUPTED", "UNKNOWN"])
def test_running_run_can_enter_terminal_state(target):
    event = transition_run("RUNNING", target, reason="test")
    assert event.from_status == "RUNNING"
    assert event.to_status == target


def test_created_run_must_start_before_completion():
    assert transition_run("CREATED", "RUNNING").to_status == "RUNNING"
    with pytest.raises(InvalidStateTransitionError):
        transition_run("CREATED", "SUCCESS")


@pytest.mark.parametrize("current,target", [
    ("SUCCESS", "RUNNING"),
    ("FAILED", "SUCCESS"),
    ("BLOCKED", "FAILED"),
    ("RUNNING", "RUNNING"),
])
def test_run_invalid_transitions_rejected(current, target):
    with pytest.raises(InvalidStateTransitionError):
        transition_run(current, target)


def test_stage_lifecycle():
    assert transition_stage("PENDING", "RUNNING").to_status == "RUNNING"
    assert transition_stage("RUNNING", "SUCCESS").to_status == "SUCCESS"
    assert transition_stage("PENDING", "SKIPPED").to_status == "SKIPPED"


def test_stage_terminal_state_is_immutable():
    with pytest.raises(InvalidStateTransitionError):
        transition_stage("SUCCESS", "RUNNING")


@pytest.mark.parametrize("legacy,expected", [
    ("PASS", StatusCategory.SUCCESS),
    ("reused", StatusCategory.SUCCESS),
    ("WARNING", StatusCategory.WARNING),
    ("COLLECTION_REQUIRED", StatusCategory.BLOCKED),
    ("COLLECTION_UNAVAILABLE", StatusCategory.BLOCKED),
    ("BLOCKED_FIRST_VALIDATION", StatusCategory.BLOCKED),
    ("BLOCKED_SECOND_VALIDATION", StatusCategory.BLOCKED),
    ("STAGING_EMPTY", StatusCategory.BLOCKED),
    ("CLEANING_EMPTY", StatusCategory.BLOCKED),
    ("FAILED", StatusCategory.FAILED),
    ("not-yet-known", StatusCategory.UNKNOWN),
])
def test_legacy_status_mapping(legacy, expected):
    assert category_for_legacy_status(legacy) == expected

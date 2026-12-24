"""Execution state models and transition rules (D09.1)."""
from .models import RunStatus, StageStatus, StatusCategory, StatusTransition
from .state_machine import (
    InvalidStateTransitionError,
    category_for_legacy_status,
    transition_run,
    transition_stage,
)

__all__ = [
    "RunStatus", "StageStatus", "StatusCategory", "StatusTransition",
    "InvalidStateTransitionError", "category_for_legacy_status",
    "transition_run", "transition_stage",
]

from .orchestrator import (StageContext, StageOrchestrator, StageOutcome, StageSpec, StageToken, StageOrchestrationError, StageAlreadyActiveError, StageNotFoundError, StageDependencyError, CheckpointPersistenceError)

__all__ += ["StageContext", "StageOrchestrator", "StageOutcome", "StageSpec", "StageToken", "StageOrchestrationError", "StageAlreadyActiveError", "StageNotFoundError", "StageDependencyError", "CheckpointPersistenceError"]

from .checkpoints import (
    Checkpoint, CheckpointStore, CheckpointError, CheckpointCorruptError,
    CheckpointSerializationError, CheckpointNotFoundError, canonical_fingerprint,
)

__all__ += [
    "Checkpoint", "CheckpointStore", "CheckpointError", "CheckpointCorruptError",
    "CheckpointSerializationError", "CheckpointNotFoundError", "canonical_fingerprint",
]

from .recovery import (
    RecoveryError, RecoveryAction, RetryPolicy, RecoveryDecision,
    RecoveryReport, RecoveryManager,
)
__all__ += [
    "RecoveryError", "RecoveryAction", "RetryPolicy", "RecoveryDecision",
    "RecoveryReport", "RecoveryManager",
]

from .locks import (
    FileLock, ResourceLockManager, LockError, LockTimeoutError, LockAcquisitionError, resource_lock,
)
__all__ += [
    "FileLock", "ResourceLockManager", "LockError", "LockTimeoutError",
    "LockAcquisitionError", "resource_lock",
]

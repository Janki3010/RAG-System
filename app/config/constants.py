from dataclasses import dataclass


@dataclass
class ProcessingStatusConstants:
    PENDING: str = "pending"
    PROCESSING: str = "processing"
    COMPLETED: str = "completed"
    FAILED: str = "failed"
    MAPPED: str = "mapped"
    VALIDATING: str = "validating"
    SKIPPED: str = "skipped"
from dataclasses import dataclass

from services.shared.models import JobStatus


@dataclass(frozen=True)
class FailureTransition:
    new_retry_count: int
    next_status: JobStatus
    should_requeue: bool
    send_to_dlq: bool
    backoff_seconds: float


def compute_backoff_seconds(retry_count: int, base_delay: float = 0.5, max_delay: float = 10.0) -> float:
    """Exponenciális backoff számítása (pl. 0.5s, 1.0s, 2.0s ...)."""
    if retry_count <= 0:
        return base_delay
    return min(max_delay, base_delay * (2 ** (retry_count - 1)))


def decide_failure_transition(
    current_retry_count: int,
    max_retries: int,
    base_delay: float = 0.5,
) -> FailureTransition:
    """
    Meghatározza egy sikertelen feldolgozási kísérlet utáni állapotátmenetet:
    - Ha new_retry_count < max_retries -> PENDING (requeue exponenciális backoff-fal)
    - Ha new_retry_count >= max_retries -> DEAD_LETTER (DLQ)
    """
    new_retry = current_retry_count + 1
    if new_retry < max_retries:
        return FailureTransition(
            new_retry_count=new_retry,
            next_status=JobStatus.PENDING,
            should_requeue=True,
            send_to_dlq=False,
            backoff_seconds=compute_backoff_seconds(new_retry, base_delay=base_delay),
        )
    return FailureTransition(
        new_retry_count=new_retry,
        next_status=JobStatus.DEAD_LETTER,
        should_requeue=False,
        send_to_dlq=True,
        backoff_seconds=0.0,
    )

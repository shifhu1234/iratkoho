import pytest

from services.shared.models import JobStatus
from services.worker.state_machine import compute_backoff_seconds, decide_failure_transition


@pytest.mark.unit
def test_compute_backoff_exponential_and_capped():
    assert compute_backoff_seconds(1, base_delay=0.5, max_delay=10.0) == 0.5
    assert compute_backoff_seconds(2, base_delay=0.5, max_delay=10.0) == 1.0
    assert compute_backoff_seconds(3, base_delay=0.5, max_delay=10.0) == 2.0
    assert compute_backoff_seconds(10, base_delay=0.5, max_delay=10.0) == 10.0


@pytest.mark.unit
def test_failure_transition_requeues_until_max_retries():
    t1 = decide_failure_transition(current_retry_count=0, max_retries=3)
    assert t1.new_retry_count == 1
    assert t1.next_status == JobStatus.PENDING
    assert t1.should_requeue is True
    assert t1.send_to_dlq is False
    assert t1.backoff_seconds == 0.5

    t2 = decide_failure_transition(current_retry_count=1, max_retries=3)
    assert t2.new_retry_count == 2
    assert t2.next_status == JobStatus.PENDING
    assert t2.should_requeue is True
    assert t2.backoff_seconds == 1.0


@pytest.mark.unit
def test_failure_transition_moves_to_dead_letter_on_exhaustion():
    t3 = decide_failure_transition(current_retry_count=2, max_retries=3)
    assert t3.new_retry_count == 3
    assert t3.next_status == JobStatus.DEAD_LETTER
    assert t3.should_requeue is False
    assert t3.send_to_dlq is True
    assert t3.backoff_seconds == 0.0

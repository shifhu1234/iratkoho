import redis

from services.shared.config import get_settings

PENDING_QUEUE_KEY = "iratkoho:jobs:pending"
PROCESSING_QUEUE_KEY = "iratkoho:jobs:processing"
DLQ_QUEUE_KEY = "iratkoho:jobs:dlq"
HEARTBEAT_KEY_PREFIX = "iratkoho:job:heartbeat:"


class QueueClient:
    """Megbízható Redis alapú feladat-várólista kliens."""

    def __init__(self) -> None:
        settings = get_settings()
        self.client = redis.Redis.from_url(
            settings.computed_redis_url,
            decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=10,
        )

    def enqueue_job(self, job_id: str) -> int:
        return int(self.client.lpush(PENDING_QUEUE_KEY, job_id))

    def queue_length(self) -> int:
        return int(self.client.llen(PENDING_QUEUE_KEY))

    def processing_length(self) -> int:
        return int(self.client.llen(PROCESSING_QUEUE_KEY))

    def dlq_length(self) -> int:
        return int(self.client.llen(DLQ_QUEUE_KEY))

    def health_check(self) -> tuple[bool, str]:
        try:
            pong = self.client.ping()
            return (True, "ok") if pong else (False, "Redis ping returned False")
        except Exception as exc:
            return False, str(exc)


_queue_client: QueueClient | None = None


def get_queue_client() -> QueueClient:
    global _queue_client
    if _queue_client is None:
        _queue_client = QueueClient()
    return _queue_client

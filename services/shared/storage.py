import io

from minio import Minio

from services.shared.config import get_settings


class StorageClient:
    """MinIO S3-kompatibilis objektumtároló kliens."""

    def __init__(self) -> None:
        settings = get_settings()
        self.uploads_bucket = settings.minio_bucket_uploads
        self.outputs_bucket = settings.minio_bucket_outputs
        self.client = Minio(
            endpoint=settings.minio_endpoint,
            access_key=settings.minio_root_user,
            secret_key=settings.minio_root_password,
            secure=settings.minio_secure,
        )

    def ensure_buckets(self) -> None:
        for bucket in (self.uploads_bucket, self.outputs_bucket):
            if not self.client.bucket_exists(bucket):
                self.client.make_bucket(bucket)

    def upload_bytes(
        self,
        bucket: str,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
    ) -> int:
        stream = io.BytesIO(data)
        self.client.put_object(
            bucket_name=bucket,
            object_name=key,
            data=stream,
            length=len(data),
            content_type=content_type,
        )
        return len(data)

    def download_bytes(self, bucket: str, key: str) -> bytes:
        response = self.client.get_object(bucket, key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    def health_check(self) -> tuple[bool, str]:
        try:
            uploads_ok = self.client.bucket_exists(self.uploads_bucket)
            outputs_ok = self.client.bucket_exists(self.outputs_bucket)
            if not (uploads_ok and outputs_ok):
                return False, f"Missing bucket(s): uploads={uploads_ok}, outputs={outputs_ok}"
            return True, "ok"
        except Exception as exc:
            return False, str(exc)


_storage_client: StorageClient | None = None


def get_storage_client() -> StorageClient:
    global _storage_client
    if _storage_client is None:
        _storage_client = StorageClient()
    return _storage_client

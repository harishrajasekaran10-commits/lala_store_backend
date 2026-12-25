# utils/r2_storage.py
"""
Cloudflare R2 object storage via the S3-compatible API.

Environment (.env):
    CLOUDFLARE_R2_ENDPOINT           - https://<account_id>.r2.cloudflarestorage.com
    CLOUDFLARE_R2_ACCESS_KEY_ID      - R2 API token access key ID
    CLOUDFLARE_R2_SECRET_ACCESS_KEY  - R2 API token secret
    CLOUDFLARE_R2_BUCKET             - default bucket (lalamystore)

Usage:
    from utils.r2_storage import r2

    r2.upload_bytes("products/123.png", image_bytes, "image/png")
    data, content_type = r2.download_bytes("products/123.png")
    url = r2.presigned_url("products/123.png", expires_in=3600)
"""
import os

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from dotenv import load_dotenv
from loguru import logger

load_dotenv()


class R2StorageError(Exception):
    pass


class R2Storage:
    def __init__(self, endpoint=None, access_key_id=None, secret_access_key=None, bucket=None):
        self.endpoint = endpoint or os.environ.get("CLOUDFLARE_R2_ENDPOINT")
        self.bucket = bucket or os.environ.get("CLOUDFLARE_R2_BUCKET")
        self.client = boto3.client(
            "s3",
            endpoint_url=self.endpoint,
            aws_access_key_id=access_key_id or os.environ.get("CLOUDFLARE_R2_ACCESS_KEY_ID"),
            aws_secret_access_key=secret_access_key or os.environ.get("CLOUDFLARE_R2_SECRET_ACCESS_KEY"),
            region_name="auto",
            config=Config(signature_version="s3v4", retries={"max_attempts": 3}),
        )

    def _call(self, action, fn, **kwargs):
        try:
            return fn(**kwargs)
        except (ClientError, BotoCoreError) as e:
            logger.error(f"R2 {action} failed ({kwargs.get('Key', '')}): {e}")
            raise R2StorageError(f"R2 {action} failed: {e}") from e

    def upload_bytes(self, key, data, content_type="application/octet-stream", bucket=None):
        """Upload bytes under `key`. Returns the key."""
        self._call(
            "upload", self.client.put_object,
            Bucket=bucket or self.bucket, Key=key, Body=data, ContentType=content_type,
        )
        return key

    def upload_fileobj(self, key, fileobj, content_type="application/octet-stream", bucket=None):
        """Stream a file-like object (e.g. FastAPI UploadFile.file) to R2."""
        self._call(
            "upload", self.client.upload_fileobj,
            Fileobj=fileobj, Bucket=bucket or self.bucket, Key=key,
            ExtraArgs={"ContentType": content_type},
        )
        return key

    def download_bytes(self, key, bucket=None):
        """Returns (bytes, content_type)."""
        obj = self._call("download", self.client.get_object, Bucket=bucket or self.bucket, Key=key)
        return obj["Body"].read(), obj.get("ContentType")

    def list_objects(self, prefix="", bucket=None):
        resp = self._call(
            "list", self.client.list_objects_v2, Bucket=bucket or self.bucket, Prefix=prefix,
        )
        return resp.get("Contents", [])

    def delete(self, key, bucket=None):
        self._call("delete", self.client.delete_object, Bucket=bucket or self.bucket, Key=key)

    def presigned_url(self, key, expires_in=3600, bucket=None):
        """Temporary public URL for a private object."""
        return self._call(
            "presign", self.client.generate_presigned_url,
            ClientMethod="get_object",
            Params={"Bucket": bucket or self.bucket, "Key": key},
            ExpiresIn=expires_in,
        )


r2 = R2Storage()

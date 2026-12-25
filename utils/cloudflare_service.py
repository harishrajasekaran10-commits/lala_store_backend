# utils/cloudflare_service.py
"""
Cloudflare API connection.

Credentials are read from the environment (.env):
    CLOUDFLARE_API_TOKEN   - preferred auth (Bearer token)
    CLOUDFLARE_API_KEY     - fallback auth (needs CLOUDFLARE_EMAIL)
    CLOUDFLARE_EMAIL       - account email, only used with the API key
    CLOUDFLARE_ACCOUNT_ID  - default account for account-scoped calls

Usage:
    from utils.cloudflare_service import cloudflare

    cloudflare.verify_connection()
    cloudflare.get(f"/accounts/{cloudflare.account_id}")
"""
import os
from urllib.parse import quote

import requests
from dotenv import load_dotenv
from loguru import logger

load_dotenv()

CLOUDFLARE_API_BASE = "https://api.cloudflare.com/client/v4"


class CloudflareError(Exception):
    """Raised when the Cloudflare API returns an error."""

    def __init__(self, message, status_code=None, errors=None):
        super().__init__(message)
        self.status_code = status_code
        self.errors = errors or []


class CloudflareClient:
    def __init__(self, api_token=None, api_key=None, email=None, account_id=None, timeout=30):
        self.api_token = api_token or os.environ.get("CLOUDFLARE_API_TOKEN")
        self.api_key = api_key or os.environ.get("CLOUDFLARE_API_KEY")
        self.email = email or os.environ.get("CLOUDFLARE_EMAIL")
        self.account_id = account_id or os.environ.get("CLOUDFLARE_ACCOUNT_ID")
        self.r2_bucket = os.environ.get("CLOUDFLARE_R2_BUCKET")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(self._auth_headers())

    def _auth_headers(self):
        headers = {"Content-Type": "application/json"}
        # The API key + email has full account access (needed for R2); the
        # current API token lacks R2/account permissions, so prefer the key.
        if self.api_key and self.email:
            headers["X-Auth-Key"] = self.api_key
            headers["X-Auth-Email"] = self.email
        elif self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
        else:
            logger.warning(
                "Cloudflare credentials missing: set CLOUDFLARE_API_TOKEN "
                "(or CLOUDFLARE_API_KEY + CLOUDFLARE_EMAIL)."
            )
        return headers

    def request(self, method, path, **kwargs):
        url = f"{CLOUDFLARE_API_BASE}/{path.lstrip('/')}"
        kwargs.setdefault("timeout", self.timeout)
        try:
            resp = self.session.request(method, url, **kwargs)
        except requests.RequestException as e:
            logger.error(f"Cloudflare request failed: {method} {path}: {e}")
            raise CloudflareError(f"Cloudflare request failed: {e}") from e

        try:
            data = resp.json()
        except ValueError:
            data = {}

        if not resp.ok or not data.get("success", False):
            errors = data.get("errors", [])
            message = "; ".join(str(err.get("message")) for err in errors) or resp.text
            logger.error(f"Cloudflare API error {resp.status_code}: {method} {path}: {message}")
            raise CloudflareError(message, status_code=resp.status_code, errors=errors)

        return data.get("result")

    def get(self, path, **kwargs):
        return self.request("GET", path, **kwargs)

    def post(self, path, **kwargs):
        return self.request("POST", path, **kwargs)

    def put(self, path, **kwargs):
        return self.request("PUT", path, **kwargs)

    def patch(self, path, **kwargs):
        return self.request("PATCH", path, **kwargs)

    def delete(self, path, **kwargs):
        return self.request("DELETE", path, **kwargs)

    def verify_connection(self):
        """Check the credentials. Returns the token/account info on success."""
        if self.api_token and not (self.api_key and self.email):
            try:
                return self.get("/user/tokens/verify")
            except CloudflareError:
                # Account-owned tokens are verified under the account
                if not self.account_id:
                    raise
                return self.get(f"/accounts/{self.account_id}/tokens/verify")
        return self.get("/user")

    def get_account(self):
        return self.get(f"/accounts/{self.account_id}")

    # ---------- R2 object storage ----------

    def _r2_object_path(self, bucket, key):
        return f"/accounts/{self.account_id}/r2/buckets/{bucket}/objects/{quote(key, safe='/')}"

    def upload_r2_object(self, key, data, content_type="application/octet-stream", bucket=None):
        """Upload bytes to R2 under `key`. Returns object metadata."""
        bucket = bucket or self.r2_bucket
        return self.put(
            self._r2_object_path(bucket, key),
            data=data,
            headers={"Content-Type": content_type},
        )

    def get_r2_object(self, key, bucket=None):
        """Download an object from R2. Returns (bytes, content_type)."""
        bucket = bucket or self.r2_bucket
        url = f"{CLOUDFLARE_API_BASE}{self._r2_object_path(bucket, key)}"
        resp = self.session.get(url, timeout=self.timeout)
        if not resp.ok:
            raise CloudflareError(resp.text, status_code=resp.status_code)
        return resp.content, resp.headers.get("Content-Type")

    def list_r2_objects(self, prefix=None, bucket=None):
        bucket = bucket or self.r2_bucket
        params = {"prefix": prefix} if prefix else None
        return self.get(f"/accounts/{self.account_id}/r2/buckets/{bucket}/objects", params=params)

    def delete_r2_object(self, key, bucket=None):
        bucket = bucket or self.r2_bucket
        return self.delete(self._r2_object_path(bucket, key))


cloudflare = CloudflareClient()

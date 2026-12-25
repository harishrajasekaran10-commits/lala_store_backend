# firebase_service.py
import logging
import os
from pathlib import Path

import firebase_admin
from firebase_admin import credentials, messaging

logger = logging.getLogger(__name__)

KEY_NAME = "firebase-admin-sdk.json"
HERE = Path(__file__).resolve().parent


def _find_key() -> str:
    candidates = [
        os.getenv("FIREBASE_CREDENTIALS"),
        HERE / KEY_NAME,
        HERE.parent / KEY_NAME,
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return str(c)
    raise FileNotFoundError(f"{KEY_NAME} not found. Looked in: {[str(c) for c in candidates if c]}")


if not firebase_admin._apps:
    firebase_admin.initialize_app(credentials.Certificate(_find_key()))


def send_push(tokens: list[str], title: str, body: str, data: dict | None = None):
    """Send to multiple device tokens. Returns list of invalid tokens to clean up."""
    if not tokens:
        return []

    message = messaging.MulticastMessage(
        tokens=tokens,
        notification=messaging.Notification(title=title, body=body),
        data={k: str(v) for k, v in (data or {}).items()},  
        android=messaging.AndroidConfig(
            priority="high",
            notification=messaging.AndroidNotification(channel_id="orders", sound="default"),
        ),
    )
    response = messaging.send_each_for_multicast(message)
     
    logger.info(
        "FCM '%s': %d sent, %d failed (of %d tokens)",
        title, response.success_count, response.failure_count, len(tokens),
    )

    invalid = []
    for token, res in zip(tokens, response.responses):
        if not res.success and isinstance(
            res.exception,
            (messaging.UnregisteredError, messaging.SenderIdMismatchError),
        ):
            invalid.append(token)
    return invalid
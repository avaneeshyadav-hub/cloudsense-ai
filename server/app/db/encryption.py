"""Fernet symmetric encryption for storing cloud credentials at rest."""

import json
import logging

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings

logger = logging.getLogger(__name__)

_fernet = Fernet(settings.encryption_key.encode())


def encrypt_credentials(credentials: dict) -> str:
    return _fernet.encrypt(json.dumps(credentials).encode()).decode()


class DecryptionError(Exception):
    """Raised when stored credentials cannot be decrypted."""


def decrypt_credentials(token: str) -> dict:
    try:
        return json.loads(_fernet.decrypt(token.encode()).decode())
    except (InvalidToken, json.JSONDecodeError) as exc:
        logger.error("Failed to decrypt credentials: %s", exc)
        raise DecryptionError(
            "Stored credentials could not be decrypted (key mismatch or corrupt data)"
        ) from exc

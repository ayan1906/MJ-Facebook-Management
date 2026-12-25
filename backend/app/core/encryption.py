from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


class TokenEncryptionError(RuntimeError):
    """Raised when token encryption or decryption fails (never includes secrets)."""


def _get_fernet() -> Fernet:
    key = get_settings().meta_token_encryption_key.strip()
    if not key:
        raise TokenEncryptionError(
            "META_TOKEN_ENCRYPTION_KEY is not configured in backend/.env."
        )
    try:
        return Fernet(key.encode("utf-8"))
    except Exception as exc:
        raise TokenEncryptionError("Invalid META_TOKEN_ENCRYPTION_KEY format.") from exc


def encrypt_token(plaintext: str) -> str:
    """Encrypt a sensitive access token using Fernet authenticated encryption."""
    if not plaintext:
        raise TokenEncryptionError("Cannot encrypt an empty token.")
    fernet = _get_fernet()
    return fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_token(ciphertext: str) -> str:
    """Decrypt a stored access token without ever logging or exposing raw values."""
    if not ciphertext:
        raise TokenEncryptionError("Encrypted token is missing.")
    fernet = _get_fernet()
    try:
        return fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise TokenEncryptionError("Stored token could not be decrypted.") from exc

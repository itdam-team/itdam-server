"""자체 토큰(A2): 액세스 JWT(HS256, sub·sid·exp·iat만), 리프레시 토큰(32바이트 랜덤, DB엔 SHA-256만)."""
import base64
import hashlib
import secrets
import time
from datetime import datetime, timedelta, timezone

import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.errors import ApiError


def _secret() -> str:
    secret = get_settings().jwt_secret
    if len(secret) < 32:
        raise RuntimeError("JWT_SECRET이 비었거나 32자보다 짧습니다")
    return secret


def issue_access_token(user_id: int, session_id: int) -> str:
    now = int(time.time())
    claims = {"sub": str(user_id), "sid": str(session_id), "iat": now,
              "exp": now + get_settings().access_token_ttl}
    return jwt.encode(claims, _secret(), algorithm="HS256")


def decode_access_token(token: str) -> tuple[int, int]:
    try:
        claims = jwt.decode(token, _secret(), algorithms=["HS256"], options={"require": ["sub", "sid", "exp"]})
        return int(claims["sub"]), int(claims["sid"])
    except jwt.ExpiredSignatureError:
        raise ApiError(401, "ACCESS_TOKEN_EXPIRED", "액세스 토큰 만료")
    except (jwt.InvalidTokenError, ValueError):
        raise ApiError(401, "ACCESS_TOKEN_INVALID", "액세스 토큰 오류")


def new_refresh_token() -> str:
    return secrets.token_urlsafe(32)


def hash_refresh_token(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def refresh_expires_at() -> datetime:
    return datetime.now(timezone.utc) + timedelta(seconds=get_settings().refresh_token_ttl)


# 동시 갱신 유예(A2): 새 리프레시 토큰을 암호화해 DB(grace_token_enc)에 30초만 둔다.
def _fernet() -> Fernet:
    key = hashlib.sha256(b"itdam-grace-token:" + _secret().encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_grace_token(token: str) -> bytes:
    return _fernet().encrypt(token.encode())


def decrypt_grace_token(blob: bytes) -> str | None:
    try:
        return _fernet().decrypt(bytes(blob)).decode()
    except InvalidToken:
        return None

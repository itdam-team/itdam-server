import secrets
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from fastapi.security import HTTPAuthorizationCredentials

from app.api.deps import bearer_scheme
from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.security import (
    decode_access_token,
    decrypt_grace_token,
    encrypt_grace_token,
    hash_refresh_token,
    issue_access_token,
    new_refresh_token,
    refresh_expires_at,
)
from app.db.session import connect, set_user_context
from app.schemas.auth import AuthTokens, LoginIn, LogoutIn, RefreshIn
from app.services import social

router = APIRouter(prefix="/auth", tags=["auth"])


def _tokens(user_id: int, session_id: int, refresh_token: str, signup_step: str) -> AuthTokens:
    s = get_settings()
    return AuthTokens(access_token=issue_access_token(user_id, session_id), refresh_token=refresh_token,
                      expires_in=s.access_token_ttl, refresh_expires_in=s.refresh_token_ttl,
                      signup_step=signup_step)


@router.post("/{provider}/login", response_model=AuthTokens, summary="소셜 로그인 (01-01)")
def login(provider: Literal["google", "kakao"], body: LoginIn) -> AuthTokens:
    subject = social.verify(provider, body.provider_token)
    refresh = new_refresh_token()
    with connect() as conn, conn.transaction():
        user_id, session_id, step = conn.execute(
            "SELECT user_id, session_id, signup_step FROM sec.login(%s, %s, %s, %s, %s)",
            (provider, subject, body.device_id, hash_refresh_token(refresh), refresh_expires_at()),
        ).fetchone()
    return _tokens(user_id, session_id, refresh, step)


@router.post("/refresh", response_model=AuthTokens, summary="토큰 갱신")
def refresh(body: RefreshIn) -> AuthTokens:
    new = new_refresh_token()
    with connect() as conn, conn.transaction():
        outcome, user_id, session_id, step, grace_enc = conn.execute(
            """SELECT outcome, user_id, session_id, signup_step, grace_token_enc
               FROM sec.rotate_session(%s, %s, %s, %s, make_interval(secs => %s))""",
            (hash_refresh_token(body.refresh_token), hash_refresh_token(new), encrypt_grace_token(new),
             refresh_expires_at(), get_settings().refresh_grace_seconds),
        ).fetchone()
    # REUSED는 세션 폐기를 커밋한 뒤(위 with를 빠져나온 뒤) 401을 준다.
    if outcome == "ROTATED":
        return _tokens(user_id, session_id, new, step)
    if outcome == "GRACE":
        same = decrypt_grace_token(grace_enc)
        if same:
            return _tokens(user_id, session_id, same, step)
    if outcome == "REUSED":
        raise ApiError(401, "REFRESH_TOKEN_REUSED", "이미 교체된 리프레시 토큰 재사용")
    raise ApiError(401, "REFRESH_TOKEN_INVALID", "리프레시 토큰 만료·폐기·없음")


@router.post("/logout", status_code=204, summary="로그아웃 (06-02)")
def logout(body: LogoutIn,
           cred: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)]) -> Response:
    with connect() as conn, conn.transaction():
        user_id = session_id = None
        if cred is not None:
            try:
                user_id, session_id = decode_access_token(cred.credentials)
            except ApiError:
                pass
        if user_id is None and body.refresh_token:
            # 리프레시 토큰만 있으면 rotate_session으로 세션 주인을 찾는다(바로 아래에서 폐기하므로 새 토큰은 버린다).
            row = conn.execute(
                "SELECT user_id, session_id FROM sec.rotate_session(%s, %s, NULL, now())",
                (hash_refresh_token(body.refresh_token), hash_refresh_token(secrets.token_urlsafe(32))),
            ).fetchone()
            user_id, session_id = row
        if user_id is not None:
            set_user_context(conn, user_id, session_id)
            conn.execute(
                """UPDATE account.auth_sessions SET revoked_at = now(), revoke_reason = 'LOGOUT'
                   WHERE device_id = %s AND revoked_at IS NULL""",
                (body.device_id,),
            )
            conn.execute("DELETE FROM app.push_tokens WHERE device_id = %s", (body.device_id,))
    return Response(status_code=204)

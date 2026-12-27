from typing import Annotated

import psycopg
from fastapi import Depends, Path
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.errors import ApiError
from app.core.security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


def bearer_claims(cred: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)]) -> tuple[int, int]:
    """Authorization: Bearer <액세스 토큰> → (user_id, session_id). DB 확인은 check_session에서."""
    if cred is None:
        raise ApiError(401, "ACCESS_TOKEN_INVALID", "Authorization 헤더 없음")
    return decode_access_token(cred.credentials)


AuthClaims = Annotated[tuple[int, int], Depends(bearer_claims)]
IdPath = Annotated[int, Path(ge=1, le=2**63 - 1)]


def check_session(conn: psycopg.Connection, session_id: int, *, require_done: bool = True) -> str:
    """user_transaction 안에서 호출. 세션이 살아 있는지(로그아웃·탈퇴·재로그인 아님) 보고 signup_step을 돌려준다.
    require_done이면 가입을 마치지 않은 사용자를 403 SIGNUP_INCOMPLETE로 막는다(A1)."""
    row = conn.execute(
        """SELECT u.signup_step FROM account.auth_sessions s JOIN app.users u ON u.id = s.user_id
           WHERE s.id = %s AND s.revoked_at IS NULL""",
        (session_id,),
    ).fetchone()
    if row is None:
        raise ApiError(401, "ACCESS_TOKEN_INVALID", "폐기된 세션 또는 탈퇴한 사용자")
    step = row[0]
    if require_done and step != "DONE":
        raise ApiError(403, "SIGNUP_INCOMPLETE", "가입 미완료", details={"signup_step": step})
    return step

from fastapi import APIRouter, Response

from app.api.deps import AuthClaims, check_session
from app.core.errors import ApiError
from app.db.session import user_transaction
from app.schemas.push import PushTokenIn

router = APIRouter(tags=["notifications"])


@router.put("/push-tokens", status_code=204, summary="푸시 토큰 등록·갱신")
def put_push_token(body: PushTokenIn, auth: AuthClaims) -> Response:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id, require_done=False)
        # 남의 기기 행을 덮어쓰지 못하게, 로그인할 때 쓴 기기만 받는다.
        device_id = conn.execute("SELECT device_id FROM account.auth_sessions WHERE id = %s", (session_id,)).fetchone()[0]
        if body.device_id != device_id:
            raise ApiError(400, "VALIDATION_FAILED", "로그인한 기기의 device_id가 아님", fields={"device_id": "not_this_device"})
        conn.execute("SELECT sec.register_push_token(%s, %s, %s)", (body.device_id, body.platform, body.token))
    return Response(status_code=204)

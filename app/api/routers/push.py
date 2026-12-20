from fastapi import APIRouter, Response

from app.api.deps import AuthClaims, check_session
from app.db.session import user_transaction
from app.schemas.push import PushTokenIn

router = APIRouter(tags=["notifications"])


@router.put("/push-tokens", status_code=204, summary="푸시 토큰 등록·갱신")
def put_push_token(body: PushTokenIn, auth: AuthClaims) -> Response:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id, require_done=False)
        conn.execute("SELECT sec.register_push_token(%s, %s, %s)", (body.device_id, body.platform, body.token))
    return Response(status_code=204)

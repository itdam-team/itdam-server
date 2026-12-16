from fastapi import APIRouter, Response
from psycopg.rows import dict_row

from app.api.deps import AuthClaims, check_session
from app.db.session import user_transaction
from app.schemas.me import Me, Profile

router = APIRouter(prefix="/me", tags=["me"])


@router.get("", response_model=Me, summary="내 가입 단계·기본 정보")
def get_me(auth: AuthClaims) -> Me:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        step = check_session(conn, session_id, require_done=False)
        row = conn.cursor(row_factory=dict_row).execute(
            "SELECT name, birth_date, sex, blood_abo, blood_rh FROM app.user_profiles WHERE user_id = %s",
            (user_id,),
        ).fetchone()
    return Me(signup_step=step, profile=Profile(**row) if row else None)


@router.delete("", status_code=204, summary="회원탈퇴 (06-02)")
def delete_me(auth: AuthClaims) -> Response:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id, require_done=False)
        conn.execute("SELECT sec.withdraw()")
    return Response(status_code=204)

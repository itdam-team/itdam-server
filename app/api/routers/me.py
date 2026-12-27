from fastapi import APIRouter, Response
from psycopg.rows import dict_row

from app.api.deps import AuthClaims, check_session
from app.core.errors import ApiError
from app.db.session import user_transaction
from app.schemas.me import Me, Profile
from app.services import kakao_unlink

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


@router.put("/profile", response_model=Me, summary="기본 정보 저장 (01-03, 06-02)")
def put_profile(body: Profile, auth: AuthClaims) -> Me:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        if check_session(conn, session_id, require_done=False) == "CONSENT":
            raise ApiError(409, "SIGNUP_STEP_MISMATCH", "동의 전에 기본 정보 저장")
        conn.execute(
            """INSERT INTO app.user_profiles (user_id, name, birth_date, sex, blood_abo, blood_rh)
               VALUES (%s, %s, %s, %s, %s, %s)
               ON CONFLICT (user_id) DO UPDATE SET name = EXCLUDED.name, birth_date = EXCLUDED.birth_date,
                 sex = EXCLUDED.sex, blood_abo = EXCLUDED.blood_abo, blood_rh = EXCLUDED.blood_rh, updated_at = now()""",
            (user_id, body.name, body.birth_date, body.sex, body.blood_abo, body.blood_rh),
        )
        conn.execute("UPDATE app.users SET signup_step = 'DONE', updated_at = now() WHERE id = %s AND signup_step <> 'DONE'",
                     (user_id,))
    return Me(signup_step="DONE", profile=body)


@router.delete("", status_code=204, summary="회원탈퇴 (06-02)")
def delete_me(auth: AuthClaims) -> Response:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id, require_done=False)
        conn.execute("SELECT sec.withdraw()")
    kakao_unlink.run_due()  # 탈퇴를 커밋한 뒤에 부른다. 실패해도 탈퇴는 그대로 끝난다
    return Response(status_code=204)

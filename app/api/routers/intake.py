from fastapi import APIRouter
from psycopg.rows import dict_row

from app.api.deps import AuthClaims, check_session
from app.db.session import user_transaction
from app.schemas.intake import Disease, IntakeOverview
from app.services import intake

router = APIRouter(tags=["intake"])


@router.get("/diseases", response_model=list[Disease], summary="병명 칩 목록 (01-05)")
def get_diseases(auth: AuthClaims) -> list[Disease]:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        rows = conn.cursor(row_factory=dict_row).execute(
            "SELECT code, name_ko AS name, measurement_type FROM ref.disease_master ORDER BY sort_order").fetchall()
    return [Disease(**r) for r in rows]


@router.get("/intake", response_model=IntakeOverview, summary="문진 항목 4개 상태 (01-04, 01-13, 05-01)")
def get_intake(auth: AuthClaims) -> IntakeOverview:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return intake.overview(conn, user_id)

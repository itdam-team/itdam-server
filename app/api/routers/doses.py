from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import AuthClaims, check_session
from app.core.errors import ApiError
from app.core.kst import today_kst
from app.db.session import user_transaction
from app.schemas.common import CalendarDate
from app.schemas.dose import DayDoses, DoseCheckIn, Progress
from app.services import doses

router = APIRouter(tags=["doses"])

MAX_DAYS = 42  # 6주 달력


@router.get("/doses", response_model=DayDoses, summary="그 날짜의 약 묶음과 복약 체크 (02-01, 04-01)")
def get_doses(auth: AuthClaims, date: Annotated[CalendarDate | None, Query()] = None) -> DayDoses:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return doses.day_doses(conn, user_id, date or today_kst())


@router.put("/doses/checks", response_model=DayDoses, summary="복약 체크 저장·취소 (02-01, 02-03, 04-01)")
def put_checks(body: DoseCheckIn, auth: AuthClaims) -> DayDoses:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        doses.save_checks(conn, user_id, body)
        return doses.day_doses(conn, user_id, body.date)


@router.get("/doses/progress", response_model=Progress, summary="기간의 날짜별 복용 진행도 (02-01, 04-01)")
def get_progress(auth: AuthClaims, start: Annotated[CalendarDate, Query(alias="from")],
                 end: Annotated[CalendarDate, Query(alias="to")]) -> Progress:
    if not 0 <= (end - start).days < MAX_DAYS:
        raise ApiError(400, "VALIDATION_FAILED", f"from~to는 최대 {MAX_DAYS}일", fields={"to": "out_of_range"})
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return Progress(days=doses.progress(conn, user_id, start, end))

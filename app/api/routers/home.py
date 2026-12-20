from datetime import date as Date
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.api.deps import AuthClaims, check_session
from app.core.kst import today_kst
from app.db.session import user_transaction
from app.schemas.appointment import AppointmentCard
from app.schemas.common import CalendarDate
from app.schemas.dose import DayDoses, DayProgress
from app.services import appointments, doses

router = APIRouter(tags=["home"])


class Home(BaseModel):
    date: Date
    week: list[DayProgress]
    appointment_cards: list[AppointmentCard]
    doses: DayDoses


@router.get("/home", response_model=Home, summary="홈 한 번에 조회 (02-01)")
def get_home(auth: AuthClaims, date: Annotated[CalendarDate | None, Query()] = None) -> Home:
    user_id, session_id = auth
    day = date or today_kst()
    monday = day - timedelta(days=day.weekday())
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return Home(date=day, week=doses.progress(conn, user_id, monday, monday + timedelta(days=6)),
                    appointment_cards=appointments.list_cards(conn, user_id, "upcoming"),
                    doses=doses.day_doses(conn, user_id, day))

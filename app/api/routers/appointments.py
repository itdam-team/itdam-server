from typing import Literal

from fastapi import APIRouter, Response

from app.api.deps import AuthClaims, IdPath, check_session
from app.db.session import user_transaction
from app.schemas.appointment import (
    Appointment,
    AppointmentCard,
    AppointmentIn,
    BloodPressure,
    BloodPressureIn,
    Glucose,
    Memo,
    MemoIn,
    VisitSummary,
    VisitSummaryIn,
)
from app.services import appointments

router = APIRouter(prefix="/appointments", tags=["appointments"])


@router.get("", response_model=list[AppointmentCard], summary="진료 목록 (03-01, 03-03, 03-04)")
def get_appointments(auth: AuthClaims, scope: Literal["upcoming", "past", "today"]) -> list[AppointmentCard]:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return appointments.list_cards(conn, user_id, scope)


@router.post("", response_model=Appointment, status_code=201, summary="진료 일정 저장 (03-02)")
def post_appointment(body: AppointmentIn, auth: AuthClaims) -> Appointment:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return appointments.get(conn, user_id, appointments.create(conn, user_id, body))


@router.get("/{id}", response_model=Appointment, summary="진료 하나 (03-02, 03-05, 03-09)")
def get_appointment(id: IdPath, auth: AuthClaims) -> Appointment:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return appointments.get(conn, user_id, id)


@router.put("/{id}", response_model=Appointment, summary="진료 일정 수정 (03-02)")
def put_appointment(id: IdPath, body: AppointmentIn, auth: AuthClaims) -> Appointment:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        appointments.update(conn, user_id, id, body)
        return appointments.get(conn, user_id, id)


@router.delete("/{id}", status_code=204, summary="일정 · 진료 기록 삭제 (03-02, 03-09)")
def delete_appointment(id: IdPath, auth: AuthClaims) -> Response:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        appointments.delete(conn, user_id, id)
    return Response(status_code=204)


@router.post("/{id}/start", response_model=Appointment, summary="진료 시작 기록 (02-01, 03-03, 03-04)")
def start_appointment(id: IdPath, auth: AuthClaims) -> Appointment:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        appointments.start(conn, user_id, id)
        return appointments.get(conn, user_id, id)


@router.put("/{id}/memo", response_model=Memo, summary="질문·메모 저장 (03-05)")
def put_memo(id: IdPath, body: MemoIn, auth: AuthClaims) -> Memo:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return appointments.save_memo(conn, user_id, id, body)


@router.put("/{id}/vitals/bp", response_model=BloodPressure, summary="혈압 저장 (03-07)")
def put_bp(id: IdPath, body: BloodPressureIn, auth: AuthClaims) -> BloodPressure:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        appointments.save_bp(conn, user_id, id, body)
    return BloodPressure(**body.model_dump())


@router.put("/{id}/vitals/glucose", response_model=Glucose, summary="혈당 저장 (03-08)")
def put_glucose(id: IdPath, body: Glucose, auth: AuthClaims) -> Glucose:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        appointments.save_glucose(conn, user_id, id, body)
    return body


@router.put("/{id}/summary", response_model=VisitSummary, summary="진료 요약 저장 + 다음 진료 만들기 (03-09)")
def put_summary(id: IdPath, body: VisitSummaryIn, auth: AuthClaims) -> VisitSummary:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return appointments.save_summary(conn, user_id, id, body)

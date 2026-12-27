from datetime import date
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, Query
from psycopg.rows import dict_row
from pydantic import BaseModel

from app.api.deps import AuthClaims, check_session
from app.core.kst import KstDatetime
from app.db.session import user_transaction

router = APIRouter(tags=["notifications"])

# 사용자가 바꾸지 않는 고정 시각(KST)
MEDICATION_TIMES = {"MORNING": "08:00", "LUNCH": "12:30", "DINNER": "18:30", "BEDTIME": "22:00"}
PAGE_SIZE = 30


class NotificationSettingsIn(BaseModel):
    medication_enabled: bool
    appointment_enabled: bool


class NotificationSettings(NotificationSettingsIn):
    medication_times: dict[str, str] = MEDICATION_TIMES


class Notification(BaseModel):
    id: int
    type: Literal["APPOINTMENT", "MEDICATION", "MEDICATION_NO_CHECK"]
    title: str
    body: str
    target_date: date | None
    sent_at: KstDatetime


class NotificationPage(BaseModel):
    items: list[Notification]
    next_cursor: str | None


def _settings(conn: psycopg.Connection, user_id: int) -> NotificationSettings:
    row = conn.execute("SELECT medication_enabled, appointment_enabled FROM app.notification_settings WHERE user_id = %s",
                       (user_id,)).fetchone() or (True, True)
    return NotificationSettings(medication_enabled=row[0], appointment_enabled=row[1])


@router.get("/notification-settings", response_model=NotificationSettings, summary="알림 설정 (06-03)")
def get_notification_settings(auth: AuthClaims) -> NotificationSettings:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return _settings(conn, user_id)


@router.put("/notification-settings", response_model=NotificationSettings, summary="알림 설정 저장 (06-03)")
def put_notification_settings(body: NotificationSettingsIn, auth: AuthClaims) -> NotificationSettings:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        conn.execute(
            """INSERT INTO app.notification_settings (user_id, medication_enabled, appointment_enabled) VALUES (%s, %s, %s)
               ON CONFLICT (user_id) DO UPDATE SET medication_enabled = EXCLUDED.medication_enabled,
                 appointment_enabled = EXCLUDED.appointment_enabled, updated_at = now()""",
            (user_id, body.medication_enabled, body.appointment_enabled))
        return _settings(conn, user_id)


@router.get("/notifications", response_model=NotificationPage, summary="알림 내역 (06-04)")
def get_notifications(auth: AuthClaims, type: Literal["APPOINTMENT", "MEDICATION"] | None = None,
                      cursor: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None) -> NotificationPage:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        # id는 보낸 순서대로 커지므로 커서로 쓴다. 30일이 지난 알림은 정리 배치가 돌기 전에도 주지 않는다.
        rows = conn.cursor(row_factory=dict_row).execute(
            """SELECT * FROM app.notifications
               WHERE user_id = %s AND sent_at > now() - interval '30 days' AND id < %s AND starts_with(type, %s)
               ORDER BY id DESC LIMIT %s""",
            (user_id, cursor or 2**63 - 1, type or "", PAGE_SIZE + 1)).fetchall()
    page = rows[:PAGE_SIZE]
    return NotificationPage(items=page, next_cursor=str(page[-1]["id"]) if len(rows) > PAGE_SIZE else None)

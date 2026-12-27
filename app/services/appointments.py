"""진료 일정과 기록(03-01 ~ 03-10). 상태는 저장하지 않고 오늘(KST) 기준으로 계산한다."""
from datetime import date, datetime

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core.errors import ApiError
from app.core.kst import KST, today_kst
from app.schemas.appointment import (
    Appointment,
    AppointmentCard,
    AppointmentIn,
    BloodPressure,
    BloodPressureIn,
    Glucose,
    Memo,
    MemoIn,
    NextAppointment,
    VisitSummary,
    VisitSummaryIn,
    Vitals,
)

MEASUREMENT = {"HTN": "BP", "DM": "GLUCOSE"}
CARDS = """SELECT a.*, m.appointment_id IS NOT NULL AS has_memo, s.appointment_id IS NOT NULL AS has_summary
           FROM app.appointments a
           LEFT JOIN app.appointment_memos m ON m.appointment_id = a.id
           LEFT JOIN app.visit_summaries s ON s.appointment_id = a.id
           WHERE a.user_id = %(user)s AND """
SCOPES = {
    "upcoming": """(a.appt_date > %(today)s OR (a.appt_date = %(today)s AND s.appointment_id IS NULL))
                   ORDER BY a.appt_date, a.appt_time NULLS LAST, a.id""",
    "past": """(a.appt_date < %(today)s OR s.appointment_id IS NOT NULL)
               ORDER BY a.appt_date DESC, a.appt_time DESC NULLS LAST, a.id DESC""",
    "today": "a.appt_date = %(today)s ORDER BY a.appt_time NULLS LAST, a.id",
}


def list_cards(conn: psycopg.Connection, user_id: int, scope: str) -> list[AppointmentCard]:
    rows = conn.cursor(row_factory=dict_row).execute(
        CARDS + SCOPES[scope], {"user": user_id, "today": today_kst()}).fetchall()
    return [AppointmentCard(**r, **_computed(r)) for r in rows]


def get(conn: psycopg.Connection, user_id: int, appt_id: int) -> Appointment:
    cur = conn.cursor(row_factory=dict_row)
    row = cur.execute(CARDS + "a.id = %(id)s", {"user": user_id, "id": appt_id}).fetchone()
    if row is None:
        raise _not_found()
    memo = cur.execute("SELECT questions, memo FROM app.appointment_memos WHERE appointment_id = %s",
                       (appt_id,)).fetchone()
    # 병을 바꿔 종류가 달라진 수치는 지우지 않고 숨긴다.
    vital = cur.execute("SELECT * FROM app.vital_measurements WHERE appointment_id = %s AND type = %s",
                        (appt_id, row["measurement_type"])).fetchone()
    vitals = Vitals()
    if vital and vital["type"] == "BP":
        vitals.bp = BloodPressure(**vital)
    elif vital:
        vitals.glucose = Glucose(glucose=vital["glucose"], context=vital["glucose_context"])
    return Appointment(**row, **_computed(row), memo=Memo(**memo or {}), vitals=vitals,
                       summary=_summary(conn, appt_id))


def create(conn: psycopg.Connection, user_id: int, body: AppointmentIn) -> int:
    if body.custom_disease_name and body.disease_choice != "OTHER":
        raise ApiError(400, "VALIDATION_FAILED", "custom_disease_name은 disease_choice=OTHER일 때만",
                       fields={"custom_disease_name": "not_allowed"})
    _not_past(body.appt_date, "appt_date")
    return _insert(conn, user_id, body)


def update(conn: psycopg.Connection, user_id: int, appt_id: int, body: AppointmentIn) -> None:
    old = _lock(conn, user_id, appt_id)
    if body.appt_date != old["appt_date"]:  # 지난 진료도 날짜를 그대로 두면 다른 칸은 고칠 수 있다
        _not_past(body.appt_date, "appt_date")
    custom = body.custom_disease_name if body.disease_choice == "OTHER" else None
    conn.execute(
        """UPDATE app.appointments SET kind = %s, hospital_text = %s, appt_date = %s, appt_time = %s, disease_choice = %s,
             custom_disease_name = %s, measurement_type = %s, prep_note = %s, updated_at = now(),
             started_at = CASE WHEN %s THEN NULL ELSE started_at END
           WHERE id = %s""",
        (body.kind, body.hospital_text, body.appt_date, body.appt_time, body.disease_choice, custom,
         MEASUREMENT.get(body.disease_choice), body.prep_note, body.appt_date > old["appt_date"], appt_id))


def delete(conn: psycopg.Connection, user_id: int, appt_id: int) -> None:
    if not conn.execute("DELETE FROM app.appointments WHERE id = %s AND user_id = %s", (appt_id, user_id)).rowcount:
        raise _not_found()


def start(conn: psycopg.Connection, user_id: int, appt_id: int) -> None:
    row = _lock(conn, user_id, appt_id)
    if row["started_at"] is not None:
        return
    if row["appt_date"] != today_kst():
        raise ApiError(409, "NOT_TODAY_APPOINTMENT", "오늘 진료가 아님")
    conn.execute("UPDATE app.appointments SET started_at = now(), updated_at = now() WHERE id = %s", (appt_id,))


def save_memo(conn: psycopg.Connection, user_id: int, appt_id: int, body: MemoIn) -> Memo:
    """보내지 않은 칸은 그대로 둔다(R5). 둘 다 비면 행을 지워 메모 전 상태로 돌린다.

    메모 항목은 받은 written_at을 지키고, 없으면(새 항목) 지금 시각을 붙인다.
    """
    _lock(conn, user_id, appt_id)
    old = conn.cursor(row_factory=dict_row).execute(
        "SELECT questions, memo FROM app.appointment_memos WHERE appointment_id = %s", (appt_id,)).fetchone()
    sent = {k: v or [] for k, v in body.model_dump(exclude_unset=True).items()}
    for item in sent.get("memo", []):
        item["written_at"] = item.get("written_at") or datetime.now(KST)
    new = Memo(**(old or {}) | sent)
    if not new.questions and not new.memo:
        conn.execute("DELETE FROM app.appointment_memos WHERE appointment_id = %s", (appt_id,))
    else:
        conn.execute(
            """INSERT INTO app.appointment_memos (appointment_id, user_id, questions, memo) VALUES (%s, %s, %s, %s)
               ON CONFLICT (appointment_id) DO UPDATE SET questions = EXCLUDED.questions, memo = EXCLUDED.memo,
                 updated_at = now()""", (appt_id, user_id, Jsonb(new.questions), Jsonb(new.model_dump(mode="json")["memo"])))
    return new


def save_bp(conn: psycopg.Connection, user_id: int, appt_id: int, body: BloodPressureIn) -> None:
    _save_vital(conn, user_id, appt_id, "BP", (body.systolic, body.diastolic, None, None, body.measured_at))


def save_glucose(conn: psycopg.Connection, user_id: int, appt_id: int, body: Glucose) -> None:
    _save_vital(conn, user_id, appt_id, "GLUCOSE", (None, None, body.glucose, body.context, None))


def save_summary(conn: psycopg.Connection, user_id: int, appt_id: int, body: VisitSummaryIn) -> VisitSummary:
    """요약과 다음 진료를 한 트랜잭션에서 저장한다. 다시 저장해도 다음 진료는 하나만 유지한다(M3)."""
    appt = _lock(conn, user_id, appt_id)
    if appt["appt_date"] > today_kst():
        raise ApiError(409, "FUTURE_APPOINTMENT", "아직 오지 않은 진료")
    linked = conn.cursor(row_factory=dict_row).execute(
        """SELECT n.* FROM app.visit_summaries s JOIN app.appointments n ON n.id = s.next_appointment_id
           WHERE s.appointment_id = %s FOR UPDATE OF n""", (appt_id,)).fetchone()
    next_id = linked and linked["id"]
    if body.next_appt_known == "KNOWN" and body.next_appt_date:
        # 다음 진료일이 지난 뒤 옛 요약을 고칠 때는 화면이 채워 보낸 같은 날짜를 받아 준다.
        if linked is None or linked["appt_date"] != body.next_appt_date:
            _not_past(body.next_appt_date, "next_appt_date")
        if linked is None:
            next_id = _insert(conn, user_id, AppointmentIn(
                kind="VISIT", hospital_text=appt["hospital_text"], appt_date=body.next_appt_date,
                appt_time=body.next_appt_time, disease_choice=appt["disease_choice"],
                custom_disease_name=appt["custom_disease_name"], prep_note=body.todo_note))
        elif linked["started_at"] is None:
            conn.execute("""UPDATE app.appointments SET appt_date = %s, appt_time = %s, prep_note = %s, updated_at = now()
                            WHERE id = %s""", (body.next_appt_date, body.next_appt_time, body.todo_note, next_id))
    conn.execute(
        """INSERT INTO app.visit_summaries (appointment_id, user_id, heard_explanation, med_change, next_appt_known,
                                            next_appointment_id, todo_note) VALUES (%s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (appointment_id) DO UPDATE SET heard_explanation = EXCLUDED.heard_explanation,
             med_change = EXCLUDED.med_change, next_appt_known = EXCLUDED.next_appt_known,
             next_appointment_id = EXCLUDED.next_appointment_id, todo_note = EXCLUDED.todo_note, updated_at = now()""",
        (appt_id, user_id, body.heard_explanation, body.med_change, body.next_appt_known, next_id, body.todo_note))
    return _summary(conn, appt_id)


def _summary(conn: psycopg.Connection, appt_id: int) -> VisitSummary | None:
    row = conn.cursor(row_factory=dict_row).execute(
        """SELECT s.*, n.id AS next_id, n.appt_date AS next_appt_date, n.appt_time AS next_appt_time
           FROM app.visit_summaries s LEFT JOIN app.appointments n ON n.id = s.next_appointment_id
           WHERE s.appointment_id = %s""", (appt_id,)).fetchone()
    if row is None:
        return None
    following = row["next_id"] and NextAppointment(id=row["next_id"], appt_date=row["next_appt_date"],
                                                   appt_time=row["next_appt_time"])
    return VisitSummary(**row, next_appointment=following)


def _save_vital(conn: psycopg.Connection, user_id: int, appt_id: int, kind: str, values: tuple) -> None:
    if _lock(conn, user_id, appt_id)["measurement_type"] != kind:
        raise ApiError(409, "MEASUREMENT_TYPE_MISMATCH", "그 진료에 없는 수치 칸")
    conn.execute(
        """INSERT INTO app.vital_measurements (user_id, appointment_id, type, systolic, diastolic, glucose,
                                               glucose_context, measured_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (appointment_id, type) DO UPDATE SET systolic = EXCLUDED.systolic, diastolic = EXCLUDED.diastolic,
             glucose = EXCLUDED.glucose, glucose_context = EXCLUDED.glucose_context,
             measured_at = EXCLUDED.measured_at, updated_at = now()""", (user_id, appt_id, kind, *values))


def _insert(conn: psycopg.Connection, user_id: int, body: AppointmentIn) -> int:
    return conn.execute(
        """INSERT INTO app.appointments (user_id, kind, hospital_text, appt_date, appt_time, disease_choice,
                                         custom_disease_name, measurement_type, prep_note)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (user_id, body.kind, body.hospital_text, body.appt_date, body.appt_time, body.disease_choice,
         body.custom_disease_name, MEASUREMENT.get(body.disease_choice), body.prep_note)).fetchone()[0]


def _lock(conn: psycopg.Connection, user_id: int, appt_id: int) -> dict:
    row = conn.cursor(row_factory=dict_row).execute(
        "SELECT * FROM app.appointments WHERE id = %s AND user_id = %s FOR UPDATE", (appt_id, user_id)).fetchone()
    if row is None:
        raise _not_found()
    return row


def _computed(row: dict) -> dict:
    today = today_kst()
    if row["has_summary"]:
        state = "SUMMARIZED"
    elif row["appt_date"] < today:
        state = "PAST_NO_SUMMARY"
    elif row["started_at"] is not None:
        state = "STARTED"
    elif row["appt_date"] == today:
        state = "TODAY"
    else:
        state = "MEMO_WRITTEN" if row["has_memo"] else "BEFORE_MEMO"
    return {"state": state, "days_left": (row["appt_date"] - today).days}


def _not_past(day: date, field: str) -> None:
    if day < today_kst():
        raise ApiError(400, "PAST_DATE", "오늘보다 과거 날짜", fields={field: "past"})


def _not_found() -> ApiError:
    return ApiError(404, "NOT_FOUND", "없거나 본인 기록이 아닌 진료")

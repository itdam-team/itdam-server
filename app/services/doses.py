"""복약 체크와 진행도(02-01, 02-03, 04-01). 지난 날짜는 그날 적용되던 일정으로 센다(R2 · R3)."""
from datetime import date, timedelta

import psycopg
from psycopg.rows import dict_row

from app.core.errors import ApiError
from app.core.kst import today_kst
from app.db import rows
from app.schemas.dose import DayDoses, DayProgress, DoseBundle, DoseCheckIn, DoseMedication, DoseSlot

DAY_SLOTS = ["MORNING", "LUNCH", "DINNER", "BEDTIME"]
MEALS = ["BEFORE", "WITH", "AFTER", "ANY"]


def _plans(conn: psycopg.Connection, user_id: int, start: date, end: date) -> list[dict]:
    """start~end에 걸치는 먹는 일정. first~last가 실제로 먹는 기간이고 last가 NULL이면 끝이 없다."""
    return conn.cursor(row_factory=dict_row).execute(
        """SELECT * FROM (
             SELECT m.id AS medication_id, m.name, m.dose_text, m.meal_relation, m.sort_order,
                    b.id AS bundle_id, b.name AS bundle_name, s.slots, s.is_prn,
                    GREATEST(s.valid_from, b.start_date) AS first,
                    LEAST(s.valid_to, b.start_date + s.duration_days - 1, b.deleted_on - 1, m.removed_on - 1) AS last
             FROM app.med_bundles b
             JOIN app.medications m ON m.bundle_id = b.id
             JOIN app.medication_schedules s ON s.medication_id = m.id
             WHERE b.user_id = %s) p
           WHERE first <= %s AND (last IS NULL OR (last >= %s AND last >= first))
           ORDER BY bundle_id, sort_order, medication_id""",
        (user_id, end, start)).fetchall()


def _on(plans: list[dict], day: date) -> list[dict]:
    return [p for p in plans if p["first"] <= day and (p["last"] is None or day <= p["last"])]


def _checks(conn: psycopg.Connection, user_id: int, start: date, end: date) -> set[tuple[date, int, str]]:
    return set(conn.execute(
        "SELECT dose_date, medication_id, slot FROM app.dose_checks WHERE user_id = %s AND dose_date BETWEEN %s AND %s",
        (user_id, start, end)).fetchall())


def progress(conn: psycopg.Connection, user_id: int, start: date, end: date) -> list[DayProgress]:
    plans, checks = _plans(conn, user_id, start, end), _checks(conn, user_id, start, end)
    appointments = {r[0] for r in conn.execute(
        "SELECT DISTINCT appt_date FROM app.appointments WHERE user_id = %s AND appt_date BETWEEN %s AND %s",
        (user_id, start, end)).fetchall()}
    today, out = today_kst(), []
    for n in range((end - start).days + 1):
        day = start + timedelta(days=n)
        due = [(day, p["medication_id"], slot) for p in _on(plans, day) if not p["is_prn"] for slot in p["slots"]]
        out.append(DayProgress(date=day, due_count=len(due), checked_count=sum(d in checks for d in due),
                               has_appointment=day in appointments, is_future=day > today))
    return out


def day_doses(conn: psycopg.Connection, user_id: int, day: date) -> DayDoses:
    plans = _on(_plans(conn, user_id, day, day), day)
    checked = {(med, slot) for _, med, slot in _checks(conn, user_id, day, day)}
    daily = [p for p in plans if not p["is_prn"]]
    slots = []
    for slot in DAY_SLOTS:
        due = [p for p in daily if slot in p["slots"]]
        if due:
            bundles = [_bundle([p for p in due if p["bundle_id"] == b], _prn(plans, b), slot, checked)
                       for b in dict.fromkeys(p["bundle_id"] for p in due)]
            slots.append(DoseSlot(slot=slot, checked=all(b.checked for b in bundles), bundles=bundles))
    with_daily = {p["bundle_id"] for p in daily}
    prn_only = [_bundle([], _prn(plans, b), None, checked)
                for b in dict.fromkeys(p["bundle_id"] for p in plans) if b not in with_daily]
    has_any = bool(plans) or conn.execute(
        "SELECT EXISTS (SELECT 1 FROM app.med_bundles WHERE user_id = %s AND deleted_on IS NULL)",
        (user_id,)).fetchone()[0]
    return DayDoses(date=day, progress=progress(conn, user_id, day, day)[0], editable=day <= today_kst(),
                    has_any_medication=has_any, slots=slots, prn_only_bundles=prn_only)


def _prn(plans: list[dict], bundle_id: int) -> list[dict]:
    return [p for p in plans if p["is_prn"] and p["bundle_id"] == bundle_id]


def _bundle(daily: list[dict], prn: list[dict], slot: str | None, checked: set[tuple[int, str]]) -> DoseBundle:
    """묶음 동그라미와 용법 칩은 매일 먹는 약 기준. 필요할 때 먹는 약만 있으면 그 약 기준으로 동그라미를 정한다."""
    def med(p: dict) -> DoseMedication:
        key = (p["medication_id"], "PRN" if p["is_prn"] else slot)
        return DoseMedication(medication_id=p["medication_id"], name=p["name"], dose_text=p["dose_text"],
                              is_prn=p["is_prn"], checked=key in checked)

    daily_meds, prn_meds = [med(p) for p in daily], [med(p) for p in prn]
    first = (daily or prn)[0]
    return DoseBundle(bundle_id=first["bundle_id"], name=first["bundle_name"],
                      meal_relations=sorted({p["meal_relation"] for p in daily} - {None}, key=MEALS.index),
                      checked=all(m.checked for m in daily_meds or prn_meds), has_prn=bool(prn),
                      medications=daily_meds + prn_meds)


def save_checks(conn: psycopg.Connection, user_id: int, body: DoseCheckIn) -> None:
    if body.date > today_kst():
        raise ApiError(409, "FUTURE_DATE", "앞으로의 날짜는 체크할 수 없음")
    rows.lock_user(conn, user_id)
    plans = _on(_plans(conn, user_id, body.date, body.date), body.date)
    targets, bundle_ids = _targets(conn, user_id, body, plans)
    prn_allowed = {p["medication_id"] for p in plans if p["is_prn"] and p["bundle_id"] in bundle_ids}
    if not set(body.prn_medication_ids) <= prn_allowed:
        raise ApiError(400, "VALIDATION_FAILED", "범위 안의 필요할 때 먹는 약이 아님",
                       fields={"prn_medication_ids": "out_of_scope"})
    targets |= {(m, "PRN") for m in body.prn_medication_ids}
    if not targets:
        raise ApiError(409, "MEDICATION_NOT_DUE", "그 날짜 · 시간대에 먹는 약이 없음")
    for med_id, slot in targets:
        if body.checked:
            conn.execute("""INSERT INTO app.dose_checks (user_id, medication_id, dose_date, slot) VALUES (%s, %s, %s, %s)
                            ON CONFLICT DO NOTHING""", (user_id, med_id, body.date, slot))
        else:
            conn.execute("DELETE FROM app.dose_checks WHERE medication_id = %s AND dose_date = %s AND slot = %s",
                         (med_id, body.date, slot))


def _targets(conn: psycopg.Connection, user_id: int, body: DoseCheckIn,
             plans: list[dict]) -> tuple[set[tuple[int, str]], set[int]]:
    """체크할 (약, 시간대)와, 함께 체크할 수 있는 PRN 약이 속한 묶음들."""
    in_slot = [p for p in plans if not p["is_prn"] and body.slot in p["slots"]]
    if body.scope == "SLOT":
        return {(p["medication_id"], body.slot) for p in in_slot}, {p["bundle_id"] for p in in_slot}
    if body.scope == "BUNDLE":
        _must_own(conn, user_id, "med_bundles", body.bundle_id)
        return {(p["medication_id"], body.slot) for p in in_slot if p["bundle_id"] == body.bundle_id}, {body.bundle_id}
    _must_own(conn, user_id, "medications", body.medication_id)
    plan = next((p for p in plans if p["medication_id"] == body.medication_id), None)
    slot = "PRN" if plan and plan["is_prn"] else body.slot
    if plan is None or slot not in plan["slots"]:
        raise ApiError(409, "MEDICATION_NOT_DUE", "그 날짜 · 시간대에 먹지 않는 약")
    return {(body.medication_id, slot)}, {plan["bundle_id"]}


def _must_own(conn: psycopg.Connection, user_id: int, table: str, row_id: int) -> None:
    if conn.execute(f"SELECT 1 FROM app.{table} WHERE id = %s AND user_id = %s", (row_id, user_id)).fetchone() is None:
        raise ApiError(404, "NOT_FOUND", "없거나 본인 기록이 아닌 약")

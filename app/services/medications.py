"""약 묶음(04-02 ~ 04-06). 먹는 일정은 적용 기간별로 쌓아 지난 날짜 기록을 지킨다(R3)."""
from datetime import date, timedelta

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.core.errors import ApiError
from app.core.kst import today_kst
from app.db import rows
from app.schemas.medication import Bundle, BundleIn, BundleUpdateIn, CurrentMedsIn, Medication, MedicationIn
from app.services import intake

SCHEDULE = {"slots", "duration_days", "continuous"}
# OCR 결과에서 채울 수 있는 칸 → (OCR 결과의 이름, 최대 길이)
OCR_FIELDS = {"ingredient_name": ("ingredient_name", 300), "strength": ("strength", 50),
              "instruction_raw": ("timing_raw", 500), "dose_columns_raw": ("dose_columns_raw", None)}


def list_bundles(conn: psycopg.Connection, user_id: int, bundle_id: int | None = None) -> list[Bundle]:
    """지우지 않은 묶음과 빼지 않은 약. 끝난 약도 들어 있다(ended)."""
    cur = conn.cursor(row_factory=dict_row)
    bundles = cur.execute(
        """SELECT * FROM app.med_bundles WHERE user_id = %s AND deleted_on IS NULL
           AND (%s::bigint IS NULL OR id = %s) ORDER BY id""", (user_id, bundle_id, bundle_id)).fetchall()
    meds = cur.execute(
        """SELECT m.*, s.slots, s.duration_days, s.continuous, s.is_prn, s.daily_times
           FROM app.medications m JOIN app.medication_schedules s ON s.medication_id = m.id AND s.valid_to IS NULL
           WHERE m.user_id = %s AND m.bundle_id = ANY(%s) AND m.removed_on IS NULL ORDER BY m.sort_order, m.id""",
        (user_id, [b["id"] for b in bundles])).fetchall()
    out = []
    for b in bundles:
        mine = [_medication(m, b["start_date"]) for m in meds if m["bundle_id"] == b["id"]]
        out.append(Bundle(**b, medication_count=len(mine), medications=mine))
    return out


def get_bundle(conn: psycopg.Connection, user_id: int, bundle_id: int) -> Bundle:
    found = list_bundles(conn, user_id, bundle_id)
    if not found:
        raise ApiError(404, "NOT_FOUND", "없거나 본인 기록이 아닌 묶음")
    return found[0]


def create_bundle(conn: psycopg.Connection, user_id: int, body: BundleIn, images: dict[str, str | None]) -> int:
    rows.lock_user(conn, user_id)
    ocr = _ocr_medications(conn, user_id, body.ocr_job_id) if body.ocr_job_id is not None else {}
    bundle_id = rows.insert(conn, user_id, "med_bundles", body.model_dump(exclude={"medications"}))
    for i, med in enumerate(body.medications):
        cols = _columns(med)
        if med.ocr_index is not None:
            if med.ocr_index not in ocr:
                raise ApiError(400, "VALIDATION_FAILED", "OCR 결과에 없는 약",
                               fields={f"medications.{i}.ocr_index": "unknown"})
            cols = _from_ocr(ocr[med.ocr_index], med) | cols | {"ocr_index": med.ocr_index}
        _add_medication(conn, user_id, bundle_id, i, med, cols, images)
    _fix_prn_only_notify(conn, bundle_id)
    if body.ocr_job_id is not None:
        conn.execute("UPDATE app.ocr_jobs SET image_object_key = NULL, result = NULL, purged_at = now() WHERE id = %s",
                     (body.ocr_job_id,))
    intake.set_answer(conn, user_id, "CURRENT_MEDS", "YES")
    return bundle_id


def update_bundle(conn: psycopg.Connection, user_id: int, bundle_id: int, body: BundleUpdateIn,
                  images: dict[str, str | None]) -> None:
    rows.lock_user(conn, user_id)
    cur = conn.cursor(row_factory=dict_row)
    bundle = cur.execute("SELECT * FROM app.med_bundles WHERE id = %s AND user_id = %s AND deleted_on IS NULL",
                         (bundle_id, user_id)).fetchone()
    if bundle is None:
        raise ApiError(404, "NOT_FOUND", "없거나 본인 기록이 아닌 묶음")
    saved = {m["id"]: m for m in cur.execute(
        "SELECT * FROM app.medications WHERE bundle_id = %s AND removed_on IS NULL", (bundle_id,)).fetchall()}
    ids = [m.id for m in body.medications if m.id is not None]
    rows.check_ids(ids, saved)
    rows.update(conn, "med_bundles", bundle, body.model_dump(exclude_unset=True, exclude={"medications"}))
    conn.execute("""UPDATE app.medications SET removed_on = %s, updated_at = now()
                    WHERE bundle_id = %s AND removed_on IS NULL AND id <> ALL(%s)""", (today_kst(), bundle_id, ids))
    for i, med in enumerate(body.medications):
        if med.id is None:
            _add_medication(conn, user_id, bundle_id, i, med, _columns(med), images)
        else:
            _edit_medication(conn, user_id, saved[med.id], med, {"sort_order": i}, images)
    _fix_prn_only_notify(conn, bundle_id)


def delete_bundles(conn: psycopg.Connection, user_id: int, bundle_id: int | None = None) -> int:
    """오늘부터 안 보이게 한다. 어제까지의 기록은 남는다. bundle_id가 없으면 전부. 지운 개수를 돌려준다."""
    rows.lock_user(conn, user_id)  # 다른 저장과 같은 순서로 잠가야 교착이 없다
    return conn.execute(
        """UPDATE app.med_bundles SET deleted_on = %s, updated_at = now()
           WHERE user_id = %s AND deleted_on IS NULL AND (%s::bigint IS NULL OR id = %s)""",
        (today_kst(), user_id, bundle_id, bundle_id)).rowcount


def update_medication(conn: psycopg.Connection, user_id: int, medication_id: int, body: MedicationIn,
                      images: dict[str, str | None]) -> Medication:
    rows.lock_user(conn, user_id)
    row = conn.cursor(row_factory=dict_row).execute(
        """SELECT m.* FROM app.medications m JOIN app.med_bundles b ON b.id = m.bundle_id
           WHERE m.id = %s AND m.user_id = %s AND m.removed_on IS NULL AND b.deleted_on IS NULL""",
        (medication_id, user_id)).fetchone()
    if row is None:
        raise ApiError(404, "NOT_FOUND", "없거나 본인 기록이 아닌 약")
    _edit_medication(conn, user_id, row, body, {}, images)
    _fix_prn_only_notify(conn, row["bundle_id"])
    return next(m for m in get_bundle(conn, user_id, row["bundle_id"]).medications if m.id == medication_id)


def save_current_meds(conn: psycopg.Connection, user_id: int, body: CurrentMedsIn) -> None:
    rows.lock_user(conn, user_id)
    if body.answer in ("NO", "DONT_KNOW"):
        if body.delete_registered_bundles:
            delete_bundles(conn, user_id)
        count = conn.execute("SELECT count(*) FROM app.med_bundles WHERE user_id = %s AND deleted_on IS NULL",
                             (user_id,)).fetchone()[0]
        if count:
            raise ApiError(409, "BUNDLES_EXIST", "등록된 약 묶음이 있음", details={"bundle_count": count})
    intake.set_answer(conn, user_id, "CURRENT_MEDS", body.answer)


def _medication(row: dict, start_date: date) -> Medication:
    end = None if row["continuous"] else start_date + timedelta(days=row["duration_days"] - 1)
    return Medication(**row, end_date=end, ended=end is not None and end < today_kst())


def _columns(med: MedicationIn) -> dict:
    """medications 표의 칸 중 앱이 보낸 것만(R5). 먹는 일정은 따로 저장한다."""
    cols = med.model_dump(exclude_unset=True, exclude={"id", "ocr_index"} | SCHEDULE)
    if cols.get("dose_columns_raw") is not None:
        cols["dose_columns_raw"] = Jsonb(cols["dose_columns_raw"])
    return cols


def saved_item_seqs(conn: psycopg.Connection, user_id: int, medication_ids: list[int]) -> dict[int, str | None]:
    """이미 저장된 약의 품목번호. 바뀌지 않은 약은 이미지를 다시 찾지 않으려고 쓴다."""
    return dict(conn.execute("SELECT id, mfds_item_seq FROM app.medications WHERE user_id = %s AND id = ANY(%s)",
                             (user_id, medication_ids)).fetchall())


def images_to_fetch(meds: list[MedicationIn], saved: dict[int, str | None]) -> list[str]:
    """새 약이거나 품목번호가 바뀐 약의 품목번호."""
    return [m.mfds_item_seq for m in meds
            if m.mfds_item_seq and (m.id is None or saved.get(m.id) != m.mfds_item_seq)]


def _add_medication(conn: psycopg.Connection, user_id: int, bundle_id: int, order: int, med: MedicationIn,
                    cols: dict, images: dict[str, str | None]) -> None:
    image = images.get(med.mfds_item_seq) if med.mfds_item_seq else None
    med_id = rows.insert(conn, user_id, "medications",
                         cols | {"bundle_id": bundle_id, "sort_order": order, "image_url": image})
    # 첫 일정은 묶음의 start_date부터 적용되도록 가장 이른 날짜로 둔다.
    _add_schedule(conn, user_id, med_id, date.min, med)


def _edit_medication(conn: psycopg.Connection, user_id: int, row: dict, med: MedicationIn, extra: dict,
                     images: dict[str, str | None]) -> None:
    cols = _columns(med) | extra
    if "mfds_item_seq" in cols and cols["mfds_item_seq"] != row["mfds_item_seq"]:
        cols["image_url"] = images.get(cols["mfds_item_seq"]) if cols["mfds_item_seq"] else None
    if med.dose_columns_raw == row["dose_columns_raw"]:
        cols.pop("dose_columns_raw", None)  # Jsonb끼리는 같은지 비교되지 않아 여기서 뺀다
    rows.update(conn, "medications", row, cols)

    today = today_kst()
    now = conn.cursor(row_factory=dict_row).execute(
        "SELECT * FROM app.medication_schedules WHERE medication_id = %s AND valid_to IS NULL", (row["id"],)).fetchone()
    if (now["slots"], now["duration_days"], now["continuous"]) == (med.slots, med.duration_days, med.continuous):
        return
    if now["valid_from"] == today:
        conn.execute("UPDATE app.medication_schedules SET slots = %s, duration_days = %s, continuous = %s WHERE id = %s",
                     (med.slots, med.duration_days, med.continuous, now["id"]))
    else:
        conn.execute("UPDATE app.medication_schedules SET valid_to = %s WHERE id = %s",
                     (today - timedelta(days=1), now["id"]))
        _add_schedule(conn, user_id, row["id"], today, med)


def _add_schedule(conn: psycopg.Connection, user_id: int, med_id: int, valid_from: date, med: MedicationIn) -> None:
    conn.execute(
        """INSERT INTO app.medication_schedules (user_id, medication_id, valid_from, slots, duration_days, continuous)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (user_id, med_id, valid_from, med.slots, med.duration_days, med.continuous))


def _fix_prn_only_notify(conn: psycopg.Connection, bundle_id: int) -> None:
    """필요할 때 먹는 약만 남은 묶음은 알림을 끈다."""
    conn.execute(
        """UPDATE app.med_bundles b SET notify = false WHERE id = %s AND notify AND NOT EXISTS (
             SELECT 1 FROM app.medications m JOIN app.medication_schedules s ON s.medication_id = m.id
             WHERE m.bundle_id = b.id AND m.removed_on IS NULL AND s.valid_to IS NULL AND NOT s.is_prn)""",
        (bundle_id,))


def _ocr_medications(conn: psycopg.Connection, user_id: int, job_id: int) -> dict[int, dict]:
    job = conn.execute(
        """SELECT status, result, purged_at IS NOT NULL OR expires_at < now() FROM app.ocr_jobs
           WHERE id = %s AND user_id = %s FOR UPDATE""", (job_id, user_id)).fetchone()
    if job is None:
        raise ApiError(404, "NOT_FOUND", "없거나 본인 기록이 아닌 OCR")
    status, result, gone = job
    if gone:
        raise ApiError(409, "OCR_JOB_EXPIRED", "이미 지워진 OCR 결과")
    if status != "DONE":
        raise ApiError(409, "OCR_NOT_READY", "읽기가 끝나지 않았거나 실패한 OCR")
    return {m["index"]: m for m in (result or {}).get("medications", [])}


def _from_ocr(ocr: dict, med: MedicationIn) -> dict:
    cols = {}
    for col, (key, max_length) in OCR_FIELDS.items():
        value = ocr.get(key)
        if value is not None and col not in med.model_fields_set:
            cols[col] = value[:max_length] if max_length else Jsonb(value)
    return cols

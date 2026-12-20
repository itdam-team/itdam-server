"""문진(01-04 ~ 01-10). 명세 R3(id 유지) · R4(건너뛰기) · R5(보내지 않은 칸 유지)."""
from typing import NamedTuple

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from pydantic import BaseModel

from app.core.errors import ApiError
from app.schemas.intake import (
    Admission,
    Answer,
    AnswerIn,
    Diagnosis,
    DiagnosisIn,
    DrugReaction,
    Implant,
    IntakeItemStatus,
    IntakeOverview,
    Surgery,
)

# 체크리스트 항목 → 그 항목을 이루는 질문
CHECKLIST = {
    "DIAGNOSIS": ["DIAGNOSIS"],
    "DRUG_REACTION": ["DRUG_REACTION"],
    "SURGERY_ADMISSION": ["SURGERY", "ADMISSION", "IMPLANT"],
    "CURRENT_MEDS": ["CURRENT_MEDS"],
}


def overview(conn: psycopg.Connection, user_id: int) -> IntakeOverview:
    answers = dict(conn.execute("SELECT question, answer FROM app.intake_answers WHERE user_id = %s",
                                (user_id,)).fetchall())
    items = []
    for item, questions in CHECKLIST.items():
        got = {answers.get(q) for q in questions}
        status = "UNANSWERED" if None in got else "SKIPPED" if got == {"SKIPPED"} else "ANSWERED"
        items.append(IntakeItemStatus(item=item, status=status))
    unanswered = [i.item for i in items if i.status == "UNANSWERED"]
    return IntakeOverview(items=items, completed_count=len(items) - len(unanswered),
                          next_unanswered=unanswered[0] if unanswered else None)


class ListQuestion(NamedTuple):
    question: str
    table: str
    item: type[BaseModel]
    skip_next: tuple[str, ...] = ()  # 건너뛰면 답이 없을 때만 함께 SKIPPED로 채우는 뒤쪽 화면(R4)


DRUG_REACTIONS = ListQuestion("DRUG_REACTION", "drug_reactions", DrugReaction)
SURGERIES = ListQuestion("SURGERY", "surgeries", Surgery, ("ADMISSION", "IMPLANT"))
ADMISSIONS = ListQuestion("ADMISSION", "admissions", Admission, ("IMPLANT",))
IMPLANTS = ListQuestion("IMPLANT", "implants", Implant)


def get_list(conn: psycopg.Connection, user_id: int, q: ListQuestion) -> Answer:
    return Answer[q.item](answer=_answer(conn, user_id, q.question),
                          items=[q.item(**_with_period(r)) for r in _rows(conn, user_id, q.table)])


def save_list(conn: psycopg.Connection, user_id: int, q: ListQuestion, body: AnswerIn) -> None:
    if not _save_answer(conn, user_id, q.question, body, q.skip_next):
        return
    items = body.items if body.answer == "YES" else []
    rows = {r["id"]: r for r in _rows(conn, user_id, q.table)}
    ids = [i.id for i in items if i.id is not None]
    _check_ids(ids, rows)
    conn.execute(sql.SQL("DELETE FROM {} WHERE user_id = %s AND id <> ALL(%s)").format(sql.Identifier("app", q.table)),
                 (user_id, ids))
    for item in items:
        _write(conn, user_id, q.table, rows.get(item.id), _columns(item))


def _answer(conn: psycopg.Connection, user_id: int, question: str) -> str | None:
    row = conn.execute("SELECT answer FROM app.intake_answers WHERE user_id = %s AND question = %s",
                       (user_id, question)).fetchone()
    return row and row[0]


def _save_answer(conn: psycopg.Connection, user_id: int, question: str, body: AnswerIn,
                 skip_next: tuple[str, ...] = ()) -> bool:
    """답을 저장하고, 하위 기록도 고쳐야 하면 True. SKIPPED는 YES를 덮지 않고 기록도 건드리지 않는다(R4)."""
    if body.answer == "YES" and not body.items:
        raise ApiError(400, "VALIDATION_FAILED", "YES인데 항목이 없음", fields={"items": "required"})
    # 같은 사용자의 동시 저장이 서로의 목록을 덮지 않도록 잠근다.
    conn.execute("SELECT 1 FROM app.users WHERE id = %s FOR UPDATE", (user_id,))
    conn.execute(
        """INSERT INTO app.intake_answers AS a (user_id, question, answer) VALUES (%s, %s, %s)
           ON CONFLICT (user_id, question) DO UPDATE SET answer = EXCLUDED.answer, answered_at = now()
           WHERE a.answer <> EXCLUDED.answer AND NOT (a.answer = 'YES' AND EXCLUDED.answer = 'SKIPPED')""",
        (user_id, question, body.answer))
    if body.answer != "SKIPPED":
        return True
    for q in skip_next:
        conn.execute("""INSERT INTO app.intake_answers (user_id, question, answer) VALUES (%s, %s, 'SKIPPED')
                        ON CONFLICT DO NOTHING""", (user_id, q))
    return False


def _rows(conn: psycopg.Connection, user_id: int, table: str) -> list[dict]:
    return conn.cursor(row_factory=dict_row).execute(
        sql.SQL("SELECT * FROM {} WHERE user_id = %s ORDER BY id").format(sql.Identifier("app", table)),
        (user_id,)).fetchall()


def _check_ids(ids: list[int], rows: dict[int, dict]) -> None:
    if len(set(ids)) != len(ids):
        raise ApiError(400, "VALIDATION_FAILED", "같은 항목이 두 번 옴", fields={"items": "duplicate"})
    if not set(ids) <= rows.keys():
        raise ApiError(404, "NOT_FOUND", "없거나 본인 기록이 아닌 항목 id")


def _with_period(row: dict) -> dict:
    kind = row.get("period_type")
    return row | {"period": {"type": kind, "year": row["period_year"]} if kind else None}


def _columns(item: BaseModel) -> dict:
    """보낸 칸만 표의 컬럼으로 바꾼다(R5)."""
    cols = item.model_dump(exclude_unset=True, exclude={"id"})
    if "period" in cols:
        period = cols.pop("period") or {}
        cols |= {"period_type": period.get("type"), "period_year": period.get("year")}
    return cols


def _write(conn: psycopg.Connection, user_id: int, table: str, row: dict | None, cols: dict) -> None:
    """row가 없으면 추가, 있으면 바뀐 칸만 수정. 그대로면 건강 카드의 마지막 수정일이 바뀌지 않게 둔다."""
    name = sql.Identifier("app", table)
    if row is None:
        cols = {"user_id": user_id} | cols
        conn.execute(sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            name, sql.SQL(", ").join(map(sql.Identifier, cols)), sql.SQL(", ").join(sql.Placeholder() * len(cols))),
            list(cols.values()))
        return
    changed = {c: v for c, v in cols.items() if row[c] != v}
    if changed:
        conn.execute(sql.SQL("UPDATE {} SET {}, updated_at = now() WHERE id = %s").format(
            name, sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(c)) for c in changed)),
            [*changed.values(), row["id"]])


def get_diagnoses(conn: psycopg.Connection, user_id: int) -> Answer[Diagnosis]:
    names = _disease_names(conn)
    items = []
    for r in _rows(conn, user_id, "user_diagnoses"):
        if r["deleted_at"] is None:
            complete = bool(r["period_type"] and (r["hospital_name"] or r["hospital_unknown"]) and r["treatment_status"])
            items.append(Diagnosis(**_with_period(r), name=names.get(r["disease_code"]) or r["custom_name"],
                                   complete=complete))
    return Answer[Diagnosis](answer=_answer(conn, user_id, "DIAGNOSIS"), items=items)


def save_diagnoses(conn: psycopg.Connection, user_id: int, body: AnswerIn[DiagnosisIn]) -> None:
    if not _save_answer(conn, user_id, "DIAGNOSIS", body):
        return
    items = body.items if body.answer == "YES" else []
    names = _disease_names(conn)
    rows = {r["id"]: r for r in _rows(conn, user_id, "user_diagnoses")}  # 숨긴 기록 포함
    matched = [_match_diagnosis(i, item, rows, names) for i, item in enumerate(items)]
    _check_ids([r["id"] for r in matched if r], rows)
    new = [item.disease_code or _same_name(item.custom_name) for item, row in zip(items, matched) if row is None]
    if len(set(new)) != len(new):
        raise ApiError(400, "VALIDATION_FAILED", "같은 병이 두 번 옴", fields={"items": "duplicate"})

    conn.execute("""UPDATE app.user_diagnoses SET deleted_at = now(), updated_at = now()
                    WHERE user_id = %s AND deleted_at IS NULL AND id <> ALL(%s)""",
                 (user_id, [r["id"] for r in matched if r]))
    for item, row in zip(items, matched):
        cols = {c: v for c, v in _columns(item).items() if v is not None or c not in ("disease_code", "custom_name")}
        # DB 규칙: "병원을 몰라요"와 병원 이름은 함께 있을 수 없다.
        if cols.get("hospital_unknown"):
            cols["hospital_name"] = None
        elif cols.get("hospital_name"):
            cols["hospital_unknown"] = False
        _write(conn, user_id, "user_diagnoses", row, cols | {"deleted_at": None})


def _disease_names(conn: psycopg.Connection) -> dict[str, str]:
    return dict(conn.execute("SELECT code, name_ko FROM ref.disease_master").fetchall())


def _same_name(name: str) -> str:
    return "".join(name.split())


def _match_diagnosis(i: int, item: DiagnosisIn, rows: dict[int, dict], names: dict[str, str]) -> dict | None:
    """이 항목이 가리키는 기존 기록. id가 없으면 같은 병의 기록(숨긴 것 포함)을 되살려 쓴다(R3)."""
    if item.disease_code is not None and item.disease_code not in names:
        raise ApiError(400, "VALIDATION_FAILED", "없는 병 코드", fields={f"items.{i}.disease_code": "unknown"})
    if item.id is not None:
        _check_ids([item.id], rows)
        row = rows[item.id]
        # 다른 병으로 바꾸면 이전 병의 시기·병원이 남으므로 막는다. 직접 입력한 이름은 고칠 수 있다.
        if (item.disease_code or row["disease_code"]) != row["disease_code"] or (item.custom_name and row["disease_code"]):
            raise ApiError(400, "VALIDATION_FAILED", "기존 기록의 병은 바꿀 수 없음", fields={f"items.{i}.id": "disease_mismatch"})
        return row
    if item.disease_code is not None:
        same = [r for r in rows.values() if r["disease_code"] == item.disease_code]
    else:
        same = [r for r in rows.values()
                if r["disease_code"] is None and _same_name(r["custom_name"]) == _same_name(item.custom_name)]
    return min(same, key=lambda r: r["deleted_at"] is not None, default=None)

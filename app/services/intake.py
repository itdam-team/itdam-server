"""문진(01-04 ~ 01-10). 명세 R3(id 유지) · R4(건너뛰기) · R5(보내지 않은 칸 유지)."""
import psycopg

from app.schemas.intake import IntakeItemStatus, IntakeOverview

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

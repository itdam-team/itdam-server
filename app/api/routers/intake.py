from fastapi import APIRouter
from psycopg.rows import dict_row

from app.api.deps import AuthClaims, check_session
from app.db.session import user_transaction
from app.schemas.intake import (
    Admission,
    Answer,
    AnswerIn,
    Diagnosis,
    DiagnosisIn,
    Disease,
    DrugReaction,
    Implant,
    IntakeOverview,
    Surgery,
)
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


def _get(auth: tuple[int, int], q: intake.ListQuestion) -> Answer:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return intake.get_list(conn, user_id, q)


def _put(auth: tuple[int, int], q: intake.ListQuestion, body: AnswerIn) -> Answer:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        intake.save_list(conn, user_id, q, body)
        return intake.get_list(conn, user_id, q)


@router.get("/intake/drug-reactions", response_model=Answer[DrugReaction], summary="약 반응 (01-07)")
def get_drug_reactions(auth: AuthClaims) -> Answer[DrugReaction]:
    return _get(auth, intake.DRUG_REACTIONS)


@router.put("/intake/drug-reactions", response_model=Answer[DrugReaction], summary="약 반응 저장 (01-07)")
def put_drug_reactions(body: AnswerIn[DrugReaction], auth: AuthClaims) -> Answer[DrugReaction]:
    return _put(auth, intake.DRUG_REACTIONS, body)


@router.get("/intake/surgeries", response_model=Answer[Surgery], summary="수술 (01-08)")
def get_surgeries(auth: AuthClaims) -> Answer[Surgery]:
    return _get(auth, intake.SURGERIES)


@router.put("/intake/surgeries", response_model=Answer[Surgery], summary="수술 저장 (01-08)")
def put_surgeries(body: AnswerIn[Surgery], auth: AuthClaims) -> Answer[Surgery]:
    return _put(auth, intake.SURGERIES, body)


@router.get("/intake/admissions", response_model=Answer[Admission], summary="입원 (01-09)")
def get_admissions(auth: AuthClaims) -> Answer[Admission]:
    return _get(auth, intake.ADMISSIONS)


@router.put("/intake/admissions", response_model=Answer[Admission], summary="입원 저장 (01-09)")
def put_admissions(body: AnswerIn[Admission], auth: AuthClaims) -> Answer[Admission]:
    return _put(auth, intake.ADMISSIONS, body)


@router.get("/intake/implants", response_model=Answer[Implant], summary="몸 안의 의료기구 (01-10)")
def get_implants(auth: AuthClaims) -> Answer[Implant]:
    return _get(auth, intake.IMPLANTS)


@router.put("/intake/implants", response_model=Answer[Implant], summary="몸 안의 의료기구 저장 (01-10)")
def put_implants(body: AnswerIn[Implant], auth: AuthClaims) -> Answer[Implant]:
    return _put(auth, intake.IMPLANTS, body)


@router.get("/intake/diagnoses", response_model=Answer[Diagnosis], summary="진단받은 병 (01-05, 01-06)")
def get_diagnoses(auth: AuthClaims) -> Answer[Diagnosis]:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return intake.get_diagnoses(conn, user_id)


@router.put("/intake/diagnoses", response_model=Answer[Diagnosis], summary="진단받은 병 저장 (01-05, 01-06)")
def put_diagnoses(body: AnswerIn[DiagnosisIn], auth: AuthClaims) -> Answer[Diagnosis]:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        intake.save_diagnoses(conn, user_id, body)
        return intake.get_diagnoses(conn, user_id)

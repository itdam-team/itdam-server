from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api.deps import AuthClaims, IdPath, check_session
from app.core.errors import ApiError
from app.db.session import user_transaction
from app.schemas.medication import (
    Bundle,
    BundleIn,
    BundleUpdateIn,
    CurrentMeds,
    CurrentMedsIn,
    DrugCandidate,
    DrugSearchIn,
    Medication,
    MedicationIn,
)
from app.services import drugs, intake, medications

router = APIRouter()


@router.get("/med-bundles", response_model=list[Bundle], tags=["medications"], summary="먹는 약 목록 (04-02)")
def get_bundles(auth: AuthClaims, include_ended: bool = True) -> list[Bundle]:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        bundles = medications.list_bundles(conn, user_id)
    if not include_ended:
        for b in bundles:
            b.medications = [m for m in b.medications if not m.ended]
            b.medication_count = len(b.medications)
        bundles = [b for b in bundles if b.medications]
    return bundles


@router.post("/med-bundles", response_model=Bundle, status_code=201, tags=["medications"], summary="약 묶음 등록 (04-05)")
def post_bundle(body: BundleIn, auth: AuthClaims) -> Bundle:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
    images = drugs.image_urls(medications.images_to_fetch(body.medications, {}))
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return medications.get_bundle(conn, user_id, medications.create_bundle(conn, user_id, body, images))


@router.get("/med-bundles/{id}", response_model=Bundle, tags=["medications"], summary="묶음 하나 (04-05)")
def get_bundle(id: IdPath, auth: AuthClaims) -> Bundle:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return medications.get_bundle(conn, user_id, id)


@router.put("/med-bundles/{id}", response_model=Bundle, tags=["medications"], summary="묶음 전체 수정 (01-12, 04-05)")
def put_bundle(id: IdPath, body: BundleUpdateIn, auth: AuthClaims) -> Bundle:
    user_id, session_id = auth
    images = _images(user_id, session_id, body.medications)
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        medications.update_bundle(conn, user_id, id, body, images)
        return medications.get_bundle(conn, user_id, id)


@router.delete("/med-bundles/{id}", status_code=204, tags=["medications"], summary="묶음 삭제 (01-12)")
def delete_bundle(id: IdPath, auth: AuthClaims) -> Response:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        if not medications.delete_bundles(conn, user_id, id):
            raise ApiError(404, "NOT_FOUND", "없거나 본인 기록이 아닌 묶음")
    return Response(status_code=204)


@router.put("/medications/{id}", response_model=Medication, tags=["medications"], summary="약 하나 수정 (04-06)")
def put_medication(id: IdPath, body: MedicationIn, auth: AuthClaims) -> Medication:
    user_id, session_id = auth
    images = _images(user_id, session_id, [body.model_copy(update={"id": id})])
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return medications.update_medication(conn, user_id, id, body, images)


def _images(user_id: int, session_id: int, meds: list[MedicationIn]) -> dict[str, str | None]:
    """세션을 확인하고, 새로 저장할 약 이미지를 트랜잭션 밖에서 찾는다."""
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        saved = medications.saved_item_seqs(conn, user_id, [m.id for m in meds if m.id is not None])
    return drugs.image_urls(medications.images_to_fetch(meds, saved))


@router.get("/intake/current-meds", response_model=CurrentMeds, tags=["intake"], summary="지금 먹는 약 답과 묶음 (01-12)")
def get_current_meds(auth: AuthClaims) -> CurrentMeds:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return CurrentMeds(answer=intake.get_answer(conn, user_id, "CURRENT_MEDS"),
                           bundles=medications.list_bundles(conn, user_id))


@router.put("/intake/current-meds", status_code=204, tags=["intake"], summary="지금 먹는 약 답 저장 (01-12)")
def put_current_meds(body: CurrentMedsIn, auth: AuthClaims) -> Response:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        medications.save_current_meds(conn, user_id, body)
    return Response(status_code=204)


@router.post("/drug-search", response_model=list[DrugCandidate], tags=["medications"], summary="약 이름 검색 후보 (04-06)")
def post_drug_search(body: DrugSearchIn, auth: AuthClaims) -> list[DrugCandidate]:
    """검색어(건강정보)가 접속 로그의 주소에 남지 않도록 본문으로 받는다."""
    return get_drug_search(auth, body.q, body.limit)


@router.get("/drug-search", response_model=list[DrugCandidate], tags=["medications"], deprecated=True,
            summary="약 이름 검색 후보 (앱이 POST로 바꾸면 삭제)")
def get_drug_search(auth: AuthClaims, q: Annotated[str, Query(min_length=2, max_length=50)],
                    limit: Annotated[int, Query(ge=1, le=20)] = 10) -> list[DrugCandidate]:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
    return drugs.search(q, limit)

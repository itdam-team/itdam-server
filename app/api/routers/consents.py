import psycopg
from fastapi import APIRouter, Response
from psycopg.rows import dict_row

from app.api.deps import AuthClaims, check_session
from app.core.errors import ApiError
from app.db.session import connect, user_transaction
from app.schemas.consent import Consent, ConsentDoc, ConsentsIn, ConsentType
from app.services import card, consents

router = APIRouter(tags=["me"])

SIGNUP_CONSENTS = {"AGE_OVER_14", "TERMS", "PRIVACY", "HEALTH_DATA"}


def _current_docs(conn: psycopg.Connection) -> list[ConsentDoc]:
    rows = conn.cursor(row_factory=dict_row).execute(
        """SELECT * FROM (
             SELECT DISTINCT ON (consent_type) consent_type AS type, version, title, required, url
             FROM ref.consent_documents WHERE effective_at <= now()
             ORDER BY consent_type, effective_at DESC) d
           ORDER BY array_position(ARRAY['TERMS','PRIVACY','HEALTH_DATA','DOCTOR_VIEW'], type::text)"""
    ).fetchall()
    return [ConsentDoc(**r) for r in rows]


@router.get("/consent-docs", response_model=list[ConsentDoc], summary="동의 문서 현재 버전과 본문 주소")
def get_consent_docs() -> list[ConsentDoc]:
    with connect() as conn:
        return _current_docs(conn)


@router.get("/me/consents", response_model=list[Consent], summary="현재 동의 상태 (06-01)")
def get_consents(auth: AuthClaims) -> list[Consent]:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id, require_done=False)
        return consents.current(conn, user_id)


@router.post("/me/consents", response_model=list[Consent], summary="동의 저장 (01-02, 05-03)")
def post_consents(body: ConsentsIn, auth: AuthClaims) -> list[Consent]:
    user_id, session_id = auth
    items = {i.type: i.doc_version for i in body.items}
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id, require_done=False)
        signup = set(items) != {"DOCTOR_VIEW"}
        if signup and not SIGNUP_CONSENTS <= set(items):
            raise ApiError(400, "REQUIRED_CONSENTS_MISSING", "가입 동의 4개를 한 번에 보내야 함")
        if len(items) != len(body.items) or (signup and "DOCTOR_VIEW" in items):
            raise ApiError(400, "VALIDATION_FAILED", "중복 항목이 있거나 DOCTOR_VIEW를 가입 동의와 함께 보냄",
                           fields={"items": "invalid"})
        # 사용자가 본 문서와 기록되는 버전이 같아야 하므로 현재 버전만 받는다.
        versions = {d.type: d.version for d in _current_docs(conn)} | {"AGE_OVER_14": "n/a"}
        wrong = {f"items.{i}.doc_version": "not_current" for i, item in enumerate(body.items)
                 if versions.get(item.type) != item.doc_version}
        if wrong:
            raise ApiError(400, "VALIDATION_FAILED", "현재 동의 문서 버전이 아님", fields=wrong)

        # 같은 사용자의 동시 요청이 동의를 두 번 넣지 않도록 잠근다.
        conn.execute("SELECT 1 FROM app.users WHERE id = %s FOR UPDATE", (user_id,))
        agreed = {(c.type, c.doc_version) for c in consents.current(conn, user_id)}
        for item in items.items():
            if item not in agreed:
                conn.execute("INSERT INTO app.user_consents (user_id, consent_type, doc_version) VALUES (%s, %s, %s)",
                             (user_id, *item))
        if signup:
            conn.execute("""UPDATE app.users SET signup_step = 'PROFILE', updated_at = now()
                            WHERE id = %s AND signup_step = 'CONSENT'""", (user_id,))
        return consents.current(conn, user_id)


@router.delete("/me/consents/{type}", status_code=204, summary="동의 철회 (05-03)")
def delete_consent(type: ConsentType, auth: AuthClaims) -> Response:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        if type != "DOCTOR_VIEW":
            raise ApiError(400, "CONSENT_NOT_WITHDRAWABLE", "의료진 열람 동의만 철회할 수 있음")
        conn.execute("SELECT 1 FROM app.users WHERE id = %s FOR UPDATE", (user_id,))
        conn.execute("""UPDATE app.user_consents SET withdrawn_at = now()
                        WHERE user_id = %s AND consent_type = %s AND withdrawn_at IS NULL""", (user_id, type))
        card.revoke_links(conn, user_id)
    return Response(status_code=204)

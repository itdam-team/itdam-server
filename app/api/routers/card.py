from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.deps import AuthClaims, check_session
from app.core.errors import ApiError
from app.db.session import user_transaction
from app.schemas.card import HealthCard, ShareLink, ShareSettings, ShareSettingsIn
from app.services import card

router = APIRouter()

NO_STORE = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex"}


@router.get("/health-card", response_model=HealthCard, tags=["health-card"], summary="건강 카드 (05-01)")
def get_health_card(auth: AuthClaims) -> HealthCard:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return card.health_card(conn, user_id)


@router.post("/share-links", response_model=ShareLink, status_code=201, tags=["health-card"],
             summary="QR 열람 링크 발급 (05-01, 03-06)")
def post_share_link(auth: AuthClaims) -> ShareLink:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return card.issue_link(conn, user_id)


@router.get("/share-settings", response_model=ShareSettings, tags=["health-card"], summary="공개 설정 (05-03)")
def get_share_settings(auth: AuthClaims) -> ShareSettings:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        return card.get_settings_for(conn, user_id)


@router.put("/share-settings", response_model=ShareSettings, tags=["health-card"], summary="공개 항목 저장 (05-03)")
def put_share_settings(body: ShareSettingsIn, auth: AuthClaims) -> ShareSettings:
    user_id, session_id = auth
    with user_transaction(user_id, session_id) as conn:
        check_session(conn, session_id)
        card.save_settings(conn, user_id, body)
        return card.get_settings_for(conn, user_id)


@router.get("/public/reports/{token}", tags=["public"], summary="웹 레포트 데이터 (05-02, 로그인 없음)")
def get_public_report(token: str) -> JSONResponse:
    report = card.public_report(token)
    if report is None:
        raise ApiError(410, "SHARE_LINK_UNAVAILABLE", "열람할 수 없는 페이지", headers=NO_STORE)
    return JSONResponse(report, headers=NO_STORE)

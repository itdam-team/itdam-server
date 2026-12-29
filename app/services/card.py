"""건강 카드와 QR 공유(05-01 ~ 05-03). 항목 상태 규칙은 DB의 sec.public_card(웹 레포트)와 같아야 한다."""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import psycopg
from psycopg.rows import dict_row

from app.core.config import get_settings
from app.core.errors import ApiError
from app.core.kst import KST
from app.db import rows
from app.db.session import connect_web
from app.schemas.card import (
    CardIntake,
    Diagnoses,
    DoctorViewConsent,
    DrugReactions,
    HealthCard,
    History,
    Medications,
    ShareLink,
    ShareSettings,
    ShareSettingsIn,
)
from app.services import appointments, consents, intake, medications

NOTICE = "본인이 입력한 내용입니다 · 의료진 미확인"


def health_card(conn: psycopg.Connection, user_id: int) -> HealthCard:
    profile = conn.cursor(row_factory=dict_row).execute(
        "SELECT * FROM app.user_profiles WHERE user_id = %s", (user_id,)).fetchone()
    updated = conn.execute("SELECT coalesce(health_updated_at, created_at) FROM app.users WHERE id = %s",
                           (user_id,)).fetchone()[0]
    diagnoses = intake.get_diagnoses(conn, user_id)
    reactions = intake.get_list(conn, user_id, intake.DRUG_REACTIONS)
    past = [intake.get_list(conn, user_id, q) for q in (intake.SURGERIES, intake.ADMISSIONS, intake.IMPLANTS)]
    bundles = medications.list_bundles(conn, user_id)
    taking = [m for b in bundles for m in b.medications if not m.ended]
    names = [r.drug_name for r in reactions.items if r.drug_name]
    overview = intake.overview(conn, user_id)
    return HealthCard(
        profile=profile,
        diagnoses=Diagnoses(state=_state(diagnoses.items, diagnoses.answer == "NO"),
                            items=[d.model_dump() for d in diagnoses.items]),
        drug_reactions=DrugReactions(state=_state(reactions.items, reactions.answer == "NO"), drug_names=names,
                                     unnamed_count=len(reactions.items) - len(names)),
        history=History(state=_state([i for a in past for i in a.items], all(a.answer == "NO" for a in past)),
                        **{key: [i.model_dump() for i in a.items]
                           for key, a in zip(("surgeries", "admissions", "implants"), past)}),
        # 묶음은 있는데 모두 끝났으면 '없음'이다.
        medications=Medications(
            state=_state(taking, bool(bundles) or intake.get_answer(conn, user_id, "CURRENT_MEDS") == "NO"),
            items=[m.model_dump() for m in taking]),
        last_updated_at=updated,
        intake=CardIntake(completed_count=overview.completed_count, total=len(overview.items),
                          next_unanswered=overview.next_unanswered),
        doctor_view_consented=consents.doctor_view(conn, user_id) is not None,
        today_appointment_exists=any(not a.has_summary for a in appointments.list_cards(conn, user_id, "today")),
        share_settings=_shown(conn, user_id),
    )


def _state(items: list, none: bool) -> str:
    return "ENTERED" if items else "NONE" if none else "NOT_ENTERED"


def _shown(conn: psycopg.Connection, user_id: int) -> ShareSettingsIn:
    """공개 설정. 저장한 적이 없으면 모두 공개."""
    row = conn.cursor(row_factory=dict_row).execute(
        "SELECT * FROM app.share_settings WHERE user_id = %s", (user_id,)).fetchone()
    return ShareSettingsIn(**row) if row else ShareSettingsIn(**dict.fromkeys(ShareSettingsIn.model_fields, True))


def get_settings_for(conn: psycopg.Connection, user_id: int) -> ShareSettings:
    shown = _shown(conn, user_id)
    consent = consents.doctor_view(conn, user_id)
    s = get_settings()
    return ShareSettings(**shown.model_dump(), ttl_minutes=s.share_link_ttl_minutes, view_minutes=s.report_view_minutes,
                         doctor_view_consent=consent and DoctorViewConsent(**consent.model_dump()))


def save_settings(conn: psycopg.Connection, user_id: int, body: ShareSettingsIn) -> None:
    _require_consent(conn, user_id)
    conn.execute(
        """INSERT INTO app.share_settings (user_id, show_blood_type, show_medications, show_drug_reactions,
                                           show_diagnoses, show_history)
           VALUES (%(user)s, %(show_blood_type)s, %(show_medications)s, %(show_drug_reactions)s, %(show_diagnoses)s,
                   %(show_history)s)
           ON CONFLICT (user_id) DO UPDATE SET show_blood_type = EXCLUDED.show_blood_type,
             show_medications = EXCLUDED.show_medications, show_drug_reactions = EXCLUDED.show_drug_reactions,
             show_diagnoses = EXCLUDED.show_diagnoses, show_history = EXCLUDED.show_history, updated_at = now()""",
        body.model_dump() | {"user": user_id})


def issue_link(conn: psycopg.Connection, user_id: int) -> ShareLink:
    """새 링크를 만들고 아직 안 연 이전 링크는 폐기한다(이미 연 레포트는 열람 시간까지 유지). 토큰 원문은 여기서만 나가고 DB에는 해시만 남는다."""
    rows.lock_user(conn, user_id)
    _require_consent(conn, user_id)
    shown = get_settings_for(conn, user_id)
    if not any(getattr(shown, f) for f in ShareSettingsIn.model_fields):
        raise ApiError(409, "NO_VISIBLE_ITEMS", "공개할 항목이 하나도 없음")
    conn.execute("""UPDATE app.share_links SET revoked_at = now()
                    WHERE user_id = %s AND revoked_at IS NULL AND opened_at IS NULL""", (user_id,))
    token, s = secrets.token_urlsafe(32), get_settings()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=s.share_link_ttl_minutes)
    rows.insert(conn, user_id, "share_links", {"token_hash": _hash(token), "expires_at": expires_at})
    return ShareLink(url=f"{s.share_base_url.rstrip('/')}/r/{token}", expires_at=expires_at,
                     ttl_minutes=s.share_link_ttl_minutes, view_minutes=s.report_view_minutes)


def revoke_links(conn: psycopg.Connection, user_id: int) -> None:
    """동의 철회: 이미 연 레포트까지 모두 닫는다."""
    conn.execute("UPDATE app.share_links SET revoked_at = now() WHERE user_id = %s AND revoked_at IS NULL", (user_id,))


def public_report(token: str) -> dict | None:
    """처음 열 때 열람 시간이 시작된다. 끈 항목은 키 자체가 없다. 만료 · 폐기 · 없는 토큰은 모두 None."""
    minutes = get_settings().report_view_minutes
    with connect_web() as conn:
        report = conn.execute("SELECT sec.open_report(%s, %s)", (_hash(token), minutes)).fetchone()[0]
    if report is None:
        return None
    for key in ("last_updated_at", "expires_at"):
        report[key] = datetime.fromisoformat(report[key]).astimezone(KST).isoformat()
    return report | {"notice": NOTICE, "view_minutes": minutes}


def _hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def _require_consent(conn: psycopg.Connection, user_id: int) -> None:
    if consents.doctor_view(conn, user_id) is None:
        raise ApiError(409, "DOCTOR_VIEW_CONSENT_REQUIRED", "의료진 열람 동의 없음")

import psycopg
from psycopg.rows import dict_row

from app.schemas.consent import Consent


def current(conn: psycopg.Connection, user_id: int) -> list[Consent]:
    rows = conn.cursor(row_factory=dict_row).execute(
        """SELECT DISTINCT ON (consent_type) consent_type AS type, doc_version, agreed_at
           FROM app.user_consents WHERE user_id = %s AND withdrawn_at IS NULL
           ORDER BY consent_type, agreed_at DESC""",
        (user_id,),
    ).fetchall()
    return [Consent(**r) for r in rows]


def doctor_view(conn: psycopg.Connection, user_id: int) -> Consent | None:
    """지금 유효한 의료진 열람 동의. 없으면 QR · 공개 설정을 쓸 수 없다."""
    return next((c for c in current(conn, user_id) if c.type == "DOCTOR_VIEW"), None)

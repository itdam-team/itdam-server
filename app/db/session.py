from collections.abc import Iterator
from contextlib import contextmanager

import psycopg

from app.core.config import get_settings
from app.core.errors import ApiError


def connect() -> psycopg.Connection:
    # Supabase 트랜잭션 풀러(6543)는 prepared statement를 지원하지 않으므로 끈다.
    return psycopg.connect(get_settings().database_url, prepare_threshold=None)


def connect_web() -> psycopg.Connection:
    """로그인 없는 웹 레포트용. 표를 직접 읽을 수 없는 itdam_web 역할로 붙는다."""
    url = get_settings().web_database_url
    if not url:
        raise ApiError(503, "SERVICE_UNAVAILABLE", "WEB_DATABASE_URL 미설정")
    return psycopg.connect(url, prepare_threshold=None)


def set_user_context(conn: psycopg.Connection, user_id: int, session_id: int) -> None:
    """RLS가 본인 행만 보이도록 이 트랜잭션에만 app.user_id / app.session_id를 설정한다."""
    conn.execute(
        "SELECT set_config('app.user_id', %s, true), set_config('app.session_id', %s, true)",
        (str(user_id), str(session_id)),
    )


@contextmanager
def user_transaction(user_id: int, session_id: int) -> Iterator[psycopg.Connection]:
    with connect() as conn:
        with conn.transaction():
            set_user_context(conn, user_id, session_id)
            yield conn

from collections.abc import Iterator
from contextlib import contextmanager

import psycopg

from app.core.config import get_settings


def connect() -> psycopg.Connection:
    # Supabase 트랜잭션 풀러(6543)는 prepared statement를 지원하지 않으므로 끈다.
    return psycopg.connect(get_settings().database_url, prepare_threshold=None)


@contextmanager
def user_transaction(user_id: int, session_id: int) -> Iterator[psycopg.Connection]:
    """RLS가 본인 행만 보이도록 트랜잭션 안에서 app.user_id / app.session_id를 설정한다."""
    with connect() as conn:
        with conn.transaction():
            conn.execute(
                "SELECT set_config('app.user_id', %s, true), set_config('app.session_id', %s, true)",
                (str(user_id), str(session_id)),
            )
            yield conn

"""목록을 통째로 받는 PUT이 함께 쓰는 것: 잠금, id 확인, 바뀐 칸만 저장(R3)."""
import psycopg
from psycopg import sql

from app.core.errors import ApiError


def lock_user(conn: psycopg.Connection, user_id: int) -> None:
    """같은 사용자의 동시 저장이 서로의 결과를 덮지 않도록 트랜잭션이 끝날 때까지 잠근다."""
    conn.execute("SELECT 1 FROM app.users WHERE id = %s FOR UPDATE", (user_id,))


def check_ids(ids: list[int], rows: dict[int, dict]) -> None:
    if len(set(ids)) != len(ids):
        raise ApiError(400, "VALIDATION_FAILED", "같은 항목이 두 번 옴", fields={"items": "duplicate"})
    if not set(ids) <= rows.keys():
        raise ApiError(404, "NOT_FOUND", "없거나 본인 기록이 아닌 항목 id")


def insert(conn: psycopg.Connection, user_id: int, table: str, cols: dict) -> int:
    cols = {"user_id": user_id} | cols
    return conn.execute(sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING id").format(
        sql.Identifier("app", table), sql.SQL(", ").join(map(sql.Identifier, cols)),
        sql.SQL(", ").join(sql.Placeholder() * len(cols))), list(cols.values())).fetchone()[0]


def update(conn: psycopg.Connection, table: str, row: dict, cols: dict) -> None:
    """바뀐 칸만 수정한다. 그대로면 건강 카드의 마지막 수정일이 바뀌지 않게 둔다."""
    changed = {c: v for c, v in cols.items() if row[c] != v}
    if changed:
        conn.execute(sql.SQL("UPDATE {} SET {}, updated_at = now() WHERE id = %s").format(
            sql.Identifier("app", table),
            sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(c)) for c in changed)),
            [*changed.values(), row["id"]])

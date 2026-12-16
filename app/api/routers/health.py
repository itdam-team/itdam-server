from fastapi import APIRouter, HTTPException

from app.db.session import connect

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/health/db")
def health_db() -> dict:
    try:
        with connect() as conn:
            row = conn.execute("SELECT current_user").fetchone()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"DB 연결 실패: {type(exc).__name__}") from exc
    return {"status": "ok", "db_user": row[0]}

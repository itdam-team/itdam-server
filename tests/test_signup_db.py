"""가입 흐름 통합 테스트. sql/check/setup_local.sql로 만든 로컬 DB에서만 돌린다(test_auth_db.py 참고)."""
import uuid

import pytest

from app.core.security import decode_access_token
from app.db.session import user_transaction
from tests.test_auth_db import auth, client, login, pytestmark  # noqa: F401

SIGNUP = [{"type": "AGE_OVER_14", "doc_version": "n/a"}] + [
    {"type": t, "doc_version": "test-now"} for t in ("TERMS", "PRIVACY", "HEALTH_DATA")]
DOCTOR = {"type": "DOCTOR_VIEW", "doc_version": "test-now"}
PROFILE = {"name": "홍길동", "birth_date": "1958-03-02", "sex": "M", "blood_abo": "A", "blood_rh": "POS"}


@pytest.fixture
def user(client):
    return auth(login(client, f"u-{uuid.uuid4()}", str(uuid.uuid4())))


def post(client, user, items):
    return client.post("/me/consents", headers=user, json={"items": items})


def test_consent_docs_returns_current_version_without_login(client):
    docs = client.get("/consent-docs").json()
    assert [d["type"] for d in docs] == ["TERMS", "PRIVACY", "HEALTH_DATA", "DOCTOR_VIEW"]
    assert {d["version"] for d in docs} == {"test-now"}


def test_signup_flow(client, user):
    res = client.put("/me/profile", headers=user, json=PROFILE)
    assert res.status_code == 409 and res.json()["code"] == "SIGNUP_STEP_MISMATCH"
    assert client.get("/me/consents", headers=user).json() == []

    first = post(client, user, SIGNUP)
    assert first.status_code == 200, first.text
    assert len(first.json()) == 4 and first.json()[0]["agreed_at"].endswith("+09:00")
    assert client.get("/me", headers=user).json()["signup_step"] == "PROFILE"
    assert post(client, user, SIGNUP).json() == first.json()  # 다시 보내도 새로 쌓이지 않음

    res = client.put("/me/profile", headers=user, json=PROFILE)
    assert res.status_code == 200 and res.json() == {"signup_step": "DONE", "profile": PROFILE}
    assert client.get("/me", headers=user).json() == res.json()

    changed = {**PROFILE, "name": "김길동", "blood_abo": None}
    assert client.put("/me/profile", headers=user, json=changed).json()["profile"] == changed
    assert len(post(client, user, SIGNUP).json()) == 4
    assert client.get("/me", headers=user).json() == {"signup_step": "DONE", "profile": changed}

    assert len(post(client, user, [DOCTOR]).json()) == 5
    assert len(client.get("/me/consents", headers=user).json()) == 5


@pytest.mark.parametrize("items, code", [
    (SIGNUP[:3], "REQUIRED_CONSENTS_MISSING"),
    (SIGNUP + [DOCTOR], "VALIDATION_FAILED"),
    (SIGNUP + SIGNUP[:1], "VALIDATION_FAILED"),
    (SIGNUP[:3] + [{"type": "HEALTH_DATA", "doc_version": "test-old"}], "VALIDATION_FAILED"),
    ([], "VALIDATION_FAILED"),
])
def test_bad_consents_save_nothing(client, user, items, code):
    res = post(client, user, items)
    assert res.status_code == 400 and res.json()["code"] == code
    assert client.get("/me/consents", headers=user).json() == []
    assert client.get("/me", headers=user).json()["signup_step"] == "CONSENT"


def test_doctor_view_alone_does_not_advance_signup(client, user):
    assert post(client, user, [DOCTOR]).status_code == 200
    assert client.get("/me", headers=user).json()["signup_step"] == "CONSENT"


def test_withdraw_after_signup_deletes_everything(client, user):
    post(client, user, SIGNUP)
    client.put("/me/profile", headers=user, json=PROFILE)
    ids = decode_access_token(user["Authorization"].removeprefix("Bearer "))
    with user_transaction(*ids) as conn:
        # 사진이 연결된 약 묶음: 탈퇴 때 ocr_job_id가 NULL로 '수정'되는 경로도 지나게 한다
        job = conn.execute("INSERT INTO app.ocr_jobs (user_id, captured_on) VALUES (%s, current_date) RETURNING id",
                           ids[:1]).fetchone()[0]
        conn.execute("""INSERT INTO app.med_bundles (user_id, name, start_date, notify, source, ocr_job_id)
                        VALUES (%s, '약', current_date, true, 'PHOTO', %s)""", (ids[0], job))

    assert client.delete("/me", headers=user).status_code == 204
    assert client.get("/me", headers=user).status_code == 401
    with user_transaction(*ids) as conn:
        for table in ("users WHERE id", "user_profiles WHERE user_id", "user_consents WHERE user_id",
                      "ocr_jobs WHERE user_id", "med_bundles WHERE user_id"):
            assert conn.execute(f"SELECT count(*) FROM app.{table} = %s", ids[:1]).fetchone()[0] == 0, table

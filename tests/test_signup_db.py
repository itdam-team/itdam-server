"""가입 흐름 통합 테스트. sql/check/setup_local.sql로 만든 로컬 DB에서만 돌린다(test_auth_db.py 참고)."""
import uuid

import pytest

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

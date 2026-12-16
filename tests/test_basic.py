from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_me_without_token_is_401_in_spec_format():
    res = client.get("/me")
    assert res.status_code == 401
    assert res.json()["code"] == "ACCESS_TOKEN_INVALID"


def test_login_validation_error_format():
    res = client.post("/auth/google/login", json={"provider_token": "x", "device_id": "not-a-uuid"})
    assert res.status_code == 400
    body = res.json()
    assert body["code"] == "VALIDATION_FAILED"
    assert "device_id" in body["fields"]


def test_unknown_provider_is_400():
    res = client.post("/auth/naver/login", json={"provider_token": "x", "device_id": "6f1c0f4e-5d1a-4a53-9f43-6b6f0c1b2a10"})
    assert res.status_code == 400

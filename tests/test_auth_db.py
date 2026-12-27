"""로그인 흐름 통합 테스트. 실제 DB에 사용자를 만들므로 로컬 테스트 DB에서만 돌린다.
TEST_DATABASE_URL(itdam_api 역할로 접속하는 주소)이 있을 때만 실행. Supabase 운영 DB 주소를 넣지 말 것."""
import os
import time
import uuid

import pytest
from fastapi.testclient import TestClient

TEST_DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL 없음")


@pytest.fixture(scope="module")
def client():
    os.environ.update(DATABASE_URL=TEST_DB, WEB_DATABASE_URL=TEST_DB.replace("itdam_api", "itdam_web"),
                      SHARE_BASE_URL="https://web.example", JWT_SECRET="t" * 40, DEV_LOGIN="true", APP_ENV="test")
    from app.core.config import get_settings
    get_settings.cache_clear()
    from app.main import app
    return TestClient(app)


def login(client, subject, device):
    res = client.post("/auth/kakao/login", json={"provider_token": f"dev:{subject}", "device_id": device})
    assert res.status_code == 200, res.text
    return res.json()


def auth(tok):
    return {"Authorization": f"Bearer {tok['access_token']}"}


def test_login_me_refresh_logout(client):
    dev = str(uuid.uuid4())
    tok = login(client, f"u-{uuid.uuid4()}", dev)
    assert tok["signup_step"] == "CONSENT" and tok["expires_in"] == 3600

    me = client.get("/me", headers=auth(tok))
    assert me.status_code == 200 and me.json() == {"signup_step": "CONSENT", "profile": None}

    r1 = client.post("/auth/refresh", json={"refresh_token": tok["refresh_token"]}).json()
    assert r1["refresh_token"] != tok["refresh_token"]
    # 30초 안에 직전 토큰으로 다시 오면 같은 새 리프레시 토큰(A2 동시 갱신)
    r2 = client.post("/auth/refresh", json={"refresh_token": tok["refresh_token"]}).json()
    assert r2["refresh_token"] == r1["refresh_token"]

    # 액세스 토큰 없이 리프레시 토큰만으로 로그아웃
    assert client.post("/auth/logout", json={"device_id": dev, "refresh_token": r1["refresh_token"]}).status_code == 204
    res = client.get("/me", headers=auth(r1))
    assert res.status_code == 401 and res.json()["code"] == "ACCESS_TOKEN_INVALID"
    res = client.post("/auth/refresh", json={"refresh_token": r1["refresh_token"]})
    assert res.status_code == 401


def test_reuse_after_grace_revokes_session(client, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "refresh_grace_seconds", 0)
    tok = login(client, f"u-{uuid.uuid4()}", str(uuid.uuid4()))
    new = client.post("/auth/refresh", json={"refresh_token": tok["refresh_token"]}).json()
    time.sleep(0.05)
    res = client.post("/auth/refresh", json={"refresh_token": tok["refresh_token"]})
    assert res.status_code == 401 and res.json()["code"] == "REFRESH_TOKEN_REUSED"
    # 세션이 폐기됐으므로 새 토큰도 못 씀
    res = client.post("/auth/refresh", json={"refresh_token": new["refresh_token"]})
    assert res.json()["code"] == "REFRESH_TOKEN_INVALID"


def test_relogin_same_device_revokes_old_session(client):
    dev = str(uuid.uuid4())
    a = login(client, f"u-{uuid.uuid4()}", dev)
    login(client, f"u-{uuid.uuid4()}", dev)  # 같은 기기에서 다른 계정
    assert client.get("/me", headers=auth(a)).status_code == 401


def test_withdraw(client):
    subject = f"u-{uuid.uuid4()}"
    tok = login(client, subject, str(uuid.uuid4()))
    assert client.delete("/me", headers=auth(tok)).status_code == 204
    assert client.get("/me", headers=auth(tok)).status_code == 401
    again = login(client, subject, str(uuid.uuid4()))  # 탈퇴 후 다시 가입하면 새 사용자
    assert again["signup_step"] == "CONSENT"

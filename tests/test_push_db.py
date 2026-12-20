"""푸시 토큰 통합 테스트(A4). 로컬 테스트 DB에서만 돌린다(test_auth_db.py 참고)."""
import uuid

import pytest

from app.core.security import decode_access_token
from app.db.session import user_transaction
from tests.test_auth_db import auth, client, login, pytestmark  # noqa: F401


def new_user(client, device):
    return login(client, f"u-{uuid.uuid4()}", device)


def register(client, tok, device, token, platform="ANDROID"):
    return client.put("/push-tokens", headers=auth(tok),
                      json={"device_id": device, "platform": platform, "token": token})


def saved(tok):
    ids = decode_access_token(tok["access_token"])
    with user_transaction(*ids) as conn:
        return [(str(d), t) for d, t in conn.execute("SELECT device_id, token FROM app.push_tokens").fetchall()]


def test_register_and_replace_token_before_signup_done(client):
    dev, t1, t2 = (str(uuid.uuid4()) for _ in range(3))
    tok = new_user(client, dev)
    assert register(client, tok, dev, t1).status_code == 204
    assert register(client, tok, dev, t2).status_code == 204
    assert saved(tok) == [(dev, t2)]

    client.post("/auth/logout", headers=auth(tok), json={"device_id": dev})
    assert saved(tok) == []
    assert register(client, tok, dev, t2).status_code == 401


def test_token_moves_to_latest_user_and_device(client):
    dev_a, dev_b, token = (str(uuid.uuid4()) for _ in range(3))
    a, b = new_user(client, dev_a), new_user(client, dev_b)
    register(client, a, dev_a, token)
    assert register(client, b, dev_b, token).status_code == 204  # 같은 FCM 토큰이 다른 기기 행에 있음
    assert saved(a) == [] and saved(b) == [(dev_b, token)]
    c = new_user(client, dev_b)  # 같은 기기에서 계정이 바뀜
    assert register(client, c, dev_b, token).status_code == 204
    assert saved(c) == [(dev_b, token)] and saved(b) == []


def test_cannot_take_over_another_device(client):
    dev_a, dev_b = str(uuid.uuid4()), str(uuid.uuid4())
    victim, attacker = new_user(client, dev_a), new_user(client, dev_b)
    token = str(uuid.uuid4())
    register(client, victim, dev_a, token)
    res = register(client, attacker, dev_a, str(uuid.uuid4()))
    assert res.status_code == 400 and "device_id" in res.json()["fields"]
    assert saved(victim) == [(dev_a, token)]


@pytest.mark.parametrize("bad", [{"platform": "WEB"}, {"token": ""}, {"token": "x" * 4097}])
def test_rejects_bad_input(client, bad):
    dev = str(uuid.uuid4())
    body = {"device_id": dev, "platform": "IOS", "token": "t"} | bad
    res = client.put("/push-tokens", headers=auth(new_user(client, dev)), json=body)
    assert res.status_code == 400 and res.json()["code"] == "VALIDATION_FAILED"

"""문진 통합 테스트. 로컬 테스트 DB에서만 돌린다(test_auth_db.py 참고)."""
import uuid

import pytest

from tests.test_auth_db import auth, client, login, pytestmark  # noqa: F401
from tests.test_signup_db import PROFILE, SIGNUP


@pytest.fixture
def call(client):
    return new_caller(client)


def new_caller(client):
    """가입을 마친 새 사용자로 부르는 함수. call("GET", "/intake") → (상태 코드, 본문)"""
    headers = auth(login(client, f"u-{uuid.uuid4()}", str(uuid.uuid4())))

    def call(method, path, body=None):
        res = client.request(method, path, headers=headers, json=body)
        return res.status_code, res.json()

    assert call("GET", "/intake")[0] == 403  # 가입 전에는 막힘
    call("POST", "/me/consents", {"items": SIGNUP})
    assert call("PUT", "/me/profile", PROFILE)[0] == 200
    return call


def statuses(call):
    return [i["status"] for i in call("GET", "/intake")[1]["items"]]


def test_diseases_in_order(call):
    code, body = call("GET", "/diseases")
    assert code == 200 and len(body) == 11
    assert body[0] == {"code": "HTN", "name": "고혈압", "measurement_type": "BP"}


def test_overview_starts_unanswered(call):
    code, body = call("GET", "/intake")
    assert code == 200 and {i["status"] for i in body["items"]} == {"UNANSWERED"}
    assert body["completed_count"] == 0 and body["next_unanswered"] == "DIAGNOSIS"

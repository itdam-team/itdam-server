"""탈퇴할 때 카카오 연결 끊기. 로컬 테스트 DB에서만 돌린다(test_auth_db.py 참고)."""
import io
import urllib.error
import uuid

import psycopg
import pytest

from app.core.config import get_settings
from app.services import kakao_unlink
from tests.test_auth_db import TEST_DB, auth, client, login, pytestmark  # noqa: F401


def jobs(subject=None):
    with psycopg.connect(TEST_DB.replace("itdam_api", "itdam_worker")) as conn:
        if subject is None:
            conn.execute("DELETE FROM ops.social_unlink_jobs")
            return []
        return conn.execute("SELECT attempts, last_status, next_attempt_at > now() FROM ops.social_unlink_jobs "
                            "WHERE provider_subject = %s", (subject,)).fetchall()


@pytest.fixture
def withdraw(client, monkeypatch):
    jobs()
    monkeypatch.setattr(get_settings(), "kakao_admin_key", "admin")
    monkeypatch.setattr(get_settings(), "worker_database_url", TEST_DB.replace("itdam_api", "itdam_worker"))

    def run(reply):
        sent = []

        def urlopen(req, timeout):
            sent.append(req)
            if isinstance(reply, Exception):
                raise reply
            res = io.BytesIO(b"{}")
            res.status = 200
            return res
        monkeypatch.setattr(kakao_unlink.urllib.request, "urlopen", urlopen)
        name = f"u-{uuid.uuid4()}"
        tok = login(client, name, str(uuid.uuid4()))
        assert client.delete("/me", headers=auth(tok)).status_code == 204
        assert client.get("/me", headers=auth(tok)).status_code == 401
        return f"dev:{name}", sent
    return run


def http_error(status, body):
    return urllib.error.HTTPError(kakao_unlink.URL, status, "", {}, io.BytesIO(body))


def test_success_deletes_job(withdraw):
    subject, sent = withdraw(None)
    assert jobs(subject) == [] and len(sent) == 1
    assert sent[0].get_header("Authorization") == "KakaoAK admin" and sent[0].get_method() == "POST"
    assert sent[0].data.decode() == f"target_id_type=user_id&target_id={subject.replace(':', '%3A')}"


def test_already_unlinked_deletes_job(withdraw):
    assert jobs(withdraw(http_error(400, b'{"code": -101}'))[0]) == []


@pytest.mark.parametrize("reply, status", [(http_error(401, b"x"), 401), (urllib.error.URLError("down"), None)])
def test_failure_keeps_job_and_withdrawal(withdraw, reply, status):
    subject, _ = withdraw(reply)
    assert jobs(subject) == [(1, status, True)]


def test_failed_job_is_retried_on_next_withdrawal(withdraw, monkeypatch):
    monkeypatch.setattr(kakao_unlink, "RETRY_MINUTES", (0,) * 5)
    first, _ = withdraw(urllib.error.URLError("down"))
    second, sent = withdraw(None)
    assert len(sent) == 2 and jobs(first) == jobs(second) == []


def test_db_failure_does_not_break_withdrawal(withdraw, monkeypatch):
    monkeypatch.setattr(get_settings(), "worker_database_url", "postgresql://nobody:x@127.0.0.1:1/postgres")
    subject, sent = withdraw(None)
    assert sent == [] and jobs(subject) == [(0, None, False)]

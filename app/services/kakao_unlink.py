"""탈퇴한 사용자의 카카오 연결 끊기(A5). sec.withdraw()가 ops.social_unlink_jobs에 넣은 작업을 처리한다.
따로 도는 배치는 없다. 탈퇴할 때마다 방금 넣은 작업과 전에 실패한 작업을 함께 시도한다. 회원번호는 로그에 남기지 않는다."""
import json
import logging
import urllib.error
import urllib.parse
import urllib.request

import psycopg

from app.core.config import get_settings

log = logging.getLogger(__name__)

URL = "https://kapi.kakao.com/v1/user/unlink"
RETRY_MINUTES = (1, 10, 60, 360, 1440)
NOT_LINKED = -101  # 이미 끊긴 사용자


def run_due() -> None:
    s = get_settings()
    if not (s.kakao_admin_key and s.worker_database_url):
        return
    try:
        with psycopg.connect(s.worker_database_url, prepare_threshold=None, connect_timeout=5) as conn:
            jobs = conn.execute(
                """SELECT id, provider_subject, attempts FROM ops.social_unlink_jobs
                   WHERE next_attempt_at <= now() AND attempts < %s
                   ORDER BY attempts, id DESC LIMIT 3 FOR UPDATE SKIP LOCKED""", (len(RETRY_MINUTES),)).fetchall()
            for job_id, subject, attempts in jobs:
                done, status = _unlink(subject, s.kakao_admin_key)
                if done:
                    conn.execute("DELETE FROM ops.social_unlink_jobs WHERE id = %s", (job_id,))
                else:
                    log.warning("kakao unlink failed: status=%s attempts=%s", status, attempts + 1)
                    conn.execute(
                        """UPDATE ops.social_unlink_jobs SET attempts = attempts + 1, last_status = %s,
                             next_attempt_at = now() + make_interval(mins => %s) WHERE id = %s""",
                        (status, RETRY_MINUTES[attempts], job_id))
    except psycopg.Error as exc:
        log.warning("kakao unlink skipped: %s", type(exc).__name__)


def _unlink(subject: str, admin_key: str) -> tuple[bool, int | None]:
    """(끝났는지, HTTP 상태). 응답을 못 받으면 상태는 None."""
    data = urllib.parse.urlencode({"target_id_type": "user_id", "target_id": subject}).encode()
    req = urllib.request.Request(URL, data=data, headers={"Authorization": f"KakaoAK {admin_key}"})
    try:
        with urllib.request.urlopen(req, timeout=3) as res:
            return True, res.status
    except urllib.error.HTTPError as exc:
        try:
            code = json.load(exc).get("code")
        except (ValueError, AttributeError):
            code = None
        return code == NOT_LINKED, exc.code
    except OSError:
        return False, None

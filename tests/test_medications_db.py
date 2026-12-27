"""약 묶음 통합 테스트. 로컬 테스트 DB에서만 돌린다(test_auth_db.py 참고)."""
import http.client
import io
import json
import threading
import time
from datetime import timedelta

import pytest
from psycopg.types.json import Jsonb

from app.core.config import get_settings
from app.core.kst import today_kst
from app.db.session import user_transaction
from app.schemas.medication import BundleUpdateIn
from app.services import drugs, medications
from tests.test_auth_db import client, pytestmark  # noqa: F401
from tests.test_intake_db import call, new_caller  # noqa: F401

TODAY = today_kst()


def day(n):
    return str(TODAY + timedelta(days=n))


def med(name="혈압약", **kw):
    return {"name": name, "dose_text": "1정", "continuous": True, "slots": ["DINNER", "MORNING"]} | kw


PRN = med("진통제", slots=["PRN"], continuous=False)


def bundle(*meds, **kw):
    return {"name": "약", "start_date": day(-5), "notify": True, "source": "MANUAL", "medications": list(meds)} | kw


def create(call, *meds, **kw):
    code, body = call("POST", "/med-bundles", bundle(*meds, **kw))
    assert code == 201, body
    return body


def edit(b, *meds, **kw):
    return {"name": b["name"], "start_date": b["start_date"], "notify": b["notify"], "medications": list(meds)} | kw


def schedules(call, med_id):
    with user_transaction(*call.ids) as conn:
        return conn.execute("""SELECT valid_from, valid_to, slots FROM app.medication_schedules
                               WHERE medication_id = %s ORDER BY valid_from""", (med_id,)).fetchall()


def test_create_computes_fields_and_answers_intake(call):
    call("PUT", "/intake/current-meds", {"answer": "NO"})
    b = create(call, med(), med("감기약", continuous=False, duration_days=3), PRN)
    daily, ended, prn = b["medications"]
    assert daily["slots"] == ["MORNING", "DINNER"] and daily["daily_times"] == 2 and daily["end_date"] is None
    assert ended["end_date"] == day(-3) and ended["ended"] is True
    assert prn["is_prn"] and prn["continuous"] and prn["daily_times"] is None and not prn["ended"]
    assert call("GET", "/intake/current-meds") == (200, {"answer": "YES", "bundles": [b]})
    assert call("GET", f"/med-bundles/{b['id']}") == (200, b)
    assert [m["name"] for m in call("GET", "/med-bundles?include_ended=false")[1][0]["medications"]] == ["혈압약", "진통제"]


def test_prn_only_bundle_never_notifies(call):
    assert create(call, PRN)["notify"] is False
    b = create(call, med(), PRN)
    assert b["notify"] is True
    only_prn = PRN | {"id": b["medications"][1]["id"]}
    assert call("PUT", f"/med-bundles/{b['id']}", edit(b, only_prn))[1]["notify"] is False


def test_schedule_change_applies_from_today(call):
    m = create(call, med(caution="졸림"))["medications"][0]
    path = f"/medications/{m['id']}"
    code, body = call("PUT", path, med("새 이름", slots=["LUNCH"]))
    assert code == 200 and body["id"] == m["id"] and body["name"] == "새 이름" and body["slots"] == ["LUNCH"]
    assert body["caution"] == "졸림"  # 보내지 않은 칸은 그대로
    old, new = schedules(call, m["id"])
    assert old[1] == TODAY - timedelta(days=1) and old[2] == ["MORNING", "DINNER"]
    assert new == (TODAY, None, ["LUNCH"])
    # 같은 날 다시 고치면 덮어쓰고, 그대로면 아무것도 안 한다
    call("PUT", path, med(slots=["BEDTIME"]))
    assert call("PUT", path, med(slots=["BEDTIME"], caution=None))[1]["caution"] is None
    assert schedules(call, m["id"])[1:] == [(TODAY, None, ["BEDTIME"])]


def test_bundle_put_diffs_by_id(call):
    b = create(call, med("A"), med("B"), hospital_name="예시병원")
    a, second = b["medications"]
    code, body = call("PUT", f"/med-bundles/{b['id']}", edit(b, med("C"), med("B2", id=second["id"]), name="새 묶음"))
    assert code == 200 and body["name"] == "새 묶음" and body["hospital_name"] == "예시병원"
    assert [m["name"] for m in body["medications"]] == ["C", "B2"] and body["medications"][1]["id"] == second["id"]
    assert call("PUT", f"/medications/{a['id']}", med())[0] == 404  # 뺀 약
    assert call("PUT", f"/med-bundles/{b['id']}", edit(b, med(id=a["id"])))[0] == 404


def test_delete_and_current_meds_confirmation(call):
    b = create(call, med())
    create(call, med())
    code, body = call("PUT", "/intake/current-meds", {"answer": "NO"})
    assert code == 409 and body["code"] == "BUNDLES_EXIST" and body["details"] == {"bundle_count": 2}
    assert call("DELETE", f"/med-bundles/{b['id']}")[0] == 204
    assert call("DELETE", f"/med-bundles/{b['id']}")[0] == 404
    assert call("PUT", "/intake/current-meds", {"answer": "DONT_KNOW", "delete_registered_bundles": True})[0] == 204
    assert call("GET", "/intake/current-meds")[1] == {"answer": "DONT_KNOW", "bundles": []}


def test_delete_waits_for_edit_instead_of_deadlocking(call):
    b = create(call, med())
    body = BundleUpdateIn(**edit(b, med(id=b["medications"][0]["id"]), name="새 이름"))
    result = []
    thread = threading.Thread(target=lambda: result.append(call("DELETE", f"/med-bundles/{b['id']}")))
    with user_transaction(*call.ids) as conn:
        conn.execute("SELECT 1 FROM app.users WHERE id = %s FOR UPDATE", (call.ids[0],))
        thread.start()
        time.sleep(0.5)  # 삭제 요청이 잠금을 기다리는 지점까지 가게 둔다
        medications.update_bundle(conn, call.ids[0], b["id"], body, {})
    thread.join()
    assert result == [(204, None)]


def test_text_the_db_cannot_store_is_400(call):
    for bad in ("a\u0000b", "a\ud800b"):
        code, body = call("POST", "/med-bundles", bundle(med(bad)))
        assert code == 400 and body["code"] == "VALIDATION_FAILED"
    assert call("GET", "/med-bundles")[1] == []


def test_other_users_bundle_is_404(client, call):
    b = create(call, med())
    other = new_caller(client)
    assert other("GET", f"/med-bundles/{b['id']}")[0] == 404
    assert call("GET", f"/med-bundles/{2**70}")[0] == 400
    assert other("PUT", f"/med-bundles/{b['id']}", edit(b, med()))[0] == 404
    assert other("DELETE", f"/med-bundles/{b['id']}")[0] == 404
    assert other("PUT", f"/medications/{b['medications'][0]['id']}", med())[0] == 404


@pytest.mark.parametrize("body", [
    bundle(), bundle(med(slots=[])), bundle(med(slots=["PRN", "MORNING"])), bundle(med(slots=["LUNCH", "LUNCH"])),
    bundle(med(continuous=False)), bundle(med(continuous=False, duration_days=366)), bundle(med(), name=" "),
    bundle(med(), source="PHOTO"), bundle(med(), start_date="9999-12-31"), bundle(med(ocr_index=0)),
])
def test_rejects_bad_bundles(call, body):
    code, res = call("POST", "/med-bundles", body)
    assert code == 400 and res["code"] == "VALIDATION_FAILED"
    assert call("GET", "/med-bundles")[1] == []


def test_photo_bundle_keeps_ocr_text_and_purges_job(call):
    raw = {"투약량": "1"}
    result = Jsonb({"medications": [{"index": 0, "timing_raw": "아침 식후", "strength": "5mg", "dose_columns_raw": raw}]})
    with user_transaction(*call.ids) as conn:
        pending, done = (conn.execute("INSERT INTO app.ocr_jobs (user_id, status, result, captured_on) "
                                      "VALUES (%s, %s, %s, %s) RETURNING id",
                                      (call.ids[0], s, result, TODAY)).fetchone()[0] for s in ("PENDING", "DONE"))
    photo = {"source": "PHOTO", "ocr_job_id": pending}
    assert call("POST", "/med-bundles", bundle(med(), **photo))[1]["code"] == "OCR_NOT_READY"
    photo["ocr_job_id"] = done
    m = create(call, med(ocr_index=0, strength="10mg"), **photo)["medications"][0]
    assert m["instruction_raw"] == "아침 식후" and m["strength"] == "10mg" and m["dose_columns_raw"] == raw
    new = med(dose_columns_raw={"횟수": "2"})
    assert call("PUT", f"/medications/{m['id']}", new)[1]["dose_columns_raw"] == {"횟수": "2"}
    assert call("POST", "/med-bundles", bundle(med(), **photo))[1]["code"] == "OCR_JOB_EXPIRED"


def fake_api(monkeypatch, payload):
    seen = []
    monkeypatch.setattr(get_settings(), "mfds_api_key", "key+/=")
    monkeypatch.setattr(drugs.urllib.request, "urlopen",
                        lambda url, timeout: seen.append(url) or io.BytesIO(json.dumps(payload).encode()))
    return seen


def test_drug_search_and_image(call, monkeypatch):
    monkeypatch.setattr(get_settings(), "mfds_api_key", "")
    assert call("GET", "/drug-search?q=가바")[0] == 503
    seen = fake_api(monkeypatch, {"body": {"items": [
        {"ITEM_SEQ": "1", "ITEM_NAME": "가바민정", "ITEM_IMAGE": "https://x.example/1"},
        {"ITEM_SEQ": "2", "ITEM_NAME": "가바민정2", "ITEM_IMAGE": "http://x.example/2"}]}})
    code, body = call("GET", "/drug-search?q=가바")
    assert code == 200 and body[0] == {"mfds_item_seq": "1", "name": "가바민정", "image_url": "https://x.example/1"}
    assert body[1]["image_url"] is None and "serviceKey=key%2B%2F%3D" in seen[0]
    assert call("GET", "/drug-search?q=a")[0] == 400
    assert call("POST", "/drug-search", {"q": "가바"}) == (code, body)
    assert call("POST", "/drug-search", {"q": "a"})[0] == 400 and call("POST", "/drug-search", {"q": "가바", "limit": 21})[0] == 400

    m = create(call, med(mfds_item_seq="1"))["medications"][0]
    assert m["image_url"] == "https://x.example/1"
    path, n = f"/medications/{m['id']}", len(seen)
    assert call("PUT", path, med(mfds_item_seq="1"))[1]["image_url"] and len(seen) == n  # 그대로면 다시 찾지 않음
    assert call("PUT", path, med(mfds_item_seq=None))[1]["image_url"] is None
    fake_api(monkeypatch, {"error": "x"})
    assert call("GET", "/drug-search?q=가바")[1]["code"] == "SERVICE_UNAVAILABLE"
    assert create(call, med(mfds_item_seq="9"))["medications"][0]["image_url"] is None

    def cut_off(url, timeout):
        raise http.client.IncompleteRead(b"")
    monkeypatch.setattr(drugs.urllib.request, "urlopen", cut_off)
    assert call("GET", "/drug-search?q=가바")[0] == 503


def test_image_lookup_holds_no_lock(call, monkeypatch):
    """약 이미지를 찾는 동안 같은 사용자의 다른 저장이 막히지 않는다."""
    b = create(call, med())
    m = b["medications"][0]

    def lookup(seq):
        with user_transaction(*call.ids) as conn:
            conn.execute("SELECT 1 FROM app.users WHERE id = %s FOR UPDATE NOWAIT", (call.ids[0],))
        return f"https://x.example/{seq}"
    monkeypatch.setattr(drugs, "image_url", lookup)
    assert create(call, med(mfds_item_seq="1"))["medications"][0]["image_url"] == "https://x.example/1"
    assert call("PUT", f"/medications/{m['id']}", med(mfds_item_seq="2"))[1]["image_url"] == "https://x.example/2"
    body = call("PUT", f"/med-bundles/{b['id']}", edit(b, med(id=m["id"], mfds_item_seq="3")))[1]
    assert body["medications"][0]["image_url"] == "https://x.example/3"

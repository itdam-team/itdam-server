"""진료 통합 테스트. 로컬 테스트 DB에서만 돌린다(test_auth_db.py 참고)."""
from datetime import timedelta

import pytest

from app.core.kst import today_kst
from app.db.session import user_transaction
from tests.test_auth_db import client, pytestmark  # noqa: F401
from tests.test_intake_db import call, new_caller  # noqa: F401


def day(n):
    return str(today_kst() + timedelta(days=n))


def appt(n=0, **kw):
    return {"kind": "VISIT", "hospital_text": "예시내과", "appt_date": day(n), "disease_choice": "HTN"} | kw


def create(call, n=0, **kw):
    code, body = call("POST", "/appointments", appt(n, **kw))
    assert code == 201, body
    return body


def move_to_past(call, appt_id, n=-3):
    """API는 과거 날짜를 받지 않으므로 시간이 지난 상황을 DB에서 만든다."""
    with user_transaction(*call.ids) as conn:
        conn.execute("UPDATE app.appointments SET appt_date = %s WHERE id = %s", (day(n), appt_id))


def ids(call, scope):
    return [a["id"] for a in call("GET", f"/appointments?scope={scope}")[1]]


def test_create_and_states(call):
    a = create(call, 2, appt_time="14:00", prep_note="공복")
    assert a["measurement_type"] == "BP" and a["appt_time"] == "14:00" and a["days_left"] == 2
    assert a["state"] == "BEFORE_MEMO" and a["memo"] == {"questions": [], "memo": []} and a["summary"] is None
    path = f"/appointments/{a['id']}"
    assert call("PUT", f"{path}/memo", {"questions": ["질문1", "질문2"]})[1] == {"questions": ["질문1", "질문2"], "memo": []}
    saved = call("PUT", f"{path}/memo", {"memo": [{"text": "메모"}]})[1]
    assert saved["questions"] == ["질문1", "질문2"] and saved["memo"][0]["written_at"].endswith("+09:00")
    old = {"text": "고친 메모", "written_at": "2026-12-01T09:00:00+09:00"}  # 고쳐도 처음 저장한 시각은 남는다
    saved = call("PUT", f"{path}/memo", {"memo": [old, {"text": "새 메모"}]})[1]
    assert saved["memo"][0] == old and saved["memo"][1]["text"] == "새 메모"
    assert call("GET", path)[1]["memo"] == saved
    for bad in ({"questions": "글자"}, {"questions": [" "]}, {"questions": ["가" * 201]}, {"memo": [{"text": "x"}] * 21}):
        assert call("PUT", f"{path}/memo", bad)[0] in (400, 422)
    assert call("GET", path)[1]["state"] == "MEMO_WRITTEN"
    assert call("PUT", f"{path}/memo", {"questions": None, "memo": []})[1] == {"questions": [], "memo": []}
    assert call("GET", path)[1]["state"] == "BEFORE_MEMO"
    assert call("POST", f"{path}/start")[1]["code"] == "NOT_TODAY_APPOINTMENT"
    assert call("PUT", f"{path}/summary", {})[1]["code"] == "FUTURE_APPOINTMENT"

    path = f"/appointments/{create(call)['id']}"
    assert call("GET", path)[1]["state"] == "TODAY"
    started = call("POST", f"{path}/start")[1]
    assert started["state"] == "STARTED" and started["started_at"].endswith("+09:00")
    assert call("POST", f"{path}/start")[1]["started_at"] == started["started_at"]
    body = call("PUT", path, appt(1))[1]  # 뒤로 미루면 진료 전으로
    assert body["started_at"] is None and body["state"] == "BEFORE_MEMO"


def test_scopes_and_order(call):
    late, early = create(call, 1, appt_time=None)["id"], create(call, 1, appt_time="09:00")["id"]
    today, done, past = create(call)["id"], create(call)["id"], create(call)["id"]
    call("PUT", f"/appointments/{done}/summary", {"med_change": "SAME"})
    move_to_past(call, past)
    assert ids(call, "upcoming") == [today, early, late]
    assert ids(call, "past") == [done, past]
    assert ids(call, "today") == [today, done]
    cards = call("GET", "/appointments?scope=past")[1]
    assert [c["state"] for c in cards] == ["SUMMARIZED", "PAST_NO_SUMMARY"] and cards[1]["days_left"] == -3
    assert call("GET", "/appointments")[0] == 400


def test_vitals_follow_disease(call):
    a = create(call)
    path = f"/appointments/{a['id']}"
    bp = {"systolic": 128, "diastolic": 78, "measured_at": "2026-11-22T04:50:00Z"}
    assert call("PUT", f"{path}/vitals/bp", bp)[1] == bp | {"measured_at": "2026-11-22T13:50:00+09:00"}
    assert call("PUT", f"{path}/vitals/glucose", {"glucose": 100})[1]["code"] == "MEASUREMENT_TYPE_MISMATCH"
    body = call("PUT", path, appt(disease_choice="DM"))[1]
    assert body["measurement_type"] == "GLUCOSE" and body["vitals"] == {"bp": None, "glucose": None}
    sugar = {"glucose": None, "context": "FASTING"}
    assert call("PUT", f"{path}/vitals/glucose", sugar) == (200, sugar)
    assert call("GET", path)[1]["vitals"]["glucose"] == sugar
    assert call("PUT", path, appt())[1]["vitals"]["bp"]["systolic"] == 128  # 되돌리면 다시 보임
    for bad in ({"systolic": 10}, {"measured_at": "2026-11-22T13:50:00"},
                {"measured_at": "9999-12-31T23:59:59Z"}, {"measured_at": "0001-01-01T00:00:00+09:00"}):
        assert call("PUT", f"{path}/vitals/bp", bp | bad)[0] == 400


def test_past_appointment_can_be_corrected_but_not_moved_to_past(call):
    path = f"/appointments/{create(call)['id']}"
    move_to_past(call, path.rsplit("/", 1)[1])
    assert call("PUT", path, appt(-3, hospital_text="다른내과"))[1]["hospital_text"] == "다른내과"
    assert call("PUT", path, appt(-2))[1]["code"] == "PAST_DATE"


def test_custom_disease_only_for_other(call):
    assert call("POST", "/appointments", appt(custom_disease_name="대상포진"))[0] == 400
    a = create(call, disease_choice="OTHER", custom_disease_name="대상포진")
    assert a["custom_disease_name"] == "대상포진" and a["measurement_type"] is None
    body = call("PUT", f"/appointments/{a['id']}", appt(custom_disease_name="대상포진"))[1]
    assert body["custom_disease_name"] is None


def test_summary_creates_one_next_appointment(call):
    a = create(call, disease_choice="OTHER", custom_disease_name="대상포진")
    path = f"/appointments/{a['id']}"
    summary = {"heard_explanation": "설명", "med_change": "SAME", "next_appt_known": "KNOWN",
               "next_appt_date": day(30), "next_appt_time": "10:30", "todo_note": "공복으로 오기"}
    code, body = call("PUT", f"{path}/summary", summary)
    assert code == 200 and {k: body[k] for k in summary} == summary
    nxt = call("GET", f"/appointments/{body['next_appointment']['id']}")[1]
    assert nxt["custom_disease_name"] == "대상포진" and nxt["prep_note"] == "공복으로 오기" and nxt["kind"] == "VISIT"

    again = call("PUT", f"{path}/summary", summary | {"next_appt_date": day(40)})[1]
    assert again["next_appointment"]["id"] == nxt["id"] and again["saved_at"] == body["saved_at"]
    assert ids(call, "upcoming") == [nxt["id"]]
    # UNKNOWN으로 바꿔도 만든 일정은 남고, 응답은 그 일정의 지금 값
    none = call("PUT", f"{path}/summary", {"next_appt_known": "NONE"})[1]  # 만든 일정은 남는다
    assert none["next_appt_known"] == "NONE" and none["next_appointment"]["id"] == nxt["id"]
    kept = call("PUT", f"{path}/summary", {"next_appt_known": "UNKNOWN"})[1]
    assert kept["next_appt_date"] == day(40) and ids(call, "upcoming") == [nxt["id"]]

    # 다음 진료일이 지난 뒤에도 옛 요약을 고칠 수 있다
    move_to_past(call, nxt["id"], -1)
    assert call("PUT", f"{path}/summary", summary | {"next_appt_date": day(-1)})[0] == 200
    assert call("PUT", f"{path}/summary", summary | {"next_appt_date": day(-2)})[1]["code"] == "PAST_DATE"

    assert call("DELETE", f"/appointments/{nxt['id']}")[0] == 204
    assert call("GET", path)[1]["summary"]["next_appointment"] is None
    assert call("PUT", f"{path}/summary", summary)[1]["next_appointment"]["id"] != nxt["id"]


def test_delete_keeps_next_appointment(call):
    path = f"/appointments/{create(call)['id']}"
    call("PUT", f"{path}/memo", {"memo": [{"text": "x"}]})
    body = call("PUT", f"{path}/summary", {"next_appt_known": "KNOWN", "next_appt_date": day(0)})[1]
    assert call("DELETE", path)[0] == 204 and call("GET", path)[0] == 404
    assert ids(call, "today") == [body["next_appointment"]["id"]]


def test_failed_summary_saves_nothing(call):
    path = f"/appointments/{create(call)['id']}"
    assert call("PUT", f"{path}/summary", {"next_appt_known": "KNOWN", "next_appt_date": day(-1)})[1]["code"] == "PAST_DATE"
    assert call("GET", path)[1]["summary"] is None


def test_other_users_appointment_is_404(client, call):
    path = f"/appointments/{create(call)['id']}"
    other = new_caller(client)
    bp = {"systolic": 128, "diastolic": 78, "measured_at": "2026-11-22T04:50:00Z"}
    for method, p, body in (("GET", path, None), ("PUT", path, appt()), ("DELETE", path, None),
                            ("POST", f"{path}/start", None), ("PUT", f"{path}/memo", {"memo": [{"text": "x"}]}),
                            ("PUT", f"{path}/vitals/bp", bp), ("PUT", f"{path}/summary", {})):
        assert other(method, p, body)[0] == 404, (method, p)


@pytest.mark.parametrize("bad, code", [
    ({"appt_date": day(-1)}, "PAST_DATE"), ({"appt_time": "24:00"}, "VALIDATION_FAILED"),
    ({"hospital_text": " "}, "VALIDATION_FAILED"), ({"disease_choice": "FLU"}, "VALIDATION_FAILED"),
])
def test_rejects_bad_appointments(call, bad, code):
    status, body = call("POST", "/appointments", appt() | bad)
    assert status == 400 and body["code"] == code

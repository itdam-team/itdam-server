"""문진 통합 테스트. 로컬 테스트 DB에서만 돌린다(test_auth_db.py 참고)."""
import json
import uuid

import pytest

from app.core.security import decode_access_token
from tests.test_auth_db import auth, client, login, pytestmark  # noqa: F401
from tests.test_signup_db import PROFILE, SIGNUP


@pytest.fixture
def call(client):
    return new_caller(client)


def new_caller(client):
    """가입을 마친 새 사용자로 부르는 함수. call("GET", "/intake") → (상태 코드, 본문)"""
    headers = auth(login(client, f"u-{uuid.uuid4()}", str(uuid.uuid4())))

    def call(method, path, body=None):
        # json=은 짝 없는 서로게이트를 못 보내므로 \uXXXX로 바꿔 보낸다
        content = None if body is None else json.dumps(body)
        res = client.request(method, path, headers=headers | {"Content-Type": "application/json"}, content=content)
        return res.status_code, res.json() if res.content else None

    call.ids = decode_access_token(headers["Authorization"].removeprefix("Bearer "))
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


NO, SKIP = {"answer": "NO", "items": []}, {"answer": "SKIPPED", "items": []}


@pytest.mark.parametrize("path, item", [
    ("drug-reactions", {"drug_name": "CT 조영제", "symptom": " 어지러움 "}),
    ("surgeries", {"name": "맹장 수술", "period": {"type": "YEAR", "year": 2024}}),
    ("admissions", {"reason": "폐렴", "period": None, "hospital_name": "예시병원"}),
    ("implants", {"device_type": "스텐트", "period": {"type": "Y5_TO_10"}, "note": None}),
])
def test_list_saves_edits_and_deletes_by_id(call, path, item):
    path = f"/intake/{path}"
    assert call("GET", path) == (200, {"answer": None, "items": []})
    code, body = call("PUT", path, {"answer": "YES", "items": [item, item]})
    assert code == 200 and [{k: v for k, v in i.items() if k != "id"} for i in body["items"]] == [item, item]
    first, second = body["items"]

    # 목록에서 빠진 것은 지우고, 남은 것은 id를 유지하고, 새것은 추가
    code, body = call("PUT", path, {"answer": "YES", "items": [second, item]})
    assert code == 200 and body["items"][0] == second and len(body["items"]) == 2
    assert first["id"] not in [i["id"] for i in body["items"]]

    assert call("PUT", path, SKIP) == (200, body)  # 기록이 있으면 건너뛰기가 아무것도 바꾸지 않음
    assert call("PUT", path, NO) == (200, NO)
    assert call("PUT", path, SKIP) == (200, SKIP)


def test_omitted_fields_stay_and_null_clears(call):
    item = {"reason": "폐렴", "period": {"type": "YEAR", "year": 2024}, "hospital_name": "예시병원"}
    saved = call("PUT", "/intake/admissions", {"answer": "YES", "items": [item]})[1]["items"][0]
    edit = {"id": saved["id"], "reason": "독감"}
    assert call("PUT", "/intake/admissions", {"answer": "YES", "items": [edit]})[1]["items"] == [saved | edit]
    edit |= {"period": None, "hospital_name": " "}
    assert call("PUT", "/intake/admissions", {"answer": "YES", "items": [edit]})[1]["items"] == [
        edit | {"hospital_name": None}]


def test_skip_fills_only_later_unanswered_screens(call):
    call("PUT", "/intake/admissions", NO)
    assert statuses(call)[2] == "UNANSWERED"
    call("PUT", "/intake/surgeries", SKIP)
    assert call("GET", "/intake/admissions")[1]["answer"] == "NO"
    assert call("GET", "/intake/implants")[1]["answer"] == "SKIPPED"
    assert statuses(call)[2] == "ANSWERED"


def test_skip_from_first_screen_marks_item_skipped(call):
    call("PUT", "/intake/surgeries", SKIP)
    body = call("GET", "/intake")[1]
    assert statuses(call)[2] == "SKIPPED" and body["completed_count"] == 1


def test_cannot_touch_other_users_items(client, call):
    other = new_caller(client)
    mine = call("PUT", "/intake/surgeries", {"answer": "YES", "items": [{"name": "내 수술"}]})[1]
    code, body = other("PUT", "/intake/surgeries", {"answer": "YES", "items": [mine["items"][0] | {"name": "x"}]})
    assert code == 404 and body["code"] == "NOT_FOUND"
    assert other("GET", "/intake/surgeries")[1]["answer"] is None  # 실패하면 답도 저장되지 않음
    assert call("GET", "/intake/surgeries")[1] == mine


@pytest.mark.parametrize("items", [
    [], [{"name": "  "}], [{"name": "a" * 101}], [{"period": None}],
    [{"name": "a", "period": {"type": "YEAR"}}], [{"name": "a", "period": {"type": "UNKNOWN", "year": 2020}}],
    [{"name": "a", "period": {"type": "YEAR", "year": 3000}}],
])
def test_rejects_bad_items(call, items):
    code, body = call("PUT", "/intake/surgeries", {"answer": "YES", "items": items})
    assert code == 400 and body["code"] == "VALIDATION_FAILED"


def put_diag(call, *items):
    return call("PUT", "/intake/diagnoses", {"answer": "YES", "items": list(items)})


HTN_FULL = {"disease_code": "HTN", "period": {"type": "YEAR", "year": 2022}, "hospital_name": "예시의원",
            "treatment_status": "TREATING"}


def test_diagnoses_keep_details_and_revive_hidden(call):
    code, body = put_diag(call, HTN_FULL, {"custom_name": "통풍"})
    assert code == 200
    htn, gout = body["items"]
    assert htn["name"] == "고혈압" and htn["complete"] is True and htn["hospital_unknown"] is False
    assert gout["name"] == "통풍" and gout["disease_code"] is None and gout["complete"] is False

    # 01-05에서 병만 다시 보내도 01-06 내용이 남고, 빠진 병은 숨겨진다
    assert put_diag(call, {"id": htn["id"], "disease_code": "HTN"})[1]["items"] == [htn]
    # 다시 고르면 id 없이 와도 숨긴 기록을 되살린다(직접 입력은 공백을 무시하고 비교)
    body = put_diag(call, {"disease_code": "HTN"}, {"custom_name": "통 풍"})[1]
    assert [i["id"] for i in body["items"]] == [htn["id"], gout["id"]] and body["items"][0] == htn

    assert call("PUT", "/intake/diagnoses", SKIP) == (200, body)
    assert call("PUT", "/intake/diagnoses", NO) == (200, NO)
    assert put_diag(call, {"disease_code": "HTN"})[1]["items"] == [htn]


def test_hospital_name_and_unknown_replace_each_other(call):
    item = put_diag(call, HTN_FULL)[1]["items"][0]
    item = put_diag(call, {"id": item["id"], "hospital_unknown": True, "hospital_name": "무시됨"})[1]["items"][0]
    assert item["hospital_unknown"] is True and item["hospital_name"] is None and item["complete"] is True
    item = put_diag(call, {"id": item["id"], "hospital_name": "새병원"})[1]["items"][0]
    assert item["hospital_unknown"] is False and item["hospital_name"] == "새병원"


@pytest.mark.parametrize("items", [
    [{"disease_code": "NOPE"}], [{}], [{"disease_code": "HTN", "custom_name": "고혈압"}],
    [{"disease_code": "HTN"}, {"disease_code": "HTN"}], [{"custom_name": "통풍"}, {"custom_name": "통 풍"}],
])
def test_rejects_bad_diagnoses(call, items):
    code, body = put_diag(call, *items)
    assert code == 400 and body["code"] == "VALIDATION_FAILED"
    assert call("GET", "/intake/diagnoses")[1] == {"answer": None, "items": []}


def test_diagnosis_id_rules(client, call):
    htn, gout = put_diag(call, {"disease_code": "HTN"}, {"custom_name": "통품"})[1]["items"]
    assert put_diag(call, {"id": htn["id"], "disease_code": "DM"})[0] == 400
    assert put_diag(call, {"id": htn["id"]}, {"disease_code": "HTN"})[0] == 400  # 같은 기록을 두 번 가리킴
    assert put_diag(call, {"id": gout["id"], "custom_name": "통풍"})[1]["items"][0]["name"] == "통풍"
    assert put_diag(new_caller(client), {"id": htn["id"], "disease_code": "HTN"})[0] == 404

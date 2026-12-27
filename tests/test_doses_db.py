"""복약 체크 통합 테스트. 로컬 테스트 DB에서만 돌린다(test_auth_db.py 참고)."""
import pytest

from tests.test_auth_db import client, pytestmark  # noqa: F401
from tests.test_intake_db import call, new_caller  # noqa: F401
from tests.test_medications_db import PRN, create, day, edit, med


def check(call, **kw):
    return call("PUT", "/doses/checks", {"date": day(0), "checked": True} | kw)


def counts(call, start=-6, end=1):
    days = call("GET", f"/doses/progress?from={day(start)}&to={day(end)}")[1]["days"]
    assert [d["date"] for d in days] == [day(n) for n in range(start, end + 1)]
    return [(d["due_count"], d["checked_count"]) for d in days]


def test_day_layout(call):
    assert call("GET", "/doses")[1]["has_any_medication"] is False
    b = create(call, med("A", meal_relation="AFTER"), med("B", slots=["MORNING"], meal_relation="BEFORE"), PRN, name="혈압약")
    only = create(call, PRN, name="상비약")
    body = call("GET", "/doses")[1]
    assert body["date"] == day(0) and body["editable"] and body["has_any_medication"]
    assert [s["slot"] for s in body["slots"]] == ["MORNING", "DINNER"]
    morning = body["slots"][0]["bundles"][0]
    assert morning["bundle_id"] == b["id"] and morning["meal_relations"] == ["BEFORE", "AFTER"] and morning["has_prn"]
    assert [m["name"] for m in morning["medications"]] == ["A", "B", "진통제"]
    assert [x["bundle_id"] for x in body["prn_only_bundles"]] == [only["id"]]
    assert body["progress"]["due_count"] == 3
    assert call("GET", f"/doses?date={day(1)}")[1]["editable"] is False
    assert call("GET", f"/doses?date={day(-6)}")[1]["slots"] == []  # 먹기 시작하기 전


def test_check_scopes_are_idempotent(call):
    b = create(call, med("A"), med("B", slots=["MORNING"]), PRN)
    a, _, prn = (m["id"] for m in b["medications"])
    for _ in range(2):
        code, body = check(call, scope="SLOT", slot="MORNING", prn_medication_ids=[prn])
        assert code == 200 and body["slots"][0]["checked"] and not body["slots"][1]["checked"]
        assert all(m["checked"] for m in body["slots"][0]["bundles"][0]["medications"])
        assert body["progress"]["checked_count"] == 2  # PRN은 세지 않음
    body = check(call, scope="MEDICATION", medication_id=a, slot="MORNING", checked=False)[1]
    assert not body["slots"][0]["checked"] and body["progress"]["checked_count"] == 1
    body = check(call, scope="MEDICATION", medication_id=prn, checked=False)[1]
    assert not body["slots"][0]["bundles"][0]["medications"][-1]["checked"]
    assert check(call, scope="BUNDLE", bundle_id=b["id"], slot="DINNER")[1]["slots"][1]["checked"]


def test_past_days_keep_old_schedule_after_change_and_delete(call):
    b = create(call, med("A"))  # 5일 전부터 하루 2번
    m = b["medications"][0]["id"]
    check(call, scope="SLOT", slot="MORNING", date=day(-1))
    check(call, scope="SLOT", slot="MORNING")
    assert counts(call) == [(0, 0)] + [(2, 0)] * 4 + [(2, 1), (2, 1), (2, 0)]
    call("PUT", f"/medications/{m}", med("A", slots=["LUNCH"]))
    assert counts(call) == [(0, 0)] + [(2, 0)] * 4 + [(2, 1), (1, 0), (1, 0)]
    call("DELETE", f"/med-bundles/{b['id']}")
    assert counts(call) == [(0, 0)] + [(2, 0)] * 4 + [(2, 1), (0, 0), (0, 0)]


def test_removed_and_ended_medications(call):
    b = create(call, med("A", slots=["LUNCH"]), med("B", slots=["LUNCH"], continuous=False, duration_days=2))
    assert counts(call) == [(0, 0), (2, 0), (2, 0)] + [(1, 0)] * 5
    call("PUT", f"/med-bundles/{b['id']}", edit(b, med("B", slots=["LUNCH"], continuous=False, duration_days=2,
                                                       id=b["medications"][1]["id"])))
    assert counts(call) == [(0, 0), (2, 0), (2, 0)] + [(1, 0)] * 3 + [(0, 0)] * 2


def test_check_errors(client, call):
    b = create(call, med("A", slots=["LUNCH"]), PRN)
    other_prn = create(call, PRN)["medications"][0]["id"]
    m = b["medications"][0]["id"]
    assert check(call, scope="SLOT", slot="LUNCH", date=day(1))[1]["code"] == "FUTURE_DATE"
    assert check(call, scope="MEDICATION", medication_id=m, slot="MORNING")[1]["code"] == "MEDICATION_NOT_DUE"
    assert check(call, scope="MEDICATION", medication_id=m, slot="LUNCH", date=day(-9))[1]["code"] == "MEDICATION_NOT_DUE"
    assert check(call, scope="SLOT", slot="MORNING")[1]["code"] == "MEDICATION_NOT_DUE"
    assert check(call, scope="BUNDLE", bundle_id=b["id"], slot="LUNCH", prn_medication_ids=[other_prn])[0] == 400
    assert check(call, scope="SLOT")[0] == 400
    other = new_caller(client)
    assert check(other, scope="MEDICATION", medication_id=m, slot="LUNCH")[0] == 404
    assert check(other, scope="BUNDLE", bundle_id=b["id"], slot="LUNCH")[0] == 404
    assert counts(call, 0, 0) == [(1, 0)]  # 실패한 요청은 아무것도 저장하지 않음


@pytest.mark.parametrize("start, end, code", [(0, 41, 200), (0, 42, 400), (0, -1, 400)])
def test_progress_range(call, start, end, code):
    assert call("GET", f"/doses/progress?from={day(start)}&to={day(end)}")[0] == code

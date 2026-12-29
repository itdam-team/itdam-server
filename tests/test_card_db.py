"""건강 카드 · QR 공유 · 홈 · 알림 통합 테스트. 로컬 테스트 DB에서만 돌린다(test_auth_db.py 참고)."""
from datetime import date, datetime, timedelta, timezone

from app.core.config import get_settings
from app.core.kst import today_kst
from app.db.session import user_transaction
from tests.test_appointments_db import appt
from tests.test_auth_db import client, pytestmark  # noqa: F401
from tests.test_intake_db import call, new_caller  # noqa: F401
from tests.test_medications_db import PRN, create, day, med
from tests.test_signup_db import DOCTOR, PROFILE

ALL_ON = dict.fromkeys(["show_blood_type", "show_medications", "show_drug_reactions", "show_diagnoses", "show_history"], True)


def agree(call):
    assert call("POST", "/me/consents", {"items": [DOCTOR]})[0] == 200


def put(call, path, *items, answer="YES"):
    assert call("PUT", f"/intake/{path}", {"answer": answer, "items": list(items)})[0] == 200


def report(client, url):
    return client.get(f"/public/reports/{url.rsplit('/', 1)[1]}")


def test_empty_card(call):
    card = call("GET", "/health-card")[1]
    assert card["profile"] == PROFILE and card["doctor_view_consented"] is False
    assert {card[k]["state"] for k in ("diagnoses", "drug_reactions", "history", "medications")} == {"NOT_ENTERED"}
    assert card["intake"] == {"completed_count": 0, "total": 4, "next_unanswered": "DIAGNOSIS"}
    assert card["last_updated_at"].endswith("+09:00") and card["today_appointment_exists"] is False
    assert card["share_settings"] == ALL_ON


def test_card_and_public_report_agree(client, call):
    period = {"type": "YEAR", "year": 2022}
    put(call, "diagnoses", {"disease_code": "HTN", "period": period, "hospital_name": "예시의원"})
    put(call, "drug-reactions", {"drug_name": "CT 조영제", "symptom": "어지러움"}, {"symptom": "두드러기"})
    put(call, "surgeries", answer="NO")
    put(call, "implants", {"device_type": "스텐트", "period": {"type": "Y5_TO_10"}})
    create(call, med(meal_relation="BEFORE"), med("끝난 약", continuous=False, duration_days=1), PRN)
    call("POST", "/appointments", appt())
    agree(call)

    card = call("GET", "/health-card")[1]
    assert card["drug_reactions"] == {"state": "ENTERED", "drug_names": ["CT 조영제"], "unnamed_count": 1}
    assert [m["name"] for m in card["medications"]["items"]] == ["혈압약", "진통제"]
    assert card["today_appointment_exists"] and card["doctor_view_consented"]

    code, link = call("POST", "/share-links")
    assert code == 201 and link["ttl_minutes"] == 10 and link["view_minutes"] == 30 and len(link["url"].rsplit("/", 1)[1]) == 43
    res = report(client, link["url"])
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store" and res.headers["x-robots-tag"] == "noindex"
    web = res.json()
    for section in ("diagnoses", "history", "medications", "last_updated_at"):
        assert web[section] == card[section], section
    assert web["drug_reactions"]["items"][1] == {"drug_name": None, "symptom": "두드러기"}
    assert web["header"]["birth_year"] == 1958 and web["notice"]
    assert web["view_minutes"] == 30


def test_medication_state_none_when_all_ended_or_answer_no(client, call):
    agree(call)
    call("PUT", "/intake/current-meds", {"answer": "NO"})
    states = [call("GET", "/health-card")[1]["medications"]]
    b = create(call, med(continuous=False, duration_days=1))
    states.append(call("GET", "/health-card")[1]["medications"])
    assert states == [{"state": "NONE", "items": []}] * 2
    call("DELETE", f"/med-bundles/{b['id']}")  # 답은 YES인데 묶음이 없음
    assert call("GET", "/health-card")[1]["medications"]["state"] == "NOT_ENTERED"
    assert report(client, call("POST", "/share-links")[1]["url"]).json()["medications"]["state"] == "NOT_ENTERED"


def test_share_settings_hide_sections(client, call):
    assert call("GET", "/share-settings")[1] == ALL_ON | {"doctor_view_consent": None, "ttl_minutes": 10, "view_minutes": 30}
    assert call("PUT", "/share-settings", ALL_ON)[1]["code"] == "DOCTOR_VIEW_CONSENT_REQUIRED"
    assert call("POST", "/share-links")[1]["code"] == "DOCTOR_VIEW_CONSENT_REQUIRED"
    agree(call)
    body = call("PUT", "/share-settings", ALL_ON | {"show_blood_type": False, "show_history": False})[1]
    assert body["show_history"] is False and body["doctor_view_consent"]["doc_version"] == "test-now"
    assert call("GET", "/health-card")[1]["share_settings"] == ALL_ON | {"show_blood_type": False, "show_history": False}
    web = report(client, call("POST", "/share-links")[1]["url"]).json()
    assert "history" not in web and "blood_abo" not in web["header"] and "diagnoses" in web
    call("PUT", "/share-settings", dict.fromkeys(ALL_ON, False))
    assert call("POST", "/share-links")[1]["code"] == "NO_VISIBLE_ITEMS"


def set_link(call, **ago):
    """QR 링크의 시각을 과거로 옮긴다."""
    with user_transaction(*call.ids) as conn:
        for column, minutes in ago.items():
            conn.execute(f"UPDATE app.share_links SET {column} = now() - make_interval(mins => %s)", (minutes,))


def test_report_stays_open_for_30_minutes_from_first_open(client, call):
    agree(call)
    unopened = call("POST", "/share-links")[1]["url"]
    set_link(call, expires_at=1)
    assert report(client, unopened).status_code == 410  # 10분 안에 찍지 않은 QR

    opened = call("POST", "/share-links")[1]["url"]
    before = datetime.now(timezone.utc)
    first = report(client, opened).json()["expires_at"]
    assert timedelta(minutes=29, seconds=55) < datetime.fromisoformat(first) - before < timedelta(minutes=30, seconds=5)
    assert report(client, opened).json()["expires_at"] == first  # 다시 열어도 늘어나지 않는다

    newer = call("POST", "/share-links")[1]["url"]
    assert report(client, opened).json()["expires_at"] == first  # 새 QR을 발급해도 유지
    assert report(client, newer).status_code == 200
    set_link(call, expires_at=1)
    assert report(client, opened).status_code == report(client, newer).status_code == 410


def test_withdrawal_closes_opened_reports(client, call):
    agree(call)
    urls = []
    for _ in range(2):
        urls.append(call("POST", "/share-links")[1]["url"])
        assert report(client, urls[-1]).status_code == 200
    assert call("DELETE", "/me/consents/DOCTOR_VIEW")[0] == 204
    assert [report(client, u).status_code for u in urls] == [410, 410]

    agree(call)
    url = call("POST", "/share-links")[1]["url"]
    assert report(client, url).status_code == 200
    assert call("DELETE", "/me")[0] == 204
    assert report(client, url).status_code == 410


def test_links_die_on_reissue_and_withdrawal(client, call):
    agree(call)
    first, second = (call("POST", "/share-links")[1]["url"] for _ in range(2))  # first는 열기 전에 재발급됨
    assert report(client, second).status_code == 200
    gone = [report(client, first), client.get("/public/reports/nope")]
    assert call("DELETE", "/me/consents/DOCTOR_VIEW")[0] == 204
    assert call("DELETE", "/me/consents/DOCTOR_VIEW")[0] == 204
    gone.append(report(client, second))
    agree(call)  # 다시 동의해도 옛 링크는 살아나지 않는다
    gone.append(report(client, second))
    assert {(r.status_code, r.text, r.headers["cache-control"]) for r in gone} == {(410, gone[0].text, "no-store")}
    assert call("DELETE", "/me/consents/TERMS")[1]["code"] == "CONSENT_NOT_WITHDRAWABLE"


def test_public_report_without_web_db_is_503(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "web_database_url", "")
    assert client.get("/public/reports/x").json()["code"] == "SERVICE_UNAVAILABLE"


def test_home(call):
    create(call, med())
    visit = call("POST", "/appointments", appt())[1]
    code, home = call("GET", "/home")
    assert code == 200 and home["date"] == day(0) and [a["id"] for a in home["appointment_cards"]] == [visit["id"]]
    days = [date.fromisoformat(d["date"]) for d in home["week"]]
    assert len(days) == 7 and days[0].weekday() == 0 and today_kst() in days
    today = next(d for d in home["week"] if d["date"] == day(0))
    assert today["has_appointment"] and today == home["doses"]["progress"]
    assert call("GET", "/home?date=2026-11-22")[1]["week"][0]["date"] == "2026-11-16"


def test_notification_settings_and_list(client, call):
    body = call("GET", "/notification-settings")[1]
    assert body["medication_enabled"] and body["medication_times"]["LUNCH"] == "12:30"
    off = {"medication_enabled": False, "appointment_enabled": True}
    assert call("PUT", "/notification-settings", off)[1] == body | off == call("GET", "/notification-settings")[1]

    with user_transaction(*call.ids) as conn:
        def add(kind, age="0 days"):
            conn.execute("""INSERT INTO app.notifications (user_id, type, title, body, sent_at)
                            VALUES (%s, %s, 't', 'b', now() - %s::interval)""", (call.ids[0], kind, age))
        add("MEDICATION", "31 days")
        for _ in range(30):
            add("MEDICATION")
        add("MEDICATION_NO_CHECK")
        add("APPOINTMENT")
    first = call("GET", "/notifications")[1]
    assert len(first["items"]) == 30 and first["items"][0]["type"] == "APPOINTMENT"
    rest = call("GET", f"/notifications?cursor={first['next_cursor']}")[1]
    assert len(rest["items"]) == 2 and rest["next_cursor"] is None
    assert call("GET", "/notifications?type=MEDICATION")[1]["items"][0]["type"] == "MEDICATION_NO_CHECK"
    assert len(call("GET", "/notifications?type=APPOINTMENT")[1]["items"]) == 1
    assert new_caller(client)("GET", "/notifications")[1] == {"items": [], "next_cursor": None}

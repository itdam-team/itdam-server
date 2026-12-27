"""명세 R1: 서버의 "오늘"과 응답 시각은 항상 한국 시간."""
from datetime import date, datetime, timedelta, timezone
from typing import Annotated

from pydantic import AfterValidator

KST = timezone(timedelta(hours=9))
KstDatetime = Annotated[datetime, AfterValidator(lambda d: d.astimezone(KST))]


def today_kst() -> date:
    return datetime.now(KST).date()

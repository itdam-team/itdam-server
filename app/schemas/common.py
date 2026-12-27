from datetime import date
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StringConstraints

Slot = Literal["MORNING", "LUNCH", "DINNER", "BEDTIME", "PRN"]
DaySlot = Literal["MORNING", "LUNCH", "DINNER", "BEDTIME"]
MealRelation = Literal["BEFORE", "AFTER", "WITH", "ANY"]

# 날짜 계산이 파이썬·DB 범위를 넘지 않게 막는다.
CalendarDate = Annotated[date, Field(ge=date(1900, 1, 1), le=date(2100, 12, 31))]


def text(max_length: int) -> StringConstraints:
    """적은 문장은 그대로 저장하되 공백만 있는 값은 막는다."""
    return StringConstraints(min_length=1, max_length=max_length, pattern=r"\S")


blank_to_null = AfterValidator(lambda v: v if v and v.strip() else None)

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints, field_validator

from app.core.kst import today_kst
from app.schemas.auth import SignupStep


class Profile(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
    birth_date: date
    sex: Literal["M", "F"]
    blood_abo: Literal["A", "B", "AB", "O", "UNKNOWN"] | None = None
    blood_rh: Literal["POS", "NEG", "UNKNOWN"] | None = None

    @field_validator("birth_date")
    @classmethod
    def not_future(cls, v: date) -> date:
        if v > today_kst():
            raise ValueError("미래 날짜")
        return v


class Me(BaseModel):
    signup_step: SignupStep
    profile: Profile | None = None

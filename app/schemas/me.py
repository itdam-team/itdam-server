from datetime import date
from typing import Literal

from pydantic import BaseModel

from app.schemas.auth import SignupStep


class Profile(BaseModel):
    name: str
    birth_date: date
    sex: Literal["M", "F"]
    blood_abo: Literal["A", "B", "AB", "O", "UNKNOWN"] | None = None
    blood_rh: Literal["POS", "NEG", "UNKNOWN"] | None = None


class Me(BaseModel):
    signup_step: SignupStep
    profile: Profile | None = None

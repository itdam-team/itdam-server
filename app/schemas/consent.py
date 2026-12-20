from typing import Literal

from pydantic import BaseModel, Field

from app.core.kst import KstDatetime

ConsentType = Literal["AGE_OVER_14", "TERMS", "PRIVACY", "HEALTH_DATA", "DOCTOR_VIEW"]


class ConsentDoc(BaseModel):
    type: ConsentType
    version: str
    title: str
    required: bool
    url: str | None


class ConsentItemIn(BaseModel):
    type: ConsentType
    doc_version: str


class ConsentsIn(BaseModel):
    items: list[ConsentItemIn] = Field(min_length=1)


class Consent(BaseModel):
    type: ConsentType
    doc_version: str
    agreed_at: KstDatetime

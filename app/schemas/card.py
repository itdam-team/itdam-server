from typing import Literal

from pydantic import BaseModel

from app.core.kst import KstDatetime
from app.schemas.common import MealRelation, Slot
from app.schemas.intake import IntakeItem, Period
from app.schemas.me import Profile

EntryState = Literal["ENTERED", "NONE", "NOT_ENTERED"]


class CardDiagnosis(BaseModel):
    name: str
    period: Period | None
    hospital_name: str | None


class CardSurgery(BaseModel):
    name: str
    period: Period | None


class CardAdmission(BaseModel):
    reason: str
    period: Period | None
    hospital_name: str | None


class CardImplant(BaseModel):
    device_type: str
    period: Period | None
    note: str | None


class CardMedication(BaseModel):
    name: str
    dose_text: str
    meal_relation: MealRelation | None
    slots: list[Slot]


class Diagnoses(BaseModel):
    state: EntryState
    items: list[CardDiagnosis]


class DrugReactions(BaseModel):
    state: EntryState
    drug_names: list[str]
    unnamed_count: int


class History(BaseModel):
    state: EntryState
    surgeries: list[CardSurgery]
    admissions: list[CardAdmission]
    implants: list[CardImplant]


class Medications(BaseModel):
    state: EntryState
    items: list[CardMedication]


class CardIntake(BaseModel):
    completed_count: int
    total: int
    next_unanswered: IntakeItem | None


class ShareSettingsIn(BaseModel):
    show_blood_type: bool
    show_medications: bool
    show_drug_reactions: bool
    show_diagnoses: bool
    show_history: bool


class HealthCard(BaseModel):
    profile: Profile
    diagnoses: Diagnoses
    drug_reactions: DrugReactions
    history: History
    medications: Medications
    last_updated_at: KstDatetime
    intake: CardIntake
    doctor_view_consented: bool
    today_appointment_exists: bool
    share_settings: ShareSettingsIn  # 공개 설정에서 끈 구역에 "비공개" 칩을 붙이기 위함(05-01)


class ShareLink(BaseModel):
    url: str
    expires_at: KstDatetime  # 이때까지 QR을 찍어야 열린다
    ttl_minutes: int
    view_minutes: int  # 레포트가 열려 있는 시간(처음 연 때부터)


class DoctorViewConsent(BaseModel):
    agreed_at: KstDatetime
    doc_version: str


class ShareSettings(ShareSettingsIn):
    doctor_view_consent: DoctorViewConsent | None
    ttl_minutes: int
    view_minutes: int

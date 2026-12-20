from datetime import date
from typing import Literal

from pydantic import BaseModel, model_validator

from app.schemas.common import CalendarDate, DaySlot, MealRelation


class DayProgress(BaseModel):
    date: date
    due_count: int
    checked_count: int
    has_appointment: bool
    is_future: bool


class Progress(BaseModel):
    days: list[DayProgress]


class DoseMedication(BaseModel):
    medication_id: int
    name: str
    dose_text: str
    is_prn: bool
    checked: bool


class DoseBundle(BaseModel):
    bundle_id: int
    name: str
    meal_relations: list[MealRelation]
    checked: bool
    has_prn: bool
    medications: list[DoseMedication]


class DoseSlot(BaseModel):
    slot: DaySlot
    checked: bool
    bundles: list[DoseBundle]


class DayDoses(BaseModel):
    date: date
    progress: DayProgress
    editable: bool
    has_any_medication: bool
    slots: list[DoseSlot]
    prn_only_bundles: list[DoseBundle]


class DoseCheckIn(BaseModel):
    date: CalendarDate
    slot: DaySlot | None = None
    scope: Literal["SLOT", "BUNDLE", "MEDICATION"]
    bundle_id: int | None = None
    medication_id: int | None = None
    checked: bool
    prn_medication_ids: list[int] = []

    @model_validator(mode="after")
    def scope_fields(self):
        if self.scope != "MEDICATION" and self.slot is None:
            raise ValueError("SLOT · BUNDLE이면 slot 필수")
        if self.scope == "BUNDLE" and self.bundle_id is None:
            raise ValueError("BUNDLE이면 bundle_id 필수")
        if self.scope == "MEDICATION" and self.medication_id is None:
            raise ValueError("MEDICATION이면 medication_id 필수")
        return self

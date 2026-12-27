from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import CalendarDate, MealRelation, Slot, blank_to_null, text

Storage = Literal["ROOM_TEMP", "ROOM_TEMP_LIGHT_PROTECTED"]
SLOT_ORDER = ["MORNING", "LUNCH", "DINNER", "BEDTIME", "PRN"]
Hospital = Annotated[str | None, Field(max_length=100), blank_to_null]


class MedicationIn(BaseModel):
    id: int | None = None
    ocr_index: int | None = None
    name: Annotated[str, text(100)]
    dose_text: Annotated[str, text(30)]
    duration_days: int | None = Field(default=None, ge=1, le=365)
    continuous: bool
    slots: list[Slot] = Field(min_length=1)
    meal_relation: MealRelation | None = None
    caution: Annotated[str | None, Field(max_length=300), blank_to_null] = None
    storage: Storage | None = None
    mfds_item_seq: Annotated[str | None, Field(max_length=20), blank_to_null] = None
    ingredient_name: Annotated[str | None, Field(max_length=300), blank_to_null] = None
    strength: Annotated[str | None, Field(max_length=50), blank_to_null] = None
    instruction_raw: Annotated[str | None, Field(max_length=500), blank_to_null] = None
    dose_columns_raw: dict[str, str | None] | None = None

    @model_validator(mode="after")
    def schedule(self):
        if len(set(self.slots)) != len(self.slots) or ("PRN" in self.slots and len(self.slots) > 1):
            raise ValueError("slots는 중복 없이, PRN은 혼자만")
        self.slots = sorted(self.slots, key=SLOT_ORDER.index)
        if self.slots == ["PRN"]:
            self.continuous = True
        if self.continuous:
            self.duration_days = None
        elif self.duration_days is None:
            raise ValueError("continuous=false면 duration_days 필수")
        return self


class BundleUpdateIn(BaseModel):
    name: Annotated[str, text(30)]
    start_date: CalendarDate
    notify: bool
    dispensing_date: CalendarDate | None = None
    hospital_name: Hospital = None
    pharmacy_name: Hospital = None
    medications: list[MedicationIn] = Field(min_length=1)


class BundleIn(BundleUpdateIn):
    source: Literal["PHOTO", "MANUAL"]
    ocr_job_id: int | None = None

    @model_validator(mode="after")
    def photo_needs_ocr_job(self):
        if (self.source == "PHOTO") != (self.ocr_job_id is not None):
            raise ValueError("ocr_job_id는 source=PHOTO일 때만, 그때는 필수")
        return self


class Medication(BaseModel):
    id: int
    name: str
    dose_text: str
    daily_times: int | None
    duration_days: int | None
    continuous: bool
    end_date: date | None
    ended: bool
    slots: list[Slot]
    meal_relation: MealRelation | None
    caution: str | None
    is_prn: bool
    storage: Storage | None
    mfds_item_seq: str | None
    ingredient_name: str | None
    strength: str | None
    instruction_raw: str | None
    dose_columns_raw: dict[str, str | None] | None
    image_url: str | None


class Bundle(BaseModel):
    id: int
    name: str
    start_date: date
    notify: bool
    source: Literal["PHOTO", "MANUAL"]
    dispensing_date: date | None
    hospital_name: str | None
    pharmacy_name: str | None
    medication_count: int
    medications: list[Medication]


class CurrentMeds(BaseModel):
    answer: Literal["YES", "NO", "DONT_KNOW", "SKIPPED"] | None
    bundles: list[Bundle]


class CurrentMedsIn(BaseModel):
    answer: Literal["YES", "NO", "DONT_KNOW", "SKIPPED"]
    delete_registered_bundles: bool = False


class DrugSearchIn(BaseModel):
    q: str = Field(min_length=2, max_length=50)
    limit: int = Field(10, ge=1, le=20)


class DrugCandidate(BaseModel):
    mfds_item_seq: str
    name: str
    image_url: str | None

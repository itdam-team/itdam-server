from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, StringConstraints, model_serializer, model_validator

from app.core.kst import today_kst

IntakeItem = Literal["DIAGNOSIS", "DRUG_REACTION", "SURGERY_ADMISSION", "CURRENT_MEDS"]


class Disease(BaseModel):
    code: str
    name: str
    measurement_type: Literal["BP", "GLUCOSE"] | None


class IntakeItemStatus(BaseModel):
    item: IntakeItem
    status: Literal["ANSWERED", "SKIPPED", "UNANSWERED"]


class IntakeOverview(BaseModel):
    items: list[IntakeItemStatus]
    completed_count: int
    next_unanswered: IntakeItem | None


def _text(max_length: int) -> StringConstraints:
    # 적은 문장은 그대로 저장하되 공백만 있는 값은 막는다.
    return StringConstraints(min_length=1, max_length=max_length, pattern=r"\S")


_blank_to_null = AfterValidator(lambda v: v if v and v.strip() else None)


class Period(BaseModel):
    type: Literal["YEAR", "WITHIN_5Y", "Y5_TO_10", "OVER_10Y", "UNKNOWN"]
    year: int | None = Field(default=None, ge=1900)

    @model_validator(mode="after")
    def year_only_for_year_type(self):
        if (self.type == "YEAR") != (self.year is not None):
            raise ValueError("year는 type=YEAR일 때만")
        if self.year and self.year > today_kst().year:
            raise ValueError("미래 연도")
        return self

    @model_serializer
    def without_empty_year(self) -> dict:
        return {"type": self.type} | ({"year": self.year} if self.year else {})


class DrugReaction(BaseModel):
    id: int | None = None
    drug_name: Annotated[str | None, Field(max_length=100), _blank_to_null] = None
    symptom: Annotated[str, _text(500)]


class Surgery(BaseModel):
    id: int | None = None
    name: Annotated[str, _text(100)]
    period: Period | None = None


class Admission(BaseModel):
    id: int | None = None
    reason: Annotated[str, _text(200)]
    period: Period | None = None
    hospital_name: Annotated[str | None, Field(max_length=100), _blank_to_null] = None


class Implant(BaseModel):
    id: int | None = None
    device_type: Annotated[str, _text(50)]
    period: Period | None = None
    note: Annotated[str | None, Field(max_length=200), _blank_to_null] = None


class AnswerIn[T](BaseModel):
    answer: Literal["YES", "NO", "SKIPPED"]
    items: list[T]


class Answer[T](BaseModel):
    answer: Literal["YES", "NO", "SKIPPED"] | None
    items: list[T]


TreatmentStatus = Literal["TREATING", "NOT_TREATING", "UNKNOWN"]


class DiagnosisIn(BaseModel):
    id: int | None = None
    disease_code: str | None = None
    custom_name: Annotated[str, _text(50)] | None = None
    period: Period | None = None
    hospital_name: Annotated[str | None, Field(max_length=100), _blank_to_null] = None
    hospital_unknown: bool = False
    treatment_status: TreatmentStatus | None = None

    @model_validator(mode="after")
    def one_disease(self):
        given = (self.disease_code is not None) + (self.custom_name is not None)
        if given == 2 or (given == 0 and self.id is None):
            raise ValueError("disease_code 또는 custom_name 중 하나")
        return self


class Diagnosis(BaseModel):
    id: int
    disease_code: str | None
    name: str
    period: Period | None
    hospital_name: str | None
    hospital_unknown: bool
    treatment_status: TreatmentStatus | None
    complete: bool

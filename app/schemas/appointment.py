from datetime import date, datetime, time
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, BeforeValidator, Field

from app.core.kst import KST, KstDatetime
from app.schemas.common import CalendarDate, blank_to_null, text

Kind = Literal["VISIT", "TEST"]
DiseaseChoice = Literal["HTN", "DM", "OTHER"]
State = Literal["BEFORE_MEMO", "MEMO_WRITTEN", "TODAY", "STARTED", "SUMMARIZED", "PAST_NO_SUMMARY"]
ClockIn = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
Clock = Annotated[str, BeforeValidator(lambda v: v.strftime("%H:%M") if isinstance(v, time) else v)]
Note = Annotated[str | None, Field(max_length=1000), blank_to_null]


class AppointmentIn(BaseModel):
    kind: Kind
    hospital_text: Annotated[str, text(100)]
    appt_date: CalendarDate
    appt_time: ClockIn | None = None
    disease_choice: DiseaseChoice | None = None
    custom_disease_name: Annotated[str | None, Field(max_length=50), blank_to_null] = None
    prep_note: Note = None


class AppointmentCard(BaseModel):
    id: int
    kind: Kind
    hospital_text: str
    appt_date: date
    appt_time: Clock | None
    days_left: int
    state: State
    has_summary: bool


class MemoItemIn(BaseModel):
    text: Annotated[str, text(200)]
    written_at: AwareDatetime | None = None


class MemoItem(BaseModel):
    text: str
    written_at: KstDatetime


class MemoIn(BaseModel):
    questions: Annotated[list[Annotated[str, text(200)]], Field(max_length=20)] | None = None
    memo: Annotated[list[MemoItemIn], Field(max_length=20)] | None = None


class Memo(BaseModel):
    questions: list[str] = []
    memo: list[MemoItem] = []


class BloodPressureIn(BaseModel):
    systolic: int = Field(ge=40, le=300)
    diastolic: int = Field(ge=20, le=200)
    measured_at: AwareDatetime = Field(ge=datetime(1900, 1, 1, tzinfo=KST), lt=datetime(2101, 1, 1, tzinfo=KST))


class BloodPressure(BaseModel):
    systolic: int
    diastolic: int
    measured_at: KstDatetime


class Glucose(BaseModel):
    glucose: int | None = Field(default=None, ge=10, le=1000)
    context: Literal["FASTING", "POSTPRANDIAL"] | None = None


class Vitals(BaseModel):
    bp: BloodPressure | None = None
    glucose: Glucose | None = None


class VisitSummaryIn(BaseModel):
    heard_explanation: Annotated[str | None, Field(max_length=2000), blank_to_null] = None
    med_change: Literal["CHANGED", "SAME", "UNKNOWN"] | None = None
    next_appt_known: Literal["KNOWN", "UNKNOWN", "NONE"] | None = None
    next_appt_date: CalendarDate | None = None
    next_appt_time: ClockIn | None = None
    todo_note: Note = None


class NextAppointment(BaseModel):
    id: int
    appt_date: date
    appt_time: Clock | None


class VisitSummary(BaseModel):
    heard_explanation: str | None
    med_change: Literal["CHANGED", "SAME", "UNKNOWN"] | None
    next_appt_known: Literal["KNOWN", "UNKNOWN", "NONE"] | None
    next_appt_date: date | None
    next_appt_time: Clock | None
    todo_note: str | None
    next_appointment: NextAppointment | None
    saved_at: KstDatetime


class Appointment(AppointmentCard):
    disease_choice: DiseaseChoice | None
    custom_disease_name: str | None
    measurement_type: Literal["BP", "GLUCOSE"] | None
    prep_note: str | None
    started_at: KstDatetime | None
    memo: Memo
    vitals: Vitals
    summary: VisitSummary | None

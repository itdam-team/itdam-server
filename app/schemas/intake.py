from typing import Literal

from pydantic import BaseModel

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

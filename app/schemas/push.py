from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class PushTokenIn(BaseModel):
    device_id: UUID
    platform: Literal["ANDROID", "IOS"]
    token: str = Field(min_length=1, max_length=4096)

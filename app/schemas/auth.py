from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

SignupStep = Literal["CONSENT", "PROFILE", "DONE"]


class LoginIn(BaseModel):
    provider_token: str = Field(min_length=1, description="Google은 ID 토큰, 카카오는 액세스 토큰")
    device_id: UUID


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=1)


class LogoutIn(BaseModel):
    device_id: UUID
    refresh_token: str | None = Field(default=None, description="Authorization 헤더가 없거나 만료됐을 때")


class AuthTokens(BaseModel):
    access_token: str
    refresh_token: str
    expires_in: int
    refresh_expires_in: int
    signup_step: SignupStep

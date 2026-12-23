from pydantic import BaseModel, Field, StrictInt
from typing import Literal


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=200)


class RegisterIn(LoginIn):
    display_name: str = Field(min_length=1, max_length=150)
    invite_code: str


class ConnectionIn(BaseModel):
    alias: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=8, max_length=512)
    database: str = Field(min_length=1, max_length=120)
    login: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1)


class ControlIn(BaseModel):
    title: str = Field(min_length=1, max_length=150)
    kind: Literal["ecommerce", "installations", "remote_work"]
    connection_id: str
    company_id: int | None = Field(default=None, gt=0)
    options: dict[str, StrictInt] = Field(default_factory=dict)
    image_data: str | None = Field(default=None, max_length=900000)


class ControlUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=150)
    position: int | None = Field(default=None, ge=0)
    kind: Literal["ecommerce", "installations", "remote_work"] | None = None
    connection_id: str | None = None
    company_id: int | None = Field(default=None, gt=0)
    options: dict[str, StrictInt] | None = None
    image_data: str | None = Field(default=None, max_length=900000)


class ControlOrderIn(BaseModel):
    ids: list[str] = Field(min_length=1)



class AlertRuleIn(BaseModel):
    metric_code: str = Field(min_length=1, max_length=64)
    operator: Literal["gt", "gte", "lt", "lte"]
    threshold: float = Field(ge=0, le=1000000000, allow_inf_nan=False)
    severity: Literal["info", "warning", "critical"] = "warning"


class NotificationPreferencesIn(BaseModel):
    recipient_email: str | None = Field(default=None, max_length=254)
    alerts_enabled: bool = False
    minimum_severity: Literal["info", "warning", "critical"] = "warning"
    digest_frequency: Literal["none", "daily", "weekly"] = "none"
    digest_hour: int = Field(default=8, ge=0, le=23)

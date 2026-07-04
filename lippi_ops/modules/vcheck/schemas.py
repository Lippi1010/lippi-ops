from pydantic import BaseModel


class LoginIn(BaseModel):
    username: str
    password: str


class UserIn(BaseModel):
    username: str
    password: str
    role: str = "readonly"
    enabled: bool = True


class UserUpdate(BaseModel):
    password: str | None = None
    role: str | None = None
    enabled: bool | None = None


class VCenterIn(BaseModel):
    name: str
    host: str
    username: str
    password: str
    verify_ssl: bool = False
    enabled: bool = True
    schedule_cron: str = "0 2 * * *"


class VCenterUpdate(BaseModel):
    name: str
    host: str
    username: str
    password: str = ""
    verify_ssl: bool = False
    enabled: bool = True
    schedule_cron: str = "0 2 * * *"


class VCenterOut(BaseModel):
    id: int
    name: str
    host: str
    username: str
    verify_ssl: bool
    enabled: bool
    schedule_cron: str

    class Config:
        orm_mode = True
        from_attributes = True


class RuleUpdate(BaseModel):
    key: str
    value: str
    enabled: bool = True


class NotificationIn(BaseModel):
    webhook: str = ""
    enabled: bool = False
    min_severity: str = "critical"
    repeat_hours: int = 24
    send_recovery: bool = True
    smtp_enabled: bool = False
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    smtp_from: str = ""
    smtp_to: str = ""


class RiskUpdate(BaseModel):
    status: str
    owner: str = ""
    note: str = ""


class RiskBatchUpdate(BaseModel):
    ids: list[int]
    status: str | None = None
    severity: str | None = None
    owner: str = ""
    note: str = ""
    clear_owner: bool = False
    clear_note: bool = False


class IdBatch(BaseModel):
    ids: list[int]


class FindingSeverityUpdate(BaseModel):
    severity: str

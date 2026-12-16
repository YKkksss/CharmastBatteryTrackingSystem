from datetime import datetime, timezone
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.errors import ApiError
from app.modules.auth.ses import mailbox


class PlatformPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    registration: bool = False
    registration_role: Literal["editor", "admin"] = "editor"
    until: AwareDatetime | None = None
    domains: list[str] = Field(default_factory=list, max_length=30)
    invitations: bool = True
    invite_hours: int = Field(default=24, ge=1, le=168)
    session_days: int = Field(default=7, ge=1, le=30)
    concurrent: bool = True
    password_length: int = Field(default=12, ge=12, le=30)
    attempts: int = Field(default=6, ge=3, le=10)
    file_capacity_gb: int | None = Field(default=None, ge=0, le=8_000_000, strict=True)

    @field_validator("domains")
    @classmethod
    def normalize_domains(cls, values):
        if any("@" in value for value in values):
            raise ValueError("请输入邮箱域名。")
        return sorted({mailbox("staff@" + domain).split("@")[1] for domain in values})

    @property
    def open(self):
        return self.registration and (not self.until or self.until > datetime.now(timezone.utc))

    def validate_password(self, password):
        if len(password) < self.password_length:
            raise ApiError(400, "PASSWORD_TOO_SHORT", f"当前密码策略要求至少 {self.password_length} 个字符。")


async def load_policy(connection, lock=False):
    query = "SELECT policy FROM platform_settings WHERE singleton"
    result = await connection.execute(query + (" FOR SHARE" if lock else ""))
    return PlatformPolicy.model_validate((await result.fetchone())[0])

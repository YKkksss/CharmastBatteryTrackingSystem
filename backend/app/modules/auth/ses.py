import json
import re
from dataclasses import replace
from enum import StrEnum
from secrets import randbelow

from email_validator import validate_email
from tencentcloud.common.credential import Credential
from tencentcloud.common.exception.tencent_cloud_sdk_exception import TencentCloudSDKException
from tencentcloud.common.profile.client_profile import ClientProfile
from tencentcloud.common.profile.http_profile import HttpProfile
from tencentcloud.ses.v20201002 import models, ses_client

from app.config import Settings
from app.credentials import windows_credentials
from app.modules.files.cos import read_credentials


SYSTEM_NAME = "乌托邦电池追踪系统"
TEMPLATE_ID = 75310
EXPIRE_MINUTES = 10


class EmailAction(StrEnum):
    TEST = "邮件服务测试"
    LOGIN = "登录账号"
    REGISTER = "注册账号"
    RESET_PASSWORD = "重置密码"
    BIND_EMAIL = "绑定邮箱"
    CHANGE_EMAIL = "修改邮箱"


class EmailDeliveryError(Exception):
    pass


def generate_code() -> str:
    return f"{randbelow(1_000_000):06d}"


def mailbox(value: str) -> str:
    return validate_email(value.strip(), check_deliverability=False, allow_smtputf8=False).normalized.lower()


async def mail_settings(connection, settings):
    row = await (await connection.execute("SELECT appearance->>'name' FROM platform_settings")).fetchone()
    return replace(settings, mail_system_name=row[0] or SYSTEM_NAME)


def send_code(settings: Settings, recipient: str, action: EmailAction, code: str) -> str:
    if not settings.ses_sender or not (settings.cos or settings.allow_insecure_local_auth):
        raise EmailDeliveryError("未配置邮件服务。")
    if not isinstance(action, EmailAction) or not re.fullmatch(r"[0-9]{6}", code):
        raise ValueError("验证码或操作类型无效。")
    template = models.Template()
    template.TemplateID = TEMPLATE_ID
    template.TemplateData = json.dumps({
        "system_name": settings.mail_system_name,
        "action": action.value,
        "code": code,
        "expire_minutes": str(EXPIRE_MINUTES),
    }, ensure_ascii=False)
    message = models.SendEmailRequest()
    message.FromEmailAddress = mailbox(settings.ses_sender)
    message.Destination = [mailbox(recipient)]
    message.Subject = f"【{settings.mail_system_name}】{action.value}验证码"
    message.Template = template
    message.TriggerType = 1
    try:
        source = settings.cos
        if source and settings.ses_credential_file:
            source = replace(source, credential_file=settings.ses_credential_file)
        identifier, key = read_credentials(source) if source else windows_credentials("PBDMPS/COS/dev")
        if not identifier or not key:
            raise OSError
        credential = Credential(identifier, key)
        profile = ClientProfile(httpProfile=HttpProfile(reqTimeout=10))
        client = ses_client.SesClient(credential, "ap-guangzhou", profile)
        result = client.SendEmail(message)
    except (OSError, TencentCloudSDKException) as exc:
        error = exc.get_code() if isinstance(exc, TencentCloudSDKException) else "CredentialUnavailable"
        raise EmailDeliveryError(error) from None
    if not result.MessageId:
        raise EmailDeliveryError("MissingMessageId")
    return result.MessageId

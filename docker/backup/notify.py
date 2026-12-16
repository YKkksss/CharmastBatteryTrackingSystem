import json
import sys

from email_validator import validate_email
from tencentcloud.common.credential import Credential
from tencentcloud.ses.v20201002 import models, ses_client


def send():
    with open("/ses.json") as stream:
        keys = json.load(stream)
    params = json.load(sys.stdin)
    client = ses_client.SesClient(Credential(keys["SecretId"], keys["SecretKey"]), "ap-guangzhou")
    template = models.Template()
    template.TemplateID = int(params["template"])
    template.TemplateData = json.dumps(params["variables"])
    mail = models.SendEmailRequest()
    mail.FromEmailAddress = params["sender"]
    mail.Destination = [validate_email(params["email"], check_deliverability=False).normalized]
    mail.Subject = "数据库与扫码页备份失败"
    mail.Template = template
    mail.TriggerType = 1
    if not client.SendEmail(mail).MessageId:
        raise ValueError


if __name__ == "__main__":
    try:
        send()
    except Exception:
        sys.exit(1)

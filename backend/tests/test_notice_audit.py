from asyncio import run
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

from app.modules.audit_changes import audit_detail
from app.modules.auth.notice_audit import health_body, inspect_audit, review_body, security_body


def test_review_notification_fields_and_redaction():
    review_id = str(uuid4())
    changes = {
        "model_name": "K14E", "page_version": 2, "review_id": review_id,
        "qr_token": "not-for-disclosure", "template_name": "https://private.invalid",
    }
    text = review_body("model_qr_submit", changes, "orfeika", "private@example.com", "待审核", [])
    for value in ("审核中心", "业务资料审核", "K14E", "orfeika", review_id, "页面版本 · 2", "待审核"):
        assert value in text
    assert "private" not in text and "not-for-disclosure" not in text
    change = review_body("management_request_submit", {"request_type": "domain_change"}, "", "提交人", "待审核", [])
    assert "网站绑定变更" in change and "管理操作审核" in change


def test_health_errors_and_recovery():
    metrics = {"used_bytes": 90 * 1024**3, "capacity_bytes": 100 * 1024**3, "threshold_percent": 85}
    text = health_body("file_capacity_alert", metrics, None, True, [])
    assert all(value in text for value in ("90.00 GB", "100.00 GB", "90.0%", "85%", "查看额度"))
    reset = health_body("file_capacity_alert", {**metrics, "capacity_bytes": 0}, None, False, [])
    assert "不限" in reset and "预警已解除" in reset
    failure = health_body("file_public_availability", {
        "error": "PUBLICATION_ONLINE_CONTENT_MISMATCH", "resource_kind": "attachment",
        "sample_id": "object", "http_status": 200,
    }, "品牌名称", True, [])
    assert all(value in failure for value in ("附件抽检异常", "不一致", "object", "200", "品牌名称"))


def test_member_permissions_and_platform_notifications_hide_private_values():
    settings = security_body("platform_update", {
        "before": {"domains": []}, "after": {"domains": ["example.com"], "logo": "private-data"},
    }, "管理员", None, [])
    assert "邮箱域名限制" in settings and "平台标志" in settings
    assert "example.com" not in settings and "private-data" not in settings
    changes = {"before": {"permissions": ["old"]}, "after": {"permissions": ["new1", "new2"]}}
    rights = security_body("member_permissions_update", changes, "管理员", "业务员", [])
    assert "新增 2 项，移除 1 项" in rights and "业务员" in rights and "new1" not in rights


def test_transfer_success_emits_one_redacted_security_notice_for_admins_and_bots():
    now = datetime(2026, 12, 1, 3, 4, tzinfo=UTC)
    uid, actor, target = uuid4(), uuid4(), uuid4()
    db, emit = AsyncMock(), AsyncMock()
    changes = {
        "before": {"username": "new.owner", "role": "admin"},
        "after": {"username": "new.owner", "role": "super_admin"},
        "previous_owner": "previous.owner", "method": "email", "email": "private@example.com", "code": "123456",
    }
    db.execute.return_value.fetchall.return_value = [
        (uid, "transfer_super_admin", outcome, "app_user", str(target), now, None, actor,
         "operator", changes, "super_admin", "current.username")
        for outcome in ("failure", "success")
    ]
    run(inspect_audit(db, emit, now))
    assert "transfer_super_admin" in db.execute.await_args.args[1][1]
    emit.assert_awaited_once()
    conn, source, topic, title, message = emit.await_args.args
    assert conn is db and source == str(uid) and topic == "security" and title == "总管理员权限已转让"
    assert all(value in message for value in ("previous.owner", "new.owner", "重新登录", "普通管理员", str(uid)))
    assert "private" not in message and "123456" not in message
    detail = run(audit_detail(db, {"action": "transfer_super_admin", "changes": changes}, security=True))
    assert detail["metadata"] == {
        "previous_owner": "previous.owner", "new_owner": "new.owner", "verification_method": "email",
    }


def test_personal_notifications_never_sent_to_bots():
    now = datetime(2026, 12, 1, 3, 4, tzinfo=UTC)
    recipient = uuid4()
    events = [
        (uuid4(), action, "success", "app_user", str(recipient), now, None, recipient,
         "operator", {"email": "private@example.com", "code": "123456"}, "editor", "operator")
        for action in ["password_change", "bind_email", "member_register"]
    ]
    db, emit = AsyncMock(), AsyncMock()
    db.execute.return_value.fetchall.return_value = events
    run(inspect_audit(db, emit, now))
    assert emit.await_count == 2
    for call in emit.await_args_list:
        assert call.args[-2:] == (recipient, False)
        message = call.args[4]
        assert "2026-12-01 11:04:00" in message and "审计编号" in message
        assert "private" not in message and "123456" not in message

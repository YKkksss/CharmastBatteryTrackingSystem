from app.modules.auth.notice_format import details, safe_label, time_text
from app.modules.auth.notice_jobs import ERRORS
from app.modules.auth.permissions import is_admin


REVIEWS = {
    "management_request_submit": "管理操作", "batch_review_submit": "批次资料",
    "brand_scan_template_submit": "品牌模板", "model_qr_submit": "扫码页",
    "model_qr_withdraw_submit": "扫码页撤回",
}
DECISIONS = {
    "model_qr_cancelled": "model_qr_submit",
    "management_request_approve": "management_request_submit",
    "management_request_reject": "management_request_submit",
    "batch_review_approve": "batch_review_submit", "batch_review_return": "batch_review_submit",
    **{f"{base}_{suffix}": f"{base}_submit" for base in ("brand_scan_template", "model_qr", "model_qr_withdraw")
       for suffix in ("approved", "returned")},
}
HEALTH = {"file_public_availability": "公开页或附件访问", "file_capacity_alert": "文件库容量"}
SECURITY = {"member_access_update": "成员权限或状态已修改", "member_permissions_update": "成员权限已修改",
            "member_password_reset": "成员密码已重置", "platform_update": "系统设置已更新",
            "transfer_super_admin": "总管理员权限已转让"}
REQUESTS = {
    "brand_create": "新增品牌", "brand_update": "修改品牌", "brand_delete": "删除品牌",
    "domain_change": "网站绑定变更", "security_change": "安全设置变更",
    "member_change": "成员变更", "formal_delete": "正式删除",
}
SETTINGS = {
    "name": "平台名称", "title": "标题", "logo": "平台标志", "favicon": "标签页图标",
    "login_logo": "登录页标志", "background": "登录背景", "copyright": "版权信息",
    "registration": "自主注册", "registration_role": "注册角色", "until": "注册期限",
    "domains": "邮箱域名限制", "invitations": "邀请开关", "invite_hours": "邀请有效期",
    "session_days": "登录有效期", "concurrent": "多设备登录", "password_length": "密码长度",
    "attempts": "登录重试次数", "file_capacity_gb": "文件库容量上限",
}
ROLES = {"editor": "维护专员", "admin": "管理员", "super_admin": "总管理员"}
STATES = {"active": "启用", "disabled": "停用"}


def review_body(action, changes, brand, actor, state, trace):
    original = DECISIONS.get(action, action)
    module = "管理操作审核" if original == "management_request_submit" else "业务资料审核"
    if action in REVIEWS:
        impact = "申请正在等待审核，提交不代表变更已生效。"
        advice = f"请未参与本轮操作的管理员进入审核中心 → {module}，查看申请详情并核对变更。"
    elif action == "model_qr_cancelled":
        impact = "送审内容已保留为草稿，本次撤销不影响已发布页面。"
        advice = "可在型号管理的二维码管理中继续编辑扫码页，确认后重新提交审核。"
    elif state == "审核通过":
        impact = "审批环节已完成，实际生效情况以执行或发布结果为准。"
        advice = "请在审核中心 → 我的申请查看后续处理结果。"
    else:
        impact = "本次申请未通过审核，未按本次申请执行变更。"
        advice = "请在审核中心 → 我的申请查看退回原因，修改后重新提交。"
    category = REQUESTS.get(changes.get("request_type"), REVIEWS[original])
    return details(
        "审核中心 / " + module, f"{category}申请{state}。", impact, advice,
        ("品牌", safe_label(brand)), ("型号", safe_label(changes.get("model_name"))),
        ("批次", safe_label(changes.get("batch_code"))), ("模板", safe_label(changes.get("template_name"))),
        ("页面版本", safe_label(changes.get("page_version"))),
        ("提交人" if action in REVIEWS else "撤销人" if action == "model_qr_cancelled" else "审核人", safe_label(actor)),
        ("申请编号", safe_label(changes.get("review_id") or changes.get("request_id"))), *trace,
    )


def health_body(action, changes, brand, failed, trace):
    if action == "file_capacity_alert":
        used, limit = changes.get("used_bytes"), changes.get("capacity_bytes")
        usage = f"{used / 1024**3:,.2f} GB" if isinstance(used, int) else None
        capacity = f"{limit / 1024**3:,.2f} GB" if isinstance(limit, int) and limit else "不限" if limit == 0 else None
        ratio = f"{used * 100 / limit:.1f}%" if usage and isinstance(limit, int) and limit > 0 else None
        threshold = changes.get("threshold_percent")
        return details(
            "文件库 / 容量管理", "文件库用量已达到预警阈值。" if failed else "文件库容量预警已解除。",
            "达到上限后，新文件或新版本可能无法上传。" if failed else "当前用量已不再触发容量告警。",
            "在文件库 → 查看额度核对占用；按需调整容量上限或清理无用文件。" if failed
            else "在文件库 → 查看额度确认剩余空间，并关注后续增长。",
            ("已用容量", usage), ("容量上限", capacity), ("使用率", ratio),
            ("预警阈值", f"{threshold}%" if isinstance(threshold, int) else None), *trace,
        )
    resource = {"page": "页面", "attachment": "附件"}.get(changes.get("resource_kind"), "公开页及附件")
    code = changes.get("error")
    reason = ERRORS.get(code, "未能通过公开访问校验")
    return details(
        "消费者扫码页 / 可用性巡检", f"{resource}抽检异常：{reason}。" if failed else "本轮公开访问抽检通过。",
        "该品牌的消费者可能无法查看对应资料或下载附件。" if failed else "抽检对象当前可用，未对所有页面逐一验证。",
        "请从链接与二维码核对公开页面及附件，并检查域名、证书和发布记录。" if failed
        else "请复核此前异常的页面及附件，继续观察巡检结果。",
        ("品牌", safe_label(brand)), ("抽检对象编号", safe_label(changes.get("sample_id"))),
        ("发布编号", safe_label(changes.get("publication_id"))), ("已检查附件数", safe_label(changes.get("checked_files"))),
        ("HTTP 状态", safe_label(changes.get("http_status"))), ("错误码", code if code in ERRORS else None), *trace,
    )


def security_body(action, changes, actor, member, trace):
    before, after = changes.get("before") or {}, changes.get("after") or {}
    if action == "transfer_super_admin":
        return details(
            "成员角色管理", "总管理员权限已转让给接任人。",
            "原总管理员已变为普通管理员，接任人获得全部权限。双方的登录会话已失效，需要重新登录。",
            "请核对交接双方。如发现异常，请立即联系平台负责人，并在「成员与安全日志」中核查记录。",
            ("原总管理员", safe_label(changes.get("previous_owner") or actor)),
            ("新总管理员", safe_label(after.get("username") or member)), *trace,
        )
    if action == "platform_update":
        changed = [label for key, label in SETTINGS.items() if before.get(key) != after.get(key)]
        return details(
            "系统设置", "管理员修改了平台配置。", "变更可能影响所有品牌的后台使用或账号安全策略。",
            "在业务操作日志核对修改前后差异；未经授权时请联系管理员恢复设置。",
            ("变更项", "、".join(changed)), ("操作人", safe_label(actor)), *trace,
        )
    fields = [
        ("涉及成员", safe_label(after.get("username") or member)), ("操作人", safe_label(actor)),
    ]
    if action == "member_access_update":
        impact = "该成员的原有登录会话已失效，后续访问按最新角色和状态控制。"
        for key, label, labels in (("role", "角色", ROLES), ("status", "账号状态", STATES)):
            if before.get(key) != after.get(key):
                fields.append((label, f"{labels.get(before.get(key), '未知')} → {labels.get(after.get(key), '未知')}"))
    elif action == "member_permissions_update":
        impact = "该成员可执行的业务操作范围已调整。"
        old, new = set(before.get("permissions", [])), set(after.get("permissions", []))
        fields.append(("权限变化", f"新增 {len(new - old)} 项，移除 {len(old - new)} 项"))
    elif action == "member_password_reset":
        impact = "该成员的旧密码和已有会话已失效，需要使用新密码重新登录。"
    else:
        impact = "新账号拥有管理员权限，可管理平台设置、成员和业务审核。"
    description = SECURITY.get(action, "新成员以管理员身份注册" if action == "member_register" else "已创建管理员账号")
    return details(
        "成员角色管理", description + "。", impact,
        "在成员角色管理核对账号和授权范围；如非预期，请立即限制该账号并检查业务操作日志。", *fields, *trace,
    )


async def inspect_audit(conn, emit, since):
    actions = [*REVIEWS, *DECISIONS, *HEALTH, *SECURITY, "member_create", "member_register", "password_change", "bind_email"]
    events = await (await conn.execute("""
        SELECT a.id,a.action,a.outcome,a.object_kind,a.object_id,a.occurred_at,b.internal_name,
               a.actor_id,a.actor_snapshot,a.changes,coalesce(a.changes->'after'->>'role',m.role),m.username
        FROM audit_events a LEFT JOIN brand_workspaces b ON a.brand_id=b.id
        LEFT JOIN app_users m ON a.object_kind='app_user' AND m.id::text=a.object_id
        WHERE a.occurred_at >= %s AND a.action=ANY(%s)
          AND NOT EXISTS (
              SELECT 1 FROM model_qr_reviews r
              WHERE a.action='model_qr_submit' AND r.id=(a.changes->>'review_id')::uuid AND r.status='cancelled'
          )
        ORDER BY a.occurred_at,a.id
    """, (since, actions))).fetchall()
    for uid, action, outcome, kind, target, at, brand, actor_id, actor, changes, role, member in events:
        changes = changes or {}
        trace = [("事件时间", time_text(at)), ("审计编号", str(uid))]
        if action in HEALTH:
            failed = outcome in ("failure", "failed")
            await emit(conn, str(uid), "alert" if failed else "recovery", HEALTH[action] + ("异常" if failed else "恢复正常"),
                       health_body(action, changes, brand, failed, trace))
        elif outcome != "success":
            continue
        elif action in REVIEWS:
            await emit(conn, str(uid), "review", REVIEWS[action] + "待审核",
                       review_body(action, changes, brand, actor, "待审核", trace))
        elif action in SECURITY or (action in ("member_create", "member_register") and is_admin(role)):
            await emit(conn, str(uid), "security", SECURITY.get(action, "新增管理员账号"),
                       security_body(action, changes, actor, member, trace))
        elif action in ("password_change", "bind_email") and actor_id:
            title = "您的密码已更新" if action == "password_change" else "您的绑定邮箱已变更"
            await emit(conn, str(uid), "security", title, details(
                "个人信息 / 账号安全", title + "。", "此次变更涉及您本人的账号。",
                "如非本人操作，请立即联系管理员检查登录日志和账号安全。", *trace,
            ), actor_id, False)
        elif action in DECISIONS:
            original = DECISIONS[action]
            submission = await (await conn.execute("""
                SELECT actor_id FROM audit_events WHERE object_kind=%s AND object_id=%s
                AND action=%s AND occurred_at<=%s AND (%s::text IS NULL OR changes->>'review_id'=%s)
                ORDER BY occurred_at DESC LIMIT 1
            """, (kind, target, original, at, changes.get("review_id"), changes.get("review_id")))).fetchone()
            if submission and submission[0]:
                if action == "model_qr_cancelled":
                    state = "已撤销"
                    title = "扫码页审核申请已撤销"
                else:
                    state = "已退回" if "return" in action or "reject" in action else "审核通过"
                    title = REVIEWS[original] + state
                await emit(conn, str(uid), "result", title,
                           review_body(action, changes, brand, actor, state, trace), submission[0], False)

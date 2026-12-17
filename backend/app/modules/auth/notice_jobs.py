from uuid import UUID

from psycopg.rows import dict_row

from app.modules.auth.notice_format import details, safe_label, time_text


ERRORS = {
    "PUBLICATION_ONLINE_CONTENT_MISMATCH": "线上返回的内容、大小、类型或编码与待发布文件不一致",
    "PUBLICATION_ONLINE_HTTP_STATUS": "线上访问未返回预期的 HTTP 200",
    "PUBLICATION_ONLINE_CACHE_POLICY": "线上响应缺少禁止缓存的要求",
    "PUBLICATION_ONLINE_TLS": "域名的 HTTPS 证书校验失败",
    "PUBLICATION_ONLINE_TIMEOUT": "线上校验超时",
    "PUBLICATION_ONLINE_UNREACHABLE": "无法连接公开页面服务",
    "PUBLICATION_FILE_UNAVAILABLE": "发布所需的文件不可用",
    "PUBLICATION_FILE_MISMATCH": "附件与送审文件不一致",
    "PUBLICATION_LANGUAGE_UNAVAILABLE": "缺少发布所需的语言内容",
    "PUBLICATION_RELEASE_MISMATCH": "发布文件与版本清单不一致",
    "PUBLICATION_STORAGE_UNAVAILABLE": "无法访问发布存储目录",
    "PUBLICATION_PERMISSION_CHANGED": "发布权限已变化",
    "PUBLICATION_ROUTE_INVALID": "公开路由不符合要求",
    "PUBLICATION_GENERATION_CONFLICT": "线上版本已变化",
    "PUBLICATION_POINTER_RECOVERY_FAILED": "未能恢复原来的公开版本",
    "MODEL_QR_RELEASE_CONFLICT": "当前线上版本与回滚前提不符",
    "MODEL_QR_NOT_FOUND": "未找到对应二维码",
    "QR_PUBLICATION_DOMAIN_UNVERIFIED": "二维码域名尚未核验",
    "QR_PUBLICATION_MISSING": "尚无可用的发布记录",
    "QR_SELECTION_CHANGED": "所选二维码已变化",
    "credentials_unavailable": "翻译凭据不可用",
    "invalid_credentials": "翻译服务凭据校验失败",
    "rate_limited": "翻译请求已达限流阈值",
    "access_denied": "翻译服务未授权",
    "unsupported_language_pair": "翻译服务不支持该语言组合",
    "service_not_enabled": "未开通翻译服务",
    "service_unavailable_or_overdue": "翻译服务不可用或账户欠费",
    "timeout": "翻译服务响应超时",
    "invalid_response": "翻译服务未返回有效译文",
    "request_failed": "请求翻译服务失败",
    "provider_translation_failed": "翻译供应商未完成翻译",
    "service_error": "翻译服务返回异常",
    "unsupported_kind": "当前任务进程不支持此操作",
    "worker_interrupted": "任务进程在执行中断开",
}

JOBS = {
    "model_qr.publish": ("资料发布", "型号管理 / 扫码页发布", "在审核中心核对送审版本，排查后重试发布。"),
    "publication.activate": ("资料发布", "型号管理 / 批次资料发布", "在审核中心核对批次和发布记录，再重试。"),
    "model_qr.withdraw": ("扫码页撤回", "型号管理 / 扫码页撤回", "检查撤回审核记录并核对当前公开版本。"),
    "translation.scan": ("翻译任务", "扫码页翻译", "检查翻译服务、额度及语言设置，再单独重试目标语言。"),
    "model_qr.export": ("二维码导出", "链接与二维码 / 型号码导出", "核对型号和导出范围，再重新导出。"),
    "catalog.qr_export": ("二维码导出", "链接与二维码 / 批次码导出", "核对批次和发布状态，再重新导出。"),
    "catalog.bulk_exchange": ("批量资料处理", "型号管理 / 批量资料", "查看批量任务明细，核对数据后再重试失败项。"),
    "brand.domain.verify": ("域名核验", "品牌管理 / 网站绑定", "查看核验详情，核对域名解析、证书及访问结果。"),
    "files.verify": ("上传文件校验", "文件库 / 上传校验", "检查文件详情及存储可用性，再重新上传。"),
    "files.health.notify": ("文件库告警投递", "文件库 / 运行提醒", "检查通知渠道及文件库告警记录。"),
    "system.check": ("运行自检", "系统运行 / 服务自检", "检查任务进程、数据库连接及磁盘空间。"),
}
GENERIC = ("后台任务", "系统运行 / 后台任务", "请运维人员按任务编号检查任务进程日志。")
PUBLICATIONS = {"model_qr.publish", "publication.activate"}
RESOURCES = {"page": "默认页", "language": "语言页", "attachment": "附件", "logo": "品牌标志"}


def job_message(row, previous_id=None, previous=None):
    kind, at = row["kind"], row["finished_at"]
    label, module, advice = JOBS.get(kind, GENERIC)
    if kind == "translation.scan":
        module = {"qr": "型号管理 / 扫码页翻译", "template": "品牌管理 / 扫码页模板翻译"}.get(row["scope"], module)
    elif kind == "model_qr.publish" and row["rollback"]:
        label, module = "扫码页回滚", "型号管理 / 发布历史"
    failed = row["state"] == "failed"
    failure = row if failed else previous or {}
    code = failure.get("last_error")
    reason = ERRORS.get(code)
    fields = [
        ("品牌", safe_label(row["brand"])), ("型号", safe_label(row["model"])),
        ("批次", safe_label(row["batch"])), ("模板", safe_label(row["template"])),
        ("版本", f"第 {row['version']} 版" if str(row["version"]).isdigit() else None),
        ("原文语言", safe_label(row["source_locale"])), ("目标语言", safe_label(row["locale"])),
    ]
    if failed:
        description = reason or f"{label}未完成，请按任务编号查阅后台记录"
        impact = "本次任务失败，请核对关联业务的处理结果。"
        if kind in PUBLICATIONS:
            impact = {
                "previous": "本次版本未上线，仍保留上一公开版。",
                "unpublished": "此次发布未生效，尚无公开版本。",
            }.get(row["fallback"], "未确认新版上线，请检查当前公开版本。")
            if code == "PUBLICATION_ONLINE_CONTENT_MISMATCH":
                advice = "请运维核对候选页路由、代理缓存与发布文件，修复后在发布记录中重试。"
        elif kind == "translation.scan":
            impact = "目标语言可能缺译或仍为旧译文，发布前请检查。"
    else:
        description = f"同一对象的后续{label}已成功。"
        impact = "请以本次任务结果为准。"
        advice = "核对业务结果，无需重复操作。"
        if kind in PUBLICATIONS and row["status"] == "verified":
            description, impact = "新版已发布并通过线上访问校验。", "消费者可通过原地址访问新版。"
            advice = "可扫码抽查页面内容，不必再次提交审核。"
        elif kind == "translation.scan":
            impact, advice = "目标语言翻译任务已完成，尚不代表已发布。", "请在翻译面板核对本次译文。"
        fields.extend([("原问题", reason), ("原失败任务编号", previous_id)])
        if previous:
            seconds = max(0, int((at - previous["finished_at"]).total_seconds()))
            minutes, seconds = divmod(seconds, 60)
            fields.extend([("失败时间", time_text(previous["finished_at"])), ("恢复用时", f"{minutes} 分 {seconds} 秒")])
    resource = RESOURCES.get(failure.get("resource"))
    language = safe_label(failure.get("language"))
    if resource and language:
        resource += f"（{language}）"
    http = failure.get("http_status")
    prefix = "" if failed else "原"
    fields.extend([
        (prefix + "校验环节", resource),
        (prefix + "HTTP 状态", http if str(http).isdigit() else None),
        (prefix + "错误码", code if reason else None),
        ("任务编号" if failed else "恢复任务编号", row["id"]),
        ("执行次数", row["attempts"]),
        ("失败时间" if failed else "恢复时间", time_text(at)),
    ])
    return label + ("失败" if failed else "已恢复"), details(module, description, impact, advice, *fields)


async def emit_job_notices(conn, emit, notices):
    previous = {}
    for _, _, uid, last in notices:
        if last:
            try:
                previous[uid] = UUID(last.rsplit(":", 2)[-2])
            except (ValueError, IndexError):
                pass
    ids = {uid for _, _, uid, _ in notices} | set(previous.values())
    async with conn.cursor(row_factory=dict_row) as cursor:
        await cursor.execute("""
            SELECT j.id,j.kind,j.state,j.finished_at,j.last_error,j.attempts,j.result->>'status' AS status,
                j.result#>>'{verification,resource,kind}' AS resource,
                j.result#>>'{verification,resource,language}' AS language,
                j.result#>>'{verification,http_status}' AS http_status,
                j.result#>>'{verification,fallback}' AS fallback,
                j.payload->>'scope' AS scope,j.payload->>'locale' AS locale,
                j.payload->>'source_locale' AS source_locale,j.payload ? 'rollback' AS rollback,
                coalesce(j.payload->>'version',c.draft_version::text) AS version,
                coalesce(j.payload#>>'{approved,identity,brand_name}',b.internal_name) AS brand,
                coalesce(j.payload#>>'{approved,identity,model}',m.brand_model,c.review_data#>>'{identity,model}') AS model,
                c.review_data#>>'{identity,batch_code}' AS batch,t.name AS template
            FROM background_jobs j
            LEFT JOIN model_qr_codes q ON q.id::text=coalesce(j.payload->>'qr_id',
                CASE WHEN j.payload->>'scope'='qr' THEN j.payload->>'subject_id' END)
            LEFT JOIN product_models m ON m.id=q.model_id
            LEFT JOIN named_brand_scan_templates t ON j.payload->>'scope'='template'
                AND t.id::text=j.payload->>'subject_id'
            LEFT JOIN emergency_publication_confirmations c ON c.id::text=j.payload->>'confirmation_id'
            LEFT JOIN brand_workspaces b ON b.id=coalesce(q.brand_id,c.brand_id,t.brand_id)
            WHERE j.id=ANY(%s::uuid[])
        """, (list(ids),))
        jobs = {row["id"]: row for row in await cursor.fetchall()}
    for source, channel, uid, _ in notices:
        if uid in jobs:
            prior = previous.get(uid)
            title, body = job_message(jobs[uid], prior, jobs.get(prior))
            await emit(conn, source, channel, title, body)

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from fastapi import Depends

from app.errors import ApiError

if TYPE_CHECKING:
    from app.modules.auth.repository import StaffSession


OPERATION_PERMISSIONS = {
    "brand.draft.edit": ("品牌管理", "编辑品牌公开资料草稿"),
    "model.create": ("型号与颜色", "新建型号"),
    "model.edit": ("型号与颜色", "编辑型号身份"),
    "model.copy": ("型号与颜色", "复制型号"),
    "variant.create": ("型号与颜色", "新增颜色"),
    "variant.edit": ("型号与颜色", "编辑颜色"),
    "model.content.edit": ("型号与颜色", "编辑型号扫码资料和默认资料"),
    "batch.create": ("批次列表", "建档批次"),
    "batch.edit": ("批次列表", "编辑批次身份"),
    "batch.content.edit": ("批次列表", "编辑批次扫码资料"),
    "batch.attachments.edit": ("批次列表", "维护批次附件引用"),
    "template.create": ("产品资料模板", "新建产品资料模板"),
    "template.edit": ("产品资料模板", "编辑产品资料模板"),
    "template.bind": ("产品资料模板", "绑定型号默认模板"),
    "model.import": ("资料导入", "导入型号 Excel"),
    "batch.import": ("资料导入", "批次多行录入"),
    "file.upload": ("文件库", "上传文件和登记入库"),
    "qr.export.single": ("链接与二维码", "下载单个已签发二维码"),
    "qr.export.bulk": ("链接与二维码", "批量导出已签发二维码"),
}
ALL_OPERATIONS = frozenset(OPERATION_PERMISSIONS)


def effective_permissions(role: str, stored: Iterable[str] | None) -> frozenset[str]:
    if role == "admin" or (role == "editor" and stored is None):
        return ALL_OPERATIONS
    if role == "editor":
        return ALL_OPERATIONS.intersection(stored or ())
    return frozenset()


def check_allowed(allowed: frozenset[str], codes: Iterable[str]) -> None:
    missing = [code for code in dict.fromkeys(codes) if code not in allowed]
    if missing:
        labels = "、".join(OPERATION_PERMISSIONS[code][1] for code in missing)
        raise ApiError(403, "ACCESS_DENIED", f"当前账号未获授权：{labels}。", details={"missing_permissions": missing})


def check_permissions(session: StaffSession, *codes: str) -> None:
    check_allowed(session.permissions, codes)


def require_permission(code: str):
    from app.modules.auth.routes import require_staff

    async def dependency(session=Depends(require_staff)):
        check_permissions(session, code)
        return session

    return dependency


async def lock_permissions(connection, session: StaffSession, *codes: str) -> None:
    result = await connection.execute("""
        SELECT operation_permissions FROM public.app_users
        WHERE id = %s AND role = %s AND status = 'active' AND auth_version = %s
        FOR SHARE
    """, (session.user_id, session.role, session.auth_version))
    account = await result.fetchone()
    if account is None:
        raise ApiError(403, "ACCESS_DENIED", "账号状态或角色已变更，请重新登录。")
    active = await connection.execute("""
        SELECT id FROM public.user_sessions
        WHERE id = %s AND user_id = %s AND revoked_at IS NULL AND expires_at > CURRENT_TIMESTAMP
        FOR SHARE
    """, (session.id, session.user_id))
    if await active.fetchone() is None:
        raise ApiError(401, "SESSION_EXPIRED", "登录会话已失效，请重新登录。")
    check_allowed(effective_permissions(session.role, account[0]), codes)

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from fastapi import Depends

from app.errors import ApiError

if TYPE_CHECKING:
    from app.modules.auth.repository import StaffSession


ADMIN_ROLES = frozenset({"admin", "super_admin"})
STAFF_ROLES = ADMIN_ROLES | {"editor"}
MANAGED_ROLES = {"super_admin": {"admin", "editor"}, "admin": {"editor"}}


def is_admin(role: str) -> bool:
    return role in ADMIN_ROLES


def check_managed_role(actor_role: str, target_role: str) -> None:
    if target_role not in MANAGED_ROLES.get(actor_role, ()):
        raise ApiError(403, "ACCESS_DENIED", "只能管理下级角色的账号，不能管理本人、同级或上级账号。")


OPERATION_PERMISSIONS = {
    "brand.draft.edit": ("品牌管理", "编辑品牌公开资料草稿"),
    "model.create": ("型号管理", "新建型号"),
    "model.edit": ("型号管理", "编辑型号身份"),
    "model.copy": ("型号管理", "复制型号"),
    "variant.create": ("型号管理", "新增颜色"),
    "variant.edit": ("型号管理", "编辑颜色"),
    "model.qr.create": ("型号管理", "新建型号二维码"),
    "model.qr.edit": ("型号管理", "编辑二维码扫码页"),
    "model.qr.submit": ("型号管理", "提交二维码审核"),
    "model.content.edit": ("型号管理", "编辑型号扫码资料和默认资料"),
    "batch.create": ("批次列表", "建档批次"),
    "batch.edit": ("批次列表", "编辑批次身份"),
    "batch.content.edit": ("批次列表", "编辑批次扫码资料"),
    "batch.attachments.edit": ("批次列表", "维护批次附件引用"),
    "batch.review.submit": ("批次列表", "提交批次审核"),
    "template.bind": ("型号管理", "沿用历史型号资料"),
    "model.import": ("资料导入", "导入型号 Excel"),
    "batch.import": ("资料导入", "批次多行录入"),
    "file.upload": ("文件库", "上传文件和登记入库"),
    "qr.export.single": ("链接与二维码", "下载单个已签发二维码"),
    "qr.export.bulk": ("链接与二维码", "批量导出二维码"),
}
ALL_OPERATIONS = frozenset(OPERATION_PERMISSIONS)
PAGE_PERMISSIONS = {
    "page.workspace": "工作台",
    "page.brands": "品牌管理",
    "page.models": "型号管理",
    "page.batches": "批次列表",
    "page.reviews": "审核中心",
    "page.links": "链接与二维码",
    "page.sites": "网站绑定",
    "page.files": "文件库",
    "page.messages": "消息中心",
    "page.members": "成员角色管理",
    "page.analytics": "访问统计",
    "page.audit": "业务操作日志",
    "page.settings": "系统设置",
    "page.tutorial": "使用教程",
}
ALL_PAGES = frozenset(PAGE_PERMISSIONS)
EDITOR_PAGES = ALL_PAGES - {"page.members", "page.settings"}
OPERATION_PAGES = {
    "brand.draft.edit": ("page.brands",),
    "model.create": ("page.models",),
    "model.edit": ("page.models",),
    "model.copy": ("page.models",),
    "variant.create": ("page.models",),
    "variant.edit": ("page.models",),
    "model.content.edit": ("page.models",),
    "model.qr.create": ("page.models", "page.links"),
    "model.qr.edit": ("page.models", "page.links"),
    "model.qr.submit": ("page.models", "page.links"),
    "batch.create": ("page.batches",),
    "batch.edit": ("page.batches",),
    "batch.content.edit": ("page.batches",),
    "batch.attachments.edit": ("page.batches",),
    "batch.review.submit": ("page.batches",),
    "template.bind": ("page.models",),
    "model.import": ("page.models",),
    "batch.import": ("page.batches",),
    "file.upload": ("page.files",),
    "qr.export.single": ("page.links", "page.models", "page.batches"),
    "qr.export.bulk": ("page.links", "page.models"),
}


def assigned_permissions(role: str, stored: Iterable[str] | None) -> frozenset[str]:
    if role not in STAFF_ROLES:
        return frozenset()
    if role == "super_admin" or stored is None:
        return ALL_OPERATIONS
    return ALL_OPERATIONS.intersection(stored)


def effective_pages(role: str, stored: Iterable[str] | None = None) -> frozenset[str]:
    if role not in STAFF_ROLES:
        return frozenset()
    available = EDITOR_PAGES if role == "editor" else ALL_PAGES
    if role == "super_admin" or stored is None:
        return available
    return available.intersection(stored)


def effective_permissions(
    role: str, stored: Iterable[str] | None, stored_pages: Iterable[str] | None,
) -> frozenset[str]:
    pages = effective_pages(role, stored_pages)
    return frozenset(code for code in assigned_permissions(role, stored) if not pages.isdisjoint(OPERATION_PAGES[code]))


def check_allowed_pages(allowed: frozenset[str], codes: tuple[str, ...]) -> None:
    if allowed.isdisjoint(codes):
        labels = "、".join(PAGE_PERMISSIONS[code] for code in codes)
        raise ApiError(403, "PAGE_ACCESS_DENIED", f"当前账号无权访问「{labels}」。", details={"missing_pages": list(codes)})


def check_pages(session: StaffSession, *codes: str) -> None:
    check_allowed_pages(session.pages, codes)


def require_page(*codes: str):
    from app.modules.auth.routes import require_staff

    async def dependency(session=Depends(require_staff)):
        check_pages(session, *codes)
        return session

    return dependency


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
        SELECT operation_permissions, page_permissions FROM public.app_users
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
    permissions = effective_permissions(session.role, *account)
    check_allowed(permissions, codes)
    if session.pages != effective_pages(session.role, account[1]) or session.permissions != permissions:
        raise ApiError(403, "ACCESS_DENIED", "当前账号权限已变更，请刷新页面。")

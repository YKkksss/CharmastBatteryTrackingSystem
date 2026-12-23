from asyncio import run
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from app.errors import ApiError
from app.modules.catalog.batch_review import decision_blocker
from app.modules.catalog.brand_support import lock_brand_admin, require_brand_admin
from app.modules.catalog.model_qr_repository import can_cancel_review
from app.modules.catalog.named_scan_templates import can_decide
from app.modules.catalog.qr_tasks import actor_current


@pytest.mark.parametrize("role", ["admin", "super_admin"])
def test_brand_admin_lock_rechecks_exact_current_role(role):
    actor = SimpleNamespace(user_id=uuid4(), auth_version=3, role=role)
    connection = AsyncMock()
    cursor = connection.execute.return_value
    cursor.fetchone.return_value = (actor.user_id,)
    assert run(require_brand_admin(actor)) is actor
    run(lock_brand_admin(connection, actor))
    assert connection.execute.call_args.args[1] == (actor.user_id, role, actor.auth_version)
    cursor.fetchone.return_value = None
    with pytest.raises(ApiError) as denied:
        run(lock_brand_admin(connection, actor))
    assert denied.value.status_code == 403


@pytest.mark.parametrize("role,admin", [("admin", True), ("super_admin", True), ("editor", False)])
def test_catalog_review_authority_and_self_review(role, admin):
    actor = SimpleNamespace(user_id=uuid4(), role=role, permissions=set(), pages={"page.reviews"})
    policy = SimpleNamespace(publication_review_required=True)
    other = uuid4()
    batch = {"status": "pending", "participants": [{"id": str(other)}]}
    template = {"review_status": "pending", "brand_status": "active", "participants": [other]}
    qr = {"review_status": "pending", "review_submitted_by": other}
    assert decision_blocker(batch, actor, policy) == (None if admin else "admin_only")
    assert can_decide(template, actor) is admin
    assert can_cancel_review(qr, actor) is admin
    batch["participants"].append({"id": str(actor.user_id)})
    template["participants"].append(actor.user_id)
    assert decision_blocker(batch, actor, policy) == ("self_review" if admin else "admin_only")
    assert not can_decide(template, actor)


@pytest.mark.parametrize("role,admin", [("admin", True), ("super_admin", True), ("editor", False)])
def test_preprint_worker_checks_administrator_role(role, admin):
    payload = {"actor_id": uuid4(), "auth_version": 2, "purpose": "preprint", "delivery": "package"}
    connection = Mock()
    connection.execute.return_value.fetchone.return_value = (role, None, None)
    assert actor_current(connection, payload) is admin

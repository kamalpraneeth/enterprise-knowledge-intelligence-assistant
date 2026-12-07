"""
Comprehensive security, RBAC, Document ACL, quota enforcement, user admin,
audit logging, auth edge-case, and reindex-all tests.
"""
from datetime import datetime, timedelta, timezone
import uuid

from fastapi import HTTPException
from httpx import AsyncClient
import jwt
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.rate_limit import get_client_ip
from app.core.security import create_access_token, create_refresh_token, hash_password
from app.models.conversation import AgentApproval, ApprovalStatus, ToolExecution, ToolStatus
from app.models.document import Document
from app.models.user import User, UserRole
from app.services.quota import check_and_enforce_quota, record_llm_usage


def _auth(user: User) -> dict[str, str]:
    token = create_access_token({"sub": user.id, "role": user.role.value})
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_admin_users_crud_and_self_lockout_guards(
    client: AsyncClient,
    db: AsyncSession,
    admin_user: User,
    employee_user: User,
):
    admin_h = _auth(admin_user)
    emp_h = _auth(employee_user)

    # Non-admin blocked from user management
    assert (await client.get("/api/users/", headers=emp_h)).status_code == 403
    assert (
        await client.post(
            "/api/users/",
            headers=emp_h,
            json={"email": "new@test.com", "full_name": "New User", "password": "Password123!", "role": "employee"},
        )
    ).status_code == 403

    # Create user as admin
    create_resp = await client.post(
        "/api/users/",
        headers=admin_h,
        json={
            "email": "KM@Test.com",
            "full_name": "Knowledge Manager",
            "password": "StrongPassword123!",
            "role": "knowledge_manager",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["email"] == "km@test.com"
    assert created["role"] == "knowledge_manager"

    # Duplicate email rejected (409) & invalid role rejected (422)
    dup = await client.post(
        "/api/users/",
        headers=admin_h,
        json={"email": "km@test.com", "full_name": "Dup", "password": "StrongPassword123!", "role": "employee"},
    )
    assert dup.status_code == 409

    bad_role = await client.post(
        "/api/users/",
        headers=admin_h,
        json={"email": "bad@test.com", "full_name": "Bad Role", "password": "StrongPassword123!", "role": "superroot"},
    )
    assert bad_role.status_code == 422

    # List users excludes demo by default and includes when requested
    demo_resp = await client.post("/api/auth/demo-session")
    assert demo_resp.status_code == 201

    list_no_demo = await client.get("/api/users/?include_demo=false", headers=admin_h)
    assert list_no_demo.status_code == 200
    assert all(u["role"] != "demo" for u in list_no_demo.json()["items"])

    list_with_demo = await client.get("/api/users/?include_demo=true", headers=admin_h)
    assert list_with_demo.status_code == 200
    assert any(u["role"] == "demo" for u in list_with_demo.json()["items"])

    # Admin self-lockout protections: cannot deactivate or demote self
    assert (
        await client.patch(f"/api/users/{admin_user.id}", headers=admin_h, json={"is_active": False})
    ).status_code == 400
    assert (
        await client.patch(f"/api/users/{admin_user.id}", headers=admin_h, json={"role": "employee"})
    ).status_code == 400
    assert (await client.delete(f"/api/users/{admin_user.id}", headers=admin_h)).status_code == 400

    # Valid update & invalid role update & 404 on unknown user
    upd = await client.patch(
        f"/api/users/{created['id']}",
        headers=admin_h,
        json={"full_name": "Updated KM", "role": "employee", "is_active": False},
    )
    assert upd.status_code == 200
    assert upd.json()["full_name"] == "Updated KM"
    assert upd.json()["role"] == "employee"
    assert upd.json()["is_active"] is False

    assert (
        await client.patch(f"/api/users/{created['id']}", headers=admin_h, json={"role": "invalid"})
    ).status_code == 422
    assert (await client.patch("/api/users/does-not-exist", headers=admin_h, json={"is_active": True})).status_code == 404

    # Deactivated user cannot call authenticated endpoints or refresh tokens
    deactivated_token = create_access_token({"sub": created["id"], "role": "employee"})
    assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {deactivated_token}"})).status_code == 401

    deactivated_refresh = create_refresh_token({"sub": created["id"], "role": "employee"})
    assert (await client.post("/api/auth/refresh", json={"refresh_token": deactivated_refresh})).status_code == 401

    # Delete user cleanly & 404 on repeat delete
    assert (await client.delete(f"/api/users/{created['id']}", headers=admin_h)).status_code == 204
    assert (await client.delete(f"/api/users/{created['id']}", headers=admin_h)).status_code == 404


@pytest.mark.asyncio
async def test_auth_security_edge_cases_and_registration_toggle(
    client: AsyncClient,
    employee_user: User,
    monkeypatch: pytest.MonkeyPatch,
):
    emp_h = _auth(employee_user)

    # Logout records audit event
    lo = await client.post("/api/auth/logout", headers=emp_h)
    assert lo.status_code == 200
    assert "logged out" in lo.json()["message"].lower()

    # Refresh token rejected as bearer access token, and access token rejected at /refresh
    refresh_tok = create_refresh_token({"sub": employee_user.id, "role": "employee"})
    assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {refresh_tok}"})).status_code == 401

    access_tok = create_access_token({"sub": employee_user.id, "role": "employee"})
    assert (await client.post("/api/auth/refresh", json={"refresh_token": access_tok})).status_code == 401

    # Expired JWT rejected
    expired = jwt.encode(
        {
            "sub": employee_user.id,
            "role": "employee",
            "type": "access",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=5),
        },
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM,
    )
    assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"})).status_code == 401

    # Self-registration toggle: disabled -> 403, enabled -> 201 + duplicate 409
    monkeypatch.setattr(settings, "ALLOW_SELF_REGISTRATION", False)
    reg_off = await client.post(
        "/api/auth/register",
        json={"email": "self@test.com", "full_name": "Self User", "password": "Password123!"},
    )
    assert reg_off.status_code == 403

    monkeypatch.setattr(settings, "ALLOW_SELF_REGISTRATION", True)
    reg_on = await client.post(
        "/api/auth/register",
        json={"email": "self@test.com", "full_name": "Self User", "password": "Password123!"},
    )
    assert reg_on.status_code == 201
    assert reg_on.json()["role"] == "employee"

    reg_dup = await client.post(
        "/api/auth/register",
        json={"email": "self@test.com", "full_name": "Self User", "password": "Password123!"},
    )
    assert reg_dup.status_code == 409


@pytest.mark.asyncio
async def test_persistent_quota_enforcement_in_production_mode(
    db: AsyncSession,
    employee_user: User,
    monkeypatch: pytest.MonkeyPatch,
):
    demo_user = User(
        id=str(uuid.uuid4()),
        email="demo-quota@demo.ekia.local",
        full_name="Demo Quota User",
        hashed_password=hash_password("TempPass123!"),
        role=UserRole.DEMO,
    )
    db.add(demo_user)
    await db.commit()

    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "GLOBAL_DAILY_LLM_REQUEST_LIMIT", 5)
    monkeypatch.setattr(settings, "GLOBAL_DAILY_TOKEN_LIMIT", 1000)
    monkeypatch.setattr(settings, "DEMO_DAILY_REQUEST_LIMIT", 2)

    # Under limits -> allowed
    budget = await check_and_enforce_quota(db, demo_user)
    assert budget["remaining_user_requests"] == 2
    assert budget["remaining_global_requests"] == 5

    # Record 2 demo requests -> hits demo per-session daily cap (429)
    for _ in range(2):
        await record_llm_usage(db, demo_user.id, "groq", "llama-3.3-70b-versatile", "chat", 50, 50, 120.5)
    await db.commit()

    with pytest.raises(HTTPException) as demo_exc:
        await check_and_enforce_quota(db, demo_user)
    assert demo_exc.value.status_code == 429
    assert "demo session limit" in demo_exc.value.detail.lower()

    # Standard employee is still allowed until global cap
    emp_budget = await check_and_enforce_quota(db, employee_user)
    assert emp_budget["remaining_global_requests"] == 3

    # Exceed global token budget -> 429
    await record_llm_usage(db, employee_user.id, "groq", "llama-3.3-70b-versatile", "chat", 600, 400, 200.0)
    await db.commit()
    with pytest.raises(HTTPException) as tok_exc:
        await check_and_enforce_quota(db, employee_user)
    assert tok_exc.value.status_code == 429
    assert "token budget" in tok_exc.value.detail.lower()

    # Increase token budget but hit global daily request limit -> 429
    monkeypatch.setattr(settings, "GLOBAL_DAILY_TOKEN_LIMIT", 100000)
    for _ in range(2):
        await record_llm_usage(db, employee_user.id, "groq", "llama-3.3-70b-versatile", "chat", 10, 10, 50.0)
    await db.commit()
    with pytest.raises(HTTPException) as req_exc:
        await check_and_enforce_quota(db, employee_user)
    assert req_exc.value.status_code == 429
    assert "daily ai service quota" in req_exc.value.detail.lower()


@pytest.mark.asyncio
async def test_admin_metrics_roles_audit_filters_and_documents_reindex_all(
    client: AsyncClient,
    db: AsyncSession,
    admin_user: User,
    employee_user: User,
):
    admin_h = _auth(admin_user)
    emp_h = _auth(employee_user)

    # Create a knowledge manager to verify restricted ACL guard & demo-doc delete guard
    km = User(
        id=str(uuid.uuid4()),
        email="km2@test.com",
        full_name="KM Two",
        hashed_password=hash_password("KmPass123!"),
        role=UserRole.KNOWLEDGE_MANAGER,
    )
    db.add(km)
    await db.commit()
    km_h = _auth(km)

    # KM cannot assign 'restricted' access level (admin only)
    res_block = await client.post(
        "/api/documents/upload",
        headers=km_h,
        data={"access_level": "restricted"},
        files={"file": ("sec.txt", b"Enterprise restricted board guidelines " * 10, "text/plain")},
    )
    assert res_block.status_code == 403

    # Invalid access_level returns 422
    bad_lvl = await client.post(
        "/api/documents/upload",
        headers=admin_h,
        data={"access_level": "top_secret"},
        files={"file": ("sec.txt", b"Enterprise policy content " * 10, "text/plain")},
    )
    assert bad_lvl.status_code == 422

    # Upload 2 documents (public + restricted) and test list filters
    pub_text = (
        "ACME REMOTE WORK POLICY\n\n"
        "SECTION 1: FLEXIBLE SCHEDULES\n"
        "Employees may work remotely up to three days per week with manager coordination and core hours.\n"
    ).encode("utf-8")
    up1 = await client.post(
        "/api/documents/upload?sync=true",
        headers=admin_h,
        data={"title": "Remote Work Policy", "category": "HR", "access_level": "public"},
        files={"file": ("remote_work.txt", pub_text, "text/plain")},
    )
    assert up1.status_code == 201
    doc1_id = up1.json()["id"]

    # Mark doc1 as seeded demo doc and verify KM cannot delete seeded demo documents
    d1 = await db.get(Document, doc1_id)
    d1.is_demo = True
    await db.commit()
    assert (await client.delete(f"/api/documents/{doc1_id}", headers=km_h)).status_code == 403

    # Document list filtering: status, category, access_level, search, invalid status 422
    filt = await client.get(
        "/api/documents/?status=indexed&category=HR&access_level=public&search=Remote",
        headers=admin_h,
    )
    assert filt.status_code == 200
    assert filt.json()["total"] == 1

    assert (await client.get("/api/documents/?status=invalid_state", headers=admin_h)).status_code == 422
    assert (await client.get("/api/documents/nonexistent-id", headers=admin_h)).status_code == 404
    assert (await client.get("/api/documents/nonexistent-id/chunks", headers=admin_h)).status_code == 404
    assert (await client.post("/api/documents/nonexistent-id/reindex", headers=admin_h)).status_code == 404
    assert (await client.delete("/api/documents/nonexistent-id", headers=admin_h)).status_code == 404

    # POST /api/documents/reindex-all: non-admin 403, admin skips already-matched unless force=true
    assert (await client.post("/api/documents/reindex-all", headers=emp_h)).status_code == 403
    assert (await client.post("/api/documents/reindex-all", headers=km_h)).status_code == 403

    skip_res = await client.post("/api/documents/reindex-all", headers=admin_h)
    assert skip_res.status_code == 200
    assert skip_res.json()["skipped"] == 1
    assert skip_res.json()["reindexed"] == 0

    force_res = await client.post("/api/documents/reindex-all?force=true", headers=admin_h)
    assert force_res.status_code == 200
    assert force_res.json()["reindexed"] == 1
    assert force_res.json()["failed"] == 0
    assert "embedding_type" in force_res.json()

    # Seed real LLMUsageLog, ToolExecution, and AgentApproval rows to test /api/admin/metrics
    await record_llm_usage(db, employee_user.id, "groq", "llama-3.3-70b-versatile", "chat", 120, 80, 310.0)
    db.add(
        ToolExecution(
            id=str(uuid.uuid4()),
            user_id=employee_user.id,
            tool_name="search_knowledge_base",
            input_args={"query": "remote work"},
            output={"total_found": 1},
            status=ToolStatus.SUCCESS,
            duration_ms=15.0,
        )
    )
    db.add(
        AgentApproval(
            id=str(uuid.uuid4()),
            user_id=employee_user.id,
            tool_name="create_support_request",
            arguments={"title": "VPN Issue", "description": "Cannot connect to VPN"},
            reason="Agent proposed ticket",
            status=ApprovalStatus.PENDING,
        )
    )
    await db.commit()

    # Admin metrics vs employee metrics vs demo metrics
    m_admin = await client.get("/api/admin/metrics", headers=admin_h)
    assert m_admin.status_code == 200
    ma = m_admin.json()
    assert ma["total_users"] >= 3
    assert ma["llm_usage_today"]["requests"] >= 1
    assert ma["approvals"]["pending"] >= 1
    assert ma["runtime"]["embedding_type"] in ("dense_neural", "feature_hashing", "test_deterministic")

    m_emp = await client.get("/api/admin/metrics", headers=emp_h)
    assert m_emp.status_code == 200
    assert m_emp.json()["total_users"] is None  # non-admin does not see org user counts

    # Audit log filtering by event_type
    logs = await client.get("/api/admin/audit-logs?event_type=documents_reindex_all&page=1&page_size=10", headers=admin_h)
    assert logs.status_code == 200
    assert logs.json()["total"] >= 1
    assert all(ev["event_type"] == "documents_reindex_all" for ev in logs.json()["items"])

    # Clean up
    assert (await client.delete(f"/api/documents/{doc1_id}", headers=admin_h)).status_code == 204


def test_rate_limit_client_ip_extraction():
    class _Client:
        host = "10.0.0.5"

    class _Req:
        def __init__(self, headers, client):
            self.headers = headers
            self.client = client

    assert get_client_ip(_Req({"x-forwarded-for": "203.0.113.9, 10.0.0.1"}, _Client())) == "203.0.113.9"
    assert get_client_ip(_Req({}, _Client())) == "10.0.0.5"
    assert get_client_ip(_Req({}, None)) == "127.0.0.1"

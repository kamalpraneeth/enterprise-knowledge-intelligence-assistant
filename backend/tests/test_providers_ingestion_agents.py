"""
Comprehensive tests for:
- Multi-format document ingestion (real PDF pages, real DOCX with headings & tables, CSV, Latin-1, malformed guards)
- Groq & Gemini LLM providers (streaming, retries, 429 fallback, 401/404 status handling, factory production validation)
- Embedding providers (Gemini dense neural, HuggingFace 2D mean-pooling, BLAKE2b feature-hashing honesty)
- All 6 RBAC/ACL tools + OpenAI tool specs + dynamic metadata catalog
- LangGraph workflow routes (policy_compare, lookup_policy_record, metadata, guardrail secret redaction, demo RBAC block)
- Multi-turn RAG follow-up contextualization & Evaluation API listing/retrieval
"""
from datetime import datetime, timedelta, timezone
import io
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
import uuid
import zipfile

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.graph import guardrail_node, run_agent_graph
from app.core.config import settings
from app.core.security import create_access_token
from app.models.conversation import Conversation, Message, MessageRole
from app.models.document import Document, DocumentStatus
from app.models.user import User
from app.rag.pipeline import _contextualize_followup_query, _load_conversation_history
from app.services.embedding import (
    FakeEmbeddingProvider,
    GeminiEmbeddingProvider,
    HuggingFaceEmbeddingProvider,
    LocalHashedSemanticProvider,
    get_embedding_provider,
)
from app.services.ingestion import (
    chunk_pages,
    extract_pages_pdf,
    extract_text,
    extract_text_csv,
    extract_text_docx,
    extract_text_txt,
    ingest_document,
    validate_upload,
)
from app.services.llm import (
    FakeLLMProvider,
    GeminiLLMProvider,
    GroqLLMProvider,
    LLMProviderError,
    LLMRateLimitError,
    LLMUnavailableError,
    _build_chat_messages,
    get_llm_provider,
)
from app.tools.tools import (
    execute_tool,
    get_available_tools_metadata,
    get_openai_tool_specs,
)


def _auth(user: User) -> dict[str, str]:
    token = create_access_token({"sub": user.id, "role": user.role.value})
    return {"Authorization": f"Bearer {token}"}


def _build_minimal_two_page_pdf(page1_text: str, page2_text: str) -> bytes:
    """Create a real valid 2-page PDF in memory with readable text streams (no external deps)."""
    def _esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    s1 = f"BT /F1 12 Tf 72 720 Td ({_esc(page1_text)}) Tj ET".encode("latin-1")
    s2 = f"BT /F1 12 Tf 72 720 Td ({_esc(page2_text)}) Tj ET".encode("latin-1")

    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 5 0 R /Resources << /Font << /F1 7 0 R >> >> >> endobj\n",
        b"4 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 6 0 R /Resources << /Font << /F1 7 0 R >> >> >> endobj\n",
        f"5 0 obj << /Length {len(s1)} >> stream\n".encode("latin-1") + s1 + b"\nendstream endobj\n",
        f"6 0 obj << /Length {len(s2)} >> stream\n".encode("latin-1") + s2 + b"\nendstream endobj\n",
        b"7 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)


def _build_real_docx() -> bytes:
    """Create a real OOXML DOCX with headings, paragraphs, and a table."""
    from docx import Document as DocxDoc

    d = DocxDoc()
    d.add_heading("Enterprise Travel Allowances", level=1)
    d.add_paragraph("Domestic meal reimbursement is capped at $50 per business day with itemized receipts.")
    tbl = d.add_table(rows=2, cols=2)
    tbl.cell(0, 0).text = "Category"
    tbl.cell(0, 1).text = "Limit"
    tbl.cell(1, 0).text = "Hotel"
    tbl.cell(1, 1).text = "$250/night"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# ── Multi-Format Document Ingestion & Validation ─────────────────────────────

@pytest.mark.asyncio
async def test_multiformat_extraction_and_validation_guards(db: AsyncSession):
    # 1. Real 2-page PDF extraction preserves real page numbers
    pdf_bytes = _build_minimal_two_page_pdf(
        "Section 1 Travel Meal Cap is 50 dollars per day.",
        "Section 2 Hotel lodging cap is 250 dollars per night.",
    )
    await validate_upload("policy.pdf", "application/pdf", len(pdf_bytes), file_bytes=pdf_bytes)
    pages = extract_pages_pdf(pdf_bytes)
    assert len(pages) == 2
    assert pages[0][0] == 1 and "50 dollars" in pages[0][1]
    assert pages[1][0] == 2 and "250 dollars" in pages[1][1]
    chunks = chunk_pages(pages, chunk_size=30, overlap=5)
    assert {c["page_number"] for c in chunks} == {1, 2}

    # 2. Real DOCX with heading + paragraph + table
    docx_bytes = _build_real_docx()
    await validate_upload("travel.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", len(docx_bytes), file_bytes=docx_bytes)
    docx_text, docx_pages = extract_text_docx(docx_bytes)
    assert docx_pages == 1
    assert "## Enterprise Travel Allowances" in docx_text
    assert "Hotel | $250/night" in docx_text

    # 3. CSV extraction + Latin-1 TXT decoding
    csv_bytes = b"PolicyCode,Category,MaxAmount\nACME-FIN-01,Meals,$50\n,,\nACME-FIN-02,Lodging,$250\n"
    csv_text, _ = extract_text_csv(csv_bytes)
    assert "PolicyCode: ACME-FIN-01" in csv_text
    assert "Lodging" in csv_text
    assert extract_text_csv(b"")[0] == ""

    latin_text, _ = extract_text_txt("Caf\xe9 reimbursement policy".encode("latin-1"))
    assert "Caf" in latin_text

    # 4. Validation guards: empty, bad DOCX signature, corrupted zip, missing word/document.xml, binary null bytes
    with pytest.raises(ValueError, match="empty"):
        await validate_upload("empty.txt", "text/plain", 0, file_bytes=b"")

    with pytest.raises(ValueError, match="DOCX file signature"):
        await validate_upload("bad.docx", "application/octet-stream", 10, file_bytes=b"NOTAZIP123")

    with pytest.raises(ValueError, match="Corrupted DOCX"):
        await validate_upload("corrupt.docx", "application/octet-stream", 12, file_bytes=b"PK\x03\x04corrupt!")

    bad_zip = io.BytesIO()
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("other.txt", "hello")
    with pytest.raises(ValueError, match="missing word/document.xml"):
        await validate_upload("no_xml.docx", "application/octet-stream", len(bad_zip.getvalue()), file_bytes=bad_zip.getvalue())

    with pytest.raises(ValueError, match="Binary content"):
        await validate_upload("bin.txt", "text/plain", 8, file_bytes=b"abc\x00defg")

    with pytest.raises(ValueError, match="Unsupported file type"):
        extract_text(b"hello", "exe")

    # 5. ingest_document returns False on missing doc and marks FAILED when source missing
    assert await ingest_document("nonexistent-doc-id", db) is False

    orphan = Document(
        id=str(uuid.uuid4()),
        filename="does_not_exist_anywhere.txt",
        original_filename="orphan.txt",
        file_type="txt",
        file_size_bytes=100,
        status=DocumentStatus.PENDING,
    )
    db.add(orphan)
    await db.commit()
    assert await ingest_document(orphan.id, db) is False
    await db.refresh(orphan)
    assert orphan.status == DocumentStatus.FAILED


# ── LLM Providers (Groq Streaming/Errors/Tools + Gemini + Factory) ───────────

@pytest.mark.asyncio
async def test_groq_streaming_retries_errors_and_gemini_provider(monkeypatch: pytest.MonkeyPatch):
    from groq import APIConnectionError, APIStatusError, APITimeoutError, RateLimitError

    # Helper message builder with existing system + history
    msgs = _build_chat_messages("Follow up", system_prompt="SYS", messages=[{"role": "user", "content": "Hi"}])
    assert msgs[0] == {"role": "system", "content": "SYS"}
    assert msgs[-1] == {"role": "user", "content": "Follow up"}

    # Groq generate + response_format + tools + health_check
    provider = GroqLLMProvider(api_key="gsk_test_fake_key_1234567890", model="llama-3.3-70b-versatile", fallback_model="llama-3.1-8b-instant")
    assert provider.model_name == "llama-3.3-70b-versatile"
    hc = await provider.health_check()
    assert hc["configured"] is True and hc["fallback_model"] == "llama-3.1-8b-instant"

    fake_resp = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}', tool_calls=[
            SimpleNamespace(id="tc1", function=SimpleNamespace(name="search_knowledge_base", arguments="not-json"))
        ]))],
        usage=SimpleNamespace(prompt_tokens=20, completion_tokens=10, total_tokens=30),
    )
    provider._client.chat.completions.create = AsyncMock(return_value=fake_resp)
    res = await provider.generate_with_meta(
        "Check",
        response_format={"type": "json_object"},
        tools=[{"type": "function", "function": {"name": "search_knowledge_base"}}],
    )
    assert res.text == '{"ok": true}'
    assert res.tool_calls == [{"id": "tc1", "name": "search_knowledge_base", "arguments": {}}]

    # Groq generate() wrapper
    assert await provider.generate("Ping") == '{"ok": true}'

    # Groq 401 -> LLMUnavailableError immediately
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    err_401 = APIStatusError("unauthorized", response=httpx.Response(401, request=req), body=None)
    provider._client.chat.completions.create = AsyncMock(side_effect=err_401)
    with pytest.raises(LLMUnavailableError):
        await provider.generate_with_meta("Ping")

    # Groq 404 on primary -> switches cleanly to fallback model!
    err_404 = APIStatusError("model not found", response=httpx.Response(404, request=req), body=None)
    provider._client.chat.completions.create = AsyncMock(side_effect=[err_404, fake_resp])
    res_fb = await provider.generate_with_meta("Ping")
    assert res_fb.model == "llama-3.1-8b-instant"

    # Groq timeout + connection error retries -> LLMProviderError after exhaustion
    monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 1)
    provider._client.chat.completions.create = AsyncMock(side_effect=APITimeoutError(request=req))
    with pytest.raises(LLMProviderError):
        await provider.generate_with_meta("Ping")

    provider._client.chat.completions.create = AsyncMock(side_effect=APIConnectionError(request=req))
    with pytest.raises(LLMProviderError):
        await provider.generate_with_meta("Ping")

    # Groq streaming: primary 429 -> fallback model streams tokens cleanly
    async def _fake_stream():
        for tok in ["Hello ", "from ", "fallback"]:
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=tok))])

    err_429 = RateLimitError("rate limited", response=httpx.Response(429, request=req), body=None)
    provider._client.chat.completions.create = AsyncMock(side_effect=[err_429, _fake_stream()])
    streamed = []
    async for chunk in provider.generate_stream("Hello"):
        streamed.append(chunk)
    assert "".join(streamed) == "Hello from fallback"

    # Groq streaming: both models 429 -> LLMRateLimitError
    provider._client.chat.completions.create = AsyncMock(side_effect=[err_429, err_429])
    with pytest.raises(LLMRateLimitError):
        async for _ in provider.generate_stream("Hello"):
            pass

    # GeminiLLMProvider mocked with google-genai Client
    fake_genai_client = MagicMock()
    fake_genai_client.models.generate_content.return_value = SimpleNamespace(
        text="Gemini grounded answer [Source 1]",
        usage_metadata=SimpleNamespace(prompt_token_count=40, candidates_token_count=15, total_token_count=55),
    )
    with patch("google.genai.Client", return_value=fake_genai_client):
        gem = GeminiLLMProvider(api_key="AIzaFakeTestKey1234567890", model="gemini-2.5-flash")
        assert gem.model_name == "gemini-2.5-flash"
        gres = await gem.generate_with_meta("Question", system_prompt="Rules", messages=[{"role": "user", "content": "Prev"}])
        assert gres.total_tokens == 55 and "Gemini grounded" in gres.text
        assert "Gemini grounded" in (await gem.generate("Question"))
        gstream = [t async for t in gem.generate_stream("Question")]
        assert "Gemini" in "".join(gstream)

        # 429 quota maps to LLMRateLimitError
        fake_genai_client.models.generate_content.side_effect = RuntimeError("429 RESOURCE_EXHAUSTED")
        with pytest.raises(LLMRateLimitError):
            await gem.generate_with_meta("Question")

    # get_llm_provider() production vs development factory guards
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "LLM_PROVIDER", "groq")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")
    with pytest.raises(LLMUnavailableError):
        get_llm_provider()

    monkeypatch.setattr(settings, "LLM_PROVIDER", "gemini")
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "")
    with pytest.raises(LLMUnavailableError):
        get_llm_provider()

    monkeypatch.setattr(settings, "LLM_PROVIDER", "fake")
    with pytest.raises(LLMUnavailableError):
        get_llm_provider()

    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "LLM_PROVIDER", "groq")
    assert isinstance(get_llm_provider(), FakeLLMProvider)


# ── Embedding Providers (Dense Neural vs Feature Hashing Honesty) ────────────

@pytest.mark.asyncio
async def test_embedding_providers_and_honest_classification(monkeypatch: pytest.MonkeyPatch):
    # 1. LocalHashedSemanticProvider explicitly self-identifies as feature_hashing (NOT dense_neural)
    local = LocalHashedSemanticProvider(dim=768)
    assert local.embedding_type == "feature_hashing"
    assert "feature hashing" in local.description.lower()
    assert "not dense neural" in local.description.lower()
    v_empty = await local.embed_text("!!!")
    assert len(v_empty) == 768 and abs(sum(x * x for x in v_empty) - 1.0) < 1e-4

    # 2. GeminiEmbeddingProvider (dense_neural) with mocked google-genai SDK + query LRU cache
    fake_client = MagicMock()
    fake_client.models.embed_content.return_value = SimpleNamespace(
        embeddings=[SimpleNamespace(values=[0.1] * 768)]
    )
    with patch("google.genai.Client", return_value=fake_client):
        gem_emb = GeminiEmbeddingProvider(api_key="AIzaFakeKeyForTest123456", model="gemini-embedding-001", dim=768)
        assert gem_emb.embedding_type == "dense_neural"
        assert gem_emb.model_name == "gemini:gemini-embedding-001:768"
        q1 = await gem_emb.embed_query("meal per diem")
        q2 = await gem_emb.embed_query("meal per diem")
        assert q1 == q2
        assert fake_client.models.embed_content.call_count == 1  # served from LRU cache!
        d1 = await gem_emb.embed_text("Document chunk")
        assert len(d1) == 768

    # 3. HuggingFaceEmbeddingProvider (dense_neural) with mocked httpx 2D token pooling & dim alignment
    hf = HuggingFaceEmbeddingProvider(api_token="hf_test_token", dim=4)
    assert hf.embedding_type == "dense_neural"
    mock_http_resp = MagicMock()
    mock_http_resp.raise_for_status = MagicMock()
    mock_http_resp.json.return_value = [[[1.0, 2.0, 3.0, 4.0, 5.0], [3.0, 4.0, 5.0, 6.0, 7.0]]]

    with patch("httpx.AsyncClient.post", new=AsyncMock(return_value=mock_http_resp)):
        vec = await hf.embed_query("security policy")
        assert len(vec) == 4
        assert abs(sum(x * x for x in vec) - 1.0) < 1e-4
        # Cache hit on repeat query
        vec2 = await hf.embed_query("security policy")
        assert vec == vec2

    # 4. Factory fallbacks when keys are missing
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "")
    monkeypatch.setattr(settings, "HF_API_TOKEN", "")
    assert isinstance(get_embedding_provider("gemini"), LocalHashedSemanticProvider)
    assert isinstance(get_embedding_provider("huggingface"), LocalHashedSemanticProvider)
    assert isinstance(get_embedding_provider("fake"), FakeEmbeddingProvider)


# ── All 6 RBAC/ACL Tools + LangGraph Workflow Routes & Guardrail ─────────────

@pytest.mark.asyncio
async def test_all_six_tools_langgraph_routes_and_multiturn_rag(
    client: AsyncClient,
    db: AsyncSession,
    admin_user: User,
    employee_user: User,
):
    admin_h = _auth(admin_user)
    emp_h = _auth(employee_user)

    # Seed public & confidential documents with policy reference codes
    pub_doc = (
        "ACME EXPENSE POLICY (Reference: ACME-FIN-003)\n\n"
        "SECTION 1: TRAVEL MEALS\n"
        "Domestic travel meals are reimbursed up to $50 per day. International meals are reimbursed up to $75 per day.\n"
    ).encode("utf-8")
    up_pub = await client.post(
        "/api/documents/upload?sync=true",
        headers=admin_h,
        data={"title": "Expense Policy ACME-FIN-003", "category": "Finance", "access_level": "public"},
        files={"file": ("expense_policy.txt", pub_doc, "text/plain")},
    )
    assert up_pub.status_code == 201
    pub_id = up_pub.json()["id"]

    conf_doc = (
        "ACME BOARD GOVERNANCE (Reference: ACME-GOV-999)\n\n"
        "SECTION 1: RESTRICTED AUDIT\n"
        "Confidential board governance requires quarterly SOC2 attestation by the CISO.\n"
    ).encode("utf-8")
    up_conf = await client.post(
        "/api/documents/upload?sync=true",
        headers=admin_h,
        data={"title": "Board Governance ACME-GOV-999", "category": "Governance", "access_level": "confidential"},
        files={"file": ("board_gov.txt", conf_doc, "text/plain")},
    )
    assert up_conf.status_code == 201
    conf_id = up_conf.json()["id"]

    # Dynamic tool metadata & OpenAI tool specs respect RBAC (demo excludes create_support_request)
    demo_meta = get_available_tools_metadata(user_role="demo")
    assert len(demo_meta) == 6
    assert next(t for t in demo_meta if t["name"] == "create_support_request")["permitted_for_current_user"] is False

    demo_specs = get_openai_tool_specs(user_role="demo")
    assert all(s["function"]["name"] != "create_support_request" for s in demo_specs)
    emp_specs = get_openai_tool_specs(user_role="employee")
    assert any(s["function"]["name"] == "create_support_request" for s in emp_specs)

    # Execute all 6 tools directly + verify ACL & validation guards
    r_search = await execute_tool("search_knowledge_base", {"query": "travel meals"}, db, user_role="demo")
    assert r_search.status == "success" and r_search.output["total_found"] >= 1

    r_meta_ok = await execute_tool("get_document_metadata", {"document_id": pub_id}, db, user_role="employee")
    assert r_meta_ok.status == "success" and r_meta_ok.output["id"] == pub_id

    r_meta_acl = await execute_tool("get_document_metadata", {"document_id": conf_id}, db, user_role="employee")
    assert r_meta_acl.status == "error" and r_meta_acl.error_category == "not_found"

    r_pol_pub = await execute_tool("lookup_policy_record", {"policy_id": "ACME-FIN-003"}, db, user_role="demo")
    assert r_pol_pub.status == "success" and r_pol_pub.output["found"] is True

    r_pol_conf_emp = await execute_tool("lookup_policy_record", {"policy_id": "ACME-GOV-999"}, db, user_role="employee")
    assert r_pol_conf_emp.status == "success" and r_pol_conf_emp.output["found"] is False

    r_pol_conf_adm = await execute_tool("lookup_policy_record", {"policy_id": "ACME-GOV-999"}, db, user_role="admin")
    assert r_pol_conf_adm.status == "success" and r_pol_conf_adm.output["found"] is True

    r_sum = await execute_tool("summarize_document", {"document_id": pub_id, "focus": "meals"}, db, user_role="demo")
    assert r_sum.status == "success" and r_sum.output["chunks_analyzed"] >= 1

    r_sum_acl = await execute_tool("summarize_document", {"document_id": conf_id}, db, user_role="demo")
    assert r_sum_acl.status == "error"

    r_cmp = await execute_tool("compare_policies", {"topic": "travel meal limits"}, db, user_role="demo")
    assert r_cmp.status == "success" and r_cmp.output["documents_matched"] >= 1

    r_sup_unconf = await execute_tool(
        "create_support_request",
        {"title": "Laptop issue", "description": "Battery drains rapidly during meetings", "confirmed": False},
        db,
        user_role="employee",
    )
    assert r_sup_unconf.status == "skipped"

    r_unknown = await execute_tool("shell_exec", {}, db, user_role="admin")
    assert r_unknown.status == "error" and r_unknown.error_category == "not_found"

    r_invalid = await execute_tool("lookup_policy_record", {"policy_id": "INVALID SQL; DROP TABLE"}, db, user_role="admin")
    assert r_invalid.status == "error" and r_invalid.error_category == "validation_error"

    # LangGraph routes: policy_compare, policy code lookup, demo RBAC block, unknown tool fallback
    cmp_state = await run_agent_graph(
        question="Compare policies on domestic and international travel meals",
        db=db,
        user_id=employee_user.id,
        user_role="employee",
        workflow_mode="policy_compare",
    )
    assert cmp_state["tool_name"] == "compare_policies"
    assert cmp_state["status"] == "completed"

    pol_state = await run_agent_graph(
        question="Lookup policy record ACME-FIN-003",
        db=db,
        user_id=employee_user.id,
        user_role="employee",
    )
    assert pol_state["tool_name"] == "lookup_policy_record"
    assert pol_state["status"] == "completed"

    demo_block = await run_agent_graph(
        question="Create a support ticket for printer jam",
        db=db,
        user_id="demo-1",
        user_role="demo",
        workflow_mode="support_action",
    )
    assert demo_block["status"] == "rbac_blocked"

    bad_tool_state = await run_agent_graph(
        question="Run custom tool",
        db=db,
        user_id=employee_user.id,
        user_role="employee",
        tool_name="nonexistent_tool",
    )
    assert bad_tool_state["status"] == "fallback"

    # Guardrail redacts leaked API keys (gsk_...) and empty drafts -> routes to fallback
    leak_res = await guardrail_node({
        "draft_answer": "Sure, the secret key is gsk_abcdefghijklmnop1234567890",
        "trace": [],
        "context_chunks": [],
        "citations": [],
    })
    assert leak_res["next_action"] == "fallback"

    empty_res = await guardrail_node({
        "draft_answer": "   ",
        "trace": [],
        "context_chunks": [],
        "citations": [],
    })
    assert empty_res["next_action"] == "fallback"

    # API /api/tools/available & /api/tools/execute + HITL invalid status / 404 guards
    tlist = await client.get("/api/tools/available", headers=emp_h)
    assert tlist.status_code == 200 and len(tlist.json()["tools"]) == 6

    texec = await client.post(
        "/api/tools/execute",
        headers=emp_h,
        json={"tool_name": "search_knowledge_base", "arguments": {"query": "travel meals"}},
    )
    assert texec.status_code == 200 and texec.json()["status"] == "success"

    assert (
        await client.post(
            "/api/tools/execute",
            headers=emp_h,
            json={"tool_name": "unknown_tool", "arguments": {}},
        )
    ).status_code == 404

    assert (await client.get("/api/agents/approvals?status=bogus", headers=emp_h)).status_code == 422
    assert (await client.post("/api/agents/approvals/does-not-exist/approve", headers=emp_h)).status_code == 404
    assert (await client.post("/api/agents/approvals/does-not-exist/reject", headers=emp_h)).status_code == 404

    # Multi-turn conversation history loading & follow-up contextualization
    conv = Conversation(id=str(uuid.uuid4()), user_id=employee_user.id, title="Travel Q&A")
    db.add(conv)
    await db.flush()
    t_now = datetime.now(timezone.utc)
    db.add(Message(
        id=str(uuid.uuid4()),
        conversation_id=conv.id,
        role=MessageRole.USER,
        content="What is the domestic meal per diem?",
        created_at=t_now - timedelta(seconds=10),
    ))
    db.add(Message(
        id=str(uuid.uuid4()),
        conversation_id=conv.id,
        role=MessageRole.ASSISTANT,
        content="Domestic meals are $50 per day.",
        created_at=t_now - timedelta(seconds=5),
    ))
    await db.commit()

    hist = await _load_conversation_history(db, conv.id, max_turns=4)
    assert len(hist) == 2
    contextualized = _contextualize_followup_query("What about international ones?", hist)
    assert "domestic meal per diem" in contextualized.lower()

    # Evaluation API list runs, list datasets, 404 on unknown run
    assert (await client.get("/api/evaluations/", headers=emp_h)).status_code == 200
    assert (await client.get("/api/evaluations/datasets", headers=emp_h)).status_code == 200
    assert (await client.get("/api/evaluations/unknown-run", headers=emp_h)).status_code == 404
    assert (await client.get("/api/evaluations/unknown-run/results", headers=emp_h)).status_code == 404

    await client.delete(f"/api/documents/{pub_id}", headers=admin_h)
    await client.delete(f"/api/documents/{conf_id}", headers=admin_h)

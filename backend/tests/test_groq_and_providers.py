"""
Unit tests for GroqLLMProvider (primary), embedding providers (LocalHashedSemanticProvider,
FakeEmbeddingProvider NaN/Inf safety), Neon URL normalization, and production SECRET_KEY enforcement.
"""
import math
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.config import Settings
from app.db.session import normalize_async_database_url
from app.services.embedding import FakeEmbeddingProvider, LocalHashedSemanticProvider
from app.services.llm import GroqLLMProvider, LLMUnavailableError


def test_production_rejects_default_or_short_secret_key():
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(APP_ENV="production", SECRET_KEY="change-me-in-production")

    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings(APP_ENV="production", SECRET_KEY="short-key")

    strong = Settings(APP_ENV="production", SECRET_KEY="a" * 40)
    assert strong.is_production is True


def test_neon_database_url_normalization():
    raw = "postgresql://user:pass@ep-test-pooler.us-east-1.aws.neon.tech/ekia?sslmode=require&channel_binding=require"
    clean_url, connect_args = normalize_async_database_url(raw)
    assert clean_url.startswith("postgresql+asyncpg://")
    assert "sslmode" not in clean_url
    assert "channel_binding" not in clean_url
    assert "ssl" in connect_args

    sqlite_url, sqlite_args = normalize_async_database_url("sqlite+aiosqlite:///:memory:")
    assert sqlite_url == "sqlite+aiosqlite:///:memory:"
    assert sqlite_args == {}


@pytest.mark.asyncio
async def test_embedding_providers_zero_nan_and_semantic_signal():
    fake = FakeEmbeddingProvider(dim=768)
    for i in range(60):
        vec = await fake.embed_text(f"Enterprise compliance sample document #{i} with numbers {i * 137}")
        assert len(vec) == 768
        assert all(not math.isnan(x) and not math.isinf(x) for x in vec)
        norm = math.sqrt(sum(x * x for x in vec))
        assert abs(norm - 1.0) < 1e-4

    local = LocalHashedSemanticProvider(dim=768)
    v_pto_q = await local.embed_text("annual PTO paid time off accrual days")
    v_pto_doc = await local.embed_text("Full-time employees accrue 20 days of annual PTO paid time off per year")
    v_sec_doc = await local.embed_text("AES-256 disk encryption and TLS 1.2 firewall configuration")

    def cosine(a, b):
        return sum(x * y for x, y in zip(a, b))

    assert cosine(v_pto_q, v_pto_doc) > cosine(v_pto_q, v_sec_doc)


@pytest.mark.asyncio
async def test_groq_provider_generation_usage_and_429_fallback():
    provider = GroqLLMProvider(
        api_key="gsk_test_fake_key_for_unit_tests_123456",
        model="llama-3.3-70b-versatile",
        fallback_model="llama-3.1-8b-instant",
    )

    # 1. Standard successful completion with usage + tool_calls
    mock_choice = SimpleNamespace(
        message=SimpleNamespace(
            content="Employees receive 20 days annual leave [Source 1].",
            tool_calls=[
                SimpleNamespace(
                    id="call_1",
                    function=SimpleNamespace(
                        name="lookup_policy_record",
                        arguments='{"policy_id": "ACME-FIN-003"}',
                    ),
                )
            ],
        )
    )
    mock_resp = SimpleNamespace(
        choices=[mock_choice],
        usage=SimpleNamespace(prompt_tokens=120, completion_tokens=25, total_tokens=145),
    )

    mock_client = MagicMock()
    mock_client.chat.completions.create = AsyncMock(return_value=mock_resp)
    provider._client = mock_client

    res = await provider.generate_with_meta("What is the leave policy?")
    assert "20 days" in res.text
    assert res.provider == "groq"
    assert res.model == "llama-3.3-70b-versatile"
    assert res.total_tokens == 145
    assert res.tool_calls[0]["name"] == "lookup_policy_record"

    # 2. Automatic switch to fallback model on real groq.RateLimitError (HTTP 429)
    import httpx
    from groq import RateLimitError

    call_models = []

    async def fake_create(**kwargs):
        call_models.append(kwargs["model"])
        if kwargs["model"] == "llama-3.3-70b-versatile":
            req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
            resp = httpx.Response(429, headers={"retry-after": "0.01"}, request=req)
            raise RateLimitError("rate limit exceeded", response=resp, body={})
        return mock_resp

    mock_client.chat.completions.create = AsyncMock(side_effect=fake_create)
    fallback_res = await provider.generate_with_meta("What is the travel cap?")
    assert "llama-3.3-70b-versatile" in call_models
    assert "llama-3.1-8b-instant" in call_models
    assert fallback_res.model == "llama-3.1-8b-instant"


@pytest.mark.asyncio
async def test_groq_provider_missing_key_raises_unavailable():
    with pytest.raises(LLMUnavailableError):
        GroqLLMProvider(api_key="")

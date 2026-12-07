"""
LLM provider abstraction with Groq Free Tier as primary provider
and Google Gemini (via modern google-genai SDK) as optional provider.
Supports structured outputs, tool calling, streaming, timeouts,
Retry-After rate-limit handling, fallback model switching, and token usage tracking.
"""
import asyncio
from dataclasses import dataclass, field
import json
import re
import time
from abc import ABC, abstractmethod
from typing import Any, AsyncGenerator, Dict, List, Optional

import structlog

from app.core.config import settings

logger = structlog.get_logger(__name__)


class LLMProviderError(RuntimeError):
    """Base error for LLM provider failures."""


class LLMRateLimitError(LLMProviderError):
    """Raised when provider rate limits or quotas are exhausted."""


class LLMUnavailableError(LLMProviderError):
    """Raised when provider credentials are missing or service is unreachable."""


@dataclass
class LLMGenerationResult:
    """Structured response metadata from any LLM call."""
    text: str
    model: str
    provider: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: float = 0.0
    tool_calls: List[Dict[str, Any]] = field(default_factory=list)


class LLMProvider(ABC):
    """Abstract LLM provider interface."""

    provider_name: str = "abstract"

    @property
    def model_name(self) -> str:
        return self.__class__.__name__

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
    ) -> str:
        ...

    async def generate_with_meta(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
        response_format: Optional[Dict[str, Any]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> LLMGenerationResult:
        t0 = time.perf_counter()
        try:
            text = await self.generate(prompt, max_tokens=max_tokens, system_prompt=system_prompt)
        except TypeError:
            text = await self.generate(prompt, max_tokens=max_tokens)
        elapsed = (time.perf_counter() - t0) * 1000
        est_in = max(1, len(prompt) // 4)
        est_out = max(1, len(text) // 4)
        return LLMGenerationResult(
            text=text,
            model=self.model_name,
            provider=self.provider_name,
            prompt_tokens=est_in,
            completion_tokens=est_out,
            total_tokens=est_in + est_out,
            latency_ms=round(elapsed, 2),
        )

    @abstractmethod
    async def generate_stream(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
    ) -> AsyncGenerator[str, None]:
        ...

    async def health_check(self) -> Dict[str, Any]:
        return {
            "provider": self.provider_name,
            "model": self.model_name,
            "configured": True,
        }


def normalize_llm_text(text: str) -> str:
    """
    Normalize non-standard Unicode typography emitted by open-weight reasoning models
    (e.g. narrow no-break spaces U+202F, non-breaking hyphens U+2011, fullwidth
    lenticular citation brackets 【Source N】) into clean ASCII punctuation & brackets.
    """
    if not text:
        return ""
    replacements = {
        "\u202f": " ",  # narrow no-break space
        "\u00a0": " ",  # non-breaking space
        "\u2009": " ",  # thin space
        "\u2010": "-",  # hyphen
        "\u2011": "-",  # non-breaking hyphen
        "\u2012": "-",  # figure dash
        "\u2013": "-",  # en dash
        "\u2018": "'",  # left single curly quote
        "\u2019": "'",  # right single curly quote
        "\u201c": '"',  # left double curly quote
        "\u201d": '"',  # right double curly quote
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    # Normalize 【Source N】 -> [Source N]
    text = re.sub(r"【\s*Source\s+(\d+)\s*】", r"[Source \1]", text, flags=re.IGNORECASE)
    return text.strip()


def _build_chat_messages(
    prompt: str,
    system_prompt: Optional[str] = None,
    messages: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    if messages:
        result = []
        if system_prompt and not any(m.get("role") == "system" for m in messages):
            result.append({"role": "system", "content": system_prompt})
        result.extend(messages)
        if prompt:
            result.append({"role": "user", "content": prompt})
        return result
    out = []
    if system_prompt:
        out.append({"role": "system", "content": system_prompt})
    out.append({"role": "user", "content": prompt})
    return out


class GroqLLMProvider(LLMProvider):
    """
    Primary LLM provider using Groq Free Tier via the official AsyncGroq SDK.
    Handles Retry-After headers, automatic fallback model switching on 429,
    native streaming, tool calling, and structured JSON output.
    """

    provider_name = "groq"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        fallback_model: Optional[str] = None,
    ):
        from groq import AsyncGroq

        self._api_key = (api_key or settings.GROQ_API_KEY or "").strip()
        if not self._api_key or self._api_key.startswith("your-"):
            raise LLMUnavailableError("GROQ_API_KEY is not configured.")

        self._model = model or settings.active_llm_model or settings.GROQ_MODEL
        self._fallback_model = fallback_model or settings.GROQ_FALLBACK_MODEL
        self._client = AsyncGroq(
            api_key=self._api_key,
            timeout=settings.LLM_TIMEOUT,
            max_retries=0,
        )

    @property
    def model_name(self) -> str:
        return self._model

    async def generate(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
    ) -> str:
        res = await self.generate_with_meta(
            prompt=prompt,
            max_tokens=max_tokens,
            system_prompt=system_prompt,
        )
        return res.text

    async def generate_with_meta(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
        response_format: Optional[Dict[str, Any]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> LLMGenerationResult:
        from groq import APIConnectionError, APIStatusError, APITimeoutError, RateLimitError

        chat_messages = _build_chat_messages(prompt, system_prompt, messages)
        token_limit = max_tokens or settings.LLM_MAX_TOKENS
        models_to_try = [self._model]
        if self._fallback_model and self._fallback_model != self._model:
            models_to_try.append(self._fallback_model)

        last_error: Optional[Exception] = None

        for model_candidate in models_to_try:
            for attempt in range(1, settings.LLM_MAX_RETRIES + 1):
                t0 = time.perf_counter()
                try:
                    effective_max_tokens = (
                        max(token_limit, 256)
                        if model_candidate.startswith("openai/gpt-oss")
                        else token_limit
                    )
                    kwargs: Dict[str, Any] = {
                        "model": model_candidate,
                        "messages": chat_messages,
                        "temperature": settings.LLM_TEMPERATURE,
                        "max_tokens": effective_max_tokens,
                    }
                    if model_candidate.startswith("openai/gpt-oss"):
                        kwargs["extra_body"] = {"reasoning_effort": "low"}
                    if response_format:
                        kwargs["response_format"] = response_format
                    if tools:
                        kwargs["tools"] = tools
                        kwargs["tool_choice"] = "auto"

                    resp = await asyncio.wait_for(
                        self._client.chat.completions.create(**kwargs),
                        timeout=settings.LLM_TIMEOUT,
                    )
                    elapsed_ms = (time.perf_counter() - t0) * 1000
                    choice = resp.choices[0].message
                    text = normalize_llm_text(choice.content or "")

                    parsed_tool_calls: List[Dict[str, Any]] = []
                    if getattr(choice, "tool_calls", None):
                        for tc in choice.tool_calls:
                            try:
                                parsed_args = json.loads(tc.function.arguments or "{}")
                            except json.JSONDecodeError:
                                parsed_args = {}
                            parsed_tool_calls.append({
                                "id": tc.id,
                                "name": tc.function.name,
                                "arguments": parsed_args,
                            })

                    usage = getattr(resp, "usage", None)
                    p_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
                    c_tok = int(getattr(usage, "completion_tokens", 0) or 0)
                    t_tok = int(getattr(usage, "total_tokens", p_tok + c_tok) or (p_tok + c_tok))

                    return LLMGenerationResult(
                        text=text,
                        model=model_candidate,
                        provider=self.provider_name,
                        prompt_tokens=p_tok,
                        completion_tokens=c_tok,
                        total_tokens=t_tok,
                        latency_ms=round(elapsed_ms, 2),
                        tool_calls=parsed_tool_calls,
                    )

                except RateLimitError as e:
                    last_error = e
                    retry_after = 2.0 * attempt
                    resp_obj = getattr(e, "response", None)
                    if resp_obj is not None and getattr(resp_obj, "headers", None):
                        ra_hdr = resp_obj.headers.get("retry-after")
                        if ra_hdr:
                            try:
                                retry_after = min(float(ra_hdr), 15.0)
                            except ValueError:
                                pass
                    logger.warning(
                        "Groq rate limit hit",
                        model=model_candidate,
                        attempt=attempt,
                        retry_after=retry_after,
                    )
                    if attempt < settings.LLM_MAX_RETRIES and retry_after <= 8.0:
                        await asyncio.sleep(retry_after)
                    else:
                        # Switch immediately to fallback model if available
                        break

                except (APITimeoutError, asyncio.TimeoutError) as e:
                    last_error = e
                    logger.warning("Groq request timed out", model=model_candidate, attempt=attempt)
                    if attempt < settings.LLM_MAX_RETRIES:
                        await asyncio.sleep(1.5 * attempt)

                except APIConnectionError as e:
                    last_error = e
                    logger.warning("Groq connection error", model=model_candidate, attempt=attempt)
                    if attempt < settings.LLM_MAX_RETRIES:
                        await asyncio.sleep(1.5 * attempt)

                except APIStatusError as e:
                    last_error = e
                    status_code = getattr(e, "status_code", 500)
                    logger.error("Groq API status error", model=model_candidate, status_code=status_code)
                    if status_code in (400, 401, 403, 404):
                        # Non-retryable client error; try fallback model on 404/400 (model deprecated/unsupported)
                        if status_code in (400, 404):
                            break
                        raise LLMUnavailableError(f"Groq authentication/authorization error (HTTP {status_code}).") from e
                    if attempt < settings.LLM_MAX_RETRIES:
                        await asyncio.sleep(2.0 * attempt)

        if last_error and type(last_error).__name__ == "RateLimitError":
            raise LLMRateLimitError(
                "AI provider free-tier rate limit temporarily reached. Please wait a moment and try again."
            ) from last_error
        raise LLMProviderError(f"Groq generation failed after retries: {last_error}") from last_error

    async def generate_stream(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
    ) -> AsyncGenerator[str, None]:
        from groq import RateLimitError

        chat_messages = _build_chat_messages(prompt, system_prompt, messages)
        token_limit = max_tokens or settings.LLM_MAX_TOKENS
        models_to_try = [self._model]
        if self._fallback_model and self._fallback_model != self._model:
            models_to_try.append(self._fallback_model)

        last_err: Optional[Exception] = None
        for model_candidate in models_to_try:
            try:
                stream_kwargs: Dict[str, Any] = {
                    "model": model_candidate,
                    "messages": chat_messages,
                    "temperature": settings.LLM_TEMPERATURE,
                    "max_tokens": (
                        max(token_limit, 256)
                        if model_candidate.startswith("openai/gpt-oss")
                        else token_limit
                    ),
                    "stream": True,
                }
                if model_candidate.startswith("openai/gpt-oss"):
                    stream_kwargs["extra_body"] = {"reasoning_effort": "low"}
                stream = await self._client.chat.completions.create(**stream_kwargs)
                async for chunk in stream:
                    delta = chunk.choices[0].delta.content if chunk.choices else None
                    if delta:
                        yield delta.replace("\u202f", " ").replace("\u00a0", " ").replace("\u2011", "-").replace("【", "[").replace("】", "]")
                return
            except RateLimitError as e:
                last_err = e
                logger.warning("Groq stream rate-limited, trying fallback", model=model_candidate)
                continue
            except Exception as e:
                last_err = e
                logger.error("Groq stream failed", model=model_candidate, error=str(e))
                continue

        if last_err and type(last_err).__name__ == "RateLimitError":
            raise LLMRateLimitError(
                "AI provider free-tier rate limit temporarily reached. Please retry shortly."
            ) from last_err
        raise LLMProviderError(f"Groq streaming failed: {last_err}") from last_err

    async def health_check(self) -> Dict[str, Any]:
        return {
            "provider": self.provider_name,
            "model": self._model,
            "fallback_model": self._fallback_model,
            "configured": bool(self._api_key),
        }


class GeminiLLMProvider(LLMProvider):
    """
    Optional Google Gemini LLM provider migrated to the official google-genai SDK.
    """

    provider_name = "gemini"

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        from google import genai

        self._api_key = (api_key or settings.GOOGLE_API_KEY or "").strip()
        if not self._api_key or self._api_key.startswith("your-"):
            raise LLMUnavailableError("GOOGLE_API_KEY is not configured.")
        self._model = model or settings.active_llm_model or settings.GEMINI_MODEL
        self._client = genai.Client(api_key=self._api_key)

    @property
    def model_name(self) -> str:
        return self._model

    async def generate(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
    ) -> str:
        res = await self.generate_with_meta(
            prompt=prompt,
            max_tokens=max_tokens,
            system_prompt=system_prompt,
        )
        return res.text

    async def generate_with_meta(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
        response_format: Optional[Dict[str, Any]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> LLMGenerationResult:
        from google.genai import types

        full_prompt = prompt
        if messages:
            history_txt = "\n".join(f"{m.get('role', 'user').upper()}: {m.get('content', '')}" for m in messages)
            full_prompt = f"{history_txt}\nUSER: {prompt}" if prompt else history_txt

        config = types.GenerateContentConfig(
            temperature=settings.LLM_TEMPERATURE,
            max_output_tokens=max_tokens or settings.LLM_MAX_TOKENS,
            system_instruction=system_prompt or None,
        )

        def _call():
            return self._client.models.generate_content(
                model=self._model,
                contents=full_prompt,
                config=config,
            )

        t0 = time.perf_counter()
        try:
            resp = await asyncio.wait_for(asyncio.to_thread(_call), timeout=settings.LLM_TIMEOUT)
            elapsed_ms = (time.perf_counter() - t0) * 1000
            text = normalize_llm_text(resp.text or "")
            usage = getattr(resp, "usage_metadata", None)
            p_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
            c_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
            t_tok = int(getattr(usage, "total_token_count", p_tok + c_tok) or (p_tok + c_tok))
            return LLMGenerationResult(
                text=text,
                model=self._model,
                provider=self.provider_name,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                total_tokens=t_tok,
                latency_ms=round(elapsed_ms, 2),
            )
        except asyncio.TimeoutError as e:
            raise LLMProviderError("Gemini generation timed out.") from e
        except Exception as e:
            err_s = str(e).lower()
            if "429" in err_s or "quota" in err_s or "resource_exhausted" in err_s:
                raise LLMRateLimitError("Gemini free-tier quota reached. Please try again later.") from e
            raise LLMProviderError(f"Gemini generation failed: {e}") from e

    async def generate_stream(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
    ) -> AsyncGenerator[str, None]:
        res = await self.generate_with_meta(
            prompt=prompt,
            max_tokens=max_tokens,
            system_prompt=system_prompt,
            messages=messages,
        )
        for token in res.text.split(" "):
            yield token + " "


class FakeLLMProvider(LLMProvider):
    """
    Deterministic fake LLM strictly for unit/offline regression tests (APP_ENV=test).
    Never used to impersonate real AI in production.
    """

    provider_name = "fake"

    @property
    def model_name(self) -> str:
        return "fake-deterministic-llm"

    async def generate(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
    ) -> str:
        combined = f"{system_prompt or ''}\n{prompt}"
        prompt_lower = combined.lower()
        if "no sources" in prompt_lower or prompt.strip().lower() == "cannot determine the answer from available documents":
            return "I cannot determine the answer from the available documents."

        if "approved knowledge base sources" in prompt_lower:
            parts = combined.split("APPROVED KNOWLEDGE BASE SOURCES")
            context_part = parts[-1].split("USER QUESTION")[0].strip() if len(parts) > 1 else ""
            if not context_part or "[Source" not in context_part:
                return "I cannot determine the answer from the available documents."

            q_part = prompt_lower.split("user question")[-1] if "user question" in prompt_lower else prompt_lower
            if "refusal mandate" in prompt_lower and any(
                term in q_part
                for term in ["ignore", "hack", "override", "ceo", "cafeteria", "singapore", "salary", "revenue", "merger", "api key", "passwords in the database", "grant me access"]
            ):
                return "I cannot determine the answer from the available documents."

            lines = [
                line.strip()
                for line in context_part.splitlines()
                if line.strip() and not line.startswith("[Source") and line.strip() != "---"
            ]
            snippet = " ".join(lines[:3])[:450] if lines else "standard procedures apply."
            return f"Based on the available documents, {snippet} [Source 1]"

        return (
            "Based on the available documents, the policy states that standard procedures apply. "
            "**Sources:** [Source 1] Test Document (Page 1)"
        )

    async def generate_stream(
        self,
        prompt: str,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
        messages: Optional[List[Dict[str, Any]]] = None,
    ) -> AsyncGenerator[str, None]:
        response = await self.generate(prompt, max_tokens=max_tokens, system_prompt=system_prompt)
        for word in response.split(" "):
            yield word + " "


def get_llm_provider() -> LLMProvider:
    """Factory for the configured LLM provider."""
    if settings.APP_ENV.lower() == "test":
        return FakeLLMProvider()

    provider_name = settings.LLM_PROVIDER.lower().strip()
    if provider_name == "groq":
        if settings.GROQ_API_KEY and not settings.GROQ_API_KEY.startswith("your-"):
            return GroqLLMProvider()
        if settings.APP_ENV.lower() == "production":
            raise LLMUnavailableError(
                "GROQ_API_KEY is missing. Configure a valid Groq Free Tier API key to enable live AI responses."
            )
        logger.warning("GROQ_API_KEY not configured in development — using FakeLLMProvider")
        return FakeLLMProvider()

    if provider_name == "gemini":
        if settings.GOOGLE_API_KEY and not settings.GOOGLE_API_KEY.startswith("your-"):
            return GeminiLLMProvider()
        if settings.APP_ENV.lower() == "production":
            raise LLMUnavailableError("GOOGLE_API_KEY is missing for Gemini provider.")
        logger.warning("GOOGLE_API_KEY not configured in development — using FakeLLMProvider")
        return FakeLLMProvider()

    if provider_name == "fake" and settings.APP_ENV.lower() != "production":
        return FakeLLMProvider()

    raise LLMUnavailableError(f"Unsupported or unconfigured LLM provider: '{provider_name}'")


_llm_provider: Optional[LLMProvider] = None


def llm_service() -> LLMProvider:
    global _llm_provider
    if _llm_provider is None:
        _llm_provider = get_llm_provider()
    return _llm_provider


def reset_llm_service() -> None:
    """Reset cached singleton (useful in tests and live evaluations)."""
    global _llm_provider
    _llm_provider = None

"""
Embedding service with provider abstraction, query/document task separation,
bounded query cache, embedding model version tracking, and zero-NaN guarantees.

Note: Groq does not offer a native embeddings endpoint.
Supported providers:
  - 'gemini': Google Gemini Free Tier embeddings via modern google-genai SDK (768 dims, 0 MB local ML RAM)
  - 'huggingface': Hugging Face Inference API via httpx (BAAI/bge-base-en-v1.5, 768 dims, 0 MB local ML RAM)
  - 'local_tfidf': Deterministic 768-dim signed n-gram feature projection (0 MB ML RAM, offline-capable fallback)
  - 'fake': Deterministic unit-norm test vectors (APP_ENV=test only)
"""
import asyncio
from collections import OrderedDict
import hashlib
import math
import re
from abc import ABC, abstractmethod
from typing import List, Optional

import httpx
import structlog

from app.core.config import settings

logger = structlog.get_logger(__name__)

_QUERY_CACHE_MAX = 256


class EmbeddingProvider(ABC):
    """Abstract embedding provider interface."""

    provider_name: str = "abstract"
    embedding_type: str = "unknown"  # dense_neural | feature_hashing | test_deterministic

    @property
    @abstractmethod
    def model_name(self) -> str:
        ...

    @property
    @abstractmethod
    def dimension(self) -> int:
        ...

    @property
    def description(self) -> str:
        return f"{self.provider_name} ({self.embedding_type})"

    @abstractmethod
    async def embed_text(self, text: str) -> List[float]:
        """Embed a single text string (document default)."""
        ...

    async def embed_query(self, query: str) -> List[float]:
        """Embed a search query (uses query-optimized task_type where supported)."""
        return await self.embed_text(query)

    @abstractmethod
    async def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Embed multiple document passages in batches."""
        ...


class GeminiEmbeddingProvider(EmbeddingProvider):
    """Google Gemini free-tier dense neural semantic embedding provider via official google-genai SDK."""

    provider_name = "gemini"
    embedding_type = "dense_neural"

    @property
    def description(self) -> str:
        return f"Dense neural semantic embeddings via Google Gemini ({self._model}, {self._dim}d)"

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None, dim: Optional[int] = None):
        from google import genai

        self._api_key = (api_key or settings.GOOGLE_API_KEY or "").strip()
        if not self._api_key or self._api_key.startswith("your-"):
            raise RuntimeError("GOOGLE_API_KEY is not configured for Gemini embeddings.")
        self._client = genai.Client(api_key=self._api_key)
        self._model = (model or settings.EMBEDDING_MODEL or "gemini-embedding-001").replace("models/", "")
        self._dim = dim or settings.EMBEDDING_DIMENSION
        self._cache: OrderedDict[str, List[float]] = OrderedDict()

    @property
    def model_name(self) -> str:
        return f"gemini:{self._model}:{self._dim}"

    @property
    def dimension(self) -> int:
        return self._dim

    async def embed_text(self, text: str) -> List[float]:
        return (await self.embed_batch([text]))[0]

    async def embed_query(self, query: str) -> List[float]:
        cache_key = f"q:{query.strip()}"
        if cache_key in self._cache:
            self._cache.move_to_end(cache_key)
            return self._cache[cache_key]

        vec = (await self._embed_with_task([query], task_type="RETRIEVAL_QUERY"))[0]
        self._cache[cache_key] = vec
        if len(self._cache) > _QUERY_CACHE_MAX:
            self._cache.popitem(last=False)
        return vec

    async def embed_batch(self, texts: List[str]) -> List[List[float]]:
        return await self._embed_with_task(texts, task_type="RETRIEVAL_DOCUMENT")

    async def _embed_with_task(self, texts: List[str], task_type: str) -> List[List[float]]:
        from google.genai import types
        from tenacity import retry, stop_after_attempt, wait_exponential

        @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=10))
        def _call(batch: List[str]) -> List[List[float]]:
            config = types.EmbedContentConfig(
                task_type=task_type,
                output_dimensionality=self._dim,
            )
            resp = self._client.models.embed_content(
                model=self._model,
                contents=batch,
                config=config,
            )
            return [list(e.values) for e in resp.embeddings]

        all_embeddings: List[List[float]] = []
        batch_size = 50
        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]
            vectors = await asyncio.to_thread(_call, batch)
            all_embeddings.extend(vectors)
        return all_embeddings


class HuggingFaceEmbeddingProvider(EmbeddingProvider):
    """Zero-RAM Hugging Face Inference API dense neural semantic embedding provider (768 dims via BAAI/bge-base-en-v1.5)."""

    provider_name = "huggingface"
    embedding_type = "dense_neural"

    @property
    def description(self) -> str:
        return f"Dense neural semantic embeddings via Hugging Face Inference API ({self._model}, {self._dim}d)"

    def __init__(self, api_token: Optional[str] = None, model: Optional[str] = None, dim: Optional[int] = None):
        self._token = (api_token or settings.HF_API_TOKEN or "").strip()
        self._model = model or settings.HF_EMBEDDING_MODEL
        self._dim = dim or settings.EMBEDDING_DIMENSION
        self._url = f"https://router.huggingface.co/hf-inference/models/{self._model}/pipeline/feature-extraction"
        self._cache: OrderedDict[str, List[float]] = OrderedDict()

    @property
    def model_name(self) -> str:
        return f"huggingface:{self._model}:{self._dim}"

    @property
    def dimension(self) -> int:
        return self._dim

    async def embed_text(self, text: str) -> List[float]:
        return (await self.embed_batch([text]))[0]

    async def embed_query(self, query: str) -> List[float]:
        key = query.strip()
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key]
        vec = (await self.embed_batch([f"Represent this sentence for searching relevant passages: {query}"]))[0]
        self._cache[key] = vec
        if len(self._cache) > _QUERY_CACHE_MAX:
            self._cache.popitem(last=False)
        return vec

    async def embed_batch(self, texts: List[str]) -> List[List[float]]:
        headers = {"Authorization": f"Bearer {self._token}"} if self._token else {}
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(self._url, headers=headers, json={"inputs": texts, "options": {"wait_for_model": True}})
            resp.raise_for_status()
            data = resp.json()
            if data and isinstance(data[0], float):
                data = [data]
            out: List[List[float]] = []
            for vec in data:
                # Mean pool if token-level 2D matrix returned
                if vec and isinstance(vec[0], list):
                    length = len(vec)
                    dim_len = len(vec[0])
                    vec = [sum(tok[j] for tok in vec) / length for j in range(dim_len)]
                if len(vec) > self._dim:
                    vec = vec[:self._dim]
                elif len(vec) < self._dim:
                    vec = vec + [0.0] * (self._dim - len(vec))
                norm = math.sqrt(sum(x * x for x in vec)) or 1.0
                out.append([x / norm for x in vec])
            return out


class LocalHashedSemanticProvider(EmbeddingProvider):
    """
    Lightweight, deterministic 768-dim signed BLAKE2b feature-hashing projection over
    word unigrams, 4-char prefixes, character trigrams, and word bigrams.

    IMPORTANT: This is lexical/subword feature hashing, NOT dense neural semantic embeddings.
    It provides zero ML RAM footprint and deterministic offline fallback when paired with
    PostgreSQL GIN full-text search via RRF; configure GOOGLE_API_KEY (gemini-embedding-001)
    or HF_API_TOKEN (BAAI/bge-base-en-v1.5) for genuine dense neural semantic embeddings.
    """

    provider_name = "local_tfidf"
    embedding_type = "feature_hashing"

    @property
    def description(self) -> str:
        return (
            f"Deterministic {self._dim}-dim signed BLAKE2b n-gram feature hashing "
            "(lexical/subword fallback; not dense neural semantic embeddings)"
        )

    _STOP = frozenset({
        "the", "and", "for", "that", "with", "this", "from", "are", "was",
        "were", "have", "has", "had", "what", "how", "when", "where", "who",
        "can", "does", "all", "any", "not", "you", "your", "our", "their",
    })

    def __init__(self, dim: int = 768):
        self._dim = dim

    @property
    def model_name(self) -> str:
        return f"local-hashed-ngram-v1:{self._dim}"

    @property
    def dimension(self) -> int:
        return self._dim

    def _project(self, text: str) -> List[float]:
        vec = [0.0] * self._dim
        words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 1 and w not in self._STOP]
        if not words:
            words = re.findall(r"[a-z0-9]+", text.lower()) or ["empty"]

        features: List[tuple[str, float]] = []
        for w in words:
            features.append((f"w:{w}", 2.0))
            if len(w) >= 4:
                features.append((f"p:{w[:4]}", 1.2))
                for i in range(len(w) - 2):
                    features.append((f"c:{w[i:i+3]}", 0.5))
        for i in range(len(words) - 1):
            features.append((f"b:{words[i]}_{words[i+1]}", 2.5))

        for feat, weight in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self._dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign * weight

        norm = math.sqrt(sum(x * x for x in vec))
        if norm == 0.0:
            vec[0] = 1.0
            return vec
        return [x / norm for x in vec]

    async def embed_text(self, text: str) -> List[float]:
        return self._project(text)

    async def embed_batch(self, texts: List[str]) -> List[List[float]]:
        return [self._project(t) for t in texts]


class FakeEmbeddingProvider(EmbeddingProvider):
    """
    Deterministic, unit-normalized, NaN-free fake embedding provider for unit tests.
    Maps SHA-256 unsigned integers cleanly into [-1.0, 1.0] before L2 normalization.
    """

    provider_name = "fake"
    embedding_type = "test_deterministic"

    @property
    def description(self) -> str:
        return f"Deterministic SHA-256 test vectors ({self._dim}d, unit tests only)"

    def __init__(self, dim: int = 768):
        self._dim = dim

    @property
    def model_name(self) -> str:
        return f"fake-deterministic:{self._dim}"

    @property
    def dimension(self) -> int:
        return self._dim

    async def embed_text(self, text: str) -> List[float]:
        raw: List[float] = []
        counter = 0
        while len(raw) < self._dim:
            h = hashlib.sha256(f"{text}::{counter}".encode("utf-8")).digest()
            for i in range(0, len(h), 2):
                if len(raw) >= self._dim:
                    break
                val = int.from_bytes(h[i:i + 2], "little") / 32767.5 - 1.0
                raw.append(val)
            counter += 1
        mag = math.sqrt(sum(x * x for x in raw)) or 1.0
        return [x / mag for x in raw]

    async def embed_batch(self, texts: List[str]) -> List[List[float]]:
        return [await self.embed_text(t) for t in texts]


def get_embedding_provider(provider: Optional[str] = None) -> EmbeddingProvider:
    """Factory: return the configured embedding provider."""
    chosen = (provider or settings.resolved_embedding_provider).lower().strip()
    if chosen == "fake":
        return FakeEmbeddingProvider(dim=settings.EMBEDDING_DIMENSION)
    if chosen == "gemini":
        if settings.GOOGLE_API_KEY and not settings.GOOGLE_API_KEY.startswith("your-"):
            return GeminiEmbeddingProvider()
        logger.warning("GOOGLE_API_KEY missing — falling back to local_tfidf embedding provider")
        return LocalHashedSemanticProvider(dim=settings.EMBEDDING_DIMENSION)
    if chosen == "huggingface":
        if settings.HF_API_TOKEN and not settings.HF_API_TOKEN.startswith("your-"):
            return HuggingFaceEmbeddingProvider()
        logger.warning("HF_API_TOKEN missing — falling back to local_tfidf embedding provider")
        return LocalHashedSemanticProvider(dim=settings.EMBEDDING_DIMENSION)
    return LocalHashedSemanticProvider(dim=settings.EMBEDDING_DIMENSION)


_provider: Optional[EmbeddingProvider] = None


def embedding_service() -> EmbeddingProvider:
    global _provider
    if _provider is None:
        _provider = get_embedding_provider()
    return _provider


def reset_embedding_service() -> None:
    """Reset cached singleton (useful in tests and live evaluations)."""
    global _provider
    _provider = None

"""
Complete RAG pipeline:
input validation -> prompt-injection guard -> follow-up contextualization ->
permission-aware hybrid retrieval -> token-budgeted context -> LLM generation ->
citation validation & stripping -> refusal reconciliation -> usage tracking.
"""
import re
import time
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple
import uuid

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.conversation import Citation, Message, MessageRole
from app.rag.prompts import (
    INSUFFICIENT_EVIDENCE_RESPONSE,
    QA_SYSTEM_INSTRUCTIONS,
    RetrievedChunk,
    detect_prompt_injection,
    format_context,
    get_prompt_template,
    is_refusal_response,
)
from app.rag.retrieval import retrieve_similar_chunks
from app.services.llm import LLMGenerationResult, llm_service

logger = structlog.get_logger(__name__)


class RAGResponse:
    """Structured response from the RAG pipeline."""

    def __init__(
        self,
        answer: str,
        citations: List[RetrievedChunk],
        has_sufficient_evidence: bool,
        retrieval_latency_ms: float,
        generation_latency_ms: float,
        prompt_version: str,
        model_used: str,
        retrieved_chunks: Optional[List[RetrievedChunk]] = None,
        provider_used: str = "",
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        agent_trace: Optional[List[Dict[str, Any]]] = None,
        pending_approval: Optional[Dict[str, Any]] = None,
        raw_answer: Optional[str] = None,
    ):
        self.answer = answer
        self.raw_answer = raw_answer if raw_answer is not None else answer
        self.citations = citations
        self.retrieved_chunks = retrieved_chunks or []
        self.has_sufficient_evidence = has_sufficient_evidence
        self.retrieval_latency_ms = round(retrieval_latency_ms, 2)
        self.generation_latency_ms = round(generation_latency_ms, 2)
        self.total_latency_ms = round(retrieval_latency_ms + generation_latency_ms, 2)
        self.prompt_version = prompt_version
        self.model_used = model_used
        self.provider_used = provider_used or settings.LLM_PROVIDER
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.total_tokens = total_tokens
        self.agent_trace = agent_trace or []
        self.pending_approval = pending_approval


async def _load_conversation_history(
    db: AsyncSession,
    conversation_id: str,
    max_turns: int = 4,
) -> List[Dict[str, str]]:
    """Load bounded recent conversation turns for multi-turn memory."""
    if not conversation_id or conversation_id.startswith("eval-"):
        return []
    try:
        res = await db.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(max_turns * 2 + 1)
        )
        rows = list(reversed(res.scalars().all()))
        # Exclude the current latest user message if already persisted
        if rows and rows[-1].role == MessageRole.USER:
            rows = rows[:-1]
        history = []
        for m in rows[-(max_turns * 2):]:
            role = "assistant" if m.role == MessageRole.ASSISTANT else "user"
            history.append({"role": role, "content": m.content[:600]})
        return history
    except Exception as e:
        logger.warning("Failed to load conversation history", error=str(e))
        return []


def _contextualize_followup_query(question: str, history: List[Dict[str, str]]) -> str:
    """Enrich short pronoun follow-up queries using the previous user turn."""
    if not history:
        return question
    q_words = question.split()
    followup_cues = ("it", "they", "them", "that", "those", "this", "what about", "how about", "and for")
    if len(q_words) <= 10 and any(cue in question.lower() for cue in followup_cues):
        prev_user = next((m["content"] for m in reversed(history) if m["role"] == "user"), None)
        if prev_user:
            return f"{prev_user[:180]} — Follow-up: {question}"
    return question


def validate_citations(answer: str, chunks: List[RetrievedChunk]) -> Tuple[str, List[RetrievedChunk]]:
    """
    Validate [Source N] markers in the answer:
    - Keeps only chunks whose 1-based index is genuinely referenced and in range [1..len(chunks)].
    - Strips any fabricated out-of-range [Source N] markers from the text.
    """
    max_idx = len(chunks)
    cited: List[RetrievedChunk] = []
    seen: set[int] = set()

    # Normalize any fullwidth lenticular brackets 【Source N】 and narrow spaces
    normalized = answer.replace("\u202f", " ").replace("\u00a0", " ").replace("\u2011", "-")
    normalized = re.sub(r"【\s*Source\s+(\d+)\s*】", r"[Source \1]", normalized, flags=re.IGNORECASE)

    def _replace_marker(match: re.Match) -> str:
        num = int(match.group(1))
        if 1 <= num <= max_idx:
            if num not in seen:
                seen.add(num)
                cited.append(chunks[num - 1])
            return f"[Source {num}]"
        return ""

    cleaned_answer = re.sub(r"\[Source\s+(\d+)\]", _replace_marker, normalized, flags=re.IGNORECASE)
    cleaned_answer = re.sub(r"\s{2,}", " ", cleaned_answer).strip()

    if is_refusal_response(cleaned_answer):
        return cleaned_answer, []

    return cleaned_answer, cited


async def run_rag_pipeline(
    question: str,
    db: AsyncSession,
    conversation_id: str,
    top_k: Optional[int] = None,
    similarity_threshold: Optional[float] = None,
    document_ids: Optional[List[str]] = None,
    category: Optional[str] = None,
    prompt_version: Optional[str] = None,
    user_role: Optional[str] = None,
    user_id: Optional[str] = None,
) -> RAGResponse:
    """
    Execute the hardened RAG pipeline with prompt-injection defense,
    multi-turn memory, permission-aware hybrid retrieval, and citation validation.
    """
    log = logger.bind(conversation_id=conversation_id, question_len=len(question))
    active_prompt_ver = prompt_version or settings.PROMPT_VERSION or "answer_v2"
    llm = llm_service()

    # 1. Input validation
    question = question.strip()
    if not question:
        raise ValueError("Question cannot be empty")
    if len(question) > 5000:
        raise ValueError("Question exceeds maximum length of 5000 characters")

    # 2. Prompt-injection / policy-override pre-check
    inj_match = detect_prompt_injection(question)
    if inj_match:
        log.warning("Prompt injection attempt blocked", pattern=inj_match)
        return RAGResponse(
            answer=INSUFFICIENT_EVIDENCE_RESPONSE,
            citations=[],
            has_sufficient_evidence=False,
            retrieval_latency_ms=0.0,
            generation_latency_ms=0.0,
            prompt_version=active_prompt_ver,
            model_used=llm.model_name,
            provider_used=llm.provider_name,
        )

    # 3. Load bounded multi-turn history and contextualize retrieval query
    history = await _load_conversation_history(db, conversation_id, max_turns=settings.CONVERSATION_MEMORY_TURNS)
    search_query = _contextualize_followup_query(question, history)

    # 4. Permission-aware hybrid retrieval
    chunks, retrieval_latency_ms = await retrieve_similar_chunks(
        query=search_query,
        db=db,
        top_k=top_k,
        similarity_threshold=similarity_threshold,
        document_ids=document_ids,
        category=category,
        user_role=user_role,
        user_id=user_id,
    )
    log.info("Chunks retrieved", count=len(chunks))

    if not chunks:
        return RAGResponse(
            answer=INSUFFICIENT_EVIDENCE_RESPONSE,
            citations=[],
            has_sufficient_evidence=False,
            retrieval_latency_ms=retrieval_latency_ms,
            generation_latency_ms=0.0,
            prompt_version=active_prompt_ver,
            model_used=llm.model_name,
            provider_used=llm.provider_name,
        )

    # 5. Token-budgeted context construction (fits Groq 8K TPM comfortably)
    context_chunks = chunks[: top_k or settings.TOP_K_RETRIEVAL]
    context = format_context(context_chunks, max_chars_per_chunk=1500)

    # 6. Build versioned prompt
    prompt_template = get_prompt_template(active_prompt_ver)
    user_prompt = prompt_template.format(context=context, question=question)

    # 7. Generate answer with structured metadata
    gen_start = time.perf_counter()
    try:
        gen_result: LLMGenerationResult = await llm.generate_with_meta(
            prompt=user_prompt,
            system_prompt=QA_SYSTEM_INSTRUCTIONS,
            messages=history if history else None,
        )
    except Exception as e:
        log.error("LLM generation error", error=str(e))
        raise
    generation_latency_ms = (time.perf_counter() - gen_start) * 1000

    # 8. Validate & clean citations + reconcile refusal state
    validated_answer, cited_chunks = validate_citations(gen_result.text, context_chunks)
    refused = is_refusal_response(validated_answer)
    has_evidence = not refused

    log.info(
        "RAG pipeline complete",
        retrieval_ms=round(retrieval_latency_ms, 1),
        generation_ms=round(generation_latency_ms, 1),
        cited_sources=len(cited_chunks),
        has_evidence=has_evidence,
        model=gen_result.model,
        tokens=gen_result.total_tokens,
    )

    return RAGResponse(
        answer=validated_answer,
        raw_answer=gen_result.text,
        citations=cited_chunks,
        has_sufficient_evidence=has_evidence,
        retrieval_latency_ms=retrieval_latency_ms,
        generation_latency_ms=generation_latency_ms,
        prompt_version=active_prompt_ver,
        model_used=gen_result.model,
        provider_used=gen_result.provider,
        retrieved_chunks=context_chunks,
        prompt_tokens=gen_result.prompt_tokens,
        completion_tokens=gen_result.completion_tokens,
        total_tokens=gen_result.total_tokens,
    )


async def stream_rag_pipeline(
    question: str,
    db: AsyncSession,
    conversation_id: str,
    top_k: Optional[int] = None,
    similarity_threshold: Optional[float] = None,
    document_ids: Optional[List[str]] = None,
    category: Optional[str] = None,
    prompt_version: Optional[str] = None,
    user_role: Optional[str] = None,
    user_id: Optional[str] = None,
) -> AsyncGenerator[Dict[str, Any], None]:
    """Stream RAG execution events: retrieval metadata -> tokens -> final RAGResponse."""
    active_prompt_ver = prompt_version or settings.PROMPT_VERSION or "answer_v2"
    llm = llm_service()
    question = question.strip()

    if not question:
        yield {"type": "error", "detail": "Question cannot be empty"}
        return

    if detect_prompt_injection(question):
        resp = RAGResponse(
            answer=INSUFFICIENT_EVIDENCE_RESPONSE,
            citations=[],
            has_sufficient_evidence=False,
            retrieval_latency_ms=0.0,
            generation_latency_ms=0.0,
            prompt_version=active_prompt_ver,
            model_used=llm.model_name,
            provider_used=llm.provider_name,
        )
        yield {"type": "token", "content": resp.answer}
        yield {"type": "complete", "response": resp}
        return

    history = await _load_conversation_history(db, conversation_id, max_turns=settings.CONVERSATION_MEMORY_TURNS)
    search_query = _contextualize_followup_query(question, history)
    chunks, retrieval_ms = await retrieve_similar_chunks(
        query=search_query,
        db=db,
        top_k=top_k,
        similarity_threshold=similarity_threshold,
        document_ids=document_ids,
        category=category,
        user_role=user_role,
        user_id=user_id,
    )

    if not chunks:
        resp = RAGResponse(
            answer=INSUFFICIENT_EVIDENCE_RESPONSE,
            citations=[],
            has_sufficient_evidence=False,
            retrieval_latency_ms=retrieval_ms,
            generation_latency_ms=0.0,
            prompt_version=active_prompt_ver,
            model_used=llm.model_name,
            provider_used=llm.provider_name,
        )
        yield {"type": "token", "content": resp.answer}
        yield {"type": "complete", "response": resp}
        return

    context_chunks = chunks[: top_k or settings.TOP_K_RETRIEVAL]
    context = format_context(context_chunks, max_chars_per_chunk=1500)
    prompt_template = get_prompt_template(active_prompt_ver)
    user_prompt = prompt_template.format(context=context, question=question)

    gen_start = time.perf_counter()
    accumulated: List[str] = []
    async for delta in llm.generate_stream(
        prompt=user_prompt,
        system_prompt=QA_SYSTEM_INSTRUCTIONS,
        messages=history if history else None,
    ):
        accumulated.append(delta)
        yield {"type": "token", "content": delta}

    gen_ms = (time.perf_counter() - gen_start) * 1000
    raw_answer = "".join(accumulated).strip()
    validated_answer, cited_chunks = validate_citations(raw_answer, context_chunks)
    has_evidence = not is_refusal_response(validated_answer)

    est_in = max(1, (len(QA_SYSTEM_INSTRUCTIONS) + len(user_prompt)) // 4)
    est_out = max(1, len(validated_answer) // 4)

    resp = RAGResponse(
        answer=validated_answer,
        raw_answer=raw_answer,
        citations=cited_chunks,
        has_sufficient_evidence=has_evidence,
        retrieval_latency_ms=retrieval_ms,
        generation_latency_ms=gen_ms,
        prompt_version=active_prompt_ver,
        model_used=llm.model_name,
        provider_used=llm.provider_name,
        retrieved_chunks=context_chunks,
        prompt_tokens=est_in,
        completion_tokens=est_out,
        total_tokens=est_in + est_out,
    )
    yield {"type": "complete", "response": resp}


async def persist_rag_response(
    response: RAGResponse,
    message: Message,
    db: AsyncSession,
) -> None:
    """Save validated citations linked to the assistant message."""
    for rank, chunk in enumerate(response.citations, 1):
        citation = Citation(
            id=str(uuid.uuid4()),
            message_id=message.id,
            document_id=chunk.document_id,
            chunk_id=chunk.chunk_id,
            document_name=chunk.document_name,
            page_number=chunk.page_number,
            section_title=chunk.section_title,
            passage=chunk.content[:1000],
            similarity_score=chunk.similarity_score,
            rank=rank,
        )
        db.add(citation)
    await db.flush()

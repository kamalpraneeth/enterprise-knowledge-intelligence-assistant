"""
Chat API: conversational RAG + LangGraph Agent interface with real SSE streaming,
persistent quota enforcement, multi-turn memory, IDOR-protected conversations/feedback,
and granular LangGraph execution trace output.
"""
from datetime import datetime
import json
from typing import Any, Dict, List, Optional
import uuid

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.agents.graph import run_agent_graph
from app.core.config import settings
from app.core.deps import get_current_user
from app.core.rate_limit import get_client_ip, limiter
from app.db.session import get_db
from app.models.conversation import (
    AuditEvent,
    Citation,
    Conversation,
    Message,
    MessageRole,
    UserFeedback,
)
from app.models.user import User
from app.rag.pipeline import persist_rag_response, run_rag_pipeline, stream_rag_pipeline
from app.services.quota import check_and_enforce_quota, record_llm_usage

router = APIRouter()
logger = structlog.get_logger(__name__)


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=5000)
    conversation_id: Optional[str] = None
    stream: bool = False
    use_agent: Optional[bool] = None
    workflow_mode: str = Field(default="auto", max_length=40)
    top_k: Optional[int] = Field(default=None, ge=1, le=20)
    similarity_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    document_ids: Optional[List[str]] = None
    category: Optional[str] = Field(default=None, max_length=100)


class CitationOut(BaseModel):
    id: str
    document_id: Optional[str] = None
    document_name: Optional[str]
    page_number: Optional[int]
    section_title: Optional[str]
    passage: Optional[str]
    similarity_score: Optional[float]
    rank: int


class MessageOut(BaseModel):
    id: str
    role: str
    content: str
    citations: List[CitationOut] = []
    has_sufficient_evidence: Optional[bool] = None
    retrieval_latency_ms: Optional[float] = None
    generation_latency_ms: Optional[float] = None
    total_latency_ms: Optional[float] = None
    model_used: Optional[str] = None
    provider_used: Optional[str] = None
    total_tokens: Optional[int] = None
    intent: Optional[str] = None
    status: Optional[str] = None
    agent_trace: List[Dict[str, Any]] = []
    pending_approval: Optional[Dict[str, Any]] = None
    created_at: datetime


class ChatResponse(BaseModel):
    conversation_id: str
    message: MessageOut


class FeedbackRequest(BaseModel):
    message_id: str
    rating: int = Field(..., ge=1, le=5)
    comment: Optional[str] = Field(default=None, max_length=2000)


async def _get_or_create_conversation(
    db: AsyncSession,
    user: User,
    conversation_id: Optional[str],
    initial_question: str,
) -> Conversation:
    if conversation_id:
        result = await db.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user.id,
            )
        )
        conv = result.scalar_one_or_none()
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return conv

    conv = Conversation(
        id=str(uuid.uuid4()),
        user_id=user.id,
        title=initial_question.strip()[:80],
    )
    db.add(conv)
    await db.flush()
    return conv


@router.post("/chat", response_model=ChatResponse, summary="Ask the AI assistant")
@limiter.limit("30/minute")
async def chat(
    request: Request,
    body: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Submit a question and receive a source-grounded answer orchestrated by LangGraph
    (or direct RAG pipeline when AGENT_ORCHESTRATOR=custom) with validated citations,
    execution trace, and HITL approval support.
    """
    await check_and_enforce_quota(db, current_user)
    conv = await _get_or_create_conversation(db, current_user, body.conversation_id, body.question)

    user_msg = Message(
        id=str(uuid.uuid4()),
        conversation_id=conv.id,
        role=MessageRole.USER,
        content=body.question,
    )
    db.add(user_msg)
    await db.flush()

    use_langgraph = (
        body.use_agent
        if body.use_agent is not None
        else settings.AGENT_ORCHESTRATOR.lower() == "langgraph"
    )

    citations_out: List[CitationOut] = []
    agent_trace: List[Dict[str, Any]] = []
    pending_approval: Optional[Dict[str, Any]] = None
    intent: Optional[str] = None
    run_status: Optional[str] = None
    provider_used: str = settings.LLM_PROVIDER
    total_tokens = 0

    try:
        if use_langgraph:
            state = await run_agent_graph(
                question=body.question,
                db=db,
                user_id=current_user.id,
                user_role=current_user.role.value,
                conversation_id=conv.id,
                workflow_mode=body.workflow_mode,
                top_k=body.top_k,
                similarity_threshold=body.similarity_threshold,
                document_ids=body.document_ids,
                category=body.category,
            )
            answer_text = state.get("final_answer") or ""
            retrieval_ms = float(state.get("retrieval_latency_ms") or 0.0)
            generation_ms = float(state.get("generation_latency_ms") or 0.0)
            total_ms = round(retrieval_ms + generation_ms, 2)
            has_evidence = bool(state.get("has_sufficient_evidence", False))
            model_used = state.get("model_used") or settings.active_llm_model
            provider_used = state.get("provider_used") or settings.LLM_PROVIDER
            prompt_tokens = int(state.get("prompt_tokens") or 0)
            completion_tokens = int(state.get("completion_tokens") or 0)
            total_tokens = int(state.get("total_tokens") or 0)
            agent_trace = list(state.get("trace") or [])
            pending_approval = state.get("pending_approval")
            intent = state.get("intent")
            run_status = state.get("status")
            prompt_version = state.get("prompt_version") or settings.PROMPT_VERSION

            assistant_msg = Message(
                id=str(uuid.uuid4()),
                conversation_id=conv.id,
                role=MessageRole.ASSISTANT,
                content=answer_text,
                retrieval_latency_ms=retrieval_ms,
                generation_latency_ms=generation_ms,
                total_latency_ms=total_ms,
                prompt_version=prompt_version,
                model_used=model_used,
                has_sufficient_evidence=has_evidence,
            )
            db.add(assistant_msg)
            await db.flush()

            for idx, c in enumerate(state.get("citations") or [], start=1):
                cit = Citation(
                    id=str(uuid.uuid4()),
                    message_id=assistant_msg.id,
                    document_id=c.get("document_id") or None,
                    chunk_id=c.get("chunk_id") or None,
                    document_name=c.get("document_name"),
                    page_number=c.get("page_number"),
                    section_title=c.get("section_title"),
                    passage=(c.get("passage") or "")[:1000],
                    similarity_score=c.get("similarity_score"),
                    rank=idx,
                )
                db.add(cit)
                citations_out.append(
                    CitationOut(
                        id=cit.id,
                        document_id=cit.document_id,
                        document_name=cit.document_name,
                        page_number=cit.page_number,
                        section_title=cit.section_title,
                        passage=cit.passage,
                        similarity_score=cit.similarity_score,
                        rank=cit.rank,
                    )
                )

            if total_tokens > 0 or generation_ms > 0:
                await record_llm_usage(
                    db=db,
                    user_id=current_user.id,
                    provider=provider_used,
                    model=model_used,
                    operation="chat_agent",
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=generation_ms,
                )
        else:
            rag_response = await run_rag_pipeline(
                question=body.question,
                db=db,
                conversation_id=conv.id,
                top_k=body.top_k,
                similarity_threshold=body.similarity_threshold,
                document_ids=body.document_ids,
                category=body.category,
                user_role=current_user.role.value,
                user_id=current_user.id,
            )
            provider_used = rag_response.provider_used
            total_tokens = rag_response.total_tokens
            intent = "knowledge_qa"
            run_status = "completed" if rag_response.has_sufficient_evidence else "fallback"

            assistant_msg = Message(
                id=str(uuid.uuid4()),
                conversation_id=conv.id,
                role=MessageRole.ASSISTANT,
                content=rag_response.answer,
                retrieval_latency_ms=rag_response.retrieval_latency_ms,
                generation_latency_ms=rag_response.generation_latency_ms,
                total_latency_ms=rag_response.total_latency_ms,
                prompt_version=rag_response.prompt_version,
                model_used=rag_response.model_used,
                has_sufficient_evidence=rag_response.has_sufficient_evidence,
            )
            db.add(assistant_msg)
            await db.flush()
            await persist_rag_response(rag_response, assistant_msg, db)

            cit_res = await db.execute(
                select(Citation).where(Citation.message_id == assistant_msg.id).order_by(Citation.rank)
            )
            for c in cit_res.scalars().all():
                citations_out.append(
                    CitationOut(
                        id=c.id,
                        document_id=c.document_id,
                        document_name=c.document_name,
                        page_number=c.page_number,
                        section_title=c.section_title,
                        passage=c.passage,
                        similarity_score=c.similarity_score,
                        rank=c.rank,
                    )
                )

            if rag_response.total_tokens > 0 or rag_response.generation_latency_ms > 0:
                await record_llm_usage(
                    db=db,
                    user_id=current_user.id,
                    provider=rag_response.provider_used,
                    model=rag_response.model_used,
                    operation="chat_rag",
                    prompt_tokens=rag_response.prompt_tokens,
                    completion_tokens=rag_response.completion_tokens,
                    latency_ms=rag_response.generation_latency_ms,
                )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))

    db.add(
        AuditEvent(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            event_type="document_query",
            resource_type="conversation",
            resource_id=conv.id,
            details={
                "orchestrator": "langgraph" if use_langgraph else "rag",
                "intent": intent,
                "query_length": len(body.question),
                "citations_count": len(citations_out),
                "has_sufficient_evidence": assistant_msg.has_sufficient_evidence,
                "total_tokens": total_tokens,
                "total_latency_ms": assistant_msg.total_latency_ms,
            },
            ip_address=get_client_ip(request),
        )
    )
    await db.commit()

    return ChatResponse(
        conversation_id=conv.id,
        message=MessageOut(
            id=assistant_msg.id,
            role=assistant_msg.role.value,
            content=assistant_msg.content,
            citations=citations_out,
            has_sufficient_evidence=assistant_msg.has_sufficient_evidence,
            retrieval_latency_ms=assistant_msg.retrieval_latency_ms,
            generation_latency_ms=assistant_msg.generation_latency_ms,
            total_latency_ms=assistant_msg.total_latency_ms,
            model_used=assistant_msg.model_used,
            provider_used=provider_used,
            total_tokens=total_tokens,
            intent=intent,
            status=run_status,
            agent_trace=agent_trace,
            pending_approval=pending_approval,
            created_at=assistant_msg.created_at,
        ),
    )


@router.post("/chat/stream", summary="Stream grounded RAG answer via Server-Sent Events")
@limiter.limit("30/minute")
async def chat_stream(
    request: Request,
    body: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Stream real-time LLM tokens over SSE followed by validated citations and persistence metadata."""
    await check_and_enforce_quota(db, current_user)
    conv = await _get_or_create_conversation(db, current_user, body.conversation_id, body.question)
    conv_id = conv.id
    user_id = current_user.id
    user_role = current_user.role.value
    client_ip = get_client_ip(request)

    user_msg = Message(
        id=str(uuid.uuid4()),
        conversation_id=conv_id,
        role=MessageRole.USER,
        content=body.question,
    )
    db.add(user_msg)
    await db.commit()

    from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

    stream_session_factory = async_sessionmaker(
        bind=AsyncEngine(db.get_bind()),
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async def event_generator():
        async with stream_session_factory() as stream_db:
            try:
                yield f"data: {json.dumps({'type': 'meta', 'conversation_id': conv_id})}\n\n"
                async for event in stream_rag_pipeline(
                    question=body.question,
                    db=stream_db,
                    conversation_id=conv_id,
                    top_k=body.top_k,
                    similarity_threshold=body.similarity_threshold,
                    document_ids=body.document_ids,
                    category=body.category,
                    user_role=user_role,
                    user_id=user_id,
                ):
                    if event["type"] == "token":
                        yield f"data: {json.dumps({'type': 'token', 'content': event['content']})}\n\n"
                    elif event["type"] == "error":
                        yield f"data: {json.dumps({'type': 'error', 'detail': event['detail']})}\n\n"
                        return
                    elif event["type"] == "complete":
                        rag_resp = event["response"]
                        assistant_msg = Message(
                            id=str(uuid.uuid4()),
                            conversation_id=conv_id,
                            role=MessageRole.ASSISTANT,
                            content=rag_resp.answer,
                            retrieval_latency_ms=rag_resp.retrieval_latency_ms,
                            generation_latency_ms=rag_resp.generation_latency_ms,
                            total_latency_ms=rag_resp.total_latency_ms,
                            prompt_version=rag_resp.prompt_version,
                            model_used=rag_resp.model_used,
                            has_sufficient_evidence=rag_resp.has_sufficient_evidence,
                        )
                        stream_db.add(assistant_msg)
                        await stream_db.flush()
                        await persist_rag_response(rag_resp, assistant_msg, stream_db)

                        if rag_resp.total_tokens > 0 or rag_resp.generation_latency_ms > 0:
                            await record_llm_usage(
                                db=stream_db,
                                user_id=user_id,
                                provider=rag_resp.provider_used,
                                model=rag_resp.model_used,
                                operation="chat_stream",
                                prompt_tokens=rag_resp.prompt_tokens,
                                completion_tokens=rag_resp.completion_tokens,
                                latency_ms=rag_resp.generation_latency_ms,
                            )

                        stream_db.add(
                            AuditEvent(
                                id=str(uuid.uuid4()),
                                user_id=user_id,
                                event_type="document_query",
                                resource_type="conversation",
                                resource_id=conv_id,
                                details={
                                    "orchestrator": "rag_stream",
                                    "query_length": len(body.question),
                                    "citations_count": len(rag_resp.citations),
                                    "total_latency_ms": rag_resp.total_latency_ms,
                                },
                                ip_address=client_ip,
                            )
                        )
                        await stream_db.commit()

                        cit_res = await stream_db.execute(
                            select(Citation).where(Citation.message_id == assistant_msg.id).order_by(Citation.rank)
                        )
                        cits = [
                            {
                                "id": c.id,
                                "document_id": c.document_id,
                                "document_name": c.document_name,
                                "page_number": c.page_number,
                                "section_title": c.section_title,
                                "passage": c.passage,
                                "similarity_score": c.similarity_score,
                                "rank": c.rank,
                            }
                            for c in cit_res.scalars().all()
                        ]
                        payload = {
                            "type": "done",
                            "conversation_id": conv_id,
                            "message": {
                                "id": assistant_msg.id,
                                "role": assistant_msg.role.value,
                                "content": assistant_msg.content,
                                "citations": cits,
                                "has_sufficient_evidence": assistant_msg.has_sufficient_evidence,
                                "retrieval_latency_ms": assistant_msg.retrieval_latency_ms,
                                "generation_latency_ms": assistant_msg.generation_latency_ms,
                                "total_latency_ms": assistant_msg.total_latency_ms,
                                "model_used": assistant_msg.model_used,
                                "provider_used": rag_resp.provider_used,
                                "total_tokens": rag_resp.total_tokens,
                                "created_at": assistant_msg.created_at.isoformat(),
                            },
                        }
                        yield f"data: {json.dumps(payload)}\n\n"
            except Exception as e:
                logger.error("Chat SSE stream failed", error=str(e))
                yield f"data: {json.dumps({'type': 'error', 'detail': 'Streaming generation failed. Please try again.'})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/conversations", summary="List conversations")
async def list_conversations(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List the current user's conversations."""
    query = select(Conversation).where(Conversation.user_id == current_user.id)
    count = await db.execute(select(func.count()).select_from(query.subquery()))
    total = count.scalar() or 0

    result = await db.execute(
        query.order_by(Conversation.updated_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    convs = result.scalars().all()

    return {
        "items": [
            {
                "id": c.id,
                "title": c.title,
                "created_at": c.created_at,
                "updated_at": c.updated_at,
            }
            for c in convs
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/conversations/{conversation_id}", summary="Get conversation with messages")
async def get_conversation(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == current_user.id,
        )
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    # Eager-load citations in a single query (eliminates N+1 queries)
    msg_result = await db.execute(
        select(Message)
        .options(selectinload(Message.citations))
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at)
    )
    messages = msg_result.scalars().all()

    msgs_out = []
    for msg in messages:
        sorted_cits = sorted(msg.citations, key=lambda c: c.rank)
        msgs_out.append({
            "id": msg.id,
            "role": msg.role.value,
            "content": msg.content,
            "has_sufficient_evidence": msg.has_sufficient_evidence,
            "retrieval_latency_ms": msg.retrieval_latency_ms,
            "generation_latency_ms": msg.generation_latency_ms,
            "total_latency_ms": msg.total_latency_ms,
            "model_used": msg.model_used,
            "created_at": msg.created_at,
            "citations": [
                {
                    "id": c.id,
                    "document_id": c.document_id,
                    "document_name": c.document_name,
                    "page_number": c.page_number,
                    "section_title": c.section_title,
                    "passage": c.passage,
                    "similarity_score": c.similarity_score,
                    "rank": c.rank,
                }
                for c in sorted_cits
            ],
        })

    return {"id": conv.id, "title": conv.title, "messages": msgs_out}


@router.delete("/conversations/{conversation_id}", status_code=204, summary="Delete conversation")
async def delete_conversation(
    conversation_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete a conversation and all dependent messages, citations, and feedback."""
    from sqlalchemy import delete as sql_delete
    from app.models.conversation import AgentApproval, ToolExecution

    result = await db.execute(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == current_user.id,
        )
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    msg_ids_res = await db.execute(select(Message.id).where(Message.conversation_id == conversation_id))
    msg_ids = list(msg_ids_res.scalars().all())
    if msg_ids:
        await db.execute(sql_delete(Citation).where(Citation.message_id.in_(msg_ids)))
        await db.execute(sql_delete(UserFeedback).where(UserFeedback.message_id.in_(msg_ids)))
        await db.execute(sql_delete(ToolExecution).where(ToolExecution.message_id.in_(msg_ids)))
        await db.execute(sql_delete(Message).where(Message.id.in_(msg_ids)))

    await db.execute(sql_delete(AgentApproval).where(AgentApproval.conversation_id == conversation_id))
    await db.execute(sql_delete(Conversation).where(Conversation.id == conversation_id))
    db.add(
        AuditEvent(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            event_type="conversation_deleted",
            resource_type="conversation",
            resource_id=conversation_id,
            ip_address=get_client_ip(request),
        )
    )
    await db.commit()


@router.post("/feedback", summary="Submit answer feedback")
async def submit_feedback(
    data: FeedbackRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Submit or update a 1-5 rating for an assistant message owned by the current user."""
    result = await db.execute(
        select(Message)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .where(
            Message.id == data.message_id,
            Conversation.user_id == current_user.id,
        )
    )
    msg = result.scalar_one_or_none()
    if not msg:
        raise HTTPException(status_code=404, detail="Message not found")

    existing_res = await db.execute(
        select(UserFeedback).where(
            UserFeedback.message_id == data.message_id,
            UserFeedback.user_id == current_user.id,
        )
    )
    existing = existing_res.scalar_one_or_none()
    if existing:
        existing.rating = data.rating
        existing.comment = data.comment
        feedback_id = existing.id
    else:
        feedback = UserFeedback(
            id=str(uuid.uuid4()),
            message_id=data.message_id,
            user_id=current_user.id,
            rating=data.rating,
            comment=data.comment,
        )
        db.add(feedback)
        feedback_id = feedback.id

    await db.commit()
    return {"message": "Feedback recorded", "feedback_id": feedback_id, "rating": data.rating}

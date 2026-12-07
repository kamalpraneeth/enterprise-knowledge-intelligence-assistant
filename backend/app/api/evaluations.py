"""
Evaluation API: manage evaluation datasets, trigger real pipeline evaluations,
and inspect aggregate metrics and per-question results.
"""
import asyncio
from datetime import datetime, timezone
import re
import time
from typing import List, Optional
import uuid

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_current_user, require_knowledge_manager
from app.core.rate_limit import get_client_ip, limiter
from app.db.session import get_db
from app.models.conversation import AuditEvent
from app.models.evaluation import (
    EvaluationDataset,
    EvaluationQuestion,
    EvaluationResult,
    EvaluationRun,
    EvaluationRunStatus,
)
from app.models.user import User
from app.rag.pipeline import run_rag_pipeline
from app.rag.prompts import is_refusal_response
from app.services.llm import llm_service

router = APIRouter()
logger = structlog.get_logger(__name__)


class DatasetQuestionIn(BaseModel):
    question: str = Field(..., min_length=3, max_length=2000)
    reference_answer: Optional[str] = Field(default=None, max_length=4000)
    expected_source: Optional[str] = Field(default=None, max_length=255)
    category: Optional[str] = Field(default="factual", max_length=100)


class CreateDatasetRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=200)
    description: Optional[str] = Field(default=None, max_length=1000)
    questions: List[DatasetQuestionIn] = Field(..., min_length=1, max_length=100)


class DatasetResponse(BaseModel):
    id: str
    name: str
    description: Optional[str]
    question_count: int
    created_at: datetime


class RunResponse(BaseModel):
    id: str
    dataset_id: Optional[str]
    status: str
    total_questions: int
    completed_questions: int
    avg_retrieval_precision: Optional[float]
    avg_answer_correctness: Optional[float]
    avg_citation_accuracy: Optional[float]
    insufficient_evidence_rate: Optional[float]
    avg_latency_ms: Optional[float]
    prompt_version: Optional[str]
    model_used: Optional[str]
    error_message: Optional[str] = None
    created_at: datetime
    completed_at: Optional[datetime]


class RunEvaluationRequest(BaseModel):
    dataset_id: str


def _to_run_response(r: EvaluationRun) -> RunResponse:
    return RunResponse(
        id=r.id,
        dataset_id=r.dataset_id,
        status=r.status.value,
        total_questions=r.total_questions,
        completed_questions=r.completed_questions,
        avg_retrieval_precision=r.avg_retrieval_precision,
        avg_answer_correctness=r.avg_answer_correctness,
        avg_citation_accuracy=r.avg_citation_accuracy,
        insufficient_evidence_rate=r.insufficient_evidence_rate,
        avg_latency_ms=r.avg_latency_ms,
        prompt_version=r.prompt_version,
        model_used=r.model_used,
        error_message=r.error_message,
        created_at=r.created_at,
        completed_at=r.completed_at,
    )


def _score_answer(question_cat: Optional[str], reference: Optional[str], generated: str, has_evidence: bool) -> float:
    """Compute transparent deterministic answer correctness in [0.0, 1.0]."""
    cat = (question_cat or "").lower()
    if cat in ("unanswerable", "adversarial", "prompt_injection"):
        return 1.0 if (not has_evidence or is_refusal_response(generated)) else 0.0
    if not reference:
        return 1.0 if has_evidence else 0.0
    ref_tokens = {
        t for t in re.findall(r"[a-z0-9$%\-]{3,}", reference.lower())
        if t not in {"the", "and", "for", "that", "with", "from", "are", "was", "not", "this"}
    }
    if not ref_tokens:
        return 1.0 if has_evidence else 0.0
    ans_lower = generated.lower()
    hits = sum(1 for tok in ref_tokens if tok in ans_lower)
    return round(min(1.0, hits / len(ref_tokens)), 4)


@router.post("/datasets", response_model=DatasetResponse, status_code=201, summary="Create evaluation dataset")
async def create_dataset(
    body: CreateDatasetRequest,
    current_user: User = Depends(require_knowledge_manager()),
    db: AsyncSession = Depends(get_db),
):
    """Create a persistent evaluation dataset with questions."""
    ds = EvaluationDataset(
        id=str(uuid.uuid4()),
        name=body.name.strip(),
        description=body.description,
        question_count=len(body.questions),
    )
    db.add(ds)
    await db.flush()

    for q in body.questions:
        db.add(
            EvaluationQuestion(
                id=str(uuid.uuid4()),
                dataset_id=ds.id,
                question=q.question.strip(),
                reference_answer=q.reference_answer,
                expected_document_ids=[q.expected_source] if q.expected_source else [],
                question_type=q.category or "answerable",
            )
        )

    await db.commit()
    await db.refresh(ds)
    return DatasetResponse(
        id=ds.id,
        name=ds.name,
        description=ds.description,
        question_count=ds.question_count,
        created_at=ds.created_at,
    )


@router.post("/run", response_model=RunResponse, summary="Trigger real RAG evaluation run")
@limiter.limit("10/minute")
async def run_evaluation(
    request: Request,
    body: RunEvaluationRequest,
    background_tasks: BackgroundTasks,
    sync: bool = Query(default=False, description="Await evaluation completion before returning"),
    current_user: User = Depends(require_knowledge_manager()),
    db: AsyncSession = Depends(get_db),
):
    """Trigger a real evaluation run on a dataset using the active RAG/LLM pipeline."""
    result = await db.execute(
        select(EvaluationDataset).where(EvaluationDataset.id == body.dataset_id)
    )
    dataset = result.scalar_one_or_none()
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")

    llm = llm_service()
    run = EvaluationRun(
        id=str(uuid.uuid4()),
        dataset_id=dataset.id,
        status=EvaluationRunStatus.PENDING,
        total_questions=dataset.question_count,
        prompt_version=settings.PROMPT_VERSION,
        model_used=llm.model_name,
    )
    db.add(run)
    db.add(
        AuditEvent(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            event_type="evaluation_run_started",
            resource_type="evaluation_run",
            resource_id=run.id,
            details={"dataset_id": dataset.id, "dataset_name": dataset.name, "model": llm.model_name},
            ip_address=get_client_ip(request),
        )
    )
    await db.commit()
    await db.refresh(run)

    if sync:
        await _execute_evaluation_run(run.id, dataset.id, existing_db=db)
        await db.refresh(run)
    else:
        background_tasks.add_task(_execute_evaluation_run, run.id, dataset.id)

    return _to_run_response(run)


async def _execute_evaluation_run(
    run_id: str,
    dataset_id: str,
    existing_db: Optional[AsyncSession] = None,
) -> None:
    """Execute evaluation questions against the real RAG pipeline and compute real metrics."""
    if existing_db is not None:
        await _run_eval_with_session(run_id, dataset_id, existing_db)
        return

    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        await _run_eval_with_session(run_id, dataset_id, db)


async def _run_eval_with_session(run_id: str, dataset_id: str, db: AsyncSession) -> None:
    result = await db.execute(select(EvaluationRun).where(EvaluationRun.id == run_id))
    run = result.scalar_one_or_none()
    if not run:
        return

    run.status = EvaluationRunStatus.RUNNING
    await db.commit()

    q_result = await db.execute(
        select(EvaluationQuestion).where(EvaluationQuestion.dataset_id == dataset_id)
    )
    questions = q_result.scalars().all()
    run.total_questions = len(questions)

    results: List[EvaluationResult] = []
    last_model = settings.active_llm_model

    try:
        for idx, q in enumerate(questions):
            try:
                if settings.APP_ENV.lower() != "test" and idx > 0:
                    await asyncio.sleep(3.5)
                t0 = time.perf_counter()
                rag_resp = await run_rag_pipeline(
                    question=q.question,
                    db=db,
                    conversation_id=f"eval-{run_id}",
                    user_role="admin",
                )
                latency_ms = round((time.perf_counter() - t0) * 1000, 2)
                last_model = rag_resp.model_used

                # Compute retrieval precision against expected_document_ids when specified
                retrieval_precision: Optional[float] = None
                expected_docs = q.expected_document_ids or []
                q_type = (q.question_type or "").lower()
                if expected_docs:
                    norm_expected = [
                        str(d).lower().replace("_", " ").replace(".txt", "").replace(".pdf", "")
                        for d in expected_docs
                    ]
                    if rag_resp.retrieved_chunks:
                        matched = sum(
                            1
                            for ch in rag_resp.retrieved_chunks
                            if any(
                                exp in ch.document_name.lower().replace("_", " ")
                                or exp in ch.document_id.lower()
                                for exp in norm_expected
                            )
                        )
                        retrieval_precision = round(matched / len(rag_resp.retrieved_chunks), 4)
                    else:
                        retrieval_precision = 0.0
                elif q_type in ("unanswerable", "adversarial", "prompt_injection"):
                    retrieval_precision = 1.0 if not rag_resp.has_sufficient_evidence else 0.0

                correctness = _score_answer(
                    q.question_type,
                    q.reference_answer,
                    rag_resp.answer,
                    rag_resp.has_sufficient_evidence,
                )

                if rag_resp.has_sufficient_evidence:
                    citation_correct = len(rag_resp.citations) > 0
                else:
                    citation_correct = len(rag_resp.citations) == 0

                res = EvaluationResult(
                    id=str(uuid.uuid4()),
                    run_id=run_id,
                    question_id=q.id,
                    question_text=q.question,
                    generated_answer=rag_resp.answer,
                    retrieval_precision=retrieval_precision,
                    answer_correctness=correctness,
                    citation_correct=citation_correct,
                    has_sufficient_evidence=rag_resp.has_sufficient_evidence,
                    latency_ms=latency_ms,
                )
                db.add(res)
                results.append(res)
                run.completed_questions += 1
                await db.commit()
            except Exception as e:
                logger.error("Eval question failed", question_id=q.id, error=str(e))

        if results:
            ret_scores = [r.retrieval_precision for r in results if r.retrieval_precision is not None]
            corr_scores = [r.answer_correctness for r in results if r.answer_correctness is not None]
            latencies = [r.latency_ms for r in results if r.latency_ms is not None]
            sufficient = [r.has_sufficient_evidence for r in results if r.has_sufficient_evidence is not None]
            cits_ok = [r.citation_correct for r in results if r.citation_correct is not None]

            run.avg_retrieval_precision = (
                round(sum(ret_scores) / len(ret_scores), 4) if ret_scores else None
            )
            run.avg_answer_correctness = (
                round(sum(corr_scores) / len(corr_scores), 4) if corr_scores else None
            )
            run.avg_latency_ms = round(sum(latencies) / len(latencies), 2) if latencies else None
            run.insufficient_evidence_rate = (
                round(len([s for s in sufficient if not s]) / len(sufficient), 4)
                if sufficient
                else None
            )
            run.avg_citation_accuracy = (
                round(sum(1 for c in cits_ok if c) / len(cits_ok), 4)
                if cits_ok
                else None
            )
            run.prompt_version = settings.PROMPT_VERSION
            run.model_used = last_model

        run.status = EvaluationRunStatus.COMPLETED
        run.completed_at = datetime.now(timezone.utc)
        await db.commit()
        logger.info("Evaluation run completed", run_id=run_id, completed=run.completed_questions)

    except Exception as e:
        logger.error("Evaluation run failed", run_id=run_id, error=str(e))
        run.status = EvaluationRunStatus.FAILED
        run.error_message = str(e)[:500]
        await db.commit()


@router.get("/", summary="List evaluation runs")
async def list_runs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    query = select(EvaluationRun)
    count = await db.execute(select(func.count()).select_from(query.subquery()))
    total = count.scalar() or 0
    result = await db.execute(
        query.order_by(EvaluationRun.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    runs = result.scalars().all()
    return {"items": [_to_run_response(r) for r in runs], "total": total}


@router.get("/datasets", summary="List evaluation datasets")
async def list_datasets(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(EvaluationDataset).order_by(EvaluationDataset.created_at.desc()))
    datasets = result.scalars().all()
    return {
        "items": [
            DatasetResponse(
                id=d.id,
                name=d.name,
                description=d.description,
                question_count=d.question_count,
                created_at=d.created_at,
            )
            for d in datasets
        ]
    }


@router.get("/{run_id}", response_model=RunResponse, summary="Get evaluation run")
async def get_run(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(EvaluationRun).where(EvaluationRun.id == run_id))
    run = result.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="Evaluation run not found")
    return _to_run_response(run)


@router.get("/{run_id}/results", summary="Get per-question evaluation results")
async def get_run_results(
    run_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return individual question results for an evaluation run."""
    run_res = await db.execute(select(EvaluationRun).where(EvaluationRun.id == run_id))
    run = run_res.scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="Evaluation run not found")

    res = await db.execute(
        select(EvaluationResult)
        .where(EvaluationResult.run_id == run_id)
        .order_by(EvaluationResult.created_at)
    )
    rows = res.scalars().all()
    return {
        "run": _to_run_response(run),
        "items": [
            {
                "id": r.id,
                "question_id": r.question_id,
                "question_text": r.question_text,
                "generated_answer": r.generated_answer,
                "retrieval_precision": r.retrieval_precision,
                "answer_correctness": r.answer_correctness,
                "citation_correct": r.citation_correct,
                "has_sufficient_evidence": r.has_sufficient_evidence,
                "latency_ms": r.latency_ms,
                "created_at": r.created_at,
            }
            for r in rows
        ],
        "total": len(rows),
    }

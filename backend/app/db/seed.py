"""
Idempotent database seeder for EKIA:
1. Seeds standard accounts (passwords configurable via environment variables; no undocumented admin@company.com).
2. Seeds and indexes synthetic enterprise demonstration documents into PostgreSQL (raw_text + pgvector chunks).
3. Seeds the standard evaluation benchmark dataset into evaluation_datasets & evaluation_questions.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import uuid

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_password
from app.models.document import Document, DocumentAccessLevel, DocumentChunk, DocumentStatus
from app.models.evaluation import EvaluationDataset, EvaluationQuestion
from app.models.user import User, UserRole
from app.services.embedding import embedding_service
from app.services.ingestion import chunk_pages, normalize_text

logger = structlog.get_logger(__name__)

DEMO_DOCS_META = {
    "Employee_Handbook.txt": {
        "title": "Synthetic Employee Handbook v3.2 (Sample Demo)",
        "category": "HR & People",
        "access_level": DocumentAccessLevel.PUBLIC.value,
        "description": "Synthetic sample employee handbook covering working hours, PTO, sick leave, resignation notice, and code of conduct.",
    },
    "Travel_Reimbursement_Policy.txt": {
        "title": "Synthetic Travel & Reimbursement Policy (ACME-FIN-003)",
        "category": "Finance & Travel",
        "access_level": DocumentAccessLevel.PUBLIC.value,
        "description": "Synthetic sample corporate travel policy covering domestic/international approval, flights, hotel caps, meal per diem, and expense deadlines.",
    },
    "IT_Security_Policy.txt": {
        "title": "Synthetic IT Security & Acceptable Use Policy (ACME-IT-001)",
        "category": "IT & Security",
        "access_level": DocumentAccessLevel.PUBLIC.value,
        "description": "Synthetic sample IT security policy covering password rules, MFA, BYOD, data classification, phishing reporting, and software licensing.",
    },
    "Remote_Work_and_Operations_SOP.txt": {
        "title": "Synthetic Remote Work & Workplace Operations SOP (ACME-OPS-004)",
        "category": "Operations & Safety",
        "access_level": DocumentAccessLevel.PUBLIC.value,
        "description": "Synthetic sample SOP covering remote work eligibility, onboarding training, performance reviews, parental leave, overtime, and workplace safety reporting.",
    },
    "Executive_Compliance_Brief.txt": {
        "title": "Synthetic Internal Audit & Compliance Controls (Restricted Sample)",
        "category": "Governance & Compliance",
        "access_level": DocumentAccessLevel.CONFIDENTIAL.value,
        "description": "Synthetic confidential document used to verify document-level access control isolation (accessible to Knowledge Managers and Admins only).",
    },
}


async def seed_demo_accounts(session: AsyncSession) -> None:
    """Seed initial accounts idempotently using configured passwords."""
    accounts = [
        {
            "email": "admin@ekia.local",
            "full_name": "System Administrator",
            "password": settings.DEMO_ADMIN_PASSWORD,
            "role": UserRole.ADMIN,
        },
        {
            "email": "km@ekia.local",
            "full_name": "Knowledge Manager",
            "password": settings.DEMO_KM_PASSWORD,
            "role": UserRole.KNOWLEDGE_MANAGER,
        },
        {
            "email": "employee@ekia.local",
            "full_name": "Standard Employee",
            "password": settings.DEMO_EMPLOYEE_PASSWORD,
            "role": UserRole.EMPLOYEE,
        },
    ]

    for item in accounts:
        res = await session.execute(select(User).where(User.email == item["email"]))
        user = res.scalar_one_or_none()
        if not user:
            user = User(
                id=str(uuid.uuid4()),
                email=item["email"],
                full_name=item["full_name"],
                hashed_password=hash_password(item["password"]),
                role=item["role"],
                is_active=True,
            )
            session.add(user)
            logger.info("Seeded account", email=item["email"], role=item["role"].value)
        elif user.role != item["role"]:
            user.role = item["role"]
            logger.info("Synchronized account role", email=item["email"], role=item["role"].value)

    # Repair legacy admin@company.com role ONLY if pre-existing (never create undocumented accounts)
    legacy_res = await session.execute(select(User).where(User.email == "admin@company.com"))
    legacy_admin = legacy_res.scalar_one_or_none()
    if legacy_admin and legacy_admin.role != UserRole.ADMIN:
        legacy_admin.role = UserRole.ADMIN
        logger.info("Repaired legacy admin@company.com role to admin")

    await session.commit()


async def seed_demo_documents(session: AsyncSession) -> None:
    """
    Idempotently seed synthetic demo policy documents into PostgreSQL with full
    raw_text persistence and genuine vector embeddings.
    """
    demo_dir = Path(__file__).resolve().parent.parent.parent / "demo_documents"
    if not demo_dir.exists():
        logger.warning("Demo documents directory not found", path=str(demo_dir))
        return

    admin_res = await session.execute(select(User).where(User.email == "admin@ekia.local"))
    admin_user = admin_res.scalar_one_or_none()
    owner_id = admin_user.id if admin_user else None

    embedder = embedding_service()
    target_model = embedder.model_name

    for doc_path in sorted(demo_dir.glob("*.txt")):
        raw_bytes = doc_path.read_bytes()
        text = normalize_text(raw_bytes.decode("utf-8", errors="replace"))
        content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        meta = DEMO_DOCS_META.get(doc_path.name, {
            "title": f"Synthetic {doc_path.stem.replace('_', ' ')} (Sample Demo)",
            "category": "General",
            "access_level": DocumentAccessLevel.PUBLIC.value,
            "description": "Synthetic sample enterprise policy document.",
        })

        existing_res = await session.execute(
            select(Document).where(
                Document.original_filename == doc_path.name,
                Document.status != DocumentStatus.DELETED,
            )
        )
        existing = existing_res.scalar_one_or_none()
        if existing and existing.status == DocumentStatus.INDEXED and existing.embedding_model == target_model and (existing.chunk_count or 0) > 0:
            continue

        chunks_data = chunk_pages([(1, text)])
        if not chunks_data:
            continue

        try:
            embeddings = await embedder.embed_batch([c["content"] for c in chunks_data])
        except Exception as e:
            logger.error("Failed to embed demo document during seed", filename=doc_path.name, error=str(e))
            continue

        if existing:
            from sqlalchemy import delete
            await session.execute(delete(DocumentChunk).where(DocumentChunk.document_id == existing.id))
            doc = existing
            doc.raw_text = text
            doc.content_hash = content_hash
            doc.title = meta["title"]
            doc.category = meta["category"]
            doc.access_level = meta["access_level"]
            doc.description = meta["description"]
            doc.is_demo = True
        else:
            doc = Document(
                id=str(uuid.uuid4()),
                filename=doc_path.name,
                original_filename=doc_path.name,
                file_type="txt",
                file_size_bytes=len(raw_bytes),
                title=meta["title"],
                description=meta["description"],
                category=meta["category"],
                access_level=meta["access_level"],
                is_demo=True,
                content_hash=content_hash,
                raw_text=text,
                status=DocumentStatus.PROCESSING,
                page_count=1,
                uploaded_by=owner_id,
            )
            session.add(doc)
            await session.flush()

        chunk_objs = [
            DocumentChunk(
                id=str(uuid.uuid4()),
                document_id=doc.id,
                chunk_index=c["chunk_index"],
                content=c["content"],
                page_number=c.get("page_number", 1),
                section_title=c.get("section_title"),
                token_count=c.get("token_count"),
                embedding_model=target_model,
                embedding=emb,
            )
            for c, emb in zip(chunks_data, embeddings)
        ]
        session.add_all(chunk_objs)

        doc.status = DocumentStatus.INDEXED
        doc.chunk_count = len(chunk_objs)
        doc.embedding_model = target_model
        doc.indexed_at = datetime.now(timezone.utc)
        doc.error_message = None
        logger.info("Seeded and indexed synthetic demo document", filename=doc_path.name, chunks=len(chunk_objs))

    await session.commit()


async def seed_demo_evaluation_dataset(session: AsyncSession) -> None:
    """Idempotently seed the standard RAG evaluation dataset into PostgreSQL for the Evaluation UI."""
    dataset_file = Path(__file__).resolve().parent.parent.parent.parent / "evals" / "datasets" / "evaluation_dataset_v2_heldout.json"
    if not dataset_file.exists():
        dataset_file = Path(__file__).resolve().parent.parent.parent.parent / "evals" / "datasets" / "evaluation_dataset_v1.json"
    if not dataset_file.exists():
        return

    data = json.loads(dataset_file.read_text(encoding="utf-8"))
    ds_name = data.get("name", "EKIA Standard Benchmark")

    existing_res = await session.execute(select(EvaluationDataset).where(EvaluationDataset.name == ds_name))
    if existing_res.scalar_one_or_none():
        return

    questions = data.get("questions", [])
    dataset = EvaluationDataset(
        id=str(uuid.uuid4()),
        name=ds_name,
        description=data.get("description", "Standardized RAG quality benchmark dataset"),
        question_count=len(questions),
    )
    session.add(dataset)
    await session.flush()

    for item in questions:
        q = EvaluationQuestion(
            id=str(uuid.uuid4()),
            dataset_id=dataset.id,
            question=item.get("question", ""),
            reference_answer=item.get("reference_answer"),
            expected_document_ids=item.get("expected_documents", []),
            question_type=item.get("question_type", "answerable"),
        )
        session.add(q)

    await session.commit()
    logger.info("Seeded evaluation dataset", name=ds_name, count=len(questions))


async def seed_database() -> None:
    """Idempotently seed accounts, synthetic demo documents, and evaluation dataset."""
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        await seed_demo_accounts(session)
        await seed_demo_documents(session)
        await seed_demo_evaluation_dataset(session)


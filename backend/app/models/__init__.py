"""
Register all SQLAlchemy ORM models so Base.metadata and Alembic autogenerate
discover every table reliably.
"""
from app.models.user import User, UserRole
from app.models.document import Document, DocumentChunk, DocumentStatus, DocumentAccessLevel
from app.models.conversation import (
    Conversation,
    Message,
    MessageRole,
    Citation,
    ToolExecution,
    ToolStatus,
    UserFeedback,
    AuditEvent,
    LLMUsageLog,
    AgentApproval,
    ApprovalStatus,
)
from app.models.evaluation import (
    EvaluationDataset,
    EvaluationQuestion,
    EvaluationRun,
    EvaluationResult,
    EvaluationRunStatus,
)

__all__ = [
    "User",
    "UserRole",
    "Document",
    "DocumentChunk",
    "DocumentStatus",
    "DocumentAccessLevel",
    "Conversation",
    "Message",
    "MessageRole",
    "Citation",
    "ToolExecution",
    "ToolStatus",
    "UserFeedback",
    "AuditEvent",
    "LLMUsageLog",
    "AgentApproval",
    "ApprovalStatus",
    "EvaluationDataset",
    "EvaluationQuestion",
    "EvaluationRun",
    "EvaluationResult",
    "EvaluationRunStatus",
]

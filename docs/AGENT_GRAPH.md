# EKIA LangGraph Agentic Architecture

EKIA orchestrates chat queries and multi-step enterprise workflows using a compiled typed LangGraph `StateGraph` (`backend/app/agents/graph.py`) wired directly into `/api/chat` and `/api/agents/run`.

## StateGraph Topology

```mermaid
stateDiagram-v2
    [*] --> router
    router --> retrieve : knowledge_qa
    router --> tool_node : policy_lookup / policy_compare / support_action / llm_tool
    router --> fallback : adversarial_blocked (prompt injection)

    retrieve --> generate : has_sufficient_evidence = true
    retrieve --> fallback : 0 authorized passages

    tool_node --> generate : read-only tool succeeded
    tool_node --> [*] : rbac_blocked OR pending_approval (HITL queued)
    tool_node --> fallback : tool error

    generate --> guardrail : validated citations + draft
    guardrail --> [*] : safe & grounded (completed)
    guardrail --> fallback : secret leak OR empty output

    fallback --> [*] : safe refusal (zero fabricated sources)
```

## Node Responsibilities

1. **`router`**: Runs prompt-injection and policy-override detection first. Classifies explicit workflow modes (`rag_qa`, `policy_compare`, `support_action`, `tool_exec`), deterministic tool cues (e.g., policy codes like `ACME-FIN-003`), or invokes native Groq function-calling when action verbs are present.
2. **`retrieve`**: Loads bounded multi-turn conversation history (`CONVERSATION_MEMORY_TURNS=4`), contextualizes pronoun follow-up queries, and runs permission-aware Hybrid RRF search (`pgvector` HNSW + PostgreSQL GIN FTS) scoped strictly to the caller's role clearance.
3. **`tool_node`**:
   - Verifies tool membership in `TOOL_REGISTRY` (allowlist).
   - Enforces per-tool RBAC via `TOOL_ALLOWED_ROLES` (public `demo` users are strictly blocked from write tools).
   - Enforces **Human-in-the-Loop (HITL) approval gating** for tools in `TOOL_REQUIRES_APPROVAL` (`create_support_request`): persists an `AgentApproval` row in `PENDING` state and halts cleanly until a human approves via `POST /api/agents/approvals/{id}/approve` or rejects via `/reject`.
   - Validates all tool arguments via strict Pydantic schemas and logs every execution into `tool_executions`.
4. **`generate`**: Synthesizes a grounded answer via Groq (`openai/gpt-oss-120b` with automatic `qwen/qwen3.8-27b` fallback on 429), normalizes typography & brackets, validates `[Source N]` citations, strips any out-of-range references, and tracks real token usage (`prompt_tokens`, `completion_tokens`, `total_tokens`).
5. **`guardrail`**: Checks the draft for empty output or accidental secret/token patterns (`gsk_...`, `AIza...`, private key blocks) and enforces refusal/citation consistency.
6. **`fallback`**: Returns the standardized insufficient-evidence refusal message with zero citations.

## Execution Controls & Observability

- **Recursion Limit**: Enforced via `config={"recursion_limit": max(8, settings.MAX_AGENT_STEPS * 2)}`.
- **Granular Node Trace**: Every node appends `{node, decision/status, duration_ms, ...}` to `state["trace"]`, returned directly in `/api/chat` and `/api/agents/run` and rendered visually in the EKIA UI.
- **Persistent Audit Trail**: Every workflow run, tool execution, RBAC denial, and HITL decision writes an `AuditEvent` record in PostgreSQL.

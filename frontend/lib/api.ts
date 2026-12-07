/**
 * EKIA Typed API Client.
 * Connects exclusively to real FastAPI backend endpoints with zero mock fallbacks.
 * Supports Render free-tier cold-start handling, SSE streaming, LangGraph workflows,
 * HITL approvals, hybrid retrieval, evaluations, and RBAC administration.
 */

const API_BASE = (process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000').replace(/\/+$/, '');

export class APIError extends Error {
  constructor(public status: number, message: string) {
    super(message);
    this.name = 'APIError';
  }
}

async function request<T>(
  path: string,
  options: RequestInit & { token?: string; timeoutMs?: number } = {}
): Promise<T> {
  const { token, timeoutMs = 45000, ...fetchOptions } = options;
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(fetchOptions.headers as Record<string, string>),
  };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...fetchOptions,
      headers,
      signal: controller.signal,
    });
  } catch (err: unknown) {
    clearTimeout(timer);
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new APIError(504, 'Request timed out. The backend service may be waking from standby — please retry.');
    }
    throw new APIError(0, 'Unable to reach the EKIA backend API. Please check connectivity and try again.');
  } finally {
    clearTimeout(timer);
  }

  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const err = await response.json();
      if (typeof err.detail === 'string') {
        detail = err.detail;
      } else if (Array.isArray(err.detail) && err.detail.length > 0) {
        detail = err.detail.map((d: { msg?: string }) => d.msg || JSON.stringify(d)).join('; ');
      }
    } catch {
      if (response.status === 502 || response.status === 503) {
        detail = 'Backend service is waking up from standby. Please retry in a few seconds.';
      }
    }
    throw new APIError(response.status, detail);
  }

  if (response.status === 204) return undefined as T;
  return response.json();
}

export const api = {
  health: {
    check: () => request<{ status: string; service: string; version: string }>('/health', { timeoutMs: 65000 }),
    ready: () => request<{ status: string; database: string }>('/ready', { timeoutMs: 65000 }),
  },

  system: {
    status: () => request<SystemStatus>('/api/system/status', { timeoutMs: 65000 }),
  },

  auth: {
    login: (email: string, password: string) =>
      request<AuthTokenResponse>('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email, password }),
        timeoutMs: 65000,
      }),
    register: (email: string, full_name: string, password: string) =>
      request<AuthTokenResponse>('/api/auth/register', {
        method: 'POST',
        body: JSON.stringify({ email, full_name, password }),
        timeoutMs: 65000,
      }),
    demoSession: () =>
      request<AuthTokenResponse>('/api/auth/demo-session', {
        method: 'POST',
        timeoutMs: 65000,
      }),
    refresh: (refresh_token: string) =>
      request<AuthTokenResponse>('/api/auth/refresh', {
        method: 'POST',
        body: JSON.stringify({ refresh_token }),
      }),
    me: (token: string) =>
      request<{ id: string; email: string; full_name: string; role: string; is_active: boolean }>(
        '/api/auth/me',
        { token }
      ),
    logout: (token: string) =>
      request<{ message: string }>('/api/auth/logout', { method: 'POST', token }),
  },

  documents: {
    list: (
      token: string,
      params?: { page?: number; page_size?: number; status?: string; search?: string; category?: string }
    ) => {
      const sp = new URLSearchParams();
      if (params?.page) sp.set('page', String(params.page));
      if (params?.page_size) sp.set('page_size', String(params.page_size));
      if (params?.status) sp.set('status', params.status);
      if (params?.search) sp.set('search', params.search);
      if (params?.category) sp.set('category', params.category);
      const qs = sp.toString();
      return request<{
        items: DocumentItem[];
        total: number;
        page: number;
        page_size: number;
      }>(`/api/documents/${qs ? `?${qs}` : ''}`, { token });
    },
    get: (token: string, id: string) =>
      request<DocumentItem>(`/api/documents/${id}`, { token }),
    chunks: (token: string, id: string, limit = 50, offset = 0) =>
      request<DocumentChunksResponse>(
        `/api/documents/${id}/chunks?limit=${limit}&offset=${offset}`,
        { token }
      ),
    upload: async (
      token: string,
      file: File,
      meta?: { title?: string; description?: string; category?: string; access_level?: string }
    ): Promise<DocumentItem> => {
      const formData = new FormData();
      formData.append('file', file);
      if (meta?.title) formData.append('title', meta.title);
      if (meta?.description) formData.append('description', meta.description);
      if (meta?.category) formData.append('category', meta.category);
      if (meta?.access_level) formData.append('access_level', meta.access_level);

      const response = await fetch(`${API_BASE}/api/documents/upload`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
        body: formData,
      });
      if (!response.ok) {
        const err = await response.json().catch(() => ({}));
        throw new APIError(response.status, err.detail || `Upload failed: HTTP ${response.status}`);
      }
      return response.json();
    },
    reindex: (token: string, id: string) =>
      request<{ message: string; document_id: string }>(`/api/documents/${id}/reindex`, {
        method: 'POST',
        token,
      }),
    delete: (token: string, id: string) =>
      request<void>(`/api/documents/${id}`, { method: 'DELETE', token }),
  },

  chat: {
    send: (
      token: string,
      payload: {
        question: string;
        conversation_id?: string;
        top_k?: number;
        similarity_threshold?: number;
        workflow_mode?: string;
        use_agent?: boolean;
        category?: string;
      }
    ) =>
      request<ChatResponse>('/api/chat', {
        method: 'POST',
        token,
        timeoutMs: 60000,
        body: JSON.stringify(payload),
      }),

    stream: async (
      token: string,
      payload: {
        question: string;
        conversation_id?: string;
        top_k?: number;
        similarity_threshold?: number;
        category?: string;
      },
      onEvent: (evt: ChatStreamEvent) => void
    ): Promise<void> => {
      const response = await fetch(`${API_BASE}/api/chat/stream`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ ...payload, stream: true }),
      });

      if (!response.ok) {
        const err = await response.json().catch(() => ({}));
        throw new APIError(response.status, err.detail || `Stream failed: HTTP ${response.status}`);
      }

      const reader = response.body?.getReader();
      if (!reader) throw new APIError(500, 'Streaming body unavailable');

      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const parts = buffer.split('\n\n');
        buffer = parts.pop() || '';
        for (const chunk of parts) {
          const line = chunk.trim();
          if (!line.startsWith('data:')) continue;
          const jsonStr = line.slice(5).trim();
          if (!jsonStr) continue;
          try {
            const parsed = JSON.parse(jsonStr) as ChatStreamEvent;
            onEvent(parsed);
          } catch {
            // ignore malformed keepalive frame
          }
        }
      }
    },

    conversations: (token: string, page = 1, pageSize = 25) =>
      request<{ items: ConversationItem[]; total: number }>(
        `/api/conversations?page=${page}&page_size=${pageSize}`,
        { token }
      ),
    getConversation: (token: string, id: string) =>
      request<ConversationDetail>(`/api/conversations/${id}`, { token }),
    deleteConversation: (token: string, id: string) =>
      request<void>(`/api/conversations/${id}`, { method: 'DELETE', token }),
    feedback: (token: string, message_id: string, rating: number, comment?: string) =>
      request<{ message: string; feedback_id: string; rating: number }>('/api/feedback', {
        method: 'POST',
        token,
        body: JSON.stringify({ message_id, rating, comment }),
      }),
  },

  retrieval: {
    search: (
      token: string,
      params: {
        query: string;
        top_k?: number;
        similarity_threshold?: number;
        category?: string;
        hybrid?: boolean;
      }
    ) =>
      request<RetrievalResponse>('/api/retrieval/search', {
        method: 'POST',
        token,
        body: JSON.stringify(params),
      }),
  },

  tools: {
    available: (token: string) =>
      request<{ tools: ToolInfo[]; current_user_role: string }>('/api/tools/available', { token }),
    execute: (token: string, tool_name: string, arguments_: Record<string, unknown>) =>
      request<ToolExecutionResult>('/api/tools/execute', {
        method: 'POST',
        token,
        body: JSON.stringify({ tool_name, arguments: arguments_ }),
      }),
  },

  agents: {
    workflows: (token: string) =>
      request<AgentWorkflowsCatalog>('/api/agents/workflows', { token }),
    run: (
      token: string,
      payload: {
        question: string;
        workflow_mode?: string;
        tool_name?: string;
        tool_arguments?: Record<string, unknown>;
        top_k?: number;
        similarity_threshold?: number;
        category?: string;
      }
    ) =>
      request<AgentRunResponse>('/api/agents/run', {
        method: 'POST',
        token,
        timeoutMs: 60000,
        body: JSON.stringify(payload),
      }),
    approvals: (token: string, status?: string) =>
      request<{ items: AgentApprovalItem[]; total: number }>(
        `/api/agents/approvals${status ? `?status=${encodeURIComponent(status)}` : ''}`,
        { token }
      ),
    approve: (token: string, id: string, comment?: string) =>
      request<AgentApprovalDecisionResponse>(`/api/agents/approvals/${id}/approve`, {
        method: 'POST',
        token,
        body: JSON.stringify({ comment }),
      }),
    reject: (token: string, id: string, comment?: string) =>
      request<AgentApprovalDecisionResponse>(`/api/agents/approvals/${id}/reject`, {
        method: 'POST',
        token,
        body: JSON.stringify({ comment }),
      }),
    history: (token: string, limit = 30) =>
      request<{ items: ToolExecutionHistoryItem[]; total: number }>(
        `/api/agents/history?limit=${limit}`,
        { token }
      ),
  },

  evaluations: {
    list: (token: string) =>
      request<{ items: EvaluationRun[]; total: number }>('/api/evaluations/', { token }),
    run: (token: string, dataset_id: string) =>
      request<EvaluationRun>('/api/evaluations/run', {
        method: 'POST',
        token,
        body: JSON.stringify({ dataset_id }),
      }),
    get: (token: string, id: string) =>
      request<EvaluationRun>(`/api/evaluations/${id}`, { token }),
    results: (token: string, id: string) =>
      request<{ run: EvaluationRun; items: EvaluationQuestionResult[]; total: number }>(
        `/api/evaluations/${id}/results`,
        { token }
      ),
    datasets: (token: string) =>
      request<{ items: EvaluationDataset[] }>('/api/evaluations/datasets', { token }),
    createDataset: (
      token: string,
      payload: {
        name: string;
        description?: string;
        questions: Array<{
          question: string;
          reference_answer?: string;
          expected_source?: string;
          category?: string;
        }>;
      }
    ) =>
      request<EvaluationDataset>('/api/evaluations/datasets', {
        method: 'POST',
        token,
        body: JSON.stringify(payload),
      }),
  },

  users: {
    list: (token: string) =>
      request<{ items: UserItem[]; total: number }>('/api/users/', { token }),
    create: (token: string, data: { email: string; full_name: string; password: string; role: string }) =>
      request<UserItem>('/api/users/', { method: 'POST', token, body: JSON.stringify(data) }),
    update: (token: string, id: string, data: Partial<{ full_name: string; role: string; is_active: boolean }>) =>
      request<UserItem>(`/api/users/${id}`, { method: 'PATCH', token, body: JSON.stringify(data) }),
    delete: (token: string, id: string) =>
      request<void>(`/api/users/${id}`, { method: 'DELETE', token }),
  },

  admin: {
    metrics: (token: string) =>
      request<AdminMetricsResponse>('/api/admin/metrics', { token }),
    auditLogs: (token: string, params?: { event_type?: string; limit?: number; offset?: number }) => {
      const sp = new URLSearchParams();
      if (params?.event_type) sp.set('event_type', params.event_type);
      if (params?.limit) sp.set('limit', String(params.limit));
      if (params?.offset) sp.set('offset', String(params.offset));
      const qs = sp.toString();
      return request<{ items: AuditLogItem[]; total: number }>(
        `/api/admin/audit-logs${qs ? `?${qs}` : ''}`,
        { token }
      );
    },
  },
};

// ── Shared Types ─────────────────────────────────────────────────────────────

export interface AuthTokenResponse {
  access_token: string;
  refresh_token?: string;
  token_type: string;
  user_id: string;
  email: string;
  full_name: string;
  role: string;
  is_demo?: boolean;
}

export interface SystemStatus {
  status: string;
  version: string;
  environment: string;
  llm_provider: string;
  llm_model: string;
  llm_fallback_model?: string;
  embedding_provider: string;
  embedding_model: string;
  embedding_type?: 'dense_neural' | 'feature_hashing' | 'test_deterministic' | string;
  embedding_description?: string;
  embedding_dimension: number;
  database_backend: string;
  vector_index: string;
  hybrid_search_enabled: boolean;
  orchestrator: string;
  prompt_version: string;
  public_demo_mode: boolean;
  allow_self_registration: boolean;
  chunk_size: number;
  chunk_overlap: number;
}

export interface DocumentItem {
  id: string;
  original_filename: string;
  file_type: string;
  file_size_bytes: number;
  title?: string;
  description?: string;
  category?: string;
  access_level: string;
  is_demo?: boolean;
  embedding_model?: string;
  status: string;
  page_count?: number;
  chunk_count?: number;
  error_message?: string;
  created_at: string;
  indexed_at?: string;
}

export interface DocumentChunkItem {
  id: string;
  chunk_index: number;
  content: string;
  page_number?: number;
  section_title?: string;
  token_count?: number;
  embedding_model?: string;
}

export interface DocumentChunksResponse {
  document_id: string;
  document_name: string;
  access_level: string;
  total_chunks: number;
  chunks: DocumentChunkItem[];
}

export interface Citation {
  id: string;
  document_id?: string;
  document_name?: string;
  page_number?: number;
  section_title?: string;
  passage?: string;
  similarity_score?: number;
  rank: number;
}

export interface AgentTraceStep {
  node: string;
  intent?: string;
  decision?: string;
  tool_selected?: string | null;
  chunks_count?: number;
  has_sufficient_evidence?: boolean;
  tool_name?: string;
  status?: string;
  approval_id?: string | null;
  error?: string;
  model?: string;
  provider?: string;
  citations_count?: number;
  total_tokens?: number;
  passed?: boolean;
  refused?: boolean;
  reason?: string;
  applied?: boolean;
  duration_ms?: number;
}

export interface PendingApprovalSummary {
  approval_id: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  status: string;
}

export interface ChatMessagePayload {
  id: string;
  role: string;
  content: string;
  citations: Citation[];
  has_sufficient_evidence?: boolean;
  retrieval_latency_ms?: number;
  generation_latency_ms?: number;
  total_latency_ms?: number;
  model_used?: string;
  provider_used?: string;
  total_tokens?: number;
  intent?: string;
  status?: string;
  agent_trace?: AgentTraceStep[];
  pending_approval?: PendingApprovalSummary | null;
  created_at: string;
}

export interface ChatResponse {
  conversation_id: string;
  message: ChatMessagePayload;
}

export type ChatStreamEvent =
  | { type: 'meta'; conversation_id: string }
  | { type: 'token'; content: string }
  | { type: 'done'; conversation_id: string; message: ChatMessagePayload }
  | { type: 'error'; detail: string };

export interface ConversationItem {
  id: string;
  title?: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail extends ConversationItem {
  messages: ChatMessagePayload[];
}

export interface RetrievalResultItem {
  chunk_id: string;
  document_id: string;
  document_name: string;
  page_number?: number;
  section_title?: string;
  content: string;
  similarity_score: number;
}

export interface RetrievalResponse {
  results: RetrievalResultItem[];
  total: number;
  latency_ms: number;
  search_mode?: string;
}

export interface ToolInfo {
  name: string;
  description: string;
  allowed_roles?: string[];
  permitted_for_current_user?: boolean;
  requires_approval?: boolean;
  parameters_schema?: Record<string, unknown>;
}

export interface ToolExecutionResult {
  tool_name: string;
  status: string;
  output?: unknown;
  error?: string;
  duration_ms: number;
}

export interface AgentWorkflowsCatalog {
  orchestrator: string;
  nodes: Array<{ id: string; role: string }>;
  workflows: Array<{
    id: string;
    name: string;
    description: string;
    requires_approval: boolean;
    restricted_for_demo?: boolean;
  }>;
  current_user_role: string;
}

export interface AgentRunResponse {
  final_answer: string;
  intent: string;
  status: string;
  has_sufficient_evidence: boolean;
  citations: Citation[];
  tool_name?: string | null;
  tool_result?: Record<string, unknown> | null;
  pending_approval?: PendingApprovalSummary | null;
  trace: AgentTraceStep[];
  model_used?: string;
  provider_used?: string;
  total_tokens?: number;
  retrieval_latency_ms?: number;
  generation_latency_ms?: number;
}

export interface AgentApprovalItem {
  id: string;
  user_id: string;
  conversation_id?: string | null;
  tool_name: string;
  arguments: Record<string, unknown>;
  reason?: string;
  status: string;
  decision_by?: string | null;
  decision_comment?: string | null;
  execution_result?: Record<string, unknown> | null;
  created_at: string;
  decided_at?: string | null;
}

export interface AgentApprovalDecisionResponse {
  id: string;
  status: string;
  tool_name: string;
  execution_result?: Record<string, unknown> | null;
  decided_at: string;
}

export interface ToolExecutionHistoryItem {
  id: string;
  tool_name: string;
  status: string;
  duration_ms?: number;
  error_category?: string | null;
  input_args?: Record<string, unknown>;
  output?: Record<string, unknown>;
  created_at: string;
}

export interface EvaluationRun {
  id: string;
  dataset_id?: string;
  status: string;
  total_questions: number;
  completed_questions: number;
  avg_retrieval_precision?: number | null;
  avg_answer_correctness?: number | null;
  avg_citation_accuracy?: number | null;
  insufficient_evidence_rate?: number | null;
  avg_latency_ms?: number | null;
  prompt_version?: string | null;
  model_used?: string | null;
  error_message?: string | null;
  created_at: string;
  completed_at?: string | null;
}

export interface EvaluationDataset {
  id: string;
  name: string;
  description?: string;
  question_count: number;
  created_at: string;
}

export interface EvaluationQuestionResult {
  id: string;
  question_id?: string;
  question_text: string;
  generated_answer: string;
  retrieval_precision?: number | null;
  answer_correctness?: number | null;
  citation_correct?: boolean | null;
  has_sufficient_evidence?: boolean | null;
  latency_ms?: number | null;
  created_at: string;
}

export interface UserItem {
  id: string;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
  created_at: string;
}

export interface AdminMetricsResponse {
  documents: { total: number; indexed: number; failed: number; total_chunks: number };
  conversations: { total: number };
  users: { total: number };
  approvals: { pending: number };
  llm_usage_today: {
    requests: number;
    request_limit: number;
    tokens: number;
    token_limit: number;
    avg_latency_ms?: number | null;
  };
  latest_evaluation?: {
    id: string;
    status: string;
    avg_retrieval_precision?: number | null;
    avg_answer_correctness?: number | null;
    avg_citation_accuracy?: number | null;
    avg_latency_ms?: number | null;
    model_used?: string | null;
    completed_at?: string | null;
  } | null;
  runtime: {
    llm_provider: string;
    llm_model: string;
    embedding_provider: string;
    embedding_model: string;
    orchestrator: string;
    hybrid_search: boolean;
  };
}

export interface AuditLogItem {
  id: string;
  user_id?: string | null;
  event_type: string;
  resource_type?: string | null;
  resource_id?: string | null;
  details?: Record<string, unknown> | null;
  ip_address?: string | null;
  created_at: string;
}

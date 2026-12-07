'use client';

import { useEffect, useState } from 'react';
import Header from '@/components/Header';
import {
  AgentApprovalItem,
  AgentRunResponse,
  AgentWorkflowsCatalog,
  api,
  ToolExecutionHistoryItem,
  ToolExecutionResult,
  ToolInfo,
} from '@/lib/api';
import { useAuthStore } from '@/lib/auth-store';
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  GitBranch,
  History,
  Play,
  Shield,
  ShieldCheck,
  Terminal,
  Wrench,
  XCircle,
} from 'lucide-react';

const DEFAULT_TOOL_ARGS: Record<string, Record<string, unknown>> = {
  search_knowledge_base: { query: 'remote work eligibility days per week', top_k: 3 },
  get_document_metadata: { document_id: '' },
  lookup_policy_record: { policy_id: 'ACME-FIN-003' },
  summarize_document: { document_id: '', focus: 'key rules and thresholds' },
  compare_policies: { topic: 'approval requirements for travel and remote work', top_k: 6 },
  create_support_request: {
    title: 'Request clarification on international hotel cap',
    description: 'Need finance confirmation on international hotel exception procedure.',
    confirmed: true,
  },
};

export default function AgentWorkflowsAndToolsPage() {
  const { token, isDemo } = useAuthStore();
  const [activeTab, setActiveTab] = useState<'workflows' | 'approvals' | 'tools'>('workflows');

  // Workflow Runner state
  const [catalog, setCatalog] = useState<AgentWorkflowsCatalog | null>(null);
  const [workflowMode, setWorkflowMode] = useState('auto');
  const [agentPrompt, setAgentPrompt] = useState(
    'Compare approval rules across travel reimbursement and remote work policies.'
  );
  const [agentRunning, setAgentRunning] = useState(false);
  const [agentResult, setAgentResult] = useState<AgentRunResponse | null>(null);
  const [agentError, setAgentError] = useState<string | null>(null);

  // Approvals state
  const [approvals, setApprovals] = useState<AgentApprovalItem[]>([]);
  const [approvalsLoading, setApprovalsLoading] = useState(false);
  const [approvalActionMsg, setApprovalActionMsg] = useState<string | null>(null);

  // Direct Tools state
  const [tools, setTools] = useState<ToolInfo[]>([]);
  const [selectedTool, setSelectedTool] = useState<ToolInfo | null>(null);
  const [paramInput, setParamInput] = useState('{}');
  const [toolLoading, setToolLoading] = useState(false);
  const [toolResult, setToolResult] = useState<ToolExecutionResult | null>(null);
  const [toolError, setToolError] = useState<string | null>(null);
  const [history, setHistory] = useState<ToolExecutionHistoryItem[]>([]);

  const loadApprovals = async () => {
    if (!token) return;
    setApprovalsLoading(true);
    try {
      const res = await api.agents.approvals(token);
      setApprovals(res.items || []);
    } catch {
      // ignore
    } finally {
      setApprovalsLoading(false);
    }
  };

  const loadHistory = async () => {
    if (!token) return;
    try {
      const res = await api.agents.history(token, 20);
      setHistory(res.items || []);
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    if (!token) return;
    api.agents
      .workflows(token)
      .then(setCatalog)
      .catch(() => {});

    api.tools
      .available(token)
      .then((res) => {
        const list = res.tools || [];
        setTools(list);
        if (list.length > 0) {
          setSelectedTool(list[0]);
          setParamInput(JSON.stringify(DEFAULT_TOOL_ARGS[list[0].name] || {}, null, 2));
        }
      })
      .catch(() => {});

    loadApprovals();
    loadHistory();
  }, [token]);

  const handleRunAgent = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token || !agentPrompt.trim()) return;
    setAgentRunning(true);
    setAgentError(null);
    setAgentResult(null);

    try {
      const res = await api.agents.run(token, {
        question: agentPrompt.trim(),
        workflow_mode: workflowMode,
      });
      setAgentResult(res);
      loadApprovals();
      loadHistory();
    } catch (err: unknown) {
      setAgentError(err instanceof Error ? err.message : 'Agent workflow execution failed.');
    } finally {
      setAgentRunning(false);
    }
  };

  const handleDecision = async (id: string, action: 'approve' | 'reject') => {
    if (!token) return;
    setApprovalActionMsg(null);
    try {
      const res =
        action === 'approve'
          ? await api.agents.approve(token, id, 'Approved via Agent Governance Console')
          : await api.agents.reject(token, id, 'Rejected via Agent Governance Console');
      setApprovalActionMsg(`Action ${res.id.slice(0, 8)} marked as ${res.status.toUpperCase()}.`);
      await loadApprovals();
      await loadHistory();
    } catch (err: unknown) {
      setApprovalActionMsg(
        err instanceof Error ? `Error: ${err.message}` : 'Failed to process approval decision.'
      );
    }
  };

  const handleSelectTool = (tool: ToolInfo) => {
    setSelectedTool(tool);
    setParamInput(JSON.stringify(DEFAULT_TOOL_ARGS[tool.name] || {}, null, 2));
    setToolResult(null);
    setToolError(null);
  };

  const handleExecuteTool = async () => {
    if (!token || !selectedTool) return;
    setToolError(null);
    setToolResult(null);
    setToolLoading(true);

    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(paramInput);
    } catch {
      setToolError('Invalid JSON arguments.');
      setToolLoading(false);
      return;
    }

    try {
      const res = await api.tools.execute(token, selectedTool.name, parsed);
      setToolResult(res);
      loadHistory();
    } catch (err: unknown) {
      setToolError(err instanceof Error ? err.message : 'Tool execution failed.');
    } finally {
      setToolLoading(false);
    }
  };

  const pendingCount = approvals.filter((a) => a.status === 'pending').length;

  return (
    <>
      <Header
        title="LangGraph Agent Workflows & Tools"
        subtitle="Multi-node StateGraph orchestration, Human-in-the-Loop approvals, and RBAC allowlisted tools"
      />

      <main className="p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto space-y-6 flex-1">
        {/* Tabs */}
        <div className="flex flex-wrap items-center gap-2 border-b border-slate-800 pb-3">
          <button
            type="button"
            onClick={() => setActiveTab('workflows')}
            className={`px-4 py-2 rounded-xl text-xs font-semibold flex items-center gap-2 transition ${
              activeTab === 'workflows'
                ? 'bg-blue-600 text-white shadow-md shadow-blue-600/25'
                : 'bg-slate-900 text-slate-400 hover:text-white border border-slate-800'
            }`}
          >
            <GitBranch className="w-4 h-4" />
            <span>LangGraph Workflows</span>
          </button>

          <button
            type="button"
            onClick={() => setActiveTab('approvals')}
            className={`px-4 py-2 rounded-xl text-xs font-semibold flex items-center gap-2 transition ${
              activeTab === 'approvals'
                ? 'bg-blue-600 text-white shadow-md shadow-blue-600/25'
                : 'bg-slate-900 text-slate-400 hover:text-white border border-slate-800'
            }`}
          >
            <ShieldCheck className="w-4 h-4" />
            <span>HITL Approvals</span>
            {pendingCount > 0 && (
              <span className="px-1.5 py-0.5 rounded-full bg-amber-500 text-slate-950 font-bold text-[10px]">
                {pendingCount}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={() => setActiveTab('tools')}
            className={`px-4 py-2 rounded-xl text-xs font-semibold flex items-center gap-2 transition ${
              activeTab === 'tools'
                ? 'bg-blue-600 text-white shadow-md shadow-blue-600/25'
                : 'bg-slate-900 text-slate-400 hover:text-white border border-slate-800'
            }`}
          >
            <Wrench className="w-4 h-4" />
            <span>Allowlisted Tools &amp; History</span>
          </button>
        </div>

        {/* TAB 1: LANGGRAPH WORKFLOW RUNNER */}
        {activeTab === 'workflows' && (
          <div className="space-y-6">
            {catalog && (
              <div className="p-5 rounded-2xl bg-slate-900/70 border border-slate-800/80">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-3">
                  Compiled LangGraph StateGraph Topology
                </h3>
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
                  {catalog.nodes.map((node) => (
                    <div
                      key={node.id}
                      className="p-3 rounded-xl bg-slate-950/70 border border-slate-800 text-xs"
                    >
                      <div className="font-mono font-bold text-purple-400">{node.id}</div>
                      <p className="text-[11px] text-slate-400 mt-1 leading-snug">{node.role}</p>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80 space-y-4">
              <form onSubmit={handleRunAgent} className="space-y-4">
                <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                  <div>
                    <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                      Workflow Mode
                    </label>
                    <select
                      value={workflowMode}
                      onChange={(e) => setWorkflowMode(e.target.value)}
                      className="w-full px-3 py-2.5 rounded-xl bg-slate-950/70 border border-slate-700/80 text-white text-xs focus:outline-none focus:ring-2 focus:ring-blue-500"
                    >
                      <option value="auto">Auto Router</option>
                      <option value="rag_qa">Grounded Knowledge Q&amp;A</option>
                      <option value="policy_compare">Cross-Policy Comparison</option>
                      <option value="support_action">Support Request (HITL Approval)</option>
                    </select>
                  </div>

                  <div className="md:col-span-3">
                    <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                      Workflow Prompt / Task
                    </label>
                    <div className="flex gap-3">
                      <input
                        type="text"
                        value={agentPrompt}
                        onChange={(e) => setAgentPrompt(e.target.value)}
                        placeholder="Describe the knowledge task, policy lookup, comparison, or support ticket..."
                        className="flex-1 px-4 py-2.5 rounded-xl bg-slate-950/70 border border-slate-700/80 text-white placeholder-slate-500 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                      />
                      <button
                        type="submit"
                        disabled={agentRunning || !agentPrompt.trim()}
                        className="px-5 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold flex items-center gap-2 shadow-lg shadow-blue-600/25 disabled:opacity-50"
                      >
                        {agentRunning ? (
                          <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                        ) : (
                          <>
                            <Play className="w-3.5 h-3.5 fill-current" />
                            <span>Run Graph</span>
                          </>
                        )}
                      </button>
                    </div>
                  </div>
                </div>
              </form>

              {agentError && (
                <div className="p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/20 text-xs text-rose-300 flex items-center gap-2">
                  <AlertCircle className="w-4 h-4 text-rose-400" />
                  <span>{agentError}</span>
                </div>
              )}

              {agentResult && (
                <div className="pt-4 border-t border-slate-800 space-y-5">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="px-2.5 py-1 rounded-full bg-purple-500/15 text-purple-300 border border-purple-500/30 font-semibold">
                        Intent: {agentResult.intent}
                      </span>
                      <span className="px-2.5 py-1 rounded-full bg-slate-800 text-slate-200 font-semibold">
                        Status: {agentResult.status}
                      </span>
                      {agentResult.model_used && (
                        <span className="font-mono text-slate-400">
                          {agentResult.provider_used} / {agentResult.model_used}
                        </span>
                      )}
                    </div>
                    <span className="text-slate-400 font-mono">
                      Retrieval: {agentResult.retrieval_latency_ms ?? 0}ms · Generation:{' '}
                      {agentResult.generation_latency_ms ?? 0}ms · Tokens:{' '}
                      {agentResult.total_tokens ?? 0}
                    </span>
                  </div>

                  {/* Step-by-step Node Trace */}
                  <div className="space-y-2">
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                      Execution Trace ({agentResult.trace.length} Nodes)
                    </h4>
                    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
                      {agentResult.trace.map((step, i) => (
                        <div
                          key={i}
                          className="p-3 rounded-xl bg-slate-950/80 border border-slate-800 text-xs space-y-1 font-mono"
                        >
                          <div className="flex items-center justify-between">
                            <span className="text-purple-400 font-bold">
                              {i + 1}. {step.node}
                            </span>
                            <span className="text-[10px] text-slate-500">
                              {step.duration_ms ?? 0} ms
                            </span>
                          </div>
                          {step.decision && (
                            <div className="text-slate-400 text-[11px]">
                              route → {step.decision}
                            </div>
                          )}
                          {step.chunks_count != null && (
                            <div className="text-blue-400 text-[11px]">
                              chunks: {step.chunks_count}
                            </div>
                          )}
                          {step.tool_name && (
                            <div className="text-emerald-400 text-[11px]">
                              tool: {step.tool_name} ({step.status})
                            </div>
                          )}
                          {step.reason && (
                            <div className="text-slate-300 text-[11px] font-sans">
                              {step.reason}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Output Answer */}
                  <div className="p-4 rounded-xl bg-slate-950/70 border border-slate-800 space-y-2">
                    <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                      Final Grounded Output
                    </div>
                    <div className="text-sm text-slate-100 whitespace-pre-wrap leading-relaxed">
                      {agentResult.final_answer}
                    </div>
                  </div>

                  {agentResult.pending_approval && (
                    <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 flex items-center justify-between gap-3 text-xs text-amber-200">
                      <span>
                        Pending HITL Approval ID:{' '}
                        <code className="font-mono">{agentResult.pending_approval.approval_id}</code>
                      </span>
                      <button
                        type="button"
                        onClick={() => setActiveTab('approvals')}
                        className="px-3 py-1.5 rounded-lg bg-amber-500 text-slate-950 font-bold"
                      >
                        Go to Approvals Queue
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        )}

        {/* TAB 2: HITL APPROVALS QUEUE */}
        {activeTab === 'approvals' && (
          <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80 space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-base font-semibold text-white">
                  Human-in-the-Loop (HITL) Approval Queue
                </h3>
                <p className="text-xs text-slate-400">
                  State-changing agent actions pause here until explicitly approved or rejected.
                </p>
              </div>
              <button
                type="button"
                onClick={loadApprovals}
                className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200"
              >
                Refresh
              </button>
            </div>

            {approvalActionMsg && (
              <div className="p-3 rounded-xl bg-blue-500/10 border border-blue-500/20 text-xs text-blue-200">
                {approvalActionMsg}
              </div>
            )}

            {approvalsLoading ? (
              <div className="py-10 text-center text-xs text-slate-400">Loading approvals...</div>
            ) : approvals.length === 0 ? (
              <div className="py-10 text-center text-sm text-slate-400 border border-dashed border-slate-800 rounded-xl">
                No HITL approval requests yet. Trigger a Support Request workflow as an Employee,
                Knowledge Manager, or Admin to see approvals here.
              </div>
            ) : (
              <div className="space-y-3">
                {approvals.map((item) => (
                  <div
                    key={item.id}
                    className="p-4 rounded-xl bg-slate-950/70 border border-slate-800 space-y-3 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-bold text-blue-400">{item.tool_name}</span>
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] uppercase font-bold ${
                            item.status === 'pending'
                              ? 'bg-amber-500/15 text-amber-300 border border-amber-500/30'
                              : item.status === 'executed'
                              ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/30'
                              : 'bg-rose-500/15 text-rose-300 border border-rose-500/30'
                          }`}
                        >
                          {item.status}
                        </span>
                      </div>
                      <span className="text-slate-500 font-mono">
                        {new Date(item.created_at).toLocaleString()}
                      </span>
                    </div>

                    <pre className="p-3 rounded-lg bg-slate-900 border border-slate-800 text-[11px] text-slate-300 overflow-x-auto">
                      {JSON.stringify(item.arguments, null, 2)}
                    </pre>

                    {item.execution_result && (
                      <div className="p-3 rounded-lg bg-emerald-500/5 border border-emerald-500/20 text-emerald-300 font-mono text-[11px]">
                        Result: {JSON.stringify(item.execution_result)}
                      </div>
                    )}

                    {item.status === 'pending' && !isDemo() && (
                      <div className="flex items-center gap-2 pt-1">
                        <button
                          type="button"
                          onClick={() => handleDecision(item.id, 'approve')}
                          className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-semibold flex items-center gap-1.5"
                        >
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          <span>Approve &amp; Execute</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDecision(item.id, 'reject')}
                          className="px-4 py-1.5 rounded-lg bg-rose-600/80 hover:bg-rose-600 text-white font-semibold flex items-center gap-1.5"
                        >
                          <XCircle className="w-3.5 h-3.5" />
                          <span>Reject</span>
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* TAB 3: DIRECT ALLOWLISTED TOOLS & EXECUTION HISTORY */}
        {activeTab === 'tools' && (
          <div className="space-y-6">
            <div className="p-4 rounded-xl bg-purple-500/10 border border-purple-500/20 text-xs text-purple-200 flex items-start gap-3">
              <Shield className="w-4 h-4 text-purple-400 flex-shrink-0 mt-0.5" />
              <span>
                Tool catalog is loaded dynamically from <code>/api/tools/available</code>. All calls
                enforce Pydantic schema validation, role-based access control, document ACLs, and
                persistent audit logging.
              </span>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
              <div className="p-5 rounded-2xl bg-slate-900/70 border border-slate-800/80 space-y-2.5">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Allowlisted Tools ({tools.length})
                </h3>
                {tools.map((t) => {
                  const isSel = selectedTool?.name === t.name;
                  return (
                    <button
                      key={t.name}
                      type="button"
                      onClick={() => handleSelectTool(t)}
                      className={`w-full text-left p-3.5 rounded-xl border transition ${
                        isSel
                          ? 'bg-blue-600/15 border-blue-500/40'
                          : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-mono font-semibold text-white">{t.name}</span>
                        {t.permitted_for_current_user === false && (
                          <span className="text-[9px] uppercase px-1.5 py-0.5 rounded bg-rose-500/15 text-rose-300 border border-rose-500/30">
                            Restricted
                          </span>
                        )}
                      </div>
                      <p className="text-[11px] text-slate-400 mt-1 leading-relaxed">
                        {t.description}
                      </p>
                    </button>
                  );
                })}
              </div>

              <div className="lg:col-span-2 p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80 flex flex-col space-y-4">
                <div className="flex items-center justify-between pb-3 border-b border-slate-800">
                  <div className="flex items-center gap-2">
                    <Terminal className="w-4 h-4 text-blue-400" />
                    <h3 className="text-sm font-semibold text-white">
                      Tool Payload:{' '}
                      <span className="font-mono text-blue-400">
                        {selectedTool?.name || 'Select a tool'}
                      </span>
                    </h3>
                  </div>
                  {selectedTool?.requires_approval && (
                    <span className="text-[10px] uppercase font-bold px-2 py-0.5 rounded bg-amber-500/15 text-amber-300 border border-amber-500/30">
                      Requires Confirmation
                    </span>
                  )}
                </div>

                {toolError && (
                  <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/20 text-xs text-rose-300">
                    {toolError}
                  </div>
                )}

                <textarea
                  rows={7}
                  value={paramInput}
                  onChange={(e) => setParamInput(e.target.value)}
                  className="w-full p-3.5 rounded-xl bg-slate-950/80 border border-slate-800 font-mono text-xs text-blue-300 focus:outline-none focus:ring-2 focus:ring-blue-500"
                />

                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={handleExecuteTool}
                    disabled={toolLoading || !selectedTool}
                    className="px-6 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold flex items-center gap-2 disabled:opacity-50"
                  >
                    {toolLoading ? (
                      <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                    ) : (
                      <>
                        <Play className="w-3.5 h-3.5 fill-current" />
                        <span>Execute Tool</span>
                      </>
                    )}
                  </button>
                </div>

                {toolResult && (
                  <div className="pt-4 border-t border-slate-800 space-y-2">
                    <div className="flex items-center justify-between text-xs">
                      <span
                        className={`font-semibold ${
                          toolResult.status === 'success' ? 'text-emerald-400' : 'text-amber-400'
                        }`}
                      >
                        Status: {toolResult.status.toUpperCase()}
                      </span>
                      <span className="text-slate-500 font-mono flex items-center gap-1">
                        <Clock className="w-3 h-3" />
                        {toolResult.duration_ms} ms
                      </span>
                    </div>
                    <pre className="p-4 rounded-xl bg-slate-950/90 border border-slate-800 font-mono text-xs text-emerald-300 overflow-x-auto">
                      {JSON.stringify(toolResult.error ? { error: toolResult.error } : toolResult.output, null, 2)}
                    </pre>
                  </div>
                )}
              </div>
            </div>

            {/* Persistent Tool Execution History */}
            <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80 space-y-3">
              <div className="flex items-center gap-2 text-sm font-semibold text-white">
                <History className="w-4 h-4 text-blue-400" />
                <span>Recent Tool Executions ({history.length})</span>
              </div>
              {history.length === 0 ? (
                <p className="text-xs text-slate-500">No tool executions recorded yet.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-950/60 text-slate-400 uppercase border-b border-slate-800">
                      <tr>
                        <th className="py-2.5 px-3">Tool</th>
                        <th className="py-2.5 px-3">Status</th>
                        <th className="py-2.5 px-3">Latency</th>
                        <th className="py-2.5 px-3">Timestamp</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/60">
                      {history.map((h) => (
                        <tr key={h.id}>
                          <td className="py-2.5 px-3 font-mono text-slate-200">{h.tool_name}</td>
                          <td className="py-2.5 px-3">
                            <span
                              className={
                                h.status === 'success' ? 'text-emerald-400' : 'text-amber-400'
                              }
                            >
                              {h.status}
                            </span>
                          </td>
                          <td className="py-2.5 px-3 font-mono text-slate-400">
                            {h.duration_ms ?? 0} ms
                          </td>
                          <td className="py-2.5 px-3 text-slate-400">
                            {new Date(h.created_at).toLocaleString()}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        )}
      </main>
    </>
  );
}

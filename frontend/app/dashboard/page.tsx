'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import Header from '@/components/Header';
import {
  AdminMetricsResponse,
  api,
  DocumentItem,
  SystemStatus,
} from '@/lib/api';
import { useAuthStore } from '@/lib/auth-store';
import {
  AlertCircle,
  ArrowUpRight,
  BarChart3,
  CheckCircle2,
  Clock,
  Database,
  FileText,
  GitBranch,
  MessageSquare,
  Search,
  Shield,
} from 'lucide-react';

export default function DashboardOverview() {
  const { user, token } = useAuthStore();
  const [metrics, setMetrics] = useState<AdminMetricsResponse | null>(null);
  const [sysStatus, setSysStatus] = useState<SystemStatus | null>(null);
  const [recentDocs, setRecentDocs] = useState<DocumentItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    let active = true;
    setLoading(true);
    setError(null);

    Promise.all([
      api.admin.metrics(token),
      api.documents.list(token, { page: 1, page_size: 6 }),
      api.system.status(),
    ])
      .then(([m, docs, sys]) => {
        if (!active) return;
        setMetrics(m);
        setRecentDocs(docs.items || []);
        setSysStatus(sys);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : 'Failed to load workspace metrics.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [token]);

  const latestEval = metrics?.latest_evaluation;
  const citationAccuracyDisplay =
    latestEval?.avg_citation_accuracy != null
      ? `${(latestEval.avg_citation_accuracy * 100).toFixed(1)}%`
      : 'No eval run yet';

  const avgLatencyDisplay =
    metrics?.llm_usage_today.avg_latency_ms != null
      ? `${Math.round(metrics.llm_usage_today.avg_latency_ms)} ms`
      : latestEval?.avg_latency_ms != null
      ? `${Math.round(latestEval.avg_latency_ms)} ms`
      : 'No traffic today';

  const kpis = [
    {
      label: 'Indexed Documents',
      value: metrics ? String(metrics.documents.indexed) : '—',
      sub: metrics
        ? `${metrics.documents.total_chunks} indexed chunks · ${metrics.documents.total} total`
        : 'Loading...',
      icon: FileText,
      color: 'text-blue-400',
      bg: 'bg-blue-500/10',
    },
    {
      label: 'Latest Citation Accuracy',
      value: citationAccuracyDisplay,
      sub: latestEval?.model_used
        ? `Model: ${latestEval.model_used}`
        : 'Run an evaluation to measure',
      icon: Shield,
      color: 'text-emerald-400',
      bg: 'bg-emerald-500/10',
    },
    {
      label: 'Avg Generation Latency',
      value: avgLatencyDisplay,
      sub: metrics
        ? `${metrics.llm_usage_today.requests} / ${metrics.llm_usage_today.request_limit} daily AI calls`
        : 'Loading...',
      icon: Clock,
      color: 'text-purple-400',
      bg: 'bg-purple-500/10',
    },
    {
      label: 'Vector Index & Embeddings',
      value: sysStatus ? `${sysStatus.embedding_dimension}-dim` : '—',
      sub: sysStatus
        ? `${sysStatus.embedding_model} · ${sysStatus.vector_index}`
        : 'Detecting...',
      icon: Database,
      color: 'text-amber-400',
      bg: 'bg-amber-500/10',
    },
  ];

  return (
    <>
      <Header
        title="Knowledge Intelligence Overview"
        subtitle={`Signed in as ${user?.full_name || 'User'} (${user?.role?.replace('_', ' ')})`}
      />

      <main className="p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto space-y-8 flex-1">
        {error && (
          <div className="p-4 rounded-xl bg-rose-500/10 border border-rose-500/20 flex items-start gap-3 text-rose-300 text-sm">
            <AlertCircle className="w-5 h-5 flex-shrink-0 mt-0.5 text-rose-400" />
            <span>{error}</span>
          </div>
        )}

        {/* Welcome Banner */}
        <div className="relative overflow-hidden rounded-2xl bg-gradient-to-r from-blue-900/30 via-indigo-900/20 to-purple-900/30 border border-blue-500/20 p-6">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
            <div>
              <div className="flex flex-wrap items-center gap-2 mb-2">
                <span className="text-xs uppercase font-bold tracking-wider px-2.5 py-0.5 rounded-full bg-blue-500/20 text-blue-300 border border-blue-500/30">
                  {sysStatus ? `${sysStatus.orchestrator.toUpperCase()} Orchestration` : 'Hybrid RAG'}
                </span>
                {sysStatus && (
                  <span className="text-xs text-slate-300 font-mono">
                    {sysStatus.llm_provider} / {sysStatus.llm_model}
                  </span>
                )}
              </div>
              <h2 className="text-xl font-bold text-white">
                Enterprise Knowledge Intelligence Assistant
              </h2>
              <p className="text-sm text-slate-300 mt-1 max-w-2xl leading-relaxed">
                Permission-aware Hybrid RAG (pgvector HNSW + PostgreSQL Full-Text Search + RRF),
                governed LangGraph workflows with Human-in-the-Loop approvals, and verifiable
                citation grounding.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <Link
                href="/dashboard/chat"
                className="px-4 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-sm font-semibold flex items-center gap-2 shadow-lg shadow-blue-600/30 transition"
              >
                <MessageSquare className="w-4 h-4" />
                <span>Launch Chat</span>
              </Link>
              <Link
                href="/dashboard/tools"
                className="px-4 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-sm font-semibold flex items-center gap-2 transition"
              >
                <GitBranch className="w-4 h-4" />
                <span>Agent Workflows</span>
              </Link>
            </div>
          </div>
        </div>

        {/* Live KPI Cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
          {kpis.map((kpi) => {
            const Icon = kpi.icon;
            return (
              <div
                key={kpi.label}
                className="p-5 rounded-2xl bg-slate-900/70 border border-slate-800/80 shadow-sm hover:border-slate-700/80 transition"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium text-slate-400">{kpi.label}</span>
                  <div className={`p-2 rounded-xl ${kpi.bg}`}>
                    <Icon className={`w-4 h-4 ${kpi.color}`} />
                  </div>
                </div>
                <div className="mt-4">
                  <span className="text-2xl font-bold text-white tracking-tight">
                    {loading ? '...' : kpi.value}
                  </span>
                </div>
                <div className="mt-1.5 text-xs text-slate-400 truncate" title={kpi.sub}>
                  {kpi.sub}
                </div>
              </div>
            );
          })}
        </div>

        {/* Workflows + Live System Telemetry */}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80">
            <h3 className="text-base font-semibold text-white mb-4">Core Workflows</h3>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <Link
                href="/dashboard/chat"
                className="p-4 rounded-xl bg-slate-950/60 border border-slate-800 hover:border-blue-500/40 hover:bg-slate-800/40 transition group"
              >
                <div className="flex items-center justify-between mb-2">
                  <div className="p-2 rounded-lg bg-blue-500/10 text-blue-400">
                    <MessageSquare className="w-5 h-5" />
                  </div>
                  <ArrowUpRight className="w-4 h-4 text-slate-500 group-hover:text-blue-400 transition" />
                </div>
                <h4 className="font-semibold text-white text-sm group-hover:text-blue-400 transition">
                  Grounded Knowledge Chat
                </h4>
                <p className="text-xs text-slate-400 mt-1">
                  Multi-turn RAG &amp; LangGraph assistant with SSE streaming, validated citations,
                  and execution traces.
                </p>
              </Link>

              <Link
                href="/dashboard/documents"
                className="p-4 rounded-xl bg-slate-950/60 border border-slate-800 hover:border-purple-500/40 hover:bg-slate-800/40 transition group"
              >
                <div className="flex items-center justify-between mb-2">
                  <div className="p-2 rounded-lg bg-purple-500/10 text-purple-400">
                    <FileText className="w-5 h-5" />
                  </div>
                  <ArrowUpRight className="w-4 h-4 text-slate-500 group-hover:text-purple-400 transition" />
                </div>
                <h4 className="font-semibold text-white text-sm group-hover:text-purple-400 transition">
                  Knowledge Base &amp; Chunks
                </h4>
                <p className="text-xs text-slate-400 mt-1">
                  Browse authorized documents, inspect real indexed chunks, and ingest PDF/DOCX/TXT/MD/CSV.
                </p>
              </Link>

              <Link
                href="/dashboard/retrieval"
                className="p-4 rounded-xl bg-slate-950/60 border border-slate-800 hover:border-emerald-500/40 hover:bg-slate-800/40 transition group"
              >
                <div className="flex items-center justify-between mb-2">
                  <div className="p-2 rounded-lg bg-emerald-500/10 text-emerald-400">
                    <Search className="w-5 h-5" />
                  </div>
                  <ArrowUpRight className="w-4 h-4 text-slate-500 group-hover:text-emerald-400 transition" />
                </div>
                <h4 className="font-semibold text-white text-sm group-hover:text-emerald-400 transition">
                  Hybrid Retrieval Lab
                </h4>
                <p className="text-xs text-slate-400 mt-1">
                  Test dense vector vs. hybrid RRF retrieval with custom Top-K, thresholds, and
                  category filters.
                </p>
              </Link>

              <Link
                href="/dashboard/evaluations"
                className="p-4 rounded-xl bg-slate-950/60 border border-slate-800 hover:border-sky-500/40 hover:bg-slate-800/40 transition group"
              >
                <div className="flex items-center justify-between mb-2">
                  <div className="p-2 rounded-lg bg-sky-500/10 text-sky-400">
                    <BarChart3 className="w-5 h-5" />
                  </div>
                  <ArrowUpRight className="w-4 h-4 text-slate-500 group-hover:text-sky-400 transition" />
                </div>
                <h4 className="font-semibold text-white text-sm group-hover:text-sky-400 transition">
                  Empirical AI Evaluation
                </h4>
                <p className="text-xs text-slate-400 mt-1">
                  Execute benchmark datasets against the live RAG pipeline and inspect real
                  per-question metrics.
                </p>
              </Link>
            </div>
          </div>

          {/* Live Governance & Telemetry */}
          <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80 flex flex-col justify-between space-y-4">
            <div>
              <h3 className="text-base font-semibold text-white mb-2">Active Guardrails</h3>
              <div className="space-y-2.5 text-xs">
                <div className="flex items-start gap-2.5 p-2.5 rounded-lg bg-slate-950/50 border border-slate-800/70">
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 flex-shrink-0 mt-0.5" />
                  <div>
                    <span className="font-semibold text-slate-200">Document-Level ACLs:</span>
                    <p className="text-slate-400 mt-0.5">
                      Retrieval and tools strictly filter documents by your role clearance.
                    </p>
                  </div>
                </div>
                <div className="flex items-start gap-2.5 p-2.5 rounded-lg bg-slate-950/50 border border-slate-800/70">
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 flex-shrink-0 mt-0.5" />
                  <div>
                    <span className="font-semibold text-slate-200">Citation Validation:</span>
                    <p className="text-slate-400 mt-0.5">
                      Out-of-range citation indices are stripped automatically; refusals return zero
                      spurious sources.
                    </p>
                  </div>
                </div>
                <div className="flex items-start gap-2.5 p-2.5 rounded-lg bg-slate-950/50 border border-slate-800/70">
                  <CheckCircle2 className="w-4 h-4 text-emerald-400 flex-shrink-0 mt-0.5" />
                  <div>
                    <span className="font-semibold text-slate-200">HITL Approvals Queue:</span>
                    <p className="text-slate-400 mt-0.5">
                      {metrics ? `${metrics.approvals.pending} pending action(s)` : 'Active'} —
                      write actions require explicit human confirmation.
                    </p>
                  </div>
                </div>
              </div>
            </div>

            {metrics && (
              <div className="pt-3 border-t border-slate-800 space-y-1.5 text-[11px] text-slate-400">
                <div className="flex justify-between">
                  <span>Daily Token Budget</span>
                  <span className="font-mono text-slate-200">
                    {metrics.llm_usage_today.tokens.toLocaleString()} /{' '}
                    {metrics.llm_usage_today.token_limit.toLocaleString()}
                  </span>
                </div>
                <div className="w-full h-1.5 rounded-full bg-slate-800 overflow-hidden">
                  <div
                    className="h-full bg-blue-500 rounded-full"
                    style={{
                      width: `${Math.min(
                        100,
                        (metrics.llm_usage_today.tokens /
                          Math.max(metrics.llm_usage_today.token_limit, 1)) *
                          100
                      )}%`,
                    }}
                  />
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Real Authorized Documents Preview */}
        <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h3 className="text-base font-semibold text-white">Authorized Knowledge Base</h3>
              <p className="text-xs text-slate-400">
                Live documents accessible to your current role ({user?.role?.replace('_', ' ')})
              </p>
            </div>
            <Link
              href="/dashboard/documents"
              className="text-xs font-semibold text-blue-400 hover:text-blue-300 flex items-center gap-1"
            >
              <span>Manage All</span>
              <ArrowUpRight className="w-3.5 h-3.5" />
            </Link>
          </div>

          {loading ? (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              {[1, 2, 3].map((i) => (
                <div
                  key={i}
                  className="h-28 rounded-xl bg-slate-950/50 border border-slate-800 animate-pulse"
                />
              ))}
            </div>
          ) : recentDocs.length === 0 ? (
            <div className="p-8 text-center rounded-xl bg-slate-950/40 border border-slate-800 text-sm text-slate-400">
              No indexed documents are currently visible for your role.
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
              {recentDocs.map((doc) => (
                <div
                  key={doc.id}
                  className="p-4 rounded-xl bg-slate-950/50 border border-slate-800 flex flex-col justify-between"
                >
                  <div className="flex items-start gap-3">
                    <div className="p-2.5 rounded-lg bg-blue-500/10 text-blue-400 flex-shrink-0">
                      <FileText className="w-4 h-4" />
                    </div>
                    <div className="min-w-0">
                      <h4 className="text-sm font-semibold text-white truncate">
                        {doc.title || doc.original_filename}
                      </h4>
                      <p className="text-xs text-slate-400 truncate mt-0.5">
                        {doc.category || doc.file_type.toUpperCase()} · {doc.access_level}
                      </p>
                    </div>
                  </div>
                  <div className="mt-3 flex items-center justify-between text-xs text-slate-400 border-t border-slate-800/80 pt-2.5">
                    <span>{doc.chunk_count ?? 0} chunks</span>
                    <span
                      className={`font-medium capitalize ${
                        doc.status === 'indexed'
                          ? 'text-emerald-400'
                          : doc.status === 'failed'
                          ? 'text-rose-400'
                          : 'text-amber-400'
                      }`}
                    >
                      {doc.status}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </main>
    </>
  );
}

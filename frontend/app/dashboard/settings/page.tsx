'use client';

import { useEffect, useState } from 'react';
import Header from '@/components/Header';
import { AdminMetricsResponse, api, SystemStatus } from '@/lib/api';
import { useAuthStore } from '@/lib/auth-store';
import { Cpu, Database, Gauge, Shield, User } from 'lucide-react';

const ROLE_CLEARANCE: Record<string, string[]> = {
  demo: ['public'],
  employee: ['public', 'internal'],
  knowledge_manager: ['public', 'internal', 'confidential'],
  admin: ['public', 'internal', 'confidential', 'restricted'],
};

export default function SettingsPage() {
  const { token, user } = useAuthStore();
  const [sysStatus, setSysStatus] = useState<SystemStatus | null>(null);
  const [metrics, setMetrics] = useState<AdminMetricsResponse | null>(null);

  useEffect(() => {
    if (!token) return;
    api.system
      .status()
      .then(setSysStatus)
      .catch(() => {});
    api.admin
      .metrics(token)
      .then(setMetrics)
      .catch(() => {});
  }, [token]);

  const clearance = ROLE_CLEARANCE[user?.role || 'demo'] || ['public'];

  return (
    <>
      <Header
        title="Settings, Runtime & Quotas"
        subtitle="Active session permissions, live AI backend configuration, and daily free-tier guardrails"
      />

      <main className="p-4 sm:p-6 lg:p-8 max-w-5xl w-full mx-auto space-y-6 flex-1">
        {/* Profile & Clearance */}
        <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80 space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <User className="w-4 h-4 text-blue-400" />
            <span>Authenticated Session</span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-xs">
            <div className="p-3.5 rounded-xl bg-slate-950/60 border border-slate-800">
              <div className="text-slate-400">Name</div>
              <div className="text-white font-semibold mt-1">{user?.full_name || '—'}</div>
            </div>
            <div className="p-3.5 rounded-xl bg-slate-950/60 border border-slate-800">
              <div className="text-slate-400">Email</div>
              <div className="text-white font-mono mt-1 truncate">{user?.email || '—'}</div>
            </div>
            <div className="p-3.5 rounded-xl bg-slate-950/60 border border-slate-800">
              <div className="text-slate-400">Role</div>
              <div className="text-blue-400 font-bold uppercase mt-1">
                {user?.role?.replace('_', ' ') || '—'}
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs pt-2">
            <Shield className="w-4 h-4 text-emerald-400" />
            <span className="text-slate-400">Document ACL Clearance:</span>
            {clearance.map((lvl) => (
              <span
                key={lvl}
                className="px-2.5 py-0.5 rounded-full bg-emerald-500/10 text-emerald-300 border border-emerald-500/20 uppercase text-[10px] font-bold"
              >
                {lvl}
              </span>
            ))}
          </div>
        </div>

        {/* Live AI & Vector Runtime */}
        <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80 space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <Cpu className="w-4 h-4 text-purple-400" />
            <span>Live Backend Architecture</span>
          </div>

          {sysStatus ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div className="p-3.5 rounded-xl bg-slate-950/60 border border-slate-800 flex justify-between">
                <span className="text-slate-400">Primary LLM Provider</span>
                <span className="font-mono text-white">{sysStatus.llm_provider}</span>
              </div>
              <div className="p-3.5 rounded-xl bg-slate-950/60 border border-slate-800 flex justify-between">
                <span className="text-slate-400">Active LLM Model</span>
                <span className="font-mono text-blue-300">{sysStatus.llm_model}</span>
              </div>
              <div className="p-3.5 rounded-xl bg-slate-950/60 border border-slate-800 flex justify-between gap-2">
                <span className="text-slate-400">Embedding Engine</span>
                <span className="font-mono text-white text-right">
                  {sysStatus.embedding_model} ({sysStatus.embedding_dimension}d)
                  <span className="block text-[10px] text-slate-400 font-sans mt-0.5">
                    {sysStatus.embedding_type === 'dense_neural'
                      ? 'Dense Neural Semantic Embeddings'
                      : sysStatus.embedding_type === 'feature_hashing'
                        ? 'Signed BLAKE2b Feature Hashing (Local Fallback)'
                        : sysStatus.embedding_type || 'Active Vector Provider'}
                  </span>
                </span>
              </div>
              <div className="p-3.5 rounded-xl bg-slate-950/60 border border-slate-800 flex justify-between">
                <span className="text-slate-400">Database &amp; Index</span>
                <span className="font-mono text-white">
                  <Database className="w-3 h-3 inline mr-1 text-purple-400" />
                  {sysStatus.database_backend} · {sysStatus.vector_index}
                </span>
              </div>
              <div className="p-3.5 rounded-xl bg-slate-950/60 border border-slate-800 flex justify-between">
                <span className="text-slate-400">Orchestrator</span>
                <span className="font-mono text-emerald-400">{sysStatus.orchestrator}</span>
              </div>
              <div className="p-3.5 rounded-xl bg-slate-950/60 border border-slate-800 flex justify-between">
                <span className="text-slate-400">Prompt Version</span>
                <span className="font-mono text-white">{sysStatus.prompt_version}</span>
              </div>
            </div>
          ) : (
            <p className="text-xs text-slate-400">Loading runtime specifications...</p>
          )}
        </div>

        {/* Daily Quotas */}
        <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80 space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <Gauge className="w-4 h-4 text-amber-400" />
            <span>Daily Free-Tier Quota Protection (UTC)</span>
          </div>

          {metrics ? (
            <div className="space-y-4 text-xs">
              <div>
                <div className="flex justify-between mb-1.5">
                  <span className="text-slate-400">Global Daily AI Requests</span>
                  <span className="font-mono text-white">
                    {metrics.llm_usage_today.requests} / {metrics.llm_usage_today.request_limit}
                  </span>
                </div>
                <div className="w-full h-2 rounded-full bg-slate-800 overflow-hidden">
                  <div
                    className="h-full bg-blue-500 rounded-full"
                    style={{
                      width: `${Math.min(
                        100,
                        (metrics.llm_usage_today.requests /
                          Math.max(metrics.llm_usage_today.request_limit, 1)) *
                          100
                      )}%`,
                    }}
                  />
                </div>
              </div>

              <div>
                <div className="flex justify-between mb-1.5">
                  <span className="text-slate-400">Global Daily Token Consumption</span>
                  <span className="font-mono text-white">
                    {metrics.llm_usage_today.tokens.toLocaleString()} /{' '}
                    {metrics.llm_usage_today.token_limit.toLocaleString()}
                  </span>
                </div>
                <div className="w-full h-2 rounded-full bg-slate-800 overflow-hidden">
                  <div
                    className="h-full bg-purple-500 rounded-full"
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
            </div>
          ) : (
            <p className="text-xs text-slate-400">Loading usage metrics...</p>
          )}
        </div>
      </main>
    </>
  );
}

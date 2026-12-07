'use client';

import { useState } from 'react';
import Header from '@/components/Header';
import { api, RetrievalResponse, RetrievalResultItem } from '@/lib/api';
import { useAuthStore } from '@/lib/auth-store';
import { AlertCircle, ArrowRight, Clock, Database, Search, Sparkles } from 'lucide-react';

export default function RetrievalLabPage() {
  const { token } = useAuthStore();
  const [query, setQuery] = useState(
    'What are the rules for meal expenses and per diem during business travel?'
  );
  const [topK, setTopK] = useState(5);
  const [threshold, setThreshold] = useState(0.3);
  const [hybrid, setHybrid] = useState(true);
  const [category, setCategory] = useState('');
  const [results, setResults] = useState<RetrievalResultItem[] | null>(null);
  const [searchMode, setSearchMode] = useState<string>('');
  const [latencyMs, setLatencyMs] = useState<number>(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim() || !token) return;

    setLoading(true);
    setError(null);

    try {
      const res: RetrievalResponse = await api.retrieval.search(token, {
        query: query.trim(),
        top_k: topK,
        similarity_threshold: threshold,
        hybrid,
        category: category.trim() || undefined,
      });
      setResults(res.results || []);
      setLatencyMs(res.latency_ms);
      setSearchMode(res.search_mode || (hybrid ? 'hybrid_rrf' : 'vector_dense'));
    } catch (err: unknown) {
      setResults(null);
      setError(err instanceof Error ? err.message : 'Search failed. Verify backend availability.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <>
      <Header
        title="Hybrid Retrieval Lab"
        subtitle="Permission-aware pgvector HNSW + PostgreSQL Full-Text Search (RRF) diagnostics"
      />

      <main className="p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto space-y-6 flex-1">
        {error && (
          <div className="p-4 rounded-xl bg-rose-500/10 border border-rose-500/20 flex items-start gap-3 text-rose-300 text-sm">
            <AlertCircle className="w-5 h-5 flex-shrink-0 mt-0.5 text-rose-400" />
            <span>{error}</span>
          </div>
        )}

        <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80">
          <form onSubmit={handleSearch} className="space-y-4">
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                Search Query
              </label>
              <div className="relative">
                <Search className="w-4 h-4 text-slate-500 absolute left-3.5 top-3.5" />
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Enter a semantic or keyword query..."
                  className="w-full pl-10 pr-4 py-3 rounded-xl bg-slate-950/70 border border-slate-700/80 text-white placeholder-slate-500 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-4 gap-4 pt-3 border-t border-slate-800/80 items-center">
              <div className="flex items-center gap-2">
                <span className="text-xs text-slate-400 font-medium">Top-K:</span>
                <div className="flex gap-1">
                  {[3, 5, 8, 10].map((k) => (
                    <button
                      key={k}
                      type="button"
                      onClick={() => setTopK(k)}
                      className={`px-2.5 py-1 rounded-lg text-xs font-semibold transition ${
                        topK === k
                          ? 'bg-blue-600 text-white'
                          : 'bg-slate-800 text-slate-400 hover:text-white'
                      }`}
                    >
                      {k}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <div className="flex justify-between text-xs text-slate-400 mb-1">
                  <span>Threshold</span>
                  <span className="font-mono text-blue-400">{threshold.toFixed(2)}</span>
                </div>
                <input
                  type="range"
                  min={0.05}
                  max={0.9}
                  step={0.05}
                  value={threshold}
                  onChange={(e) => setThreshold(Number(e.target.value))}
                  className="w-full accent-blue-500"
                />
              </div>

              <div>
                <input
                  type="text"
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                  placeholder="Filter category (optional)"
                  className="w-full px-3 py-2 rounded-xl bg-slate-950/70 border border-slate-700/80 text-white placeholder-slate-500 text-xs focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>

              <div className="flex items-center justify-between md:justify-end gap-3">
                <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={hybrid}
                    onChange={(e) => setHybrid(e.target.checked)}
                    className="rounded accent-blue-500"
                  />
                  <span>Hybrid RRF</span>
                </label>

                <button
                  type="submit"
                  disabled={loading || !query.trim()}
                  className="px-5 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold flex items-center gap-2 shadow-lg shadow-blue-600/25 disabled:opacity-50 transition"
                >
                  {loading ? (
                    <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                  ) : (
                    <>
                      <span>Search</span>
                      <ArrowRight className="w-3.5 h-3.5" />
                    </>
                  )}
                </button>
              </div>
            </div>
          </form>
        </div>

        {results !== null && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-xs text-slate-400">
              <div className="flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-blue-400" />
                <span>
                  Retrieved <strong className="text-white">{results.length}</strong> authorized
                  passage(s)
                </span>
                <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono text-[10px]">
                  <Database className="w-3 h-3 inline mr-1" />
                  {searchMode}
                </span>
              </div>
              <div className="flex items-center gap-1.5 text-slate-400 font-mono">
                <Clock className="w-3.5 h-3.5" />
                <span>{latencyMs} ms</span>
              </div>
            </div>

            {results.length === 0 ? (
              <div className="p-10 text-center rounded-2xl bg-slate-900/50 border border-slate-800 text-sm text-slate-400">
                No passages exceeded similarity threshold {threshold.toFixed(2)}. Try lowering the
                threshold or broadening your query.
              </div>
            ) : (
              <div className="grid grid-cols-1 gap-4">
                {results.map((r, idx) => {
                  const scorePct = Math.min(100, Math.max(0, Math.round(r.similarity_score * 100)));
                  return (
                    <div
                      key={r.chunk_id}
                      className="p-5 rounded-2xl bg-slate-900/70 border border-slate-800/80 space-y-3"
                    >
                      <div className="flex items-center justify-between gap-4">
                        <div className="flex items-center gap-2.5 min-w-0">
                          <span className="w-7 h-7 rounded-lg bg-blue-600/20 text-blue-400 border border-blue-500/30 font-bold text-xs flex items-center justify-center flex-shrink-0">
                            #{idx + 1}
                          </span>
                          <div className="min-w-0">
                            <div className="text-sm font-semibold text-white truncate">
                              {r.document_name}
                            </div>
                            <div className="text-[11px] text-slate-400 font-mono truncate">
                              Page {r.page_number ?? 1}
                              {r.section_title ? ` · ${r.section_title}` : ''} · Chunk {r.chunk_id.slice(0, 8)}
                            </div>
                          </div>
                        </div>

                        <div className="text-right flex-shrink-0">
                          <div className="text-xs font-bold text-blue-400 font-mono">
                            {scorePct}% Relevance
                          </div>
                          <div className="w-24 h-1.5 rounded-full bg-slate-800 mt-1 overflow-hidden">
                            <div
                              className="h-full rounded-full bg-gradient-to-r from-blue-500 to-indigo-500"
                              style={{ width: `${scorePct}%` }}
                            />
                          </div>
                        </div>
                      </div>

                      <div className="p-3.5 rounded-xl bg-slate-950/70 border border-slate-800 text-xs text-slate-300 leading-relaxed whitespace-pre-wrap">
                        {r.content}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}
      </main>
    </>
  );
}

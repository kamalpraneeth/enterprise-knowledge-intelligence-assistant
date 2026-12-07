'use client';

import { useEffect, useState } from 'react';
import Header from '@/components/Header';
import {
  api,
  EvaluationDataset,
  EvaluationQuestionResult,
  EvaluationRun,
} from '@/lib/api';
import { useAuthStore } from '@/lib/auth-store';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { AlertCircle, BarChart3, CheckCircle2, Clock, Play, RefreshCw, XCircle } from 'lucide-react';

export default function EvaluationsDashboardPage() {
  const { token, isKnowledgeManager } = useAuthStore();
  const [datasets, setDatasets] = useState<EvaluationDataset[]>([]);
  const [selectedDatasetId, setSelectedDatasetId] = useState<string>('');
  const [runs, setRuns] = useState<EvaluationRun[]>([]);
  const [selectedRun, setSelectedRun] = useState<EvaluationRun | null>(null);
  const [runResults, setRunResults] = useState<EvaluationQuestionResult[]>([]);
  const [loading, setLoading] = useState(true);
  const [triggering, setTriggering] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadRunResults = async (runId: string) => {
    if (!token) return;
    try {
      const res = await api.evaluations.results(token, runId);
      setSelectedRun(res.run);
      setRunResults(res.items || []);
    } catch {
      // ignore
    }
  };

  const loadAll = async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const [dsRes, runsRes] = await Promise.all([
        api.evaluations.datasets(token),
        api.evaluations.list(token),
      ]);
      const dsList = dsRes.items || [];
      const runList = runsRes.items || [];
      setDatasets(dsList);
      setRuns(runList);
      if (dsList.length > 0 && !selectedDatasetId) {
        setSelectedDatasetId(dsList[0].id);
      }
      if (runList.length > 0) {
        await loadRunResults(runList[0].id);
      } else {
        setSelectedRun(null);
        setRunResults([]);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to load evaluation data.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, [token]);

  // Poll active running evaluation cleanly
  useEffect(() => {
    if (!token || !selectedRun) return;
    if (selectedRun.status !== 'pending' && selectedRun.status !== 'running') return;
    const timer = setInterval(async () => {
      try {
        const updated = await api.evaluations.get(token, selectedRun.id);
        setSelectedRun(updated);
        if (updated.status === 'completed' || updated.status === 'failed') {
          await loadAll();
        }
      } catch {
        // ignore transient poll failure
      }
    }, 2500);
    return () => clearInterval(timer);
  }, [token, selectedRun]);

  const handleRunEvaluation = async () => {
    if (!token || !selectedDatasetId) return;
    setTriggering(true);
    setError(null);
    try {
      const created = await api.evaluations.run(token, selectedDatasetId);
      setSelectedRun(created);
      setRuns((prev) => [created, ...prev]);
      setRunResults([]);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not trigger evaluation run.');
    } finally {
      setTriggering(false);
    }
  };

  const fmtPct = (v?: number | null) => (v == null ? '—' : `${(v * 100).toFixed(1)}%`);

  const chartData = selectedRun
    ? [
        {
          metric: 'Retrieval Prec.',
          score: Math.round((selectedRun.avg_retrieval_precision ?? 0) * 100),
        },
        {
          metric: 'Answer Match',
          score: Math.round((selectedRun.avg_answer_correctness ?? 0) * 100),
        },
        {
          metric: 'Citation Acc.',
          score: Math.round((selectedRun.avg_citation_accuracy ?? 0) * 100),
        },
        {
          metric: 'Sufficient Evid.',
          score: Math.round((1 - (selectedRun.insufficient_evidence_rate ?? 0)) * 100),
        },
      ]
    : [];

  return (
    <>
      <Header
        title="AI Evaluation Suite"
        subtitle="Empirical benchmark runs executed against the live RAG pipeline (zero mock scores)"
      />

      <main className="p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto space-y-6 flex-1">
        {error && (
          <div className="p-4 rounded-xl bg-rose-500/10 border border-rose-500/20 flex items-start gap-3 text-rose-300 text-sm">
            <AlertCircle className="w-5 h-5 flex-shrink-0 mt-0.5 text-rose-400" />
            <span>{error}</span>
          </div>
        )}

        {/* Controls Banner */}
        <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80 flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="space-y-1">
            <h2 className="text-lg font-bold text-white flex items-center gap-2">
              <BarChart3 className="w-5 h-5 text-blue-400" />
              <span>Benchmark Runner</span>
            </h2>
            <p className="text-xs text-slate-400">
              Select a persisted benchmark dataset to measure real retrieval precision, answer
              correctness, citation accuracy, and latency.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <select
              value={selectedDatasetId}
              onChange={(e) => setSelectedDatasetId(e.target.value)}
              disabled={datasets.length === 0}
              className="px-3.5 py-2.5 rounded-xl bg-slate-950/70 border border-slate-700/80 text-white text-xs min-w-[220px]"
            >
              {datasets.length === 0 ? (
                <option value="">No datasets available</option>
              ) : (
                datasets.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} ({d.question_count} Qs)
                  </option>
                ))
              )}
            </select>

            {isKnowledgeManager() ? (
              <button
                type="button"
                onClick={handleRunEvaluation}
                disabled={
                  triggering ||
                  !selectedDatasetId ||
                  selectedRun?.status === 'running' ||
                  selectedRun?.status === 'pending'
                }
                className="px-5 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold flex items-center gap-2 shadow-lg shadow-blue-600/25 disabled:opacity-50"
              >
                {triggering || selectedRun?.status === 'running' ? (
                  <>
                    <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                    <span>
                      Evaluating ({selectedRun?.completed_questions ?? 0}/
                      {selectedRun?.total_questions ?? '?'})
                    </span>
                  </>
                ) : (
                  <>
                    <Play className="w-3.5 h-3.5 fill-current" />
                    <span>Run Real Evaluation</span>
                  </>
                )}
              </button>
            ) : (
              <span className="text-xs text-slate-400 px-3 py-2 rounded-xl bg-slate-950/60 border border-slate-800">
                Read-only view (KM/Admin triggers runs)
              </span>
            )}

            <button
              type="button"
              onClick={loadAll}
              className="p-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300"
              title="Refresh runs"
            >
              <RefreshCw className="w-4 h-4" />
            </button>
          </div>
        </div>

        {loading ? (
          <div className="py-16 text-center text-sm text-slate-400">
            Loading evaluation history...
          </div>
        ) : !selectedRun ? (
          <div className="p-12 text-center rounded-2xl bg-slate-900/50 border border-dashed border-slate-800 space-y-2">
            <BarChart3 className="w-8 h-8 text-slate-600 mx-auto" />
            <h3 className="text-base font-semibold text-white">No Evaluation Runs Yet</h3>
            <p className="text-xs text-slate-400 max-w-md mx-auto">
              Metrics are computed exclusively from real pipeline executions. Knowledge Managers and
              Admins can trigger a live evaluation run above.
            </p>
          </div>
        ) : (
          <>
            {/* Selected Run KPI Summary */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
              <div className="p-5 rounded-2xl bg-slate-900/70 border border-slate-800/80">
                <span className="text-xs text-slate-400">Retrieval Precision</span>
                <div className="mt-2 text-2xl font-bold text-blue-400">
                  {fmtPct(selectedRun.avg_retrieval_precision)}
                </div>
                <div className="text-[11px] text-slate-500 mt-1">Expected source chunk match</div>
              </div>
              <div className="p-5 rounded-2xl bg-slate-900/70 border border-slate-800/80">
                <span className="text-xs text-slate-400">Answer Correctness</span>
                <div className="mt-2 text-2xl font-bold text-emerald-400">
                  {fmtPct(selectedRun.avg_answer_correctness)}
                </div>
                <div className="text-[11px] text-slate-500 mt-1">
                  Fact recall &amp; refusal accuracy
                </div>
              </div>
              <div className="p-5 rounded-2xl bg-slate-900/70 border border-slate-800/80">
                <span className="text-xs text-slate-400">Citation Accuracy</span>
                <div className="mt-2 text-2xl font-bold text-purple-400">
                  {fmtPct(selectedRun.avg_citation_accuracy)}
                </div>
                <div className="text-[11px] text-slate-500 mt-1">
                  Prompt: {selectedRun.prompt_version || '—'}
                </div>
              </div>
              <div className="p-5 rounded-2xl bg-slate-900/70 border border-slate-800/80">
                <span className="text-xs text-slate-400">Avg Latency</span>
                <div className="mt-2 text-2xl font-bold text-sky-400">
                  {selectedRun.avg_latency_ms != null
                    ? `${Math.round(selectedRun.avg_latency_ms)} ms`
                    : '—'}
                </div>
                <div className="text-[11px] text-slate-500 mt-1 font-mono truncate">
                  Model: {selectedRun.model_used || '—'}
                </div>
              </div>
            </div>

            {/* Chart + Run Selector */}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
              <div className="lg:col-span-2 p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80 space-y-4">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-white">
                    Measured Run Metrics ({selectedRun.completed_questions}/
                    {selectedRun.total_questions} Qs)
                  </h3>
                  <span className="text-xs uppercase font-bold text-blue-400">
                    {selectedRun.status}
                  </span>
                </div>
                <div className="h-64 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chartData} margin={{ top: 10, right: 10, left: -16, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                      <XAxis dataKey="metric" stroke="#94a3b8" fontSize={11} />
                      <YAxis domain={[0, 100]} stroke="#94a3b8" fontSize={11} />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: '#0f172a',
                          borderColor: '#334155',
                          borderRadius: '8px',
                          fontSize: '12px',
                        }}
                      />
                      <Bar dataKey="score" name="Measured (%)" fill="#3b82f6" radius={[6, 6, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80 space-y-3">
                <h3 className="text-sm font-semibold text-white">Run History ({runs.length})</h3>
                <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
                  {runs.map((r) => (
                    <button
                      key={r.id}
                      type="button"
                      onClick={() => loadRunResults(r.id)}
                      className={`w-full text-left p-3 rounded-xl border text-xs transition ${
                        selectedRun.id === r.id
                          ? 'bg-blue-600/15 border-blue-500/40'
                          : 'bg-slate-950/60 border-slate-800 hover:border-slate-700'
                      }`}
                    >
                      <div className="flex justify-between font-semibold text-slate-200">
                        <span className="font-mono">{r.id.slice(0, 8)}</span>
                        <span className="uppercase text-[10px] text-blue-400">{r.status}</span>
                      </div>
                      <div className="text-[11px] text-slate-400 mt-1 flex justify-between">
                        <span>{r.model_used || 'active model'}</span>
                        <span>{fmtPct(r.avg_answer_correctness)}</span>
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            </div>

            {/* Per-Question Results Table */}
            <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80 space-y-4">
              <h3 className="text-sm font-semibold text-white">
                Per-Question Results ({runResults.length})
              </h3>
              {runResults.length === 0 ? (
                <p className="text-xs text-slate-400">
                  No question outputs recorded for this run yet.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-950/60 text-slate-400 uppercase border-b border-slate-800">
                      <tr>
                        <th className="py-3 px-4">Question</th>
                        <th className="py-3 px-4">Retrieval</th>
                        <th className="py-3 px-4">Correctness</th>
                        <th className="py-3 px-4">Citations</th>
                        <th className="py-3 px-4">Latency</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/60">
                      {runResults.map((item) => (
                        <tr key={item.id} className="hover:bg-slate-800/30">
                          <td className="py-3 px-4 max-w-md">
                            <div className="text-slate-200 font-medium">{item.question_text}</div>
                            <div className="text-[11px] text-slate-500 truncate mt-0.5">
                              {item.generated_answer}
                            </div>
                          </td>
                          <td className="py-3 px-4 font-mono text-blue-400">
                            {fmtPct(item.retrieval_precision)}
                          </td>
                          <td className="py-3 px-4 font-mono text-emerald-400">
                            {fmtPct(item.answer_correctness)}
                          </td>
                          <td className="py-3 px-4">
                            {item.citation_correct ? (
                              <span className="inline-flex items-center gap-1 text-emerald-400">
                                <CheckCircle2 className="w-3.5 h-3.5" /> Valid
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 text-rose-400">
                                <XCircle className="w-3.5 h-3.5" /> Missing
                              </span>
                            )}
                          </td>
                          <td className="py-3 px-4 font-mono text-slate-400">
                            <span className="inline-flex items-center gap-1">
                              <Clock className="w-3 h-3" />
                              {item.latency_ms != null ? `${Math.round(item.latency_ms)} ms` : '—'}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </>
        )}
      </main>
    </>
  );
}

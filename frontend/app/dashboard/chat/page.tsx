'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import Header from '@/components/Header';
import {
  AgentTraceStep,
  api,
  Citation,
  ConversationItem,
  PendingApprovalSummary,
  SystemStatus,
} from '@/lib/api';
import { useAuthStore } from '@/lib/auth-store';
import {
  BookOpen,
  Brain,
  ChevronDown,
  ChevronUp,
  Clock,
  GitBranch,
  History,
  MessageSquarePlus,
  Send,
  ShieldAlert,
  Sliders,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  User,
  Zap,
} from 'lucide-react';

interface MessageView {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  citations?: Citation[];
  has_sufficient_evidence?: boolean;
  retrieval_latency_ms?: number;
  generation_latency_ms?: number;
  total_latency_ms?: number;
  model_used?: string;
  provider_used?: string;
  total_tokens?: number;
  agent_trace?: AgentTraceStep[];
  pending_approval?: PendingApprovalSummary | null;
  rating?: number;
  streaming?: boolean;
}

const SAMPLE_QUESTIONS = [
  'How many days of annual PTO do full-time employees accrue and how many can roll over?',
  'What is the domestic daily meal per diem cap and itemized receipt threshold?',
  'What are the password length and MFA requirements in the IT Security Policy?',
  'How many remote work days per week are permitted under the Operations SOP?',
  'What was the company revenue in 2023?',
];

export default function ChatPage() {
  const { token } = useAuthStore();
  const [messages, setMessages] = useState<MessageView[]>([]);
  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [conversationId, setConversationId] = useState<string | undefined>(undefined);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [streamMode, setStreamMode] = useState(false);
  const [topK, setTopK] = useState(4);
  const [similarityThreshold, setSimilarityThreshold] = useState(0.3);
  const [showHistory, setShowHistory] = useState(false);
  const [showConfig, setShowConfig] = useState(false);
  const [sysStatus, setSysStatus] = useState<SystemStatus | null>(null);
  const [expandedCitations, setExpandedCitations] = useState<Record<string, boolean>>({});
  const [expandedTraces, setExpandedTraces] = useState<Record<string, boolean>>({});
  const messagesEndRef = useRef<HTMLDivElement>(null);

  const loadConversations = async () => {
    if (!token) return;
    try {
      const res = await api.chat.conversations(token);
      setConversations(res.items || []);
    } catch {
      // ignore initial history load failures cleanly
    }
  };

  useEffect(() => {
    loadConversations();
    api.system
      .status()
      .then(setSysStatus)
      .catch(() => {});
  }, [token]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, loading]);

  const handleSelectConversation = async (id: string) => {
    if (!token) return;
    try {
      const detail = await api.chat.getConversation(token, id);
      setConversationId(detail.id);
      setMessages(
        detail.messages.map((m) => ({
          id: m.id,
          role: m.role as 'user' | 'assistant',
          content: m.content,
          citations: m.citations,
          has_sufficient_evidence: m.has_sufficient_evidence,
          retrieval_latency_ms: m.retrieval_latency_ms,
          generation_latency_ms: m.generation_latency_ms,
          total_latency_ms: m.total_latency_ms,
          model_used: m.model_used,
        }))
      );
      setShowHistory(false);
    } catch {
      // ignore
    }
  };

  const handleDeleteConversation = async (id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    if (!token) return;
    try {
      await api.chat.deleteConversation(token, id);
      setConversations((prev) => prev.filter((c) => c.id !== id));
      if (conversationId === id) {
        setConversationId(undefined);
        setMessages([]);
      }
    } catch {
      // ignore
    }
  };

  const handleNewChat = () => {
    setConversationId(undefined);
    setMessages([]);
  };

  const handleSend = async (questionText?: string) => {
    const q = (questionText ?? input).trim();
    if (!q || loading || !token) return;

    const tempUserId = `user-${Date.now()}`;
    setMessages((prev) => [...prev, { id: tempUserId, role: 'user', content: q }]);
    if (!questionText) setInput('');
    setLoading(true);

    try {
      if (streamMode) {
        const tempAsstId = `stream-${Date.now()}`;
        setMessages((prev) => [
          ...prev,
          { id: tempAsstId, role: 'assistant', content: '', streaming: true },
        ]);

        await api.chat.stream(
          token,
          {
            question: q,
            conversation_id: conversationId,
            top_k: topK,
            similarity_threshold: similarityThreshold,
          },
          (evt) => {
            if (evt.type === 'meta') {
              setConversationId(evt.conversation_id);
            } else if (evt.type === 'token') {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === tempAsstId ? { ...m, content: m.content + evt.content } : m
                )
              );
            } else if (evt.type === 'done') {
              setConversationId(evt.conversation_id);
              const finalMsg = evt.message;
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === tempAsstId
                    ? {
                        id: finalMsg.id,
                        role: 'assistant',
                        content: finalMsg.content,
                        citations: finalMsg.citations,
                        has_sufficient_evidence: finalMsg.has_sufficient_evidence,
                        retrieval_latency_ms: finalMsg.retrieval_latency_ms,
                        generation_latency_ms: finalMsg.generation_latency_ms,
                        total_latency_ms: finalMsg.total_latency_ms,
                        model_used: finalMsg.model_used,
                        provider_used: finalMsg.provider_used,
                        total_tokens: finalMsg.total_tokens,
                        streaming: false,
                      }
                    : m
                )
              );
            } else if (evt.type === 'error') {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === tempAsstId
                    ? { ...m, content: `Request failed: ${evt.detail}`, streaming: false }
                    : m
                )
              );
            }
          }
        );
      } else {
        const res = await api.chat.send(token, {
          question: q,
          conversation_id: conversationId,
          top_k: topK,
          similarity_threshold: similarityThreshold,
        });
        setConversationId(res.conversation_id);
        const m = res.message;
        setMessages((prev) => [
          ...prev,
          {
            id: m.id,
            role: 'assistant',
            content: m.content,
            citations: m.citations,
            has_sufficient_evidence: m.has_sufficient_evidence,
            retrieval_latency_ms: m.retrieval_latency_ms,
            generation_latency_ms: m.generation_latency_ms,
            total_latency_ms: m.total_latency_ms,
            model_used: m.model_used,
            provider_used: m.provider_used,
            total_tokens: m.total_tokens,
            agent_trace: m.agent_trace,
            pending_approval: m.pending_approval,
          },
        ]);
      }
      loadConversations();
    } catch (err: unknown) {
      setMessages((prev) => [
        ...prev,
        {
          id: `err-${Date.now()}`,
          role: 'assistant',
          content:
            err instanceof Error
              ? `Request failed: ${err.message}`
              : 'An unexpected error occurred while contacting the AI service.',
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  const handleFeedback = async (messageId: string, rating: number) => {
    if (!token || messageId.startsWith('err-') || messageId.startsWith('stream-')) return;
    try {
      await api.chat.feedback(token, messageId, rating);
      setMessages((prev) => prev.map((m) => (m.id === messageId ? { ...m, rating } : m)));
    } catch {
      // ignore transient feedback errors
    }
  };

  return (
    <>
      <Header
        title="Enterprise Knowledge Chat"
        subtitle="Hybrid RAG & LangGraph orchestration with verified citations"
      />

      <div className="flex-1 flex overflow-hidden h-[calc(100vh-4rem)]">
        {/* Conversation History Sidebar */}
        {showHistory && (
          <aside className="w-72 border-r border-slate-800 bg-[hsl(222,47%,7%)] flex flex-col">
            <div className="p-4 border-b border-slate-800 flex items-center justify-between">
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Conversations ({conversations.length})
              </span>
              <button
                type="button"
                onClick={handleNewChat}
                className="text-xs text-blue-400 hover:text-blue-300 flex items-center gap-1"
              >
                <MessageSquarePlus className="w-3.5 h-3.5" />
                <span>New</span>
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-2 space-y-1">
              {conversations.length === 0 ? (
                <p className="text-xs text-slate-500 p-3 text-center">No saved conversations yet.</p>
              ) : (
                conversations.map((c) => (
                  <div
                    key={c.id}
                    onClick={() => handleSelectConversation(c.id)}
                    className={`group flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl text-xs cursor-pointer transition ${
                      conversationId === c.id
                        ? 'bg-blue-600/15 text-blue-300 border border-blue-500/30'
                        : 'text-slate-300 hover:bg-slate-800/60 border border-transparent'
                    }`}
                  >
                    <span className="truncate">{c.title || 'Untitled Conversation'}</span>
                    <button
                      type="button"
                      onClick={(e) => handleDeleteConversation(c.id, e)}
                      aria-label="Delete conversation"
                      className="opacity-0 group-hover:opacity-100 p-1 text-slate-500 hover:text-rose-400 transition"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))
              )}
            </div>
          </aside>
        )}

        {/* Main Chat Flow */}
        <div className="flex-1 flex flex-col min-w-0">
          {/* Toolbar */}
          <div className="px-4 sm:px-6 py-2.5 border-b border-slate-800 bg-slate-900/40 flex items-center justify-between gap-3">
            <div className="flex items-center gap-2 overflow-x-auto py-1">
              <button
                type="button"
                onClick={() => setShowHistory((v) => !v)}
                className={`px-2.5 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 border transition whitespace-nowrap ${
                  showHistory
                    ? 'bg-blue-500/15 text-blue-300 border-blue-500/30'
                    : 'bg-slate-800/80 text-slate-300 border-slate-700/60 hover:text-white'
                }`}
              >
                <History className="w-3.5 h-3.5" />
                <span>History</span>
              </button>

              <button
                type="button"
                onClick={handleNewChat}
                className="px-2.5 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 bg-slate-800/80 text-slate-300 border border-slate-700/60 hover:text-white transition whitespace-nowrap"
              >
                <MessageSquarePlus className="w-3.5 h-3.5" />
                <span>New Chat</span>
              </button>

              <button
                type="button"
                onClick={() => setStreamMode((v) => !v)}
                title="Toggle Server-Sent Events streaming"
                className={`px-2.5 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 border transition whitespace-nowrap ${
                  streamMode
                    ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                    : 'bg-slate-800/80 text-slate-400 border-slate-700/60 hover:text-white'
                }`}
              >
                <Zap className="w-3.5 h-3.5" />
                <span>{streamMode ? 'SSE Stream: ON' : 'LangGraph Agent: ON'}</span>
              </button>
            </div>

            <button
              type="button"
              onClick={() => setShowConfig((v) => !v)}
              title="Toggle RAG Settings"
              className={`p-2 rounded-lg transition ${
                showConfig
                  ? 'text-blue-400 bg-blue-500/10'
                  : 'text-slate-400 hover:text-white hover:bg-slate-800'
              }`}
            >
              <Sliders className="w-4 h-4" />
            </button>
          </div>

          {/* Messages Area */}
          <div className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-6">
            {messages.length === 0 && (
              <div className="max-w-3xl mx-auto py-8 space-y-6">
                <div className="text-center space-y-2">
                  <div className="w-12 h-12 mx-auto rounded-2xl bg-gradient-to-tr from-blue-600 to-indigo-600 flex items-center justify-center shadow-lg shadow-blue-600/20">
                    <Brain className="w-6 h-6 text-white" />
                  </div>
                  <h2 className="text-xl font-bold text-white">Ask Your Enterprise Knowledge Base</h2>
                  <p className="text-sm text-slate-400 max-w-xl mx-auto">
                    Answers are retrieved with permission-aware Hybrid RRF search and grounded in
                    indexed documents with strict citation validation.
                  </p>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {SAMPLE_QUESTIONS.map((q, idx) => (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => handleSend(q)}
                      disabled={loading}
                      className="text-left p-3.5 rounded-xl bg-slate-900/70 hover:bg-slate-800/80 border border-slate-800 hover:border-blue-500/40 text-xs text-slate-200 transition leading-relaxed"
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map((msg) => {
              const isUser = msg.role === 'user';
              const hasCitations = Boolean(msg.citations && msg.citations.length > 0);
              const hasTrace = Boolean(msg.agent_trace && msg.agent_trace.length > 0);
              const citExpanded = Boolean(expandedCitations[msg.id]);
              const traceExpanded = Boolean(expandedTraces[msg.id]);

              return (
                <div
                  key={msg.id}
                  className={`flex gap-3 sm:gap-4 max-w-4xl ${
                    isUser ? 'ml-auto flex-row-reverse' : 'mr-auto'
                  }`}
                >
                  <div
                    className={`w-8 h-8 rounded-xl flex items-center justify-center flex-shrink-0 ${
                      isUser
                        ? 'bg-blue-600 text-white'
                        : 'bg-gradient-to-tr from-indigo-600 to-purple-600 text-white shadow-md shadow-indigo-600/20'
                    }`}
                  >
                    {isUser ? <User className="w-4 h-4" /> : <Brain className="w-4 h-4" />}
                  </div>

                  <div
                    className={`space-y-3 max-w-[88%] ${
                      isUser
                        ? 'bg-blue-600 text-white px-5 py-3.5 rounded-2xl rounded-tr-sm shadow-md'
                        : 'bg-slate-900/90 border border-slate-800 text-slate-100 p-5 rounded-2xl rounded-tl-sm shadow-xl'
                    }`}
                  >
                    {!isUser && msg.has_sufficient_evidence === false && !msg.pending_approval && (
                      <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 flex items-start gap-2.5 text-xs text-amber-300">
                        <ShieldAlert className="w-4 h-4 text-amber-400 flex-shrink-0 mt-0.5" />
                        <div>
                          <span className="font-semibold">Insufficient Evidence Guardrail:</span>
                          <p className="mt-0.5 text-amber-200/80">
                            No authorized documents provided conclusive evidence for this query.
                          </p>
                        </div>
                      </div>
                    )}

                    {!isUser && msg.pending_approval && (
                      <div className="p-3 rounded-xl bg-purple-500/10 border border-purple-500/30 flex items-center justify-between gap-3 text-xs text-purple-200">
                        <div>
                          <span className="font-semibold text-white">
                            Human-in-the-Loop Approval Queued
                          </span>
                          <p className="text-purple-300/80 mt-0.5">
                            Tool: <code>{msg.pending_approval.tool_name}</code>
                          </p>
                        </div>
                        <Link
                          href="/dashboard/tools"
                          className="px-3 py-1.5 rounded-lg bg-purple-600 hover:bg-purple-500 text-white font-semibold whitespace-nowrap"
                        >
                          Review Approval
                        </Link>
                      </div>
                    )}

                    <div className="text-sm leading-relaxed whitespace-pre-wrap">
                      {msg.content || (msg.streaming ? 'Streaming response...' : '')}
                    </div>

                    {/* Citations + LangGraph Trace Toggles */}
                    {!isUser && (hasCitations || hasTrace) && (
                      <div className="pt-3 border-t border-slate-800 space-y-2.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-4">
                            {hasCitations && (
                              <button
                                type="button"
                                onClick={() =>
                                  setExpandedCitations((p) => ({ ...p, [msg.id]: !p[msg.id] }))
                                }
                                className="flex items-center gap-1.5 text-xs font-semibold text-blue-400 hover:text-blue-300 transition"
                              >
                                <BookOpen className="w-3.5 h-3.5" />
                                <span>
                                  {msg.citations!.length} Source Citation
                                  {msg.citations!.length > 1 ? 's' : ''}
                                </span>
                                {citExpanded ? (
                                  <ChevronUp className="w-3.5 h-3.5" />
                                ) : (
                                  <ChevronDown className="w-3.5 h-3.5" />
                                )}
                              </button>
                            )}

                            {hasTrace && (
                              <button
                                type="button"
                                onClick={() =>
                                  setExpandedTraces((p) => ({ ...p, [msg.id]: !p[msg.id] }))
                                }
                                className="flex items-center gap-1.5 text-xs font-semibold text-purple-400 hover:text-purple-300 transition"
                              >
                                <GitBranch className="w-3.5 h-3.5" />
                                <span>Agent Trace ({msg.agent_trace!.length} nodes)</span>
                                {traceExpanded ? (
                                  <ChevronUp className="w-3.5 h-3.5" />
                                ) : (
                                  <ChevronDown className="w-3.5 h-3.5" />
                                )}
                              </button>
                            )}
                          </div>

                          {msg.total_latency_ms != null && (
                            <div className="flex items-center gap-1.5 text-[11px] text-slate-400 font-mono">
                              <Clock className="w-3 h-3" />
                              <span>{Math.round(msg.total_latency_ms)} ms</span>
                            </div>
                          )}
                        </div>

                        {citExpanded && hasCitations && (
                          <div className="space-y-2">
                            {msg.citations!.map((cit, idx) => (
                              <div
                                key={cit.id || idx}
                                className="p-3 rounded-xl bg-slate-950/70 border border-slate-800 text-xs space-y-1.5"
                              >
                                <div className="flex items-center justify-between gap-2 text-slate-400">
                                  <div className="flex items-center gap-2 min-w-0">
                                    <span className="font-semibold text-blue-400">
                                      [Source {cit.rank || idx + 1}]
                                    </span>
                                    <span className="text-slate-200 font-medium truncate">
                                      {cit.document_name || 'Document'}
                                    </span>
                                    {cit.page_number != null && (
                                      <span className="text-[10px] text-slate-500">
                                        p.{cit.page_number}
                                      </span>
                                    )}
                                  </div>
                                  {cit.similarity_score != null && (
                                    <span className="text-[10px] px-2 py-0.5 rounded bg-slate-800 border border-slate-700 text-slate-300 font-mono">
                                      {(cit.similarity_score * 100).toFixed(1)}%
                                    </span>
                                  )}
                                </div>
                                {cit.section_title && (
                                  <div className="text-[10px] text-blue-300/80 font-medium">
                                    {cit.section_title}
                                  </div>
                                )}
                                <p className="text-slate-300 italic text-[11px] leading-relaxed bg-slate-900/40 p-2 rounded border border-slate-800/60">
                                  &ldquo;{cit.passage || ''}&rdquo;
                                </p>
                              </div>
                            ))}
                          </div>
                        )}

                        {traceExpanded && hasTrace && (
                          <div className="p-3 rounded-xl bg-slate-950/80 border border-slate-800 space-y-1.5 text-[11px] font-mono">
                            {msg.agent_trace!.map((step, i) => (
                              <div
                                key={i}
                                className="flex flex-wrap items-center justify-between gap-2 text-slate-300 border-b border-slate-800/60 last:border-0 pb-1 last:pb-0"
                              >
                                <div>
                                  <span className="text-purple-400 font-bold">{step.node}</span>
                                  {step.intent && (
                                    <span className="text-slate-400"> · intent={step.intent}</span>
                                  )}
                                  {step.chunks_count != null && (
                                    <span className="text-slate-400">
                                      {' '}
                                      · chunks={step.chunks_count}
                                    </span>
                                  )}
                                  {step.tool_name && (
                                    <span className="text-blue-400">
                                      {' '}
                                      · tool={step.tool_name} ({step.status})
                                    </span>
                                  )}
                                  {step.passed != null && (
                                    <span
                                      className={
                                        step.passed ? 'text-emerald-400' : 'text-amber-400'
                                      }
                                    >
                                      {' '}
                                      · {step.passed ? 'guardrail=PASS' : 'guardrail=FALLBACK'}
                                    </span>
                                  )}
                                </div>
                                {step.duration_ms != null && (
                                  <span className="text-slate-500">{step.duration_ms} ms</span>
                                )}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}

                    {/* Footer: Real Model Metadata + Feedback */}
                    {!isUser && !msg.streaming && !msg.id.startsWith('err-') && (
                      <div className="flex items-center justify-between pt-2 border-t border-slate-800/60 text-xs">
                        <div className="text-[11px] text-slate-500 font-mono truncate">
                          {msg.model_used
                            ? `${msg.provider_used || 'llm'} · ${msg.model_used}${
                                msg.total_tokens ? ` · ${msg.total_tokens} tok` : ''
                              }`
                            : 'Grounded RAG'}
                        </div>

                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => handleFeedback(msg.id, 5)}
                            aria-label="Mark answer helpful"
                            className={`p-1 rounded hover:bg-slate-800 transition ${
                              msg.rating === 5 ? 'text-emerald-400' : 'text-slate-500'
                            }`}
                          >
                            <ThumbsUp className="w-3.5 h-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => handleFeedback(msg.id, 1)}
                            aria-label="Mark answer unhelpful"
                            className={`p-1 rounded hover:bg-slate-800 transition ${
                              msg.rating === 1 ? 'text-rose-400' : 'text-slate-500'
                            }`}
                          >
                            <ThumbsDown className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              );
            })}

            {loading && !streamMode && (
              <div className="flex gap-4 max-w-4xl mr-auto">
                <div className="w-8 h-8 rounded-xl bg-gradient-to-tr from-indigo-600 to-purple-600 text-white flex items-center justify-center flex-shrink-0 animate-pulse">
                  <Brain className="w-4 h-4" />
                </div>
                <div className="bg-slate-900/90 border border-slate-800 text-slate-300 px-5 py-4 rounded-2xl rounded-tl-sm flex items-center gap-3 text-sm">
                  <div className="w-4 h-4 border-2 border-blue-500 border-t-transparent rounded-full animate-spin" />
                  <span>Running hybrid retrieval &amp; grounded synthesis...</span>
                </div>
              </div>
            )}

            <div ref={messagesEndRef} />
          </div>

          {/* Input Bar */}
          <div className="p-4 border-t border-slate-800 bg-slate-900/60 backdrop-blur">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleSend();
              }}
              className="max-w-4xl mx-auto flex items-center gap-3"
            >
              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="Ask a question about company policies, travel rules, IT security, or operations..."
                disabled={loading}
                className="flex-1 px-4 py-3 rounded-xl bg-slate-950/80 border border-slate-700/80 text-white placeholder-slate-500 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:opacity-50"
              />
              <button
                type="submit"
                disabled={loading || !input.trim()}
                className="px-5 py-3 rounded-xl bg-blue-600 hover:bg-blue-500 text-white font-medium text-sm transition shadow-lg shadow-blue-600/25 disabled:opacity-50 flex items-center gap-2"
              >
                <span>Ask</span>
                <Send className="w-4 h-4" />
              </button>
            </form>
          </div>
        </div>

        {/* Right Drawer: Live RAG Pipeline Specs & Interactive Controls */}
        {showConfig && (
          <aside className="w-80 border-l border-slate-800 bg-[hsl(222,47%,7%)] p-5 space-y-5 overflow-y-auto hidden md:block">
            <div className="flex items-center justify-between pb-3 border-b border-slate-800">
              <div className="flex items-center gap-2 text-sm font-semibold text-white">
                <Sliders className="w-4 h-4 text-blue-400" />
                <span>Live Pipeline Config</span>
              </div>
              <span className="text-[10px] uppercase font-bold px-2 py-0.5 rounded bg-blue-500/20 text-blue-400">
                Active
              </span>
            </div>

            <div className="space-y-4 text-xs">
              <div>
                <div className="flex justify-between text-slate-300 font-semibold mb-1">
                  <span>Top-K Passages</span>
                  <span className="font-mono text-blue-400">{topK}</span>
                </div>
                <input
                  type="range"
                  min={1}
                  max={10}
                  value={topK}
                  onChange={(e) => setTopK(Number(e.target.value))}
                  className="w-full accent-blue-500"
                />
              </div>

              <div>
                <div className="flex justify-between text-slate-300 font-semibold mb-1">
                  <span>Similarity Threshold</span>
                  <span className="font-mono text-blue-400">{similarityThreshold.toFixed(2)}</span>
                </div>
                <input
                  type="range"
                  min={0.1}
                  max={0.9}
                  step={0.05}
                  value={similarityThreshold}
                  onChange={(e) => setSimilarityThreshold(Number(e.target.value))}
                  className="w-full accent-blue-500"
                />
              </div>

              <div className="pt-3 border-t border-slate-800 space-y-3">
                <div>
                  <span className="text-slate-400 uppercase tracking-wider font-semibold">
                    LLM Provider &amp; Model
                  </span>
                  <p className="mt-1 font-mono text-slate-200 bg-slate-900 p-2 rounded-lg border border-slate-800">
                    {sysStatus ? `${sysStatus.llm_provider} / ${sysStatus.llm_model}` : 'Loading...'}
                  </p>
                </div>

                <div>
                  <span className="text-slate-400 uppercase tracking-wider font-semibold">
                    Embedding Pipeline
                  </span>
                  <p className="mt-1 font-mono text-slate-200 bg-slate-900 p-2 rounded-lg border border-slate-800">
                    {sysStatus
                      ? `${sysStatus.embedding_model} (${sysStatus.embedding_dimension} dims)`
                      : 'Loading...'}
                  </p>
                </div>

                <div>
                  <span className="text-slate-400 uppercase tracking-wider font-semibold">
                    Retrieval &amp; Index
                  </span>
                  <p className="mt-1 font-mono text-slate-200 bg-slate-900 p-2 rounded-lg border border-slate-800">
                    {sysStatus
                      ? `${sysStatus.database_backend} · ${sysStatus.vector_index} · ${
                          sysStatus.hybrid_search_enabled ? 'Hybrid RRF' : 'Dense'
                        }`
                      : 'Loading...'}
                  </p>
                </div>

                <div>
                  <span className="text-slate-400 uppercase tracking-wider font-semibold">
                    Chunking &amp; Prompt
                  </span>
                  <p className="mt-1 text-slate-300 bg-slate-900 p-2 rounded-lg border border-slate-800">
                    {sysStatus
                      ? `Structure-aware (${sysStatus.chunk_size}w / ${sysStatus.chunk_overlap}w overlap) · ${sysStatus.prompt_version}`
                      : 'Loading...'}
                  </p>
                </div>
              </div>
            </div>
          </aside>
        )}
      </div>
    </>
  );
}

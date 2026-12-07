'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import {
  ArrowRight,
  BarChart3,
  Brain,
  Database,
  FileText,
  GitBranch,
  Lock,
  Search,
  Shield,
  Sparkles,
  Zap,
} from 'lucide-react';
import { api } from '@/lib/api';
import { useAuthStore } from '@/lib/auth-store';

const features = [
  {
    icon: Brain,
    title: 'Grounded Generative AI',
    description:
      'High-speed LLM inference via Groq generates source-grounded answers from authorized enterprise documents with validated citations.',
    color: 'text-blue-400',
    bg: 'bg-blue-500/10',
  },
  {
    icon: Search,
    title: 'Hybrid Semantic & Full-Text RAG',
    description:
      'PostgreSQL pgvector HNSW similarity fused with PostgreSQL full-text search via Reciprocal Rank Fusion (RRF) for high precision.',
    color: 'text-violet-400',
    bg: 'bg-violet-500/10',
  },
  {
    icon: GitBranch,
    title: 'LangGraph Agent Orchestration',
    description:
      'Stateful multi-node workflow graph with intent routing, allowlisted RBAC tools, Human-in-the-Loop approvals, and node execution traces.',
    color: 'text-pink-400',
    bg: 'bg-pink-500/10',
  },
  {
    icon: Shield,
    title: 'RBAC & Document-Level ACLs',
    description:
      'Role-scoped document isolation (public, internal, confidential, restricted), JWT authentication, rate limiting, and audit logs.',
    color: 'text-emerald-400',
    bg: 'bg-emerald-500/10',
  },
  {
    icon: FileText,
    title: 'Persistent Document Ingestion',
    description:
      'Upload PDF, DOCX, TXT, Markdown, and CSV files with magic-byte validation, structure-aware chunking, and live chunk inspection.',
    color: 'text-amber-400',
    bg: 'bg-amber-500/10',
  },
  {
    icon: BarChart3,
    title: 'Empirical AI Evaluation',
    description:
      'Measure retrieval hit rate, Precision@K, MRR, groundedness, citation validity, refusal defense, and real latency end-to-end.',
    color: 'text-sky-400',
    bg: 'bg-sky-500/10',
  },
];

const techStack = [
  'Groq LLM Inference',
  'LangGraph StateGraph',
  'FastAPI',
  'PostgreSQL 16 + pgvector',
  'Next.js + React + TypeScript',
  'Hybrid RRF Search',
  'PyJWT + RBAC',
  'Alembic Migrations',
];

export default function LandingPage() {
  const router = useRouter();
  const token = useAuthStore((s) => s.token);
  const setAuth = useAuthStore((s) => s.setAuth);
  const [demoLoading, setDemoLoading] = useState(false);
  const [demoError, setDemoError] = useState<string | null>(null);

  useEffect(() => {
    if (token) router.push('/dashboard');
  }, [token, router]);

  const handleLaunchDemo = async () => {
    setDemoLoading(true);
    setDemoError(null);
    try {
      const res = await api.auth.demoSession();
      setAuth(
        res.access_token,
        {
          id: res.user_id,
          email: res.email,
          full_name: res.full_name,
          role: res.role,
        },
        res.refresh_token || null
      );
      router.push('/dashboard');
    } catch (err: unknown) {
      setDemoError(
        err instanceof Error
          ? err.message
          : 'Unable to start public demo session. The backend may be waking up — please retry.'
      );
    } finally {
      setDemoLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-[hsl(222,47%,8%)] text-slate-100">
      {/* Nav */}
      <nav className="border-b border-slate-800 bg-[hsl(222,47%,7%)]/85 backdrop-blur sticky top-0 z-50">
        <div className="max-w-7xl mx-auto px-6 h-16 flex items-center justify-between">
          <Link href="/" className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-blue-600 flex items-center justify-center shadow-md shadow-blue-600/30">
              <Brain className="w-5 h-5 text-white" />
            </div>
            <span className="font-bold text-lg tracking-tight">EKIA</span>
          </Link>

          <div className="hidden md:flex items-center gap-6 text-sm text-slate-400">
            <a href="#features" className="hover:text-white transition-colors">
              Features
            </a>
            <a href="#architecture" className="hover:text-white transition-colors">
              Architecture
            </a>
            <a href="#demo" className="hover:text-white transition-colors">
              Live Demo
            </a>
          </div>

          <div className="flex items-center gap-3">
            <Link
              href="/auth/login"
              className="text-sm text-slate-300 hover:text-white transition-colors px-3 py-2"
            >
              Sign In
            </Link>
            <button
              type="button"
              onClick={handleLaunchDemo}
              disabled={demoLoading}
              className="text-sm bg-blue-600 hover:bg-blue-500 text-white rounded-lg px-4 py-2 transition-colors font-medium disabled:opacity-60"
            >
              {demoLoading ? 'Launching...' : 'Try Live Demo'}
            </button>
          </div>
        </div>
      </nav>

      {/* Hero */}
      <section className="max-w-7xl mx-auto px-6 pt-20 pb-20 text-center">
        <div className="inline-flex items-center gap-2 bg-blue-500/10 border border-blue-500/20 rounded-full px-4 py-1.5 text-blue-400 text-sm mb-8">
          <Sparkles className="w-3.5 h-3.5" />
          Hybrid RAG · LangGraph Agents · Document-Level RBAC
        </div>
        <h1 className="text-4xl sm:text-5xl md:text-6xl font-bold tracking-tight mb-6 leading-tight">
          Enterprise Knowledge
          <br />
          <span className="gradient-text">Intelligence Assistant</span>
        </h1>
        <p className="text-slate-400 text-lg sm:text-xl max-w-2xl mx-auto mb-10 leading-relaxed">
          Search enterprise policies, verify exact source citations, orchestrate governed LangGraph
          agent workflows, and monitor RAG quality with zero fabricated outputs.
        </p>

        {demoError && (
          <div className="max-w-xl mx-auto mb-6 p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/20 text-rose-300 text-sm">
            {demoError}
          </div>
        )}

        <div className="flex items-center justify-center gap-4 flex-wrap">
          <button
            type="button"
            onClick={handleLaunchDemo}
            disabled={demoLoading}
            className="flex items-center gap-2 bg-blue-600 hover:bg-blue-500 text-white rounded-xl px-6 py-3.5 font-semibold transition-colors shadow-lg shadow-blue-600/25 disabled:opacity-60"
          >
            {demoLoading ? (
              <>
                <span className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                <span>Starting Demo Workspace...</span>
              </>
            ) : (
              <>
                <Zap className="w-4 h-4" />
                <span>Launch Live Demo (No Sign-Up)</span>
                <ArrowRight className="w-4 h-4" />
              </>
            )}
          </button>

          <Link
            href="/auth/login"
            className="flex items-center gap-2 border border-slate-700 hover:border-slate-500 text-slate-300 hover:text-white rounded-xl px-6 py-3.5 font-semibold transition-colors"
          >
            Sign In to Account
          </Link>
        </div>

        <p className="text-xs text-slate-500 mt-4">
          Instant isolated read-only demo session preloaded with synthetic sample enterprise documents.
        </p>

        <div className="flex items-center justify-center flex-wrap gap-6 sm:gap-8 mt-12 text-sm text-slate-400">
          <div className="flex items-center gap-2">
            <Lock className="w-4 h-4 text-blue-400" />
            JWT + Document ACLs
          </div>
          <div className="flex items-center gap-2">
            <FileText className="w-4 h-4 text-emerald-400" />
            Verified Source Citations
          </div>
          <div className="flex items-center gap-2">
            <GitBranch className="w-4 h-4 text-purple-400" />
            LangGraph HITL Approvals
          </div>
          <div className="flex items-center gap-2">
            <Database className="w-4 h-4 text-amber-400" />
            PostgreSQL + pgvector HNSW
          </div>
        </div>
      </section>

      {/* Features */}
      <section id="features" className="max-w-7xl mx-auto px-6 py-20 border-t border-slate-800/70">
        <div className="text-center mb-16">
          <h2 className="text-3xl font-bold mb-4">Core Platform Capabilities</h2>
          <p className="text-slate-400 text-lg max-w-2xl mx-auto">
            Engineered for verifiable answers, controlled agentic actions, and transparent evaluation.
          </p>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {features.map((feature) => (
            <div
              key={feature.title}
              className="bg-[hsl(222,47%,11%)] border border-slate-800 rounded-2xl p-6 card-hover"
            >
              <div
                className={`w-12 h-12 rounded-xl ${feature.bg} flex items-center justify-center mb-4`}
              >
                <feature.icon className={`w-6 h-6 ${feature.color}`} />
              </div>
              <h3 className="font-semibold text-lg mb-2 text-white">{feature.title}</h3>
              <p className="text-slate-400 text-sm leading-relaxed">{feature.description}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Architecture */}
      <section
        id="architecture"
        className="max-w-7xl mx-auto px-6 py-16 border-t border-slate-800/70"
      >
        <div className="text-center mb-10">
          <h2 className="text-2xl font-bold mb-3">Verified Production Architecture</h2>
          <p className="text-slate-400 text-sm max-w-xl mx-auto">
            Every component listed below is actively implemented and connected end-to-end.
          </p>
        </div>
        <div className="flex flex-wrap items-center justify-center gap-3">
          {techStack.map((tech) => (
            <span
              key={tech}
              className="bg-slate-800/60 border border-slate-700 text-slate-200 rounded-lg px-4 py-2 text-sm font-medium"
            >
              {tech}
            </span>
          ))}
        </div>
      </section>

      {/* CTA */}
      <section id="demo" className="max-w-7xl mx-auto px-6 py-20">
        <div className="bg-gradient-to-r from-blue-600/20 to-violet-600/20 border border-blue-500/20 rounded-3xl p-10 sm:p-12 text-center">
          <h2 className="text-3xl font-bold mb-4">Explore the Live Workspace</h2>
          <p className="text-slate-300 mb-8 max-w-xl mx-auto">
            Query synthetic HR, Finance, IT Security, and Operations policies using real Hybrid RAG
            and inspect LangGraph agent traces instantly.
          </p>
          <div className="flex items-center justify-center gap-4 flex-wrap">
            <button
              type="button"
              onClick={handleLaunchDemo}
              disabled={demoLoading}
              className="bg-blue-600 hover:bg-blue-500 text-white rounded-xl px-8 py-3 font-semibold transition-colors disabled:opacity-60"
            >
              {demoLoading ? 'Starting Session...' : 'Launch Instant Demo'}
            </button>
            <Link
              href="/auth/register"
              className="border border-slate-600 hover:border-slate-400 text-slate-200 rounded-xl px-8 py-3 font-semibold transition-colors"
            >
              Create Account
            </Link>
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-slate-800 py-8 text-center text-slate-500 text-sm px-6">
        <p>
          Enterprise Knowledge Intelligence Assistant (EKIA) · Built with FastAPI, LangGraph,
          Groq, PostgreSQL + pgvector, and Next.js
        </p>
      </footer>
    </div>
  );
}

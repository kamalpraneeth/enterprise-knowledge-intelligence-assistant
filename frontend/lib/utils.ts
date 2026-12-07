import { type ClassValue, clsx } from 'clsx';
import { twMerge } from 'tailwind-merge';

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function formatDate(dateString: string): string {
  return new Date(dateString).toLocaleDateString('en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  });
}

export function formatDateTime(dateString: string): string {
  return new Date(dateString).toLocaleString('en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function formatLatency(ms?: number): string {
  if (!ms) return '—';
  if (ms < 1000) return `${ms.toFixed(0)}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

export function formatPercent(value?: number): string {
  if (value === undefined || value === null) return '—';
  return `${(value * 100).toFixed(0)}%`;
}

export function statusColor(status: string): string {
  const map: Record<string, string> = {
    indexed: 'text-emerald-400',
    processing: 'text-amber-400',
    pending: 'text-sky-400',
    failed: 'text-red-400',
    completed: 'text-emerald-400',
    running: 'text-amber-400',
    success: 'text-emerald-400',
    error: 'text-red-400',
  };
  return map[status.toLowerCase()] || 'text-slate-400';
}

export function statusBg(status: string): string {
  const map: Record<string, string> = {
    indexed: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
    processing: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
    pending: 'bg-sky-500/10 text-sky-400 border-sky-500/20',
    failed: 'bg-red-500/10 text-red-400 border-red-500/20',
    completed: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
    running: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
    success: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
    error: 'bg-red-500/10 text-red-400 border-red-500/20',
    skipped: 'bg-slate-500/10 text-slate-400 border-slate-500/20',
  };
  return map[status.toLowerCase()] || 'bg-slate-500/10 text-slate-400 border-slate-500/20';
}

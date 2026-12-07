'use client';

import { useEffect, useState } from 'react';
import { Cpu, Database, Menu, Shield } from 'lucide-react';
import { api, SystemStatus } from '@/lib/api';
import { useAuthStore } from '@/lib/auth-store';
import { useSidebarToggle } from '@/app/dashboard/layout';

export default function Header({ title, subtitle }: { title: string; subtitle?: string }) {
  const { user } = useAuthStore();
  const toggleSidebar = useSidebarToggle();
  const [sysStatus, setSysStatus] = useState<SystemStatus | null>(null);
  const [connectionState, setConnectionState] = useState<'connecting' | 'online' | 'offline'>('connecting');

  useEffect(() => {
    let active = true;
    api.system
      .status()
      .then((data) => {
        if (!active) return;
        setSysStatus(data);
        setConnectionState('online');
      })
      .catch(() => {
        if (!active) return;
        setConnectionState('offline');
      });
    return () => {
      active = false;
    };
  }, []);

  const llmLabel = sysStatus
    ? `${sysStatus.llm_provider.toUpperCase()} · ${sysStatus.llm_model}`
    : 'Detecting model...';

  const dbLabel = sysStatus
    ? `${sysStatus.database_backend} (${sysStatus.vector_index})`
    : 'Detecting store...';

  return (
    <header className="h-16 border-b border-slate-800 bg-[hsl(222,47%,7%)]/85 backdrop-blur sticky top-0 z-20 px-4 sm:px-6 lg:px-8 flex items-center justify-between gap-3">
      <div className="flex items-center gap-3 min-w-0">
        {toggleSidebar && (
          <button
            type="button"
            onClick={toggleSidebar}
            aria-label="Toggle navigation menu"
            className="lg:hidden p-2 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition"
          >
            <Menu className="w-5 h-5" />
          </button>
        )}
        <div className="min-w-0">
          <h1 className="text-base sm:text-lg font-semibold tracking-tight text-white truncate">
            {title}
          </h1>
          {subtitle && (
            <p className="text-xs text-slate-400 truncate hidden sm:block">{subtitle}</p>
          )}
        </div>
      </div>

      <div className="flex items-center gap-2 sm:gap-3 flex-shrink-0">
        {user?.role === 'demo' && (
          <div className="hidden sm:flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-amber-500/10 border border-amber-500/30 text-[11px] text-amber-300 font-medium">
            <Shield className="w-3 h-3" />
            <span>Demo Session (Read-Only)</span>
          </div>
        )}

        {/* Live LLM Provider Indicator */}
        <div className="hidden xl:flex items-center gap-2 px-3 py-1.5 rounded-full bg-slate-900 border border-slate-700/80 text-xs">
          <Cpu className="w-3.5 h-3.5 text-blue-400" />
          <span className="text-slate-400">LLM:</span>
          <span className="text-slate-200 font-medium font-mono text-[11px]">{llmLabel}</span>
        </div>

        {/* Live Vector DB Indicator */}
        <div className="hidden lg:flex items-center gap-2 px-3 py-1.5 rounded-full bg-slate-900 border border-slate-700/80 text-xs">
          <Database className="w-3.5 h-3.5 text-purple-400" />
          <span className="text-slate-200 font-medium text-[11px]">{dbLabel}</span>
        </div>

        {/* API Health Status Indicator */}
        <div className="flex items-center gap-2 px-3 py-1.5 rounded-full bg-slate-900 border border-slate-700/80 text-xs">
          <div
            className={`w-2 h-2 rounded-full ${
              connectionState === 'online'
                ? 'bg-emerald-400 shadow-sm shadow-emerald-400'
                : connectionState === 'offline'
                ? 'bg-rose-400'
                : 'bg-amber-400 animate-pulse'
            }`}
          />
          <span className="text-slate-300 font-medium">
            {connectionState === 'online'
              ? 'API Connected'
              : connectionState === 'offline'
              ? 'API Unavailable'
              : 'Connecting...'}
          </span>
        </div>
      </div>
    </header>
  );
}

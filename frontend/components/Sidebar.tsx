'use client';

import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import {
  BarChart2,
  Brain,
  FileText,
  GitBranch,
  LayoutDashboard,
  LogOut,
  MessageSquare,
  Search,
  Settings,
  Users,
  X,
} from 'lucide-react';
import { api } from '@/lib/api';
import { useAuthStore } from '@/lib/auth-store';

interface SidebarProps {
  open?: boolean;
  onClose?: () => void;
}

export default function Sidebar({ open = false, onClose }: SidebarProps) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, token, clearAuth, isAdmin } = useAuthStore();

  const handleLogout = async () => {
    if (token) {
      await api.auth.logout(token).catch(() => {});
    }
    clearAuth();
    router.push('/auth/login');
  };

  const navItems = [
    { name: 'Overview', href: '/dashboard', icon: LayoutDashboard, badge: null },
    { name: 'Knowledge Chat', href: '/dashboard/chat', icon: MessageSquare, badge: 'RAG' },
    { name: 'Knowledge Base', href: '/dashboard/documents', icon: FileText, badge: null },
    { name: 'Hybrid Search Lab', href: '/dashboard/retrieval', icon: Search, badge: 'RRF' },
    { name: 'Agent Workflows', href: '/dashboard/tools', icon: GitBranch, badge: 'Graph' },
    { name: 'AI Evaluations', href: '/dashboard/evaluations', icon: BarChart2, badge: 'Live' },
    ...(isAdmin()
      ? [{ name: 'Users & Audit', href: '/dashboard/users', icon: Users, badge: 'Admin' }]
      : []),
    { name: 'Settings & Quotas', href: '/dashboard/settings', icon: Settings, badge: null },
  ];

  const getRoleColor = (role?: string) => {
    switch (role) {
      case 'admin':
        return 'bg-blue-500/10 text-blue-400 border-blue-500/20';
      case 'knowledge_manager':
        return 'bg-purple-500/10 text-purple-400 border-purple-500/20';
      case 'demo':
        return 'bg-amber-500/10 text-amber-300 border-amber-500/20';
      default:
        return 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20';
    }
  };

  return (
    <>
      {open && (
        <div
          className="fixed inset-0 z-30 bg-black/60 backdrop-blur-sm lg:hidden"
          onClick={onClose}
        />
      )}

      <aside
        className={`w-64 bg-[hsl(222,47%,7%)] border-r border-slate-800 flex flex-col h-screen fixed left-0 top-0 z-40 select-none transition-transform duration-200 ${
          open ? 'translate-x-0' : '-translate-x-full lg:translate-x-0'
        }`}
      >
        {/* Brand Header */}
        <div className="h-16 flex items-center justify-between px-5 border-b border-slate-800/80">
          <Link href="/dashboard" className="flex items-center gap-3" onClick={onClose}>
            <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-blue-600 to-indigo-600 flex items-center justify-center shadow-md shadow-blue-600/30">
              <Brain className="w-5 h-5 text-white" />
            </div>
            <div>
              <div className="flex items-center gap-1.5">
                <span className="font-bold text-base tracking-tight text-white">EKIA</span>
                <span className="text-[10px] uppercase font-semibold px-1.5 py-0.5 rounded bg-blue-500/20 text-blue-400 border border-blue-500/30">
                  v2.0
                </span>
              </div>
              <p className="text-[11px] text-slate-400 truncate max-w-[130px]">
                Knowledge Intelligence
              </p>
            </div>
          </Link>

          {onClose && (
            <button
              type="button"
              onClick={onClose}
              aria-label="Close navigation menu"
              className="lg:hidden p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>

        {/* Navigation Links */}
        <nav className="flex-1 py-4 px-3 space-y-1 overflow-y-auto" aria-label="Main Navigation">
          <div className="px-3 pb-2 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
            Workspace
          </div>
          {navItems.map((item) => {
            const isActive = pathname === item.href;
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={onClose}
                className={`flex items-center justify-between px-3 py-2.5 rounded-xl text-sm font-medium transition-all group ${
                  isActive
                    ? 'bg-blue-600/15 text-blue-400 border border-blue-500/30 shadow-sm'
                    : 'text-slate-400 hover:text-slate-100 hover:bg-slate-800/50 border border-transparent'
                }`}
              >
                <div className="flex items-center gap-3">
                  <Icon
                    className={`w-4 h-4 transition-colors ${
                      isActive ? 'text-blue-400' : 'text-slate-400 group-hover:text-slate-200'
                    }`}
                  />
                  <span>{item.name}</span>
                </div>
                {item.badge && (
                  <span
                    className={`text-[10px] px-1.5 py-0.5 rounded-md font-semibold ${
                      isActive
                        ? 'bg-blue-500/20 text-blue-300'
                        : 'bg-slate-800 text-slate-400 group-hover:text-slate-300'
                    }`}
                  >
                    {item.badge}
                  </span>
                )}
              </Link>
            );
          })}
        </nav>

        {/* User Footer Profile */}
        <div className="p-3 border-t border-slate-800/80 bg-slate-950/40">
          <div className="flex items-center justify-between p-2.5 rounded-xl bg-slate-900/60 border border-slate-800/60">
            <div className="min-w-0 flex-1 mr-2">
              <div className="text-xs font-semibold text-white truncate">
                {user?.full_name || 'Authenticated User'}
              </div>
              <div className="text-[10px] text-slate-500 truncate">{user?.email}</div>
              <div className="flex items-center gap-1.5 mt-1">
                <span
                  className={`text-[9px] uppercase px-1.5 py-0.5 rounded border font-bold ${getRoleColor(
                    user?.role
                  )}`}
                >
                  {user?.role?.replace('_', ' ') || 'user'}
                </span>
              </div>
            </div>
            <button
              type="button"
              onClick={handleLogout}
              title="Sign out"
              aria-label="Sign out"
              className="p-1.5 rounded-lg text-slate-400 hover:text-rose-400 hover:bg-rose-500/10 transition"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>
      </aside>
    </>
  );
}

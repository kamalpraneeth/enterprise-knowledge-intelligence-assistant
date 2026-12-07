'use client';

import { createContext, useContext, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import Sidebar from '@/components/Sidebar';
import { api, APIError } from '@/lib/api';
import { useAuthStore } from '@/lib/auth-store';

const SidebarToggleContext = createContext<(() => void) | null>(null);

export function useSidebarToggle() {
  return useContext(SidebarToggleContext);
}

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const token = useAuthStore((s) => s.token);
  const hasHydrated = useAuthStore((s) => s.hasHydrated);
  const clearAuth = useAuthStore((s) => s.clearAuth);
  const updateUser = useAuthStore((s) => s.updateUser);
  const [mounted, setMounted] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    if (!mounted || !hasHydrated) return;
    if (!token) {
      router.push('/auth/login');
      return;
    }

    let active = true;
    api.auth
      .me(token)
      .then((me) => {
        if (active) {
          updateUser({
            id: me.id,
            email: me.email,
            full_name: me.full_name,
            role: me.role,
          });
        }
      })
      .catch((err) => {
        if (!active) return;
        if (err instanceof APIError && err.status === 401) {
          clearAuth();
          router.push('/auth/login');
        }
      });

    return () => {
      active = false;
    };
  }, [mounted, hasHydrated, token, router, clearAuth, updateUser]);

  if (!mounted || !hasHydrated || !token) {
    return (
      <div className="min-h-screen bg-[hsl(222,47%,8%)] flex items-center justify-center">
        <div className="flex flex-col items-center gap-3">
          <div className="w-8 h-8 border-2 border-blue-500 border-t-transparent rounded-full animate-spin" />
          <span className="text-xs text-slate-400 font-medium">
            Verifying authenticated session...
          </span>
        </div>
      </div>
    );
  }

  return (
    <SidebarToggleContext.Provider value={() => setMobileMenuOpen((v) => !v)}>
      <div className="min-h-screen bg-[hsl(222,47%,8%)] text-slate-100 flex">
        <Sidebar open={mobileMenuOpen} onClose={() => setMobileMenuOpen(false)} />
        <div className="flex-1 lg:ml-64 flex flex-col min-h-screen min-w-0">
          {children}
        </div>
      </div>
    </SidebarToggleContext.Provider>
  );
}

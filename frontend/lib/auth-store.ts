/**
 * Auth store using Zustand — persists session tokens to localStorage.
 * Tokens are only sent to the configured EKIA backend API.
 */
'use client';

import { create } from 'zustand';
import { persist } from 'zustand/middleware';

export interface AuthUser {
  id: string;
  email: string;
  full_name: string;
  role: string;
}

interface AuthState {
  token: string | null;
  refreshToken: string | null;
  user: AuthUser | null;
  hasHydrated: boolean;
  setHasHydrated: (value: boolean) => void;
  setAuth: (token: string, user: AuthUser, refreshToken?: string | null) => void;
  updateUser: (user: AuthUser) => void;
  clearAuth: () => void;
  isAdmin: () => boolean;
  isKnowledgeManager: () => boolean;
  isDemo: () => boolean;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      token: null,
      refreshToken: null,
      user: null,
      hasHydrated: false,
      setHasHydrated: (value) => set({ hasHydrated: value }),
      setAuth: (token, user, refreshToken = null) =>
        set({ token, user, refreshToken }),
      updateUser: (user) => set({ user }),
      clearAuth: () => set({ token: null, refreshToken: null, user: null }),
      isAdmin: () => get().user?.role === 'admin',
      isKnowledgeManager: () =>
        get().user?.role === 'admin' || get().user?.role === 'knowledge_manager',
      isDemo: () => get().user?.role === 'demo',
    }),
    {
      name: 'ekia-auth',
      partialize: (state) => ({
        token: state.token,
        refreshToken: state.refreshToken,
        user: state.user,
      }),
      onRehydrateStorage: () => (state) => {
        state?.setHasHydrated(true);
      },
    }
  )
);

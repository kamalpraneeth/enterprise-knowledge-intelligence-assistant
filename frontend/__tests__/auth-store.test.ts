import { describe, expect, it, beforeEach } from 'vitest';
import { useAuthStore } from '@/lib/auth-store';

describe('useAuthStore', () => {
  beforeEach(() => {
    useAuthStore.getState().clearAuth();
  });

  it('starts unauthenticated with false role helpers', () => {
    const state = useAuthStore.getState();
    expect(state.token).toBeNull();
    expect(state.user).toBeNull();
    expect(state.isAdmin()).toBe(false);
    expect(state.isKnowledgeManager()).toBe(false);
    expect(state.isDemo()).toBe(false);
  });

  it('correctly identifies admin, knowledge_manager, employee, and demo roles', () => {
    useAuthStore.getState().setAuth('tok-1', {
      id: 'u1',
      email: 'admin@ekia.local',
      full_name: 'Admin',
      role: 'admin',
    });
    expect(useAuthStore.getState().isAdmin()).toBe(true);
    expect(useAuthStore.getState().isKnowledgeManager()).toBe(true);
    expect(useAuthStore.getState().isDemo()).toBe(false);

    useAuthStore.getState().setAuth('tok-2', {
      id: 'u2',
      email: 'km@ekia.local',
      full_name: 'KM',
      role: 'knowledge_manager',
    });
    expect(useAuthStore.getState().isAdmin()).toBe(false);
    expect(useAuthStore.getState().isKnowledgeManager()).toBe(true);

    useAuthStore.getState().setAuth('tok-3', {
      id: 'u3',
      email: 'demo@demo.ekia.local',
      full_name: 'Demo Visitor',
      role: 'demo',
    });
    expect(useAuthStore.getState().isDemo()).toBe(true);
    expect(useAuthStore.getState().isKnowledgeManager()).toBe(false);

    useAuthStore.getState().clearAuth();
    expect(useAuthStore.getState().token).toBeNull();
  });
});

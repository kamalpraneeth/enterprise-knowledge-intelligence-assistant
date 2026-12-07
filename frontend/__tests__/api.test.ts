import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, APIError } from '@/lib/api';

describe('EKIA API client', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('sends Authorization header and parses JSON for system status and documents', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          items: [{ id: 'd1', original_filename: 'Handbook.txt', file_type: 'txt', file_size_bytes: 1200, access_level: 'public', status: 'indexed', created_at: '2026-01-01T00:00:00Z' }],
          total: 1,
          page: 1,
          page_size: 20,
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      )
    );

    const res = await api.documents.list('test-jwt-token', { search: 'Handbook' });
    expect(res.total).toBe(1);
    expect(res.items[0].original_filename).toBe('Handbook.txt');

    const [url, opts] = fetchMock.mock.calls[0];
    expect(String(url)).toContain('/api/documents/?search=Handbook');
    expect((opts?.headers as Record<string, string>)['Authorization']).toBe('Bearer test-jwt-token');
  });

  it('surfaces real APIError details instead of silently returning mock data', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: 'Insufficient permissions' }), {
        status: 403,
        headers: { 'Content-Type': 'application/json' },
      })
    );

    await expect(api.users.list('emp-token')).rejects.toThrow(APIError);
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: 'Daily AI service quota reached' }), {
        status: 429,
        headers: { 'Content-Type': 'application/json' },
      })
    );

    await expect(api.chat.send('demo-token', { question: 'test' })).rejects.toThrow(
      'Daily AI service quota reached'
    );
  });

  it('parses SSE events cleanly in chat.stream', async () => {
    const sseBody = [
      'data: {"type":"meta","conversation_id":"conv-1"}\n\n',
      'data: {"type":"token","content":"20 days "}\n\n',
      'data: {"type":"token","content":"per year [Source 1]."}\n\n',
      'data: {"type":"done","conversation_id":"conv-1","message":{"id":"m1","role":"assistant","content":"20 days per year [Source 1].","citations":[],"created_at":"2026-01-01T00:00:00Z"}}\n\n',
    ].join('');

    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode(sseBody));
        controller.close();
      },
    });

    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
    );

    const events: string[] = [];
    let finalContent = '';
    await api.chat.stream('tok', { question: 'PTO?' }, (evt) => {
      events.push(evt.type);
      if (evt.type === 'done') finalContent = evt.message.content;
    });

    expect(events).toEqual(['meta', 'token', 'token', 'done']);
    expect(finalContent).toContain('20 days per year');
  });
});

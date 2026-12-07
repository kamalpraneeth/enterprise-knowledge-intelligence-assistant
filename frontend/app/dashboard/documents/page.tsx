'use client';

import { useEffect, useState } from 'react';
import Header from '@/components/Header';
import { api, DocumentChunkItem, DocumentItem } from '@/lib/api';
import { useAuthStore } from '@/lib/auth-store';
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  FileText,
  Layers,
  Lock,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  Upload,
  X,
} from 'lucide-react';

export default function DocumentsPage() {
  const { token, user, isAdmin, isKnowledgeManager } = useAuthStore();
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [search, setSearch] = useState('');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [docTitle, setDocTitle] = useState('');
  const [docCategory, setDocCategory] = useState('Policy');
  const [docAccessLevel, setDocAccessLevel] = useState('public');
  const [inspectDoc, setInspectDoc] = useState<DocumentItem | null>(null);
  const [inspectChunks, setInspectChunks] = useState<DocumentChunkItem[]>([]);
  const [chunksLoading, setChunksLoading] = useState(false);
  const [chunksError, setChunksError] = useState<string | null>(null);
  const [banner, setBanner] = useState<{ type: 'success' | 'error'; text: string } | null>(null);

  const fetchDocs = async (searchQuery?: string) => {
    if (!token) return;
    try {
      setLoading(true);
      const res = await api.documents.list(token, {
        page: 1,
        page_size: 50,
        search: (searchQuery ?? search).trim() || undefined,
      });
      setDocuments(res.items || []);
    } catch (err: unknown) {
      setBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Failed to load documents from backend.',
      });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchDocs();
  }, [token]);

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedFile || !token) return;

    setUploading(true);
    setBanner(null);

    try {
      const created = await api.documents.upload(token, selectedFile, {
        title: docTitle.trim() || undefined,
        category: docCategory.trim() || 'General',
        access_level: docAccessLevel,
      });
      setBanner({
        type: 'success',
        text: `Uploaded "${created.original_filename}" (${created.status}). Indexing runs automatically.`,
      });
      setSelectedFile(null);
      setDocTitle('');
      await fetchDocs();
      // Poll once after short delay to reflect indexed chunk count
      setTimeout(() => fetchDocs(), 2000);
    } catch (err: unknown) {
      setBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Document upload failed.',
      });
    } finally {
      setUploading(false);
    }
  };

  const handleOpenChunkInspector = async (doc: DocumentItem) => {
    if (!token) return;
    setInspectDoc(doc);
    setInspectChunks([]);
    setChunksError(null);
    setChunksLoading(true);
    try {
      const res = await api.documents.chunks(token, doc.id, 100, 0);
      setInspectChunks(res.chunks || []);
    } catch (err: unknown) {
      setChunksError(err instanceof Error ? err.message : 'Failed to fetch document chunks.');
    } finally {
      setChunksLoading(false);
    }
  };

  const handleReindex = async (docId: string) => {
    if (!token) return;
    setBanner(null);
    try {
      await api.documents.reindex(token, docId);
      setBanner({ type: 'success', text: 'Re-indexing triggered.' });
      await fetchDocs();
      setTimeout(() => fetchDocs(), 2000);
    } catch (err: unknown) {
      setBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Re-indexing failed.',
      });
    }
  };

  const handleDelete = async (docId: string) => {
    if (!token) return;
    setBanner(null);
    try {
      await api.documents.delete(token, docId);
      setDocuments((prev) => prev.filter((d) => d.id !== docId));
      setBanner({ type: 'success', text: 'Document and all associated vector chunks deleted.' });
    } catch (err: unknown) {
      setBanner({
        type: 'error',
        text: err instanceof Error ? err.message : 'Failed to delete document.',
      });
    }
  };

  const renderStatusBadge = (doc: DocumentItem) => {
    if (doc.status === 'indexed') {
      return (
        <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-semibold bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
          <CheckCircle2 className="w-3 h-3" />
          <span>Indexed</span>
        </span>
      );
    }
    if (doc.status === 'failed') {
      return (
        <span
          title={doc.error_message || 'Indexing failed'}
          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-semibold bg-rose-500/10 text-rose-400 border border-rose-500/20"
        >
          <AlertCircle className="w-3 h-3" />
          <span>Failed</span>
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-semibold bg-amber-500/10 text-amber-300 border border-amber-500/20">
        <Clock className="w-3 h-3" />
        <span className="capitalize">{doc.status}</span>
      </span>
    );
  };

  const renderAccessBadge = (level: string) => {
    const styles: Record<string, string> = {
      public: 'bg-emerald-500/10 text-emerald-300 border-emerald-500/20',
      internal: 'bg-blue-500/10 text-blue-300 border-blue-500/20',
      confidential: 'bg-purple-500/10 text-purple-300 border-purple-500/20',
      restricted: 'bg-rose-500/10 text-rose-300 border-rose-500/20',
    };
    return (
      <span
        className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] uppercase font-bold border ${
          styles[level] || 'bg-slate-800 text-slate-300 border-slate-700'
        }`}
      >
        <Lock className="w-2.5 h-2.5" />
        {level}
      </span>
    );
  };

  return (
    <>
      <Header
        title="Knowledge Base & Document Ingestion"
        subtitle="Authorized document catalog, live chunk inspection, and ingestion controls"
      />

      <main className="p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto space-y-6 flex-1">
        {banner && (
          <div
            className={`p-4 rounded-xl border flex items-center justify-between text-sm ${
              banner.type === 'success'
                ? 'bg-emerald-500/10 border-emerald-500/20 text-emerald-300'
                : 'bg-rose-500/10 border-rose-500/20 text-rose-300'
            }`}
          >
            <span>{banner.text}</span>
            <button type="button" onClick={() => setBanner(null)} className="p-1 hover:opacity-75">
              <X className="w-4 h-4" />
            </button>
          </div>
        )}

        {!isKnowledgeManager() && (
          <div className="p-4 rounded-xl bg-slate-900/70 border border-slate-800 text-xs text-slate-300 flex items-center gap-3">
            <Lock className="w-4 h-4 text-blue-400 flex-shrink-0" />
            <span>
              Signed in as <strong className="text-white">{user?.role?.replace('_', ' ')}</strong>.
              You can browse and inspect all documents permitted by your role clearance. Uploading,
              re-indexing, and deleting documents require Knowledge Manager or Admin privileges.
            </span>
          </div>
        )}

        {/* Upload Form (Knowledge Manager & Admin only) */}
        {isKnowledgeManager() && (
          <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80">
            <div className="flex items-center gap-3 mb-4">
              <div className="p-2.5 rounded-xl bg-blue-500/10 text-blue-400">
                <Upload className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-base font-semibold text-white">Ingest New Document</h3>
                <p className="text-xs text-slate-400">
                  Supports PDF, DOCX, TXT, Markdown, and CSV (max 10 MB) with magic-byte checks,
                  structure-aware chunking, and PostgreSQL persistence.
                </p>
              </div>
            </div>

            <form onSubmit={handleUpload} className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-4">
              <div>
                <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                  Title (Optional)
                </label>
                <input
                  type="text"
                  value={docTitle}
                  onChange={(e) => setDocTitle(e.target.value)}
                  placeholder="e.g. Travel Policy v4"
                  className="w-full px-3 py-2.5 rounded-xl bg-slate-950/70 border border-slate-700/80 text-white placeholder-slate-500 text-xs focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                  Category
                </label>
                <input
                  type="text"
                  value={docCategory}
                  onChange={(e) => setDocCategory(e.target.value)}
                  placeholder="HR, Finance, IT..."
                  className="w-full px-3 py-2.5 rounded-xl bg-slate-950/70 border border-slate-700/80 text-white placeholder-slate-500 text-xs focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                  Access Level (ACL)
                </label>
                <select
                  value={docAccessLevel}
                  onChange={(e) => setDocAccessLevel(e.target.value)}
                  className="w-full px-3 py-2.5 rounded-xl bg-slate-950/70 border border-slate-700/80 text-white text-xs focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  <option value="public">Public (All roles incl. Demo)</option>
                  <option value="internal">Internal (Employee+)</option>
                  <option value="confidential">Confidential (KM &amp; Admin)</option>
                  {isAdmin() && <option value="restricted">Restricted (Admin only)</option>}
                </select>
              </div>

              <div>
                <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
                  File
                </label>
                <input
                  type="file"
                  accept=".pdf,.txt,.docx,.md,.csv"
                  onChange={(e) => setSelectedFile(e.target.files?.[0] || null)}
                  className="w-full text-xs text-slate-400 file:mr-3 file:py-2 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-semibold file:bg-slate-800 file:text-slate-200 hover:file:bg-slate-700 cursor-pointer"
                />
              </div>

              <div className="flex items-end">
                <button
                  type="submit"
                  disabled={uploading || !selectedFile}
                  className="w-full flex items-center justify-center gap-2 py-2.5 px-4 rounded-xl bg-blue-600 hover:bg-blue-500 text-white font-medium text-xs transition shadow-lg shadow-blue-600/25 disabled:opacity-50"
                >
                  {uploading ? (
                    <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                  ) : (
                    <>
                      <Plus className="w-4 h-4" />
                      <span>Upload &amp; Index</span>
                    </>
                  )}
                </button>
              </div>
            </form>
          </div>
        )}

        {/* Document Catalog Table */}
        <div className="p-6 rounded-2xl bg-slate-900/70 border border-slate-800/80 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div>
              <h3 className="text-base font-semibold text-white">
                Knowledge Base Documents ({documents.length})
              </h3>
              <p className="text-xs text-slate-400">
                Filtered automatically by your role&apos;s document access clearance
              </p>
            </div>

            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="w-4 h-4 text-slate-500 absolute left-3 top-2.5" />
                <input
                  type="text"
                  placeholder="Search title, file, category..."
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && fetchDocs(search)}
                  className="pl-9 pr-4 py-2 rounded-xl bg-slate-950/70 border border-slate-700/80 text-white placeholder-slate-500 text-xs w-56 sm:w-64 focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>
              <button
                type="button"
                onClick={() => fetchDocs(search)}
                className="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium transition"
              >
                Refresh
              </button>
            </div>
          </div>

          {loading ? (
            <div className="py-12 text-center text-xs text-slate-400">Loading documents...</div>
          ) : documents.length === 0 ? (
            <div className="py-12 text-center text-sm text-slate-400 border border-dashed border-slate-800 rounded-xl">
              No matching documents found.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-950/60 text-slate-400 uppercase tracking-wider font-semibold border-b border-slate-800">
                  <tr>
                    <th className="py-3 px-4">Document</th>
                    <th className="py-3 px-4">Category / ACL</th>
                    <th className="py-3 px-4">Status</th>
                    <th className="py-3 px-4">Size</th>
                    <th className="py-3 px-4">Chunks</th>
                    <th className="py-3 px-4">Created</th>
                    {isKnowledgeManager() && <th className="py-3 px-4 text-right">Actions</th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/60">
                  {documents.map((doc) => (
                    <tr key={doc.id} className="hover:bg-slate-800/30 transition">
                      <td className="py-3.5 px-4">
                        <div className="flex items-start gap-3">
                          <div className="p-2 rounded-lg bg-blue-500/10 text-blue-400 flex-shrink-0">
                            <FileText className="w-4 h-4" />
                          </div>
                          <div>
                            <div className="font-semibold text-slate-200 flex items-center gap-2">
                              <span>{doc.title || doc.original_filename}</span>
                              {doc.is_demo && (
                                <span className="text-[9px] uppercase px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700">
                                  Synthetic Sample
                                </span>
                              )}
                            </div>
                            <div className="text-[11px] text-slate-500 font-mono">
                              {doc.original_filename}
                            </div>
                            {doc.error_message && (
                              <div className="text-[11px] text-rose-400 mt-0.5">
                                {doc.error_message}
                              </div>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="py-3.5 px-4 space-y-1">
                        <div className="text-slate-300">{doc.category || 'General'}</div>
                        <div>{renderAccessBadge(doc.access_level)}</div>
                      </td>
                      <td className="py-3.5 px-4">{renderStatusBadge(doc)}</td>
                      <td className="py-3.5 px-4 text-slate-400 font-mono">
                        {(doc.file_size_bytes / 1024).toFixed(1)} KB
                      </td>
                      <td className="py-3.5 px-4">
                        <button
                          type="button"
                          onClick={() => handleOpenChunkInspector(doc)}
                          disabled={!doc.chunk_count}
                          className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-blue-400 font-semibold transition disabled:opacity-40"
                        >
                          {doc.chunk_count ?? 0} Chunks
                        </button>
                      </td>
                      <td className="py-3.5 px-4 text-slate-400">
                        {new Date(doc.created_at).toLocaleDateString()}
                      </td>
                      {isKnowledgeManager() && (
                        <td className="py-3.5 px-4 text-right whitespace-nowrap space-x-1">
                          <button
                            type="button"
                            onClick={() => handleReindex(doc.id)}
                            title="Re-index Document"
                            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition"
                          >
                            <RefreshCw className="w-3.5 h-3.5" />
                          </button>
                          {(!doc.is_demo || isAdmin()) && (
                            <button
                              type="button"
                              onClick={() => handleDelete(doc.id)}
                              title="Delete Document"
                              className="p-1.5 rounded-lg text-slate-400 hover:text-rose-400 hover:bg-rose-500/10 transition"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          )}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Real Chunk Inspector Modal */}
        {inspectDoc && (
          <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
            <div className="bg-slate-900 border border-slate-800 rounded-2xl max-w-3xl w-full p-6 shadow-2xl space-y-4 max-h-[85vh] flex flex-col">
              <div className="flex items-center justify-between pb-3 border-b border-slate-800">
                <div className="flex items-center gap-2 min-w-0">
                  <Layers className="w-5 h-5 text-blue-400 flex-shrink-0" />
                  <div className="min-w-0">
                    <h3 className="font-semibold text-white text-base truncate">
                      Stored Chunks: {inspectDoc.title || inspectDoc.original_filename}
                    </h3>
                    <p className="text-[11px] text-slate-400">
                      {inspectChunks.length} chunk(s) retrieved live from database · Access:{' '}
                      {inspectDoc.access_level}
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setInspectDoc(null)}
                  className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              <div className="flex-1 overflow-y-auto space-y-3 pr-1 text-xs">
                {chunksLoading ? (
                  <div className="py-10 text-center text-slate-400">Loading stored chunks...</div>
                ) : chunksError ? (
                  <div className="p-4 rounded-xl bg-rose-500/10 border border-rose-500/20 text-rose-300">
                    {chunksError}
                  </div>
                ) : inspectChunks.length === 0 ? (
                  <div className="py-10 text-center text-slate-400">
                    No indexed chunks available for this document.
                  </div>
                ) : (
                  inspectChunks.map((c) => (
                    <div
                      key={c.id}
                      className="p-3.5 rounded-xl bg-slate-950/70 border border-slate-800 space-y-1.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 text-slate-400 font-semibold">
                        <span>
                          Chunk #{c.chunk_index + 1} · Page {c.page_number ?? 1}
                          {c.section_title ? ` · ${c.section_title}` : ''}
                        </span>
                        <span className="text-blue-400 font-mono text-[11px]">
                          ~{c.token_count ?? 0} tok · {c.embedding_model || 'embedded'}
                        </span>
                      </div>
                      <p className="text-slate-300 leading-relaxed font-mono text-[11px] bg-slate-900/50 p-2.5 rounded whitespace-pre-wrap">
                        {c.content}
                      </p>
                    </div>
                  ))
                )}
              </div>

              <div className="pt-3 border-t border-slate-800 flex justify-end">
                <button
                  type="button"
                  onClick={() => setInspectDoc(null)}
                  className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-semibold"
                >
                  Close Inspector
                </button>
              </div>
            </div>
          </div>
        )}
      </main>
    </>
  );
}

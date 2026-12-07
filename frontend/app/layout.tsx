import type { Metadata } from 'next';
import { Inter } from 'next/font/google';
import './globals.css';

const inter = Inter({ subsets: ['latin'], variable: '--font-inter' });

export const metadata: Metadata = {
  title: 'EKIA — Enterprise Knowledge Intelligence Assistant',
  description:
    'Enterprise Generative AI platform featuring Hybrid RAG (PostgreSQL pgvector HNSW + Full-Text Search), LangGraph agentic workflows with HITL approvals, and document-level RBAC.',
  keywords: ['enterprise AI', 'RAG', 'LangGraph', 'Groq', 'pgvector', 'knowledge intelligence'],
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="dark">
      <body className={`${inter.variable} font-sans antialiased`}>{children}</body>
    </html>
  );
}

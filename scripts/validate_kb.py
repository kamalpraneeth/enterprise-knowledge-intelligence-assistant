#!/usr/bin/env python3
"""
Enterprise Knowledge Base Validation Script (scripts/validate_kb.py).
Validates document quality, metadata integrity, size constraints,
duplicate identifiers, and TF-IDF semantic near-duplicates before RAG ingestion.
Uses pure-Python stdlib TF-IDF cosine similarity to avoid heavy ML memory overhead
on memory-constrained deployments (e.g., 512 MB free-tier containers).
"""
import argparse
from collections import Counter
import math
from pathlib import Path
import re
import sys
from typing import Dict, List, Tuple


MIN_FILE_SIZE_BYTES = 50
MIN_WORD_COUNT = 10
DEFAULT_SIMILARITY_THRESHOLD = 0.85

_ENGLISH_STOP_WORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has",
    "he", "in", "is", "it", "its", "of", "on", "that", "the", "to", "was",
    "were", "will", "with", "this", "these", "those", "or", "but", "not",
    "have", "had", "been", "being", "can", "could", "should", "would",
    "may", "might", "must", "shall", "all", "any", "each", "other", "such",
    "into", "over", "under", "within", "without", "through", "during",
})


def _tokenize(text: str) -> List[str]:
    tokens = re.findall(r"\b[a-zA-Z0-9]{2,}\b", text.lower())
    return [t for t in tokens if t not in _ENGLISH_STOP_WORDS]


def compute_tfidf_cosine_matrix(corpus: List[str]) -> List[List[float]]:
    """Compute pairwise smooth-IDF TF-IDF cosine similarity matrix in pure Python."""
    n = len(corpus)
    if n == 0:
        return []

    doc_tokens = [_tokenize(doc) for doc in corpus]
    df: Counter = Counter()
    for tokens in doc_tokens:
        for term in set(tokens):
            df[term] += 1

    # Smooth IDF matching scikit-learn's TfidfVectorizer(smooth_idf=True)
    idf: Dict[str, float] = {
        term: math.log((1.0 + n) / (1.0 + count)) + 1.0
        for term, count in df.items()
    }

    vectors: List[Dict[str, float]] = []
    for tokens in doc_tokens:
        tf = Counter(tokens)
        vec = {term: float(freq) * idf[term] for term, freq in tf.items() if term in idf}
        norm = math.sqrt(sum(v * v for v in vec.values()))
        if norm > 0:
            vec = {k: v / norm for k, v in vec.items()}
        vectors.append(vec)

    sim_matrix = [[0.0] * n for _ in range(n)]
    for i in range(n):
        sim_matrix[i][i] = 1.0
        vi = vectors[i]
        for j in range(i + 1, n):
            vj = vectors[j]
            if len(vi) > len(vj):
                dot = sum(val * vi.get(k, 0.0) for k, val in vj.items())
            else:
                dot = sum(val * vj.get(k, 0.0) for k, val in vi.items())
            sim_matrix[i][j] = dot
            sim_matrix[j][i] = dot

    return sim_matrix


def check_metadata(text: str, filename: str) -> List[str]:
    """Verify that document contains minimum readable structure/title metadata."""
    errors = []
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return [f"{filename}: File contains no readable text content."]

    first_few_lines = " ".join(lines[:5]).lower()
    has_header = (
        lines[0].startswith("#")
        or any(
            kw in first_few_lines
            for kw in ("policy", "guideline", "handbook", "procedure", "title:", "overview", "guide", "standard", "manual", "section")
        )
        or (len(lines) >= 2 and len(lines[0]) <= 120)
    )
    if not has_header:
        errors.append(
            f"{filename}: Missing required metadata/header (expected title or policy classification in first 5 lines)."
        )
    return errors


def validate_single_document(
    content: str,
    filename: str,
    file_size_bytes: int,
) -> Tuple[bool, List[str]]:
    """Validate a single document against size, word count, and enterprise metadata constraints."""
    errors = []
    if file_size_bytes < MIN_FILE_SIZE_BYTES:
        errors.append(
            f"{filename}: File is too small ({file_size_bytes} bytes, minimum is {MIN_FILE_SIZE_BYTES} bytes)."
        )
    word_count = len(content.split())
    if word_count < MIN_WORD_COUNT:
        errors.append(
            f"{filename}: Word count too low ({word_count} words, minimum is {MIN_WORD_COUNT} words)."
        )
    errors.extend(check_metadata(content, filename))
    return len(errors) == 0, errors


def _read_document_text(doc_path: Path) -> str:
    """Read text content from .txt, .md, .csv, .pdf, or .docx files safely."""
    ext = doc_path.suffix.lower()
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(doc_path))
            return "\n\n".join((p.extract_text() or "") for p in reader.pages)
        except Exception:
            return doc_path.read_text(encoding="utf-8", errors="ignore")
    if ext == ".docx":
        try:
            from docx import Document as DocxDocument
            doc = DocxDocument(str(doc_path))
            return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip())
        except Exception:
            return ""
    return doc_path.read_text(encoding="utf-8", errors="ignore")


def validate_knowledge_base(
    directory_path: Path,
    similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
) -> Tuple[bool, List[str]]:
    """
    Validate all knowledge base documents within a directory.

    Checks:
    1. Empty or tiny files (< 50 bytes or < 10 words)
    2. Missing required metadata headers
    3. Duplicate IDs or normalized filenames
    4. Near-duplicate content via TF-IDF cosine similarity

    Returns (is_valid: bool, errors: List[str]).
    """
    errors: List[str] = []
    dir_path = Path(directory_path)

    if not dir_path.exists() or not dir_path.is_dir():
        return False, [f"Directory not found: {dir_path}"]

    supported = {".txt", ".md", ".pdf", ".docx", ".csv"}
    doc_files = sorted([p for p in dir_path.glob("*.*") if p.suffix.lower() in supported])

    if not doc_files:
        return False, [f"No supported knowledge base documents found in {dir_path}"]

    file_texts: Dict[str, str] = {}
    seen_ids: Dict[str, str] = {}

    for doc_path in doc_files:
        file_size = doc_path.stat().st_size
        filename = doc_path.name

        clean_stem = doc_path.stem.lower().replace("_", "").replace("-", "")
        if clean_stem in seen_ids:
            errors.append(
                f"Duplicate document identifier: '{filename}' conflicts with existing '{seen_ids[clean_stem]}'."
            )
        else:
            seen_ids[clean_stem] = filename

        if file_size < MIN_FILE_SIZE_BYTES:
            errors.append(
                f"{filename}: File is too small ({file_size} bytes, minimum is {MIN_FILE_SIZE_BYTES} bytes)."
            )
            continue

        try:
            content = _read_document_text(doc_path)
        except Exception as e:
            errors.append(f"{filename}: Failed to read file content: {str(e)}")
            continue

        word_count = len(content.split())
        if word_count < MIN_WORD_COUNT:
            errors.append(
                f"{filename}: Word count too low ({word_count} words, minimum is {MIN_WORD_COUNT} words)."
            )

        errors.extend(check_metadata(content, filename))
        file_texts[filename] = content

    valid_filenames = list(file_texts.keys())
    if len(valid_filenames) >= 2:
        corpus = [file_texts[fn] for fn in valid_filenames]
        try:
            sim_matrix = compute_tfidf_cosine_matrix(corpus)
            n = len(valid_filenames)
            for i in range(n):
                for j in range(i + 1, n):
                    sim_score = sim_matrix[i][j]
                    if sim_score >= similarity_threshold:
                        pct = round(sim_score * 100, 1)
                        errors.append(
                            f"Near-duplicate content detected: '{valid_filenames[i]}' and '{valid_filenames[j]}' "
                            f"have {pct}% TF-IDF similarity (threshold: {similarity_threshold * 100}%)."
                        )
        except Exception as e:
            errors.append(f"TF-IDF similarity calculation failed: {str(e)}")

    return len(errors) == 0, errors


def main():
    parser = argparse.ArgumentParser(description="Validate EKIA knowledge base documents before ingestion.")
    parser.add_argument("directory", type=Path, help="Path to documents directory")
    parser.add_argument(
        "--similarity-threshold",
        type=float,
        default=DEFAULT_SIMILARITY_THRESHOLD,
        help=f"Cosine similarity threshold for near-duplicates (default: {DEFAULT_SIMILARITY_THRESHOLD})",
    )
    args = parser.parse_args()

    print(f"Validating Knowledge Base at: {args.directory}")
    is_valid, errors = validate_knowledge_base(
        directory_path=args.directory,
        similarity_threshold=args.similarity_threshold,
    )

    if is_valid:
        print("[SUCCESS] Knowledge base passed all quality and governance validation checks.")
        sys.exit(0)
    else:
        print(f"[FAILED] Knowledge base validation failed with {len(errors)} error(s):")
        for err in errors:
            print(f"  - {err}")
        print("\nIngestion blocked until errors are resolved.")
        sys.exit(1)


if __name__ == "__main__":
    main()

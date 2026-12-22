"""
Memory layer — short-term (conversation) + long-term (semantic search).

Short-term: in-memory list of {role, content} dicts, trimmed to a window.
Long-term:  ChromaDB collection for semantic search across any corpus.

Usage:
    from core.memory import Memory

    mem = Memory()                          # in-memory only
    mem = Memory(db_path="./data/memory")  # + ChromaDB persistence

    # Short-term (conversation history)
    mem.add("user",      "What is NVDA trading at?")
    mem.add("assistant", "NVDA is at $193.50.")
    messages = mem.messages()               # last N turns, ready for llm.chat()
    mem.clear()

    # Long-term (semantic store)
    mem.store("NVDA hit buy zone at $193, Zacks rank 2", metadata={"source": "alert"})
    mem.store("Kevin Cook bullish on semis this week",   metadata={"source": "skool"})
    results = mem.search("semiconductor buy signal", n=3)
    # returns list of {"text": ..., "metadata": ..., "distance": ...}

    # RAG over documents — split into chunks, re-indexing the same source replaces it
    mem.store_document(load_text("manual.pdf"), source="manual.pdf")
    context = mem.search_text("how do I issue an invoice?", n=4)   # paste into the prompt

    # Spanish / multilingual: use a multilingual embedding model (local, via Ollama)
    mem = Memory(db_path="./data/memory", ollama_model="bge-m3")   # ollama pull bge-m3
"""

from typing import Optional


class Memory:
    def __init__(
        self,
        db_path: Optional[str] = None,
        collection: str = "default",
        window: int = 20,
        embedding_function=None,
        ollama_model: Optional[str] = None,
        ollama_host: str = "http://localhost:11434",
    ):
        self.window = window
        self._msgs = []
        self._chroma = None
        self._embed_fn = embedding_function

        if ollama_model and not embedding_function:
            self._embed_fn = self._make_ollama_ef(ollama_model, ollama_host)

        if db_path:
            self._init_chroma(db_path, collection)

    # ── Short-term (conversation) ─────────────────────────────────────────────

    def add(self, role: str, content: str):
        """Append a turn to the conversation buffer."""
        self._msgs.append({"role": role, "content": content})
        if len(self._msgs) > self.window * 2:
            self._msgs = self._msgs[-(self.window * 2) :]

    def messages(self) -> list:
        """Return conversation history ready to pass to LLM.chat()."""
        return list(self._msgs)

    def clear(self):
        self._msgs = []

    # ── Long-term (semantic) ──────────────────────────────────────────────────

    def store(self, text: str, metadata: Optional[dict] = None, doc_id: Optional[str] = None):
        """Embed and store text in ChromaDB."""
        if not self._chroma:
            raise RuntimeError("Pass db_path to Memory() to enable long-term storage.")
        import uuid

        self._chroma.add(
            documents=[text],
            metadatas=[metadata or {}],
            ids=[doc_id or str(uuid.uuid4())],
        )

    def store_document(self, text: str, source: str, chunk_size: int = 1200, overlap: int = 200, metadata=None):
        """Split a long text into chunks and store them. Returns the number of chunks.

        Chunk ids are "<source>::<i>", so storing the same source again overwrites its chunks.
        If the new version is shorter, old trailing chunks remain — call delete_source() first.
        """
        if not self._chroma:
            raise RuntimeError("Pass db_path to Memory() to enable long-term storage.")
        chunks = chunk_text(text, chunk_size, overlap)
        if not chunks:
            return 0
        self._chroma.upsert(
            documents=chunks,
            metadatas=[{**(metadata or {}), "source": source, "chunk": i} for i in range(len(chunks))],
            ids=[f"{source}::{i}" for i in range(len(chunks))],
        )
        return len(chunks)

    def delete_source(self, source: str):
        """Remove every chunk stored from `source`."""
        if not self._chroma:
            raise RuntimeError("Pass db_path to Memory() to enable long-term storage.")
        self._chroma.delete(where={"source": source})

    def search(self, query: str, n: int = 5) -> list:
        """Semantic search. Returns list of {text, metadata, distance}."""
        if not self._chroma:
            raise RuntimeError("Pass db_path to Memory() to enable long-term storage.")
        results = self._chroma.query(query_texts=[query], n_results=n)
        out = []
        for doc, meta, dist in zip(
            results["documents"][0],
            results["metadatas"][0],
            results["distances"][0],
        ):
            out.append({"text": doc, "metadata": meta, "distance": dist})
        return out

    def search_text(self, query: str, n: int = 5) -> str:
        """Search and return results as a single string — ready to inject into a prompt."""
        hits = self.search(query, n=n)
        if not hits:
            return "No relevant memory found."
        return "\n---\n".join(
            f"[{h['metadata']['source']}]\n{h['text']}" if h["metadata"].get("source") else h["text"] for h in hits
        )

    # ── Internal ──────────────────────────────────────────────────────────────

    @staticmethod
    def _make_ollama_ef(model: str, host: str):
        """Build a ChromaDB-compatible embedding function backed by local Ollama."""
        import requests
        from chromadb.api.types import Documents, Embeddings
        from chromadb.utils.embedding_functions import EmbeddingFunction

        class _OllamaEF(EmbeddingFunction):
            def __call__(self, input: Documents) -> Embeddings:
                # /api/embed accepts a list — one HTTP call for the whole batch
                r = requests.post(f"{host}/api/embed", json={"model": model, "input": input}, timeout=60)
                r.raise_for_status()
                return r.json()["embeddings"]

        return _OllamaEF()

    def _init_chroma(self, db_path: str, collection: str):
        import chromadb

        ef = self._embed_fn
        if ef is None:
            # WARNING: downloads a MiniLM ONNX model (~25MB) from HuggingFace on first use.
            # WARNING: MiniLM is trained mostly on English — retrieval in Spanish is weaker (inferred, not
            # measured here). For Spanish/multilingual or offline use: ollama_model="bge-m3".
            from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

            ef = DefaultEmbeddingFunction()
        client = chromadb.PersistentClient(path=db_path)
        self._chroma = client.get_or_create_collection(
            name=collection,
            metadata={"hnsw:space": "cosine"},
            embedding_function=ef,
        )


# ── Document helpers ──────────────────────────────────────────────────────────


def chunk_text(text: str, chunk_size: int = 1200, overlap: int = 200) -> list:
    """Split text into ~chunk_size-character chunks, preferring paragraph, then sentence boundaries.

    overlap: characters repeated from the end of the previous chunk, so an idea cut in half
    is still findable. Sizes are in characters (~4 chars per token in English, somewhat fewer in Spanish).
    """
    if not 0 <= overlap < chunk_size:
        raise ValueError("overlap must be >= 0 and smaller than chunk_size")
    text = text.strip()
    chunks, start = [], 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        if end < len(text):
            window = text[start:end]
            for sep in ("\n\n", "\n", ". ", " "):
                cut = window.rfind(sep)
                if cut > chunk_size // 2:
                    end = start + cut + len(sep)
                    break
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        # A boundary cut can make this chunk shorter than `overlap`; cap the overlap at half the chunk
        # so we always advance (otherwise the chunk count explodes).
        start = end - min(overlap, (end - start) // 2)
    return chunks


def load_text(path: str) -> str:
    """Read .txt / .md / any text file, or a .pdf (needs `pip install pypdf`)."""
    from pathlib import Path

    p = Path(path)
    if p.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        return "\n\n".join(page.extract_text() or "" for page in PdfReader(str(p)).pages)
    return p.read_text(encoding="utf-8")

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
"""

import os
from typing import Optional


class Memory:
    def __init__(
        self,
        db_path:             Optional[str] = None,
        collection:          str  = "default",
        window:              int  = 20,
        embedding_function=None,
        ollama_model:        Optional[str] = None,
        ollama_host:         str  = "http://localhost:11434",
    ):
        self.window  = window
        self._msgs   = []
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
            self._msgs = self._msgs[-(self.window * 2):]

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
        return "\n---\n".join(h["text"] for h in hits)

    # ── Internal ──────────────────────────────────────────────────────────────

    @staticmethod
    def _make_ollama_ef(model: str, host: str):
        """Build a ChromaDB-compatible embedding function backed by local Ollama."""
        import requests
        from chromadb.api.types import Documents, Embeddings
        from chromadb.utils.embedding_functions import EmbeddingFunction

        class _OllamaEF(EmbeddingFunction):
            def __call__(self, input: Documents) -> Embeddings:
                embeddings = []
                for text in input:
                    # /api/embed is the current endpoint (replaces deprecated /api/embeddings)
                    r = requests.post(f"{host}/api/embed",
                                      json={"model": model, "input": text}, timeout=60)
                    r.raise_for_status()
                    embeddings.append(r.json()["embeddings"][0])
                return embeddings

        return _OllamaEF()

    def _init_chroma(self, db_path: str, collection: str):
        import chromadb
        ef = self._embed_fn
        if ef is None:
            # WARNING: downloads a MiniLM ONNX model (~25MB) from HuggingFace on first use.
            # For offline/local-only projects use ollama_model="nomic-embed-text" instead.
            from chromadb.utils.embedding_functions import DefaultEmbeddingFunction
            ef = DefaultEmbeddingFunction()
        client = chromadb.PersistentClient(path=db_path)
        self._chroma = client.get_or_create_collection(
            name=collection,
            metadata={"hnsw:space": "cosine"},
            embedding_function=ef,
        )

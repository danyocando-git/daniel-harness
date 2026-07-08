"""
LLM abstraction layer — call any model with the same interface.

Usage:
    from core.llm import LLM

    llm = LLM()                                               # reads LLM_PROVIDER + LLM_MODEL from .env
    llm = LLM(provider="anthropic", model="claude-sonnet-4-6")
    llm = LLM(provider="deepseek",  model="deepseek-chat")
    llm = LLM(provider="ollama",    model="qwen3:14b")

    reply = llm.chat("What is 2+2?")
    reply = llm.chat([{"role": "user", "content": "Hello"}])
    reply = llm.chat("Analyse this", system="You are a financial analyst.")
"""

import os
from typing import Optional

PROVIDERS = ("anthropic", "deepseek", "openai", "ollama")


class LLM:
    def __init__(
        self,
        provider:    Optional[str] = None,
        model:       Optional[str] = None,
        system:      Optional[str] = None,
        temperature: float = 0.7,
        max_tokens:  int   = 4096,
    ):
        self.provider    = provider    or os.getenv("LLM_PROVIDER", "anthropic")
        self.model       = model       or os.getenv("LLM_MODEL",    "claude-sonnet-4-6")
        self.system      = system
        self.temperature = temperature
        self.max_tokens  = max_tokens

        if self.provider not in PROVIDERS:
            raise ValueError(f"Unknown provider '{self.provider}'. Options: {PROVIDERS}")

    # ── Public ────────────────────────────────────────────────────────────────

    def chat(self, messages, system: Optional[str] = None) -> str:
        """Send messages, return assistant reply as string.

        messages: str (single user turn) or list of {role, content} dicts.
        system:   overrides instance system prompt for this call only.
        # WARNING: no retry on rate limits (429) or transient errors (503).
        # For production, wrap calls with tenacity or similar.
        """
        msgs = self._normalize(messages)
        sys  = system or self.system

        if self.provider == "anthropic":
            return self._anthropic(msgs, sys)
        if self.provider in ("deepseek", "openai"):
            return self._openai_compat(msgs, sys)
        if self.provider == "ollama":
            return self._ollama(msgs, sys)

    # ── Providers ─────────────────────────────────────────────────────────────

    def _anthropic(self, messages, system):
        import anthropic
        client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        kwargs = dict(model=self.model, max_tokens=self.max_tokens,
                      temperature=self.temperature, messages=messages)
        if system:
            kwargs["system"] = system
        resp = client.messages.create(**kwargs)
        text_blocks = [b for b in resp.content if hasattr(b, "text")]
        return text_blocks[0].text if text_blocks else ""

    def _openai_compat(self, messages, system):
        from openai import OpenAI
        bases = {"deepseek": "https://api.deepseek.com", "openai": "https://api.openai.com/v1"}
        keys  = {"deepseek": os.getenv("DEEPSEEK_API_KEY"), "openai": os.getenv("OPENAI_API_KEY")}
        client = OpenAI(base_url=bases[self.provider], api_key=keys[self.provider])
        all_msgs = ([{"role": "system", "content": system}] if system else []) + messages
        resp = client.chat.completions.create(
            model=self.model, messages=all_msgs,
            temperature=self.temperature, max_tokens=self.max_tokens,
        )
        return resp.choices[0].message.content

    def _ollama(self, messages, system):
        import requests
        base     = os.getenv("OLLAMA_HOST", "http://localhost:11434")
        all_msgs = ([{"role": "system", "content": system}] if system else []) + messages
        resp = requests.post(
            f"{base}/api/chat",
            json={"model": self.model, "messages": all_msgs, "stream": False,
                  "options": {"temperature": self.temperature, "num_predict": self.max_tokens}},
            timeout=120,
        )
        resp.raise_for_status()
        return resp.json()["message"]["content"]

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _normalize(self, messages) -> list:
        if isinstance(messages, str):
            return [{"role": "user", "content": messages}]
        return list(messages)

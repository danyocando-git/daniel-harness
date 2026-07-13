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
import time
from typing import Optional

PROVIDERS = ("anthropic", "deepseek", "openai", "ollama")


class LLM:
    def __init__(
        self,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        system: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
    ):
        self.provider = provider or os.getenv("LLM_PROVIDER", "anthropic")
        self.model = model or os.getenv("LLM_MODEL", "claude-sonnet-4-6")
        self.system = system
        self.temperature = temperature
        self.max_tokens = max_tokens

        if self.provider not in PROVIDERS:
            raise ValueError(f"Unknown provider '{self.provider}'. Options: {PROVIDERS}")

    # ── Public ────────────────────────────────────────────────────────────────

    def chat_with_tools(self, messages, schemas: list, system: Optional[str] = None) -> tuple:
        """Call LLM with tool schemas. Returns (reply_text, tool_calls, stop_reason).

        tool_calls is a list of {"id": ..., "name": ..., "args": {...}} dicts, or [] if none.
        stop_reason is "end_turn", "tool_use", or "max_tokens".
        """
        msgs = self._normalize(messages)
        sys = system or self.system

        if self.provider == "anthropic":
            return self._retry(lambda: self._anthropic_tools(msgs, schemas, sys))
        if self.provider in ("deepseek", "openai"):
            return self._retry(lambda: self._openai_compat_tools(msgs, schemas, sys))
        if self.provider == "ollama":
            return self._retry(lambda: self._ollama_tools(msgs, schemas, sys))

    def chat(self, messages, system: Optional[str] = None) -> str:
        """Send messages, return assistant reply as string.

        messages: str (single user turn) or list of {role, content} dicts.
        system:   overrides instance system prompt for this call only.
        """
        msgs = self._normalize(messages)
        sys = system or self.system

        if self.provider == "anthropic":
            return self._retry(lambda: self._anthropic(msgs, sys))
        if self.provider in ("deepseek", "openai"):
            return self._retry(lambda: self._openai_compat(msgs, sys))
        if self.provider == "ollama":
            return self._retry(lambda: self._ollama(msgs, sys))

    # ── Providers (with tools) ────────────────────────────────────────────────

    def _anthropic_tools(self, messages, schemas, system):
        import anthropic

        client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        kwargs = dict(
            model=self.model, max_tokens=self.max_tokens, temperature=self.temperature, messages=messages, tools=schemas
        )
        if system:
            kwargs["system"] = system
        resp = client.messages.create(**kwargs)
        text = " ".join(b.text for b in resp.content if hasattr(b, "text"))
        tool_calls = [{"id": b.id, "name": b.name, "args": b.input} for b in resp.content if b.type == "tool_use"]
        return text, tool_calls, resp.stop_reason

    def _openai_compat_tools(self, messages, schemas, system):
        from openai import OpenAI

        bases = {"deepseek": "https://api.deepseek.com", "openai": "https://api.openai.com/v1"}
        keys = {"deepseek": os.getenv("DEEPSEEK_API_KEY"), "openai": os.getenv("OPENAI_API_KEY")}
        client = OpenAI(base_url=bases[self.provider], api_key=keys[self.provider])
        all_msgs = ([{"role": "system", "content": system}] if system else []) + messages
        resp = client.chat.completions.create(
            model=self.model,
            messages=all_msgs,
            tools=schemas,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
        )
        msg = resp.choices[0].message
        tool_calls = []
        if msg.tool_calls:
            import json

            tool_calls = [
                {"id": tc.id, "name": tc.function.name, "args": json.loads(tc.function.arguments)}
                for tc in msg.tool_calls
            ]
        finish = resp.choices[0].finish_reason
        stop = "max_tokens" if finish == "length" else ("tool_use" if tool_calls else "end_turn")
        return msg.content or "", tool_calls, stop

    def _ollama_tools(self, messages, schemas, system):
        import requests
        import uuid

        base = os.getenv("OLLAMA_HOST", "http://localhost:11434")
        all_msgs = ([{"role": "system", "content": system}] if system else []) + messages
        # Convert Anthropic-style schemas to Ollama format (OpenAI-compatible)
        ollama_tools = [
            {
                "type": "function",
                "function": {
                    "name": s["name"],
                    "description": s.get("description", ""),
                    "parameters": s.get("input_schema", s.get("parameters", {})),
                },
            }
            for s in schemas
        ]
        resp = requests.post(
            f"{base}/api/chat",
            json={
                "model": self.model,
                "messages": all_msgs,
                "tools": ollama_tools,
                "stream": False,
                "options": {"temperature": self.temperature, "num_predict": self.max_tokens},
            },
            timeout=120,
        )
        resp.raise_for_status()
        msg = resp.json().get("message", {})
        text = msg.get("content", "") or ""
        raw_calls = msg.get("tool_calls") or []
        tool_calls = [
            {"id": str(uuid.uuid4()), "name": tc["function"]["name"], "args": tc["function"].get("arguments", {})}
            for tc in raw_calls
        ]
        done_reason = resp.json().get("done_reason", "")
        stop = "max_tokens" if done_reason == "length" else ("tool_use" if tool_calls else "end_turn")
        return text, tool_calls, stop

    # ── Providers ─────────────────────────────────────────────────────────────

    def _anthropic(self, messages, system):
        import anthropic

        client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        kwargs = dict(model=self.model, max_tokens=self.max_tokens, temperature=self.temperature, messages=messages)
        if system:
            kwargs["system"] = system
        resp = client.messages.create(**kwargs)
        return " ".join(b.text for b in resp.content if hasattr(b, "text"))

    def _openai_compat(self, messages, system):
        from openai import OpenAI

        bases = {"deepseek": "https://api.deepseek.com", "openai": "https://api.openai.com/v1"}
        keys = {"deepseek": os.getenv("DEEPSEEK_API_KEY"), "openai": os.getenv("OPENAI_API_KEY")}
        client = OpenAI(base_url=bases[self.provider], api_key=keys[self.provider])
        all_msgs = ([{"role": "system", "content": system}] if system else []) + messages
        resp = client.chat.completions.create(
            model=self.model,
            messages=all_msgs,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
        )
        return resp.choices[0].message.content or ""

    def _ollama(self, messages, system):
        import requests

        base = os.getenv("OLLAMA_HOST", "http://localhost:11434")
        all_msgs = ([{"role": "system", "content": system}] if system else []) + messages
        resp = requests.post(
            f"{base}/api/chat",
            json={
                "model": self.model,
                "messages": all_msgs,
                "stream": False,
                "options": {"temperature": self.temperature, "num_predict": self.max_tokens},
            },
            timeout=120,
        )
        resp.raise_for_status()
        return resp.json()["message"]["content"]

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _retry(self, fn, max_attempts: int = 3):
        """Retry fn on transient errors (connection refused, 429, 5xx). Raises on final failure."""
        for attempt in range(max_attempts):
            try:
                return fn()
            except Exception as e:
                status = getattr(getattr(e, "response", None), "status_code", None) or getattr(e, "status_code", None)
                name = type(e).__name__.lower()
                transient = (
                    status in (429, 500, 502, 503, 504)
                    or "connection" in name
                    or "timeout" in name
                    or "ratelimit" in name
                )
                if transient and attempt < max_attempts - 1:
                    time.sleep(2**attempt)
                    continue
                raise

    def _normalize(self, messages) -> list:
        if isinstance(messages, str):
            return [{"role": "user", "content": messages}]
        return list(messages)

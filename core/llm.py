"""
LLM abstraction layer — call any model with the same interface.

Usage:
    from core.llm import LLM

    llm = LLM()                                               # reads LLM_PROVIDER + LLM_MODEL from .env
    llm = LLM(provider="anthropic", model="claude-sonnet-5-5")
    llm = LLM(provider="deepseek",  model="deepseek-chat")
    llm = LLM(provider="ollama",    model="qwen3:14b")

    reply = llm.chat("What is 2+2?")
    reply = llm.chat([{"role": "user", "content": "Hello"}])
    reply = llm.chat("Analyse this", system="You are a financial analyst.")

    # Structured output — the API guarantees the JSON matches the schema (Anthropic, OpenAI, Ollama)
    data = llm.json("Extract the name and age: Ana, 34", schema={
        "type": "object",
        "properties": {"name": {"type": "string"}, "age": {"type": "integer"}},
        "required": ["name", "age"],
        "additionalProperties": False,
    })

    # Prompt caching (Anthropic) — repeated long prefixes (a manual, a big system prompt) cost ~10x less
    llm = LLM(provider="anthropic", cache=True)

    # Cost tracking across calls
    from core.costs import CostTracker
    tracker = CostTracker()
    llm = LLM(tracker=tracker)
    ...
    print(tracker.summary())
"""

import json
import os
import time
from typing import Optional

PROVIDERS = ("anthropic", "deepseek", "openai", "ollama")
DEFAULT_MODEL = "claude-sonnet-5-5"


class Refusal(Exception):
    """The model declined to answer (Anthropic stop_reason "refusal" / OpenAI message.refusal)."""

    def __init__(self, category: Optional[str] = None, explanation: Optional[str] = None):
        self.category = category
        self.explanation = explanation
        super().__init__(f"Model refused (category={category}): {explanation or ''}".strip())


class LLM:
    def __init__(
        self,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        system: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: int = 16000,
        cache: bool = False,
        effort: Optional[str] = None,
        tracker=None,
    ):
        """
        temperature: None = not sent to Anthropic (Claude 4.7+ rejects non-default values with a 400).
                     OpenAI/DeepSeek/Ollama use 0.7 when None.
        max_tokens:  16000 — on current Claude models thinking is always on and spends from this budget.
        cache:       Anthropic only. Caches the request prefix (system + earlier messages).
        effort:      Anthropic only. "low" | "medium" | "high" | "xhigh" | "max". None = model default
                     (medium on Opus 5.5 / Haiku 5.5, high on Sonnet 5.5). Lower = cheaper and faster.
        tracker:     optional core.costs.CostTracker — every call is recorded on it.
        """
        self.provider = provider or os.getenv("LLM_PROVIDER", "anthropic")
        self.model = model or os.getenv("LLM_MODEL", DEFAULT_MODEL)
        self.system = system
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.cache = cache
        self.effort = effort
        self.tracker = tracker
        # Tokens of the last call. Anthropic input_tokens excludes cached tokens.
        self.last_usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0}
        # Raw Anthropic content blocks of the last call (thinking + text + tool_use).
        # The agent tool loop sends these back untouched, as the API requires.
        self.last_content = None
        self._last_refusal = None

        if self.provider not in PROVIDERS:
            raise ValueError(f"Unknown provider '{self.provider}'. Options: {PROVIDERS}")

    # ── Public ────────────────────────────────────────────────────────────────

    def chat(self, messages, system: Optional[str] = None) -> str:
        """Send messages, return assistant reply as string. Raises Refusal if the model declines.

        messages: str (single user turn) or list of {role, content} dicts.
        system:   overrides instance system prompt for this call only.
        """
        text, _, stop = self._dispatch(self._normalize(messages), system or self.system)
        if stop == "refusal":
            raise self._last_refusal
        return text

    def json(self, messages, schema: dict, system: Optional[str] = None) -> dict:
        """Structured output: returns a dict that matches `schema` (a JSON Schema object).

        Anthropic/OpenAI: every object in the schema needs "additionalProperties": false and "required".
        DeepSeek: only JSON mode (valid JSON, schema not enforced) — the schema is added to the prompt.
        """
        msgs = self._normalize(messages)
        sys = system or self.system
        if self.provider == "deepseek":
            hint = f"Reply only with JSON matching this schema:\n{json.dumps(schema)}"
            sys = f"{sys}\n\n{hint}" if sys else hint
        text, _, stop = self._dispatch(msgs, sys, schema=schema)
        if stop == "refusal":
            raise self._last_refusal
        if stop == "max_tokens":
            raise ValueError("Structured output truncated (max_tokens reached) — raise max_tokens.")
        if not text.strip():
            raise ValueError(f"Empty response from {self.provider}/{self.model} where JSON was expected.")
        return json.loads(text)

    def chat_with_tools(self, messages, schemas: list, system: Optional[str] = None) -> tuple:
        """Call LLM with tool schemas. Returns (reply_text, tool_calls, stop_reason).

        tool_calls is a list of {"id": ..., "name": ..., "args": {...}} dicts, or [] if none.
        stop_reason is "end_turn", "tool_use", "max_tokens" or "refusal".
        """
        return self._dispatch(self._normalize(messages), system or self.system, tools=schemas)

    # ── Dispatch ──────────────────────────────────────────────────────────────

    def _dispatch(self, msgs, system, tools=None, schema=None) -> tuple:
        self._last_refusal = None
        self.last_content = None
        if self.provider == "anthropic":
            result = self._anthropic(msgs, system, tools, schema)
        elif self.provider in ("deepseek", "openai"):
            result = self._openai_compat(msgs, system, tools, schema)
        else:
            # The Anthropic/OpenAI SDKs already retry 429/5xx/connection errors (2 retries, honouring
            # retry-after). Ollama goes through plain requests, so it gets our own retry.
            result = self._retry(lambda: self._ollama(msgs, system, tools, schema))
        if self.tracker is not None:
            self.tracker.add(self.model, self.last_usage)
        return result

    # ── Providers ─────────────────────────────────────────────────────────────

    def _anthropic(self, messages, system, tools, schema):
        import anthropic

        client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        kwargs = dict(model=self.model, max_tokens=self.max_tokens, messages=messages)
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = tools
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature
        if self.cache:
            kwargs["cache_control"] = {"type": "ephemeral"}
        output_config = {}
        if schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        if self.effort:
            output_config["effort"] = self.effort
        if output_config:
            kwargs["output_config"] = output_config

        resp = client.messages.create(**kwargs)
        u = resp.usage
        self._usage(
            u.input_tokens,
            u.output_tokens,
            getattr(u, "cache_read_input_tokens", 0),
            getattr(u, "cache_creation_input_tokens", 0),
        )
        self.last_content = resp.content
        if resp.stop_reason == "refusal":
            details = getattr(resp, "stop_details", None)
            self._last_refusal = Refusal(getattr(details, "category", None), getattr(details, "explanation", None))
        text = "".join(b.text for b in resp.content if b.type == "text")
        tool_calls = [{"id": b.id, "name": b.name, "args": b.input} for b in resp.content if b.type == "tool_use"]
        return text, tool_calls, resp.stop_reason

    def _openai_compat(self, messages, system, tools, schema):
        from openai import OpenAI

        bases = {"deepseek": "https://api.deepseek.com", "openai": "https://api.openai.com/v1"}
        keys = {"deepseek": os.getenv("DEEPSEEK_API_KEY"), "openai": os.getenv("OPENAI_API_KEY")}
        client = OpenAI(base_url=bases[self.provider], api_key=keys[self.provider])
        all_msgs = ([{"role": "system", "content": system}] if system else []) + messages
        # WARNING: deepseek-chat caps max_tokens at 8192 (from its docs as remembered, not verified live).
        max_tokens = min(self.max_tokens, 8192) if self.provider == "deepseek" else self.max_tokens
        kwargs = dict(model=self.model, messages=all_msgs, temperature=self._temp(), max_tokens=max_tokens)
        if tools:
            kwargs["tools"] = tools
        if schema is not None:
            if self.provider == "openai":
                kwargs["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": "output", "schema": schema, "strict": True},
                }
            else:
                kwargs["response_format"] = {"type": "json_object"}
        resp = client.chat.completions.create(**kwargs)
        if resp.usage:
            self._usage(resp.usage.prompt_tokens, resp.usage.completion_tokens)
        msg = resp.choices[0].message
        if getattr(msg, "refusal", None):
            self._last_refusal = Refusal(explanation=msg.refusal)
            return "", [], "refusal"
        tool_calls = [
            {"id": tc.id, "name": tc.function.name, "args": json.loads(tc.function.arguments)}
            for tc in (msg.tool_calls or [])
        ]
        finish = resp.choices[0].finish_reason
        stop = "max_tokens" if finish == "length" else ("tool_use" if tool_calls else "end_turn")
        return msg.content or "", tool_calls, stop

    def _ollama(self, messages, system, tools, schema):
        import uuid

        import requests

        base = os.getenv("OLLAMA_HOST", "http://localhost:11434")
        all_msgs = ([{"role": "system", "content": system}] if system else []) + messages
        body = {
            "model": self.model,
            "messages": all_msgs,
            "stream": False,
            "options": {"temperature": self._temp(), "num_predict": self.max_tokens},
        }
        if tools:
            # Anthropic-style schemas → Ollama (OpenAI-compatible) format
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": s["name"],
                        "description": s.get("description", ""),
                        "parameters": s.get("input_schema", s.get("parameters", {})),
                    },
                }
                for s in tools
            ]
        if schema is not None:
            body["format"] = schema
        resp = requests.post(f"{base}/api/chat", json=body, timeout=120)
        resp.raise_for_status()
        data = resp.json()
        self._usage(data.get("prompt_eval_count", 0), data.get("eval_count", 0))
        msg = data.get("message", {})
        tool_calls = [
            {"id": str(uuid.uuid4()), "name": tc["function"]["name"], "args": tc["function"].get("arguments", {})}
            for tc in (msg.get("tool_calls") or [])
        ]
        stop = "max_tokens" if data.get("done_reason") == "length" else ("tool_use" if tool_calls else "end_turn")
        return msg.get("content", "") or "", tool_calls, stop

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _temp(self) -> float:
        return 0.7 if self.temperature is None else self.temperature

    def _usage(self, input_tokens, output_tokens, cache_read=0, cache_write=0):
        self.last_usage = {
            "input_tokens": input_tokens or 0,
            "output_tokens": output_tokens or 0,
            "cache_read_tokens": cache_read or 0,
            "cache_write_tokens": cache_write or 0,
        }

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

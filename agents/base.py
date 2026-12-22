"""
Base agent — LLM + memory + tools in a single loop.

This is the foundation every project agent inherits from.
Override system_prompt and register tools in __init__.

Usage:
    from agents.base import Agent
    from core.tools import ToolRegistry

    class StockAgent(Agent):
        system_prompt = "You are a financial analyst. Use tools to get real data."

        def __init__(self, **kwargs):
            super().__init__(**kwargs)

            @self.tools.tool
            def get_price(ticker: str) -> str:
                \"\"\"Get current stock price for a ticker.\"\"\"
                import yfinance as yf
                return str(yf.Ticker(ticker).fast_info["last_price"])

    agent = StockAgent(provider="anthropic", model="claude-sonnet-5-5")
    reply = agent.run("What is NVDA trading at right now?")
    reply = agent.run("And AMD?")   # memory keeps context
    agent.reset()                   # wipe conversation

    # Tools from an MCP server (see core/mcp.py)
    agent.add_mcp(["npx", "-y", "@modelcontextprotocol/server-filesystem", "/tmp"])
    agent.run("What files are in /tmp?")
    agent.close()
"""

import json
import time

from core.llm import LLM, Refusal
from core.memory import Memory
from core.tools import ToolRegistry


class Agent:
    system_prompt: str = "You are a helpful assistant."
    max_tool_rounds: int = 10  # safety: max LLM↔tool round trips per user turn

    def __init__(
        self,
        provider: str = None,
        model: str = None,
        db_path: str = None,  # set to enable long-term memory
        window: int = 20,
        trace_path: str = None,  # set to write tool-call trace JSONL
        embedding_function=None,  # custom ChromaDB embedding function
        ollama_embed_model: str = None,  # e.g. "nomic-embed-text" for local embeddings
        ollama_embed_host: str = "http://localhost:11434",
        **llm_kwargs,
    ):
        self.llm = LLM(provider=provider, model=model, system=self.system_prompt, **llm_kwargs)
        self.memory = Memory(
            db_path=db_path,
            window=window,
            embedding_function=embedding_function,
            ollama_model=ollama_embed_model,
            ollama_host=ollama_embed_host,
        )
        self.tools = ToolRegistry()
        self.trace_path = trace_path
        self._mcp = []  # open MCP connections, closed by close()

    # ── Public ────────────────────────────────────────────────────────────────

    def run(self, user_message: str) -> str:
        """Send a message, run tool loop if needed, return final reply."""
        self.memory.add("user", user_message)
        messages = self.memory.messages()

        # If no tools registered — direct reply
        if not self.tools:
            try:
                reply = self.llm.chat(messages)
            except Refusal:
                reply = "The model declined to answer this request."
            self.memory.add("assistant", reply)
            return reply

        # Tool loop
        reply = self._tool_loop(messages)
        self.memory.add("assistant", reply)
        return reply

    def reset(self):
        """Wipe conversation history."""
        self.memory.clear()

    def add_mcp(self, server, prefix: str = "", **kwargs):
        """Connect an MCP server and register its tools. server: command list, URL, or MCPServer."""
        from core.mcp import connect_mcp

        conn = connect_mcp(self.tools, server, prefix=prefix, **kwargs)
        self._mcp.append(conn)
        return conn

    def close(self):
        """Close MCP connections (stops stdio server processes)."""
        for conn in self._mcp:
            conn.close()
        self._mcp = []

    # ── Tool loop ─────────────────────────────────────────────────────────────

    def _tool_loop(self, messages: list) -> str:
        """Run LLM → tool calls → LLM until no more tool calls or max rounds."""
        return self._tool_loop_native(messages)

    def _tool_loop_native(self, messages: list) -> str:
        """Single loop for all providers with native tool calling."""
        provider = self.llm.provider
        # ollama passes schemas to _ollama_tools which expects anthropic format internally
        schema_fmt = "anthropic" if provider in ("anthropic", "ollama") else "openai"
        schemas = self.tools.schemas(schema_fmt)
        msgs = list(messages)

        for _ in range(self.max_tool_rounds):
            text, tool_calls, stop_reason = self.llm.chat_with_tools(msgs, schemas, system=self.system_prompt)

            if stop_reason == "refusal":
                return text or "The model declined to answer this request."

            if stop_reason == "max_tokens":
                return text or "Response truncated (max_tokens reached)."

            if not tool_calls:
                return text

            # Emit trace record for each tool call
            if self.trace_path and tool_calls:
                with open(self.trace_path, "a") as _tf:
                    for tc in tool_calls:
                        _tf.write(
                            json.dumps(
                                {
                                    "ts": time.time(),
                                    "provider": provider,
                                    "model": self.llm.model,
                                    "tool": tc["name"],
                                    "args": tc["args"],
                                }
                            )
                            + "\n"
                        )

            # Append tool calls + results in the format each provider expects
            if provider == "anthropic":
                # Send the raw content blocks back untouched: on current Claude models they include
                # thinking blocks, which must be returned as-is. Reconstruct only if unavailable (mocks).
                assistant_content = self.llm.last_content or (
                    ([{"type": "text", "text": text}] if text else [])
                    + [
                        {"type": "tool_use", "id": tc["id"], "name": tc["name"], "input": tc["args"]}
                        for tc in tool_calls
                    ]
                )
                msgs.append({"role": "assistant", "content": assistant_content})
                results = []
                for tc in tool_calls:
                    out, failed = self.tools.call_checked(tc["name"], tc["args"])
                    block = {"type": "tool_result", "tool_use_id": tc["id"], "content": out}
                    if failed:
                        block["is_error"] = True  # lets the model know it failed instead of trusting it
                    results.append(block)
                # All results in ONE user message — splitting them discourages parallel tool calls.
                msgs.append({"role": "user", "content": results})
            elif provider == "ollama":
                # Ollama expects arguments as a dict object, not a JSON string
                msgs.append(
                    {
                        "role": "assistant",
                        "content": text,
                        "tool_calls": [
                            {
                                "id": tc["id"],
                                "type": "function",
                                "function": {"name": tc["name"], "arguments": tc["args"]},
                            }
                            for tc in tool_calls
                        ],
                    }
                )
                for tc in tool_calls:
                    msgs.append(
                        {"role": "tool", "tool_call_id": tc["id"], "content": self.tools.call(tc["name"], tc["args"])}
                    )
            else:
                # OpenAI/DeepSeek: arguments must be a JSON string per OpenAI API spec
                msgs.append(
                    {
                        "role": "assistant",
                        "content": text,
                        "tool_calls": [
                            {
                                "id": tc["id"],
                                "type": "function",
                                "function": {"name": tc["name"], "arguments": json.dumps(tc["args"])},
                            }
                            for tc in tool_calls
                        ],
                    }
                )
                for tc in tool_calls:
                    msgs.append(
                        {"role": "tool", "tool_call_id": tc["id"], "content": self.tools.call(tc["name"], tc["args"])}
                    )

        return "Max tool rounds reached without a final answer."

    def _tool_loop_text(self, messages: list) -> str:
        """Fallback for models without native tool calling — ReAct-style text loop.
        # WARNING: fragile — depends on model following exact JSON format. Test before use.
        """
        import json
        import re

        tool_desc = "\n".join(
            f"- {name}: {self.tools._tools[name].__doc__ or ''}\n"
            f"  Call with: {json.dumps({'tool': name, 'args': {'param': 'value'}})}"
            for name in self.tools.names()
        )
        system = (
            f"{self.system_prompt}\n\n"
            f"Available tools:\n{tool_desc}\n\n"
            f'To call a tool, reply with ONLY valid JSON: {{"tool": "name", "args": {{...}}}}\n'
            f"When you have the final answer, reply normally in plain text without JSON."
        )
        msgs = list(messages)

        for _ in range(self.max_tool_rounds):
            reply = self.llm.chat(msgs, system=system)
            m = re.search(r'\{[^{}]*"tool"[^{}]*"args"[^{}]*\{[^{}]*\}[^{}]*\}', reply, re.DOTALL)
            if not m:
                return reply
            try:
                call = json.loads(m.group())
                name = call["tool"]
                args = call.get("args", {})
                result = self.tools.call(name, args)
            except Exception as e:
                result = f"Parse error: {e}"
            msgs.append({"role": "assistant", "content": reply})
            msgs.append({"role": "user", "content": f"Tool result: {result}"})

        return "Max tool rounds reached without a final answer."

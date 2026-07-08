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

    agent = StockAgent(provider="anthropic", model="claude-sonnet-4-6")
    reply = agent.run("What is NVDA trading at right now?")
    reply = agent.run("And AMD?")   # memory keeps context
    agent.reset()                   # wipe conversation
"""

from core.llm    import LLM
from core.memory import Memory
from core.tools  import ToolRegistry


class Agent:
    system_prompt: str = "You are a helpful assistant."
    max_tool_rounds: int = 5        # safety: max tool calls per user turn

    def __init__(
        self,
        provider:  str = None,
        model:     str = None,
        db_path:   str = None,      # set to enable long-term memory
        window:    int = 20,
        **llm_kwargs,
    ):
        self.llm    = LLM(provider=provider, model=model, system=self.system_prompt, **llm_kwargs)
        self.memory = Memory(db_path=db_path, window=window)
        self.tools  = ToolRegistry()

    # ── Public ────────────────────────────────────────────────────────────────

    def run(self, user_message: str) -> str:
        """Send a message, run tool loop if needed, return final reply."""
        self.memory.add("user", user_message)
        messages = self.memory.messages()

        # If no tools registered — direct reply
        if not self.tools:
            reply = self.llm.chat(messages)
            self.memory.add("assistant", reply)
            return reply

        # Tool loop
        reply = self._tool_loop(messages)
        self.memory.add("assistant", reply)
        return reply

    def reset(self):
        """Wipe conversation history."""
        self.memory.clear()

    # ── Tool loop ─────────────────────────────────────────────────────────────

    def _tool_loop(self, messages: list) -> str:
        """Run LLM → tool calls → LLM until no more tool calls or max rounds."""
        provider = self.llm.provider

        if provider == "anthropic":
            return self._tool_loop_anthropic(messages)
        if provider in ("openai", "deepseek"):
            return self._tool_loop_openai(messages)
        # Ollama: no native tool calling — inject tool descriptions in system prompt
        return self._tool_loop_text(messages)

    def _tool_loop_anthropic(self, messages: list) -> str:
        import anthropic
        import os
        client  = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        schemas = self.tools.schemas("anthropic")
        msgs    = list(messages)

        for _ in range(self.max_tool_rounds):
            resp = client.messages.create(
                model=self.llm.model,
                max_tokens=self.llm.max_tokens,
                system=self.system_prompt,
                tools=schemas,
                messages=msgs,
            )
            if resp.stop_reason == "end_turn":
                text_blocks = [b for b in resp.content if hasattr(b, "text")]
                return text_blocks[0].text if text_blocks else ""

            if resp.stop_reason == "tool_use":
                msgs.append({"role": "assistant", "content": resp.content})
                tool_results = []
                for block in resp.content:
                    if block.type == "tool_use":
                        result = self.tools.call(block.name, block.input)
                        # WARNING: tool_result format follows Anthropic docs but not live-tested
                        # in this repo. Verify with ANTHROPIC_API_KEY set before production use.
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": result,
                        })
                msgs.append({"role": "user", "content": tool_results})
                continue

            # Unexpected stop reason
            break

        return "Max tool rounds reached without a final answer."

    def _tool_loop_openai(self, messages: list) -> str:
        from openai import OpenAI
        import os
        bases   = {"deepseek": "https://api.deepseek.com", "openai": "https://api.openai.com/v1"}
        keys    = {"deepseek": os.getenv("DEEPSEEK_API_KEY"), "openai": os.getenv("OPENAI_API_KEY")}
        client  = OpenAI(base_url=bases[self.llm.provider], api_key=keys[self.llm.provider])
        schemas = self.tools.schemas("openai")
        msgs    = [{"role": "system", "content": self.system_prompt}] + list(messages)

        for _ in range(self.max_tool_rounds):
            resp = client.chat.completions.create(
                model=self.llm.model, messages=msgs, tools=schemas,
                temperature=self.llm.temperature, max_tokens=self.llm.max_tokens,
            )
            msg = resp.choices[0].message
            if not msg.tool_calls:
                return msg.content

            msgs.append(msg)
            for tc in msg.tool_calls:
                import json
                result = self.tools.call(tc.function.name, json.loads(tc.function.arguments))
                msgs.append({"role": "tool", "tool_call_id": tc.id, "content": result})

        return "Max tool rounds reached without a final answer."

    def _tool_loop_text(self, messages: list) -> str:
        """Fallback for models without native tool calling — ReAct-style text loop.
        # WARNING: fragile — depends on model following exact JSON format. Test before use.
        """
        import json, re
        tool_desc = "\n".join(
            f'- {name}: {self.tools._tools[name].__doc__ or ""}\n'
            f'  Call with: {json.dumps({"tool": name, "args": {"param": "value"}})}'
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
                call   = json.loads(m.group())
                name   = call["tool"]
                args   = call.get("args", {})
                result = self.tools.call(name, args)
            except Exception as e:
                result = f"Parse error: {e}"
            msgs.append({"role": "assistant", "content": reply})
            msgs.append({"role": "user",      "content": f"Tool result: {result}"})

        return "Max tool rounds reached without a final answer."

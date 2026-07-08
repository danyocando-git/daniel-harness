"""
Run this before using the harness in any real project.
Each test is independent — a failure tells you exactly which provider or layer broke.

Usage:
    cd ~/daniel-harness
    python -m pytest tests/ -v

    # Or single test:
    python -m pytest tests/test_tools.py::test_tool_registry -v
"""

import pytest
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


# ── ToolRegistry ──────────────────────────────────────────────────────────────

def test_tool_registry_register_and_call():
    from core.tools import ToolRegistry
    reg = ToolRegistry()

    @reg.tool
    def add(a: int, b: int) -> str:
        """Add two numbers."""
        return str(a + b)

    assert reg.call("add", {"a": 2, "b": 3}) == "5"

def test_tool_registry_missing_tool():
    from core.tools import ToolRegistry
    reg = ToolRegistry()
    result = reg.call("nonexistent", {})
    assert "not found" in result

def test_tool_registry_schema_anthropic():
    from core.tools import ToolRegistry
    reg = ToolRegistry()

    @reg.tool
    def get_price(ticker: str) -> str:
        """Get stock price."""
        return "193.50"

    schemas = reg.schemas("anthropic")
    assert len(schemas) == 1
    s = schemas[0]
    assert s["name"] == "get_price"
    assert "ticker" in s["input_schema"]["properties"]
    assert "ticker" in s["input_schema"]["required"]

def test_tool_registry_schema_openai():
    from core.tools import ToolRegistry
    reg = ToolRegistry()

    @reg.tool
    def get_price(ticker: str) -> str:
        """Get stock price."""
        return "193.50"

    schemas = reg.schemas("openai")
    assert schemas[0]["type"] == "function"
    assert schemas[0]["function"]["name"] == "get_price"

def test_tool_exception_handling():
    from core.tools import ToolRegistry
    reg = ToolRegistry()

    @reg.tool
    def broken(x: str) -> str:
        """Always fails."""
        raise ValueError("intentional error")

    result = reg.call("broken", {"x": "test"})
    assert "Error" in result


# ── Memory (short-term) ───────────────────────────────────────────────────────

def test_memory_short_term():
    from core.memory import Memory
    mem = Memory(window=3)
    mem.add("user", "hello")
    mem.add("assistant", "hi")
    msgs = mem.messages()
    assert len(msgs) == 2
    assert msgs[0]["role"] == "user"

def test_memory_window_trim():
    from core.memory import Memory
    mem = Memory(window=2)
    for i in range(10):
        mem.add("user", f"msg {i}")
        mem.add("assistant", f"reply {i}")
    # window=2 keeps last 4 messages (2 turns * 2)
    assert len(mem.messages()) == 4

def test_memory_clear():
    from core.memory import Memory
    mem = Memory()
    mem.add("user", "test")
    mem.clear()
    assert mem.messages() == []


# ── LLM (provider=ollama, no API key needed) ─────────────────────────────────

def test_llm_normalize_string():
    from core.llm import LLM
    llm = LLM(provider="ollama", model="qwen3:14b")
    msgs = llm._normalize("hello")
    assert msgs == [{"role": "user", "content": "hello"}]

def test_llm_normalize_list():
    from core.llm import LLM
    llm = LLM(provider="ollama", model="qwen3:14b")
    original = [{"role": "user", "content": "hello"}]
    assert llm._normalize(original) == original

def test_llm_unknown_provider():
    from core.llm import LLM
    with pytest.raises(ValueError, match="Unknown provider"):
        LLM(provider="fakeprovider")


# ── Integration: LLM.chat via Ollama (requires local Ollama running) ─────────

@pytest.mark.skipif(
    os.getenv("TEST_OLLAMA") != "1",
    reason="Set TEST_OLLAMA=1 to run live Ollama test"
)
def test_llm_chat_ollama_live():
    from core.llm import LLM
    llm = LLM(provider="ollama", model="qwen3:14b")
    reply = llm.chat("Reply with exactly: OK")
    assert isinstance(reply, str)
    assert len(reply) > 0


@pytest.mark.skipif(
    not os.getenv("ANTHROPIC_API_KEY"),
    reason="Set ANTHROPIC_API_KEY to run live Anthropic test"
)
def test_llm_chat_anthropic_live():
    from core.llm import LLM
    llm = LLM(provider="anthropic", model="claude-haiku-4-5-20251001")
    reply = llm.chat("Reply with exactly: OK")
    assert "OK" in reply

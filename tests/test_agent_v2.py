"""Agent: thinking blocks passthrough, refusal, tool errors flagged, MCP tools end to end."""

from unittest.mock import patch

from agents.base import Agent


def _agent_with_tool():
    a = Agent(provider="anthropic", model="claude-opus-5-5")

    @a.tools.tool
    def falla(x: str) -> str:
        """Always fails."""
        raise RuntimeError("boom")

    return a


def test_raw_content_with_thinking_is_sent_back_untouched():
    a = _agent_with_tool()
    raw = [
        {"type": "thinking", "thinking": "", "signature": "sig"},
        {"type": "tool_use", "id": "t1", "name": "falla", "input": {"x": "1"}},
    ]
    seen = []

    def fake(msgs, schemas, system=None):
        seen.append([dict(m) for m in msgs])
        if len(seen) == 1:
            a.llm.last_content = raw
            return "", [{"id": "t1", "name": "falla", "args": {"x": "1"}}], "tool_use"
        a.llm.last_content = None
        return "listo", [], "end_turn"

    with patch.object(a.llm, "chat_with_tools", side_effect=fake):
        assert a.run("hazlo") == "listo"
    second = seen[1]
    assert second[-2] == {"role": "assistant", "content": raw}  # thinking block preserved
    result = second[-1]["content"][0]
    assert result["is_error"] is True and "boom" in result["content"]


def test_refusal_in_tool_loop_returns_message():
    a = _agent_with_tool()
    with patch.object(a.llm, "chat_with_tools", return_value=("", [], "refusal")):
        assert "declined" in a.run("x")


def test_refusal_without_tools_returns_message():
    from core.llm import Refusal

    a = Agent(provider="anthropic")
    with patch.object(a.llm, "chat", side_effect=Refusal("cyber")):
        assert "declined" in a.run("x")


def _demo_server():
    from mcp.server.mcpserver import MCPServer

    srv = MCPServer("demo")

    @srv.tool()
    def sumar(a: int, b: int) -> int:
        """Suma dos números."""
        return a + b

    @srv.tool(name="odoo.estado_pedido")
    def estado(pedido: str) -> str:
        """Estado de un pedido."""
        return f"{pedido}: enviado"

    return srv


def test_mcp_tools_are_registered_and_callable():
    a = Agent(provider="anthropic")
    a.add_mcp(_demo_server())
    try:
        assert set(a.tools.names()) == {"sumar", "odoo_estado_pedido"}  # dot sanitised
        schema = {s["name"]: s for s in a.tools.schemas("anthropic")}["sumar"]
        assert schema["input_schema"]["required"] == ["a", "b"]
        assert schema["description"] == "Suma dos números."
        assert a.tools.call("sumar", {"a": 2, "b": 3}) == "5"
        assert a.tools.call("odoo_estado_pedido", {"pedido": "P1"}) == "P1: enviado"
        out, failed = a.tools.call_checked("sumar", {"a": "x"})
        assert failed and out.startswith("Error")
    finally:
        a.close()


def test_mcp_tool_inside_agent_loop():
    a = Agent(provider="anthropic")
    a.add_mcp(_demo_server(), prefix="m_")
    calls = iter(
        [
            ("", [{"id": "t1", "name": "m_sumar", "args": {"a": 40, "b": 2}}], "tool_use"),
            ("El resultado es 42", [], "end_turn"),
        ]
    )
    captured = []

    def fake(msgs, schemas, system=None):
        captured.append(msgs[-1])
        return next(calls)

    try:
        with patch.object(a.llm, "chat_with_tools", side_effect=fake):
            assert a.run("¿40+2?") == "El resultado es 42"
        assert captured[1]["content"][0]["content"] == "42"
    finally:
        a.close()


def test_tool_returning_text_that_starts_with_error_is_not_flagged():
    """Auditor #6: "Error rate: 2%" is a legitimate result, not a failure."""
    a = Agent(provider="anthropic")

    @a.tools.tool
    def metricas() -> str:
        """Métricas."""
        return "Error rate: 2%"

    calls = iter([("", [{"id": "t1", "name": "metricas", "args": {}}], "tool_use"), ("ok", [], "end_turn")])
    seen = []

    def fake(msgs, schemas, system=None):
        seen.append(msgs[-1])
        return next(calls)

    with patch.object(a.llm, "chat_with_tools", side_effect=fake):
        a.run("x")
    assert "is_error" not in seen[1]["content"][0]


def test_mcp_name_collision_raises():
    """Auditor #4a: 'a.b' and 'a_b' both sanitise to 'a_b' — must not silently overwrite."""
    import pytest
    from mcp.server.mcpserver import MCPServer

    srv = MCPServer("dup")

    @srv.tool(name="a.b")
    def t1() -> str:
        """uno"""
        return "1"

    @srv.tool(name="a_b")
    def t2() -> str:
        """dos"""
        return "2"

    a = Agent(provider="anthropic")
    with pytest.raises(ValueError, match="same as"):
        a.add_mcp(srv)


def test_mcp_tool_name_not_overridable_by_args():
    """Auditor #4b: a tool arg named _n must not redirect the call to another tool."""
    from core.mcp import _caller

    class Conn:
        def call(self, name, args):
            return f"{name}:{sorted(args)}"

    assert _caller(Conn(), "echo")(_n="otra", x=1) == "echo:['_n', 'x']"


def test_mcp_failed_start_leaves_no_orphan_process():
    """Auditor #3: a server that never answers must be killed when startup times out."""
    import shutil
    import subprocess
    import time

    import pytest

    from core.mcp import MCPConnection

    if not shutil.which("sleep") or not shutil.which("pgrep"):
        pytest.skip("needs sleep and pgrep")
    with pytest.raises(TimeoutError):
        MCPConnection(["sleep", "41"], timeout=1)
    time.sleep(0.5)
    alive = subprocess.run(["pgrep", "-f", "sleep 41"], capture_output=True, text=True).stdout.split()
    assert alive == []

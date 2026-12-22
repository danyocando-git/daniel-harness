"""
MCP bridge — use tools from any MCP server as if they were local tools.

MCP (Model Context Protocol) is the standard way to expose tools/data to models. There are ready-made
servers for GitHub, Postgres, filesystems, Odoo, etc. This module connects to one, lists its tools and
registers them in a ToolRegistry, so Agent can call them with no extra code.

Usage:
    from agents.base import Agent

    agent = Agent()
    agent.add_mcp(["npx", "-y", "@modelcontextprotocol/server-filesystem", "/tmp"])   # stdio server
    agent.add_mcp("https://example.com/mcp", prefix="docs_")                          # remote (HTTP) server
    agent.run("List the files in /tmp")
    agent.close()   # stops MCP servers

    # Without an agent:
    from core.mcp import connect_mcp
    conn = connect_mcp(registry, ["python", "my_server.py"])
    ...
    conn.close()

The MCP Python SDK is async; the harness is sync. MCPConnection runs the client on an event loop in a
background thread and keeps the session open until close().
Written against mcp 2.x (FastMCP was renamed MCPServer; attributes are snake_case: input_schema, is_error).
"""

import asyncio
import re
import threading


class MCPConnection:
    def __init__(self, server, timeout: float = 30.0, env: dict = None):
        """server: command list ["npx", "-y", "pkg", ...], a URL string, or an in-process MCPServer."""
        from mcp import Client
        from mcp.client.stdio import StdioServerParameters

        if isinstance(server, (list, tuple)):
            server = StdioServerParameters(command=server[0], args=list(server[1:]), env=env)
        self.timeout = timeout
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self._ready = _ThreadFuture()
        self._stop = None
        self._task = None

        async def main():
            self._task = asyncio.current_task()
            self._stop = asyncio.Event()
            async with Client(server) as client:
                self._ready.set_result(client)
                await self._stop.wait()

        self._main = asyncio.run_coroutine_threadsafe(main(), self._loop)
        self._main.add_done_callback(self._on_main_done)
        try:
            self.client = self._ready.result(timeout)
        except BaseException:
            self._cancel_main()  # don't leave the server process orphaned
            self._shutdown_loop()
            raise

    def _on_main_done(self, fut):
        # If the session dies before it is ready (bad command, server crash), surface the error.
        if fut.cancelled():
            self._ready.set_exception(RuntimeError("MCP session cancelled"))
        elif fut.exception() is not None:
            self._ready.set_exception(fut.exception())

    def list_tools(self) -> list:
        # WARNING: reads only the first page of tools — servers with paginated tool lists are truncated.
        return self._run(self.client.list_tools()).tools

    def call(self, name: str, args: dict) -> str:
        """Call a tool; returns its text. Raises RuntimeError if the server reports an error, TimeoutError
        if it takes longer than `timeout` (ToolRegistry turns both into a flagged error for the model)."""
        try:
            result = self._run(self.client.call_tool(name, args))
        except TimeoutError:
            raise TimeoutError(f"MCP tool '{name}' did not answer within {self.timeout}s") from None
        text = "\n".join(getattr(block, "text", None) or f"[{block.type} content]" for block in result.content)
        if result.is_error:
            raise RuntimeError(text)
        return text

    def close(self):
        """Idempotent: safe to call twice."""
        if self._stop is not None and not self._main.done():
            self._loop.call_soon_threadsafe(self._stop.set)
            try:
                self._main.result(self.timeout)
            except Exception:  # noqa: BLE001 — closing must not raise
                self._cancel_main()
        self._shutdown_loop()

    def _run(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(self.timeout)

    def _cancel_main(self):
        """Cancel the session task and wait for it to unwind (closes the client and its subprocess)."""
        if self._main.done() or not self._loop.is_running():
            return

        async def cancel():
            if self._task is not None and not self._task.done():
                self._task.cancel()
                try:
                    await self._task
                except BaseException:  # noqa: BLE001 — cancellation is expected here
                    pass

        try:
            # mcp needs ~2 s to terminate the stdio subprocess; give it a grace period of its own.
            asyncio.run_coroutine_threadsafe(cancel(), self._loop).result(max(self.timeout, 10))
        except Exception:  # noqa: BLE001 — best effort
            self._main.cancel()

    def _shutdown_loop(self):
        if self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(self.timeout)
        if not self._loop.is_running() and not self._loop.is_closed():
            self._loop.close()


class _ThreadFuture:
    """Minimal thread-safe one-shot result (avoids concurrent.futures import noise)."""

    def __init__(self):
        self._event = threading.Event()
        self._value = None
        self._error = None

    def set_result(self, value):
        if not self._event.is_set():
            self._value = value
            self._event.set()

    def set_exception(self, error):
        if not self._event.is_set():
            self._error = error
            self._event.set()

    def result(self, timeout):
        if not self._event.wait(timeout):
            raise TimeoutError("MCP server did not start in time")
        if self._error is not None:
            raise self._error
        return self._value


_VALID = re.compile(r"[^a-zA-Z0-9_-]")


def connect_mcp(registry, server, prefix: str = "", timeout: float = 30.0, env: dict = None) -> MCPConnection:
    """Connect to an MCP server and register all its tools in `registry`. Returns the connection."""
    conn = MCPConnection(server, timeout=timeout, env=env)
    try:
        tools = conn.list_tools()
        names = {}
        for tool in tools:
            # Tool names must match ^[a-zA-Z0-9_-]{1,64}$ for Anthropic/OpenAI
            name = _VALID.sub("_", f"{prefix}{tool.name}")[:64]
            if name in names or name in registry.names():
                other = names.get(name, "an already registered tool")
                raise ValueError(f"MCP tool '{tool.name}' maps to '{name}', same as {other!r}. Use a prefix.")
            names[name] = tool.name
        for tool in tools:
            name = _VALID.sub("_", f"{prefix}{tool.name}")[:64]
            registry.register_schema(
                name,
                _caller(conn, tool.name),
                tool.description or "",
                tool.input_schema or {"type": "object", "properties": {}},
            )
    except BaseException:
        conn.close()
        raise
    return conn


def _caller(conn: MCPConnection, tool_name: str):
    """Bind the tool name in a closure — not as a default argument, which a tool arg could override."""

    def call(**kwargs):
        return conn.call(tool_name, kwargs)

    return call

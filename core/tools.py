"""
Tool registry — register Python functions as callable tools for agents.

A tool is any function. Register it, and the agent can decide when to call it.
The registry handles the schema generation (for LLM tool-calling APIs) and dispatch.

Usage:
    from core.tools import ToolRegistry

    registry = ToolRegistry()

    @registry.tool
    def get_stock_price(ticker: str) -> str:
        \"\"\"Get the current price of a stock ticker.\"\"\"
        import yfinance as yf
        return str(yf.Ticker(ticker).fast_info["last_price"])

    @registry.tool
    def search_web(query: str) -> str:
        \"\"\"Search the web and return a summary.\"\"\"
        ...

    # Get all tools as Anthropic-compatible schema
    schemas = registry.schemas(provider="anthropic")

    # Dispatch a tool call (from LLM response)
    result = registry.call("get_stock_price", {"ticker": "NVDA"})

    # List registered tools
    print(registry.names())
"""

import inspect
import re
from typing import Callable, Optional

_ARG_LINE = re.compile(r"^\s*(\w+)(\s*\([^)]*\))?:\s*(.+)$")


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, Callable] = {}
        # Tools that bring their own JSON schema (e.g. from an MCP server): name -> (description, input_schema)
        self._raw: dict[str, tuple] = {}

    # ── Registration ──────────────────────────────────────────────────────────

    def tool(self, fn: Callable) -> Callable:
        """Decorator — register a function as a tool."""
        self._tools[fn.__name__] = fn
        return fn

    def register(self, fn: Callable, name: Optional[str] = None):
        """Register a function programmatically (without decorator)."""
        self._tools[name or fn.__name__] = fn

    def register_schema(self, name: str, fn: Callable, description: str, input_schema: dict):
        """Register a tool with an explicit JSON schema instead of deriving it from the signature.

        fn receives the arguments as keyword args. Used by core.mcp for tools from MCP servers.
        """
        self._tools[name] = fn
        self._raw[name] = (description, input_schema)

    # ── Dispatch ──────────────────────────────────────────────────────────────

    def call(self, name: str, args: dict) -> str:
        """Call a tool by name with a dict of arguments. Returns str result."""
        return self.call_checked(name, args)[0]

    def call_checked(self, name: str, args: dict) -> tuple:
        """Like call(), but returns (result, failed). failed=True only if the tool raised or doesn't exist —
        a tool that legitimately returns "Error rate: 2%" is not a failure."""
        if name not in self._tools:
            return f"Error: tool '{name}' not found. Available: {self.names()}", True
        try:
            return str(self._tools[name](**args)), False
        except Exception as e:
            return f"Error calling '{name}': {type(e).__name__}: {e}", True

    # ── Schema generation ─────────────────────────────────────────────────────

    def schemas(self, provider: str = "anthropic") -> list:
        """Return tool schemas for the given provider's tool-calling format."""
        if provider == "anthropic":
            return [self._anthropic_schema(name, fn) for name, fn in self._tools.items()]
        if provider in ("openai", "deepseek"):
            return [self._openai_schema(name, fn) for name, fn in self._tools.items()]
        raise ValueError(f"Unknown provider '{provider}'. Options: anthropic, openai, deepseek")

    # ── Introspection ─────────────────────────────────────────────────────────

    def names(self) -> list:
        return list(self._tools.keys())

    def __len__(self):
        return len(self._tools)

    # ── Internal ──────────────────────────────────────────────────────────────

    def _params(self, fn: Callable) -> dict:
        """Extract parameter schema from function signature and docstring."""
        sig = inspect.signature(fn)
        hints = fn.__annotations__
        arg_docs = self._parse_arg_docs(fn.__doc__ or "")
        props = {}
        required = []
        for name, param in sig.parameters.items():
            if name == "self":
                continue
            py_type = hints.get(name, str)
            prop = {"type": self._py_to_json(py_type)}
            if name in arg_docs:
                prop["description"] = arg_docs[name]
            props[name] = prop
            if param.default is inspect.Parameter.empty:
                required.append(name)
        return {"properties": props, "required": required}

    def _parse_arg_docs(self, doc: str) -> dict:
        """Parse a Google-style 'Args:' block into {param_name: description}.
        Returns {} if the docstring has no Args: section — tool-calling still
        works, it just falls back to the bare type with no per-param hint."""
        if not doc:
            return {}
        lines = doc.splitlines()
        starts = [i for i, line in enumerate(lines) if line.strip() in ("Args:", "Arguments:")]
        if not starts:
            return {}
        descriptions: dict = {}
        current = None
        for line in lines[starts[0] + 1 :]:
            if not line.strip():
                continue
            if line.strip().endswith(":") and line == line.lstrip():
                break  # reached the next top-level section (Returns:, Raises:, ...)
            match = _ARG_LINE.match(line)
            if match:
                current = match.group(1)
                descriptions[current] = match.group(3).strip()
            elif current:
                descriptions[current] += " " + line.strip()
        return descriptions

    def _py_to_json(self, py_type) -> str:
        import types as _types
        import typing

        # Unwrap Optional[X]/Union[X,None] — both typing.Optional and PEP-604 (int | None)
        if isinstance(py_type, _types.UnionType) or typing.get_origin(py_type) is typing.Union:
            args = [a for a in typing.get_args(py_type) if a is not type(None)]
            py_type = args[0] if args else str
        # Handle generics: list[str], dict[str, Any], etc.
        origin = typing.get_origin(py_type)
        if origin in (list, tuple):
            return "array"
        if origin is dict:
            return "object"
        return {str: "string", int: "integer", float: "number", bool: "boolean", list: "array", dict: "object"}.get(
            py_type, "string"
        )

    def _anthropic_schema(self, name: str, fn: Callable) -> dict:
        if name in self._raw:
            desc, schema = self._raw[name]
            return {"name": name, "description": desc, "input_schema": schema}
        p = self._params(fn)
        return {
            "name": name,
            "description": (fn.__doc__ or "").strip(),
            "input_schema": {
                "type": "object",
                "properties": p["properties"],
                "required": p["required"],
            },
        }

    def _openai_schema(self, name: str, fn: Callable) -> dict:
        if name in self._raw:
            desc, schema = self._raw[name]
            return {"type": "function", "function": {"name": name, "description": desc, "parameters": schema}}
        p = self._params(fn)
        return {
            "type": "function",
            "function": {
                "name": name,
                "description": (fn.__doc__ or "").strip(),
                "parameters": {
                    "type": "object",
                    "properties": p["properties"],
                    "required": p["required"],
                },
            },
        }

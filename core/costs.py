"""
Cost tracking — turn token usage into money.

Usage:
    from core.costs import CostTracker, cost
    tracker = CostTracker()
    llm = LLM(tracker=tracker)          # every call is recorded automatically
    llm.chat("...")
    print(tracker.summary())             # per model: calls, tokens, USD
    cost("claude-opus-5-5", llm.last_usage)  # one call

Prices in USD per million tokens: (input, output, cache_read). Cache writes = 1.25 × input (5-minute TTL).
Source: claude-api skill model table, cached 2026-11-03. Prices change — re-check before quoting them.
"""

# WARNING: prices change every few months and are not fetched live. Unknown models cost 0 (silently).
PRICES = {
    "claude-fable-5-2": (8.00, 40.00, 0.20),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-opus-5": (5.00, 25.00, 0.50),  # cache_read inferred as 0.1 × input
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-sonnet-5": (2.00, 10.00, 0.20),  # cache_read inferred as 0.1 × input
    "claude-sonnet-4-6": (3.00, 15.00, 0.30),
    # Haiku 5.5: prompts > 100K tokens cost $0.50/$2.50 — not modelled. cache_read inferred as 0.1 × input.
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}
CACHE_WRITE_MULTIPLIER = 1.25


def cost(model: str, usage: dict) -> float:
    """USD for one call. usage = LLM.last_usage."""
    pin, pout, pcache = PRICES.get(model, (0.0, 0.0, 0.0))
    return (
        usage.get("input_tokens", 0) * pin
        + usage.get("output_tokens", 0) * pout
        + usage.get("cache_read_tokens", 0) * pcache
        + usage.get("cache_write_tokens", 0) * pin * CACHE_WRITE_MULTIPLIER
    ) / 1e6


class CostTracker:
    def __init__(self):
        self.calls = []  # {"model", "label", usage..., "usd"}

    def add(self, model: str, usage: dict, label: str = None) -> float:
        usd = cost(model, usage)
        self.calls.append({"model": model, "label": label or model, **usage, "usd": usd})
        return usd

    def total(self) -> float:
        return sum(c["usd"] for c in self.calls)

    def by_label(self) -> dict:
        out = {}
        for c in self.calls:
            row = out.setdefault(c["label"], {"calls": 0, "input_tokens": 0, "output_tokens": 0, "usd": 0.0})
            row["calls"] += 1
            row["input_tokens"] += (
                c.get("input_tokens", 0) + c.get("cache_read_tokens", 0) + c.get("cache_write_tokens", 0)
            )
            row["output_tokens"] += c.get("output_tokens", 0)
            row["usd"] += c["usd"]
        return out

    def summary(self) -> str:
        lines = [f"{'label':<22} {'calls':>6} {'in':>9} {'out':>9} {'USD':>9}"]
        for label, r in self.by_label().items():
            lines.append(f"{label:<22} {r['calls']:>6} {r['input_tokens']:>9} {r['output_tokens']:>9} {r['usd']:>9.4f}")
        lines.append(f"{'TOTAL':<22} {'':>6} {'':>9} {'':>9} {self.total():>9.4f}")
        return "\n".join(lines)

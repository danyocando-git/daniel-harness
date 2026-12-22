"""Tests de core/llm.py — temperature opcional y last_usage (sin red)."""

from unittest.mock import MagicMock, patch

from core.llm import LLM


def _fake_anthropic_resp():
    resp = MagicMock()
    block = MagicMock(text="hola")
    block.type = "text"
    resp.content = [block]
    resp.stop_reason = "end_turn"
    resp.usage.input_tokens, resp.usage.output_tokens = 12, 3
    resp.usage.cache_read_input_tokens = resp.usage.cache_creation_input_tokens = 0
    return resp


def test_anthropic_no_envia_temperature_por_defecto_y_registra_usage():
    with patch("anthropic.Anthropic") as cls:
        cls.return_value.messages.create.return_value = _fake_anthropic_resp()
        llm = LLM(provider="anthropic", model="claude-opus-5-5")
        assert llm.chat("hi") == "hola"
        kwargs = cls.return_value.messages.create.call_args.kwargs
        assert "temperature" not in kwargs
        assert llm.last_usage["input_tokens"] == 12 and llm.last_usage["output_tokens"] == 3


def test_anthropic_envia_temperature_si_se_pide():
    with patch("anthropic.Anthropic") as cls:
        cls.return_value.messages.create.return_value = _fake_anthropic_resp()
        LLM(provider="anthropic", model="claude-sonnet-4-6", temperature=0.2).chat("hi")
        assert cls.return_value.messages.create.call_args.kwargs["temperature"] == 0.2


def _resp(blocks, stop="end_turn", cache_read=0, cache_write=0):
    resp = MagicMock()
    resp.content = blocks
    resp.stop_reason = stop
    resp.usage.input_tokens, resp.usage.output_tokens = 100, 20
    resp.usage.cache_read_input_tokens, resp.usage.cache_creation_input_tokens = cache_read, cache_write
    return resp


def _block(type_, **kw):
    b = MagicMock()
    b.type = type_
    for k, v in kw.items():
        setattr(b, k, v)
    return b


def test_default_model_and_max_tokens():
    llm = LLM(provider="anthropic")
    assert llm.max_tokens == 16000
    import os

    if not os.getenv("LLM_MODEL"):
        assert llm.model == "claude-sonnet-5-5"


def test_chat_ignores_thinking_blocks_and_keeps_raw_content():
    blocks = [_block("thinking", thinking=""), _block("text", text="hola")]
    with patch("anthropic.Anthropic") as cls:
        cls.return_value.messages.create.return_value = _resp(blocks)
        llm = LLM(provider="anthropic", model="claude-opus-5-5")
        assert llm.chat("hi") == "hola"
        assert llm.last_content is blocks


def test_refusal_raises():
    from core.llm import Refusal

    r = _resp([], stop="refusal")
    r.stop_details.category, r.stop_details.explanation = "cyber", "no"
    with patch("anthropic.Anthropic") as cls:
        cls.return_value.messages.create.return_value = r
        try:
            LLM(provider="anthropic", model="claude-opus-5-5").chat("hi")
            assert False, "should raise"
        except Refusal as e:
            assert e.category == "cyber"


def test_json_sends_output_config_and_parses():
    schema = {
        "type": "object",
        "properties": {"a": {"type": "integer"}},
        "required": ["a"],
        "additionalProperties": False,
    }
    with patch("anthropic.Anthropic") as cls:
        cls.return_value.messages.create.return_value = _resp([_block("text", text='{"a": 3}')])
        out = LLM(provider="anthropic", model="claude-opus-5-5", effort="low").json("x", schema)
        kwargs = cls.return_value.messages.create.call_args.kwargs
        assert out == {"a": 3}
        assert kwargs["output_config"] == {"format": {"type": "json_schema", "schema": schema}, "effort": "low"}


def test_cache_flag_and_cache_usage():
    with patch("anthropic.Anthropic") as cls:
        cls.return_value.messages.create.return_value = _resp([_block("text", text="ok")], cache_read=900)
        llm = LLM(provider="anthropic", model="claude-opus-5-5", cache=True)
        llm.chat("hi", system="big manual")
        assert cls.return_value.messages.create.call_args.kwargs["cache_control"] == {"type": "ephemeral"}
        assert llm.last_usage["cache_read_tokens"] == 900


def test_tracker_records_every_call():
    from core.costs import CostTracker

    t = CostTracker()
    with patch("anthropic.Anthropic") as cls:
        cls.return_value.messages.create.return_value = _resp([_block("text", text="ok")])
        llm = LLM(provider="anthropic", model="claude-opus-5-5", tracker=t)
        llm.chat("a")
        llm.chat("b")
    assert len(t.calls) == 2
    # 2 calls × (100 in × $4 + 20 out × $20) / 1e6 = 2 × 0.0008 = 0.0016
    assert abs(t.total() - 0.0016) < 1e-12


def test_anthropic_sdk_retries_are_not_doubled():
    """Anthropic/OpenAI rely on the SDK's own retries; our _retry wraps only Ollama."""
    calls = {"n": 0}

    def boom(**kw):
        calls["n"] += 1
        raise ConnectionError("down")

    with patch("anthropic.Anthropic") as cls:
        cls.return_value.messages.create.side_effect = boom
        try:
            LLM(provider="anthropic", model="claude-opus-5-5").chat("hi")
        except ConnectionError:
            pass
    assert calls["n"] == 1


def test_deepseek_max_tokens_capped():
    """Auditor #2: deepseek-chat rejects max_tokens > 8192."""
    with patch("openai.OpenAI") as cls:
        r = MagicMock()
        r.choices[0].message.content, r.choices[0].message.tool_calls = "ok", None
        r.choices[0].message.refusal = None
        r.choices[0].finish_reason = "stop"
        r.usage.prompt_tokens, r.usage.completion_tokens = 1, 1
        cls.return_value.chat.completions.create.return_value = r
        LLM(provider="deepseek", model="deepseek-chat").chat("hi")
        assert cls.return_value.chat.completions.create.call_args.kwargs["max_tokens"] == 8192


def test_json_empty_response_has_clear_error():
    import pytest

    with patch("anthropic.Anthropic") as cls:
        cls.return_value.messages.create.return_value = _resp([])
        with pytest.raises(ValueError, match="Empty response"):
            LLM(provider="anthropic", model="claude-opus-5-5").json("x", {"type": "object"})

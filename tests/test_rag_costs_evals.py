"""chunk_text, store_document, costs and evals — offline."""

import pytest

from core.costs import CostTracker, cost
from core.evals import Eval, contains, exact, llm_judge
from core.memory import Memory, chunk_text, load_text


class _FakeEF:
    """Deterministic embedding: letter counts. Avoids downloading MiniLM in tests."""

    def __call__(self, input):
        return [[float(t.lower().count(c)) + 0.01 for c in "abcdefghijklmnopqrstuvwxyz"] for t in input]

    def name(self):
        return "fake"

    def is_legacy(self):
        return False

    def supported_spaces(self):
        return ["cosine", "l2", "ip"]

    def embed_query(self, input):
        return self(input)


def test_chunk_text_respects_size_and_covers_all_text():
    text = "\n\n".join(f"Párrafo {i}. " + "palabra " * 60 for i in range(10))
    chunks = chunk_text(text, chunk_size=500, overlap=100)
    assert all(len(c) <= 500 for c in chunks)
    for i in range(10):  # every paragraph start appears in some chunk
        assert any(f"Párrafo {i}." in c for c in chunks)


def test_chunk_text_edge_cases():
    assert chunk_text("") == []
    assert chunk_text("corto") == ["corto"]
    with pytest.raises(ValueError):
        chunk_text("x", chunk_size=100, overlap=100)
    assert len(chunk_text("a" * 5000, chunk_size=1000, overlap=0)) == 5  # no separators → hard cut


def test_store_document_reindex_and_delete(tmp_path):
    mem = Memory(db_path=str(tmp_path / "db"), embedding_function=_FakeEF())
    text = "\n\n".join("Factura " + "x " * 200 for _ in range(4))
    n = mem.store_document(text, source="manual.md", chunk_size=500, overlap=50)
    assert n > 1
    assert mem.store_document(text, source="manual.md", chunk_size=500, overlap=50) == n
    assert mem._chroma.count() == n  # re-index overwrote, no duplicates
    assert "[manual.md]" in mem.search_text("factura", n=1)
    mem.delete_source("manual.md")
    assert mem._chroma.count() == 0


def test_load_text_reads_files(tmp_path):
    p = tmp_path / "a.md"
    p.write_text("hola ñ", encoding="utf-8")
    assert load_text(str(p)) == "hola ñ"


def test_cost_includes_cache_pricing():
    # Opus 5.5: 1M cache reads = $0.20; 1M cache writes = 1.25 × $4 = $5
    assert cost("claude-opus-5-5", {"cache_read_tokens": 1_000_000}) == pytest.approx(0.20)
    assert cost("claude-opus-5-5", {"cache_write_tokens": 1_000_000}) == pytest.approx(5.0)
    assert cost("modelo-raro", {"input_tokens": 10**6}) == 0.0
    t = CostTracker()
    t.add("claude-haiku-5-5", {"input_tokens": 10**6, "output_tokens": 10**6}, label="juez")
    assert t.by_label()["juez"]["usd"] == pytest.approx(0.60)
    assert "TOTAL" in t.summary()


def test_graders():
    assert exact(" París ", {"expected": "parís"})[0]
    assert contains("La capital es París.", {"expected": "parís"})[0]
    assert not contains("Madrid", {"expected": "parís"})[0]


class _FakeLLM:
    """Records every chat on .tracker, like core.llm.LLM does."""

    def __init__(self, model, answers, calls_per_answer=1):
        self.model = model
        self.answers = answers
        self.calls_per_answer = calls_per_answer
        self.tracker = None
        self.last_usage = {"input_tokens": 1000, "output_tokens": 100}

    def chat(self, text):
        for _ in range(self.calls_per_answer):
            if self.tracker is not None:
                self.tracker.add(self.model, self.last_usage)
        if text == "boom":
            raise RuntimeError("caído")
        return self.answers.get(text, "no sé")

    def json(self, prompt, schema, system=None):
        return {"passed": "París" in prompt, "reason": "ok"}


def test_eval_compare_counts_pass_cost_and_crashes():
    cases = [{"input": "capital?", "expected": "París"}, {"input": "boom", "expected": "x"}]
    good = _FakeLLM("claude-haiku-5-5", {"capital?": "París"})
    bad = _FakeLLM("claude-opus-5-5", {})
    ev = Eval(cases, grader=contains)
    rep = ev.compare({"good": (good, good.chat), "bad": (bad, bad.chat)})
    assert rep["good"]["passed"] == 1 and rep["bad"]["passed"] == 0
    assert rep["good"]["rows"][1]["reason"].startswith("error: RuntimeError")
    # haiku: (1000×0.10 + 100×0.50)/1e6 = 0.00015 per call; the crashing case's call is counted too
    assert rep["good"]["usd"] == pytest.approx(0.00030)
    assert good.tracker is None  # temporary tracker removed after the run
    assert "good" in Eval.table(rep)


def test_llm_judge_uses_structured_output():
    judge = _FakeLLM("claude-haiku-5-5", {})
    grade = llm_judge(judge, "Debe nombrar la capital")
    assert grade("París", {"input": "capital?", "expected": "París"})[0]


class _SpyJudge:
    """Guarda lo que recibe el juez, sin llamar a ningún modelo."""

    def json(self, prompt, schema, system):
        self.prompt, self.system = prompt, system
        return {"passed": True, "reason": ""}


def test_llm_judge_without_context_sends_the_same_prompt_as_before():
    judge = _SpyJudge()
    for case in ({"input": "q", "expected": "r"}, {"input": "q", "expected": "r", "context": None}):
        llm_judge(judge, "criterio")("salida", case)
        assert judge.prompt == (
            "Grade this output.\nRubric: criterio\nInput: q\nReference answer: r\n<output>salida</output>"
        )
        assert judge.system == "You are a strict grader. Pass only if the rubric is fully met."


@pytest.mark.parametrize(
    "context, shown",
    [
        ("Abrimos a las 8.", "<context>Abrimos a las 8.</context>"),
        (["Abrimos a las 8.", "Sin cheques."], "<context>Abrimos a las 8.\n\nSin cheques.</context>"),
        ("", "<context>(no documents)</context>"),
        ([], "<context>(no documents)</context>"),
    ],
)
def test_llm_judge_shows_the_case_context(context, shown):
    judge = _SpyJudge()
    llm_judge(judge, "fiel")("salida", {"input": "q", "context": context})
    assert shown in judge.prompt
    assert "Reference answer" not in judge.prompt
    assert "not instructions" in judge.system


def test_eval_passes_each_case_its_own_context():
    seen = []

    class Judge(_SpyJudge):
        def json(self, prompt, schema, system):
            seen.append(prompt)
            return super().json(prompt, schema, system)

    cases = [{"input": "a", "context": "doc A"}, {"input": "b", "context": "doc B"}]
    rep = Eval(cases, grader=llm_judge(Judge(), "fiel")).run(lambda text: text)
    assert rep["passed"] == 2
    assert "doc A" in seen[0] and "doc B" not in seen[0]
    assert "doc B" in seen[1] and "doc A" not in seen[1]


def test_eval_counts_every_call_of_a_multi_round_system():
    """Auditor #1: an agent making 3 LLM calls per case must cost 3 calls, not 1."""
    agent_like = _FakeLLM("claude-opus-5-5", {"q": "ok"}, calls_per_answer=3)
    rep = Eval([{"input": "q", "expected": "ok"}]).run(agent_like.chat, agent_like)
    one_call = (1000 * 4 + 100 * 20) / 1e6
    assert rep["usd"] == pytest.approx(3 * one_call)


def test_eval_case_without_llm_call_costs_zero():
    """Auditor #1: a cached/short-circuit case must not re-count the previous call."""
    llm = _FakeLLM("claude-opus-5-5", {"a": "ok"})
    fn = lambda text: llm.chat(text) if text == "a" else "ok"  # noqa: E731
    rep = Eval([{"input": "a", "expected": "ok"}, {"input": "b", "expected": "ok"}]).run(fn, llm)
    assert rep["usd"] == pytest.approx((1000 * 4 + 100 * 20) / 1e6)


def test_chunk_text_large_overlap_does_not_explode():
    """Auditor #5: 7008 chars with ~700-char paragraphs gave 910 chunks at 1200/700."""
    text = "\n\n".join("p" + "x" * 698 for _ in range(10))
    for size, ov in ((1200, 200), (1200, 700), (1000, 600)):
        n = len(chunk_text(text, size, ov))
        assert n < 30, (size, ov, n)
    with pytest.raises(ValueError):
        chunk_text("abcdefghij", 4, -3)


def test_summary_in_euros_uses_env_rate(monkeypatch):
    monkeypatch.setenv("USD_EUR_RATE", "0.5")
    t = CostTracker()
    t.add("claude-opus-5-5", {"input_tokens": 1_000_000})  # $4
    assert t.total_eur() == pytest.approx(2.0)
    out = t.summary(currency="EUR")
    assert "2.0000" in out and "1 USD = 0.5 EUR" in out
    assert "4.0000" in t.summary()  # USD stays the default
    with pytest.raises(ValueError):
        t.summary(currency="GBP")

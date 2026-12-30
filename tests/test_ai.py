"""The research assistant: search, read-only tools, the MCP server and the answer checker. No outside network and no real Claude calls."""
import asyncio, json, os, subprocess, sys
import pytest
from kalshiquant.ai import embed, search, tools
from kalshiquant.config import ROOT


def test_splitting_keeps_headings_and_every_line():
    p = search.split("# A\nx\n## B\n" + "row of text\n" * 400 + "```\n# not a heading\n```\n## C\nz", "f.md")
    assert p[0] == dict(file="f.md", heading="A", text="x") and p[-1]["heading"] == "A > C"
    assert sum(q["text"].count("row of text") for q in p) == 400 and all(len(q["text"]) <= search.SIZE + 20 for q in p)


def test_only_public_documents_are_searchable():
    files = {p["file"] for p in search.passages()}
    assert files and all(f == "README.md" or f.startswith("docs/") and f.endswith(".md") for f in files)


def test_keyword_search_works_without_the_model(monkeypatch):
    monkeypatch.setattr(embed, "model", lambda: None)
    assert "RISK_POLICY" in search.search("total open risk per day, quarter Kelly")[0]["file"]
    assert search.rank("zzzz qqqq") == []


def test_every_labelled_question_points_at_a_real_passage(monkeypatch):
    monkeypatch.setattr(embed, "model", lambda: None)
    r = search.evaluate()
    assert all(v[part]["questions"] == 20 for v in r["methods"].values() for part in ("choose", "score"))


def test_a_changed_model_file_is_never_opened(tmp_path, monkeypatch):
    pytest.importorskip("onnxruntime")
    for n in embed.FILES:
        (tmp_path / n).write_bytes(b"other")
    monkeypatch.setattr(embed, "DIR", tmp_path)
    embed.model.cache_clear()
    assert embed.model() is None
    embed.model.cache_clear()


def test_answers_are_cut_to_size():
    s = tools.out(dict(a=[dict(x="y" * 200)] * 5000))
    assert len(s) <= tools.LIMIT and "left out" in json.loads(s)["a"][-1]
    assert json.loads(tools.out(dict(x=float("nan"), y=float("inf")))) == dict(x=None, y=None)


@pytest.mark.parametrize("market", ["../../README", "metrics", "", "nfl/../weather"])
def test_unknown_market_cannot_open_other_files(market):
    assert "error" in json.loads(tools.test_results(market))


def test_check_trade_says_when_the_dashboard_is_off(monkeypatch):
    monkeypatch.setattr(tools, "LOCAL", "http://127.0.0.1:9")
    assert "not running" in tools.check_trade("X", "yes")


def test_market_tools_search_and_price(monkeypatch):
    e = dict(event="E1", series="S", category="Economics", title="Gas prices in January", sub="", volume24=3, markets=[dict(ticker="E1-A", name="Above 3", bid=.4, ask=.45, volume24=3, closes="x")])
    monkeypatch.setattr(tools.markets, "universe", lambda info: dict(ts=0, events=[e]))
    r = json.loads(tools.find_markets("gas january"))
    assert r["open_events"] == 1 and r["matches"][0]["busiest"][0]["ticker"] == "E1-A"

    class Api:
        def __init__(self, rate): pass
        def get(self, path, **p):
            return {"/markets/E1-A": dict(market=dict(ticker="E1-A", title="Gas", yes_bid_dollars="0.4000", yes_ask_dollars="0.4500", status="active")),
                    "/markets/E1-A/orderbook": dict(orderbook_fp=dict(yes_dollars=[["0.3900", "5"], ["0.4000", "7"]], no_dollars=None)),
                    "/events/E1": dict(event=dict(title="Gas", markets=[dict(ticker="E1-A", status="active")]))}.get(path)
    monkeypatch.setattr(tools, "Kalshi", Api)
    r = json.loads(tools.market_prices(" e1-a "))
    assert (r["bid"], r["ask"]) == (.4, .45) and r["yes_bids"][0] == ["0.4000", "7"] and r["no_bids"] == []
    assert json.loads(tools.market_prices("E1"))["contracts"][0]["ticker"] == "E1-A"
    assert "error" in json.loads(tools.market_prices("NOPE")) and "error" in json.loads(tools.market_prices("../series"))


# ---------- needs the optional packages
def fake(*replies):
    pytest.importorskip("langgraph")
    core = pytest.importorskip("langchain_core.language_models.fake_chat_models")
    seen = []

    class Fake(core.GenericFakeChatModel):
        def bind_tools(self, tools, **k):
            return self

        def _generate(self, messages, *a, **k):
            seen.append([m.content for m in messages])
            return super()._generate(messages, *a, **k)
    return Fake(messages=iter(replies)), seen


def call(name, n=1, **args):
    from langchain_core.messages import AIMessage
    return AIMessage("", tool_calls=[dict(name=name, args=args, id=str(n))])


def lookup(q: str) -> str:
    """Look something up."""
    return json.dumps(dict(roi=-0.0429, bets=2458, lo=-0.11, miss=58.5))


def run(model):
    from langchain_core.messages import HumanMessage
    from kalshiquant.ai.analyst import build
    return build(model, [lookup]).invoke(dict(messages=[HumanMessage("How did it do?")], rounds=0, revisions=0), dict(recursion_limit=40))


needs = pytest.mark.skipif(not __import__("importlib.util").util.find_spec("langgraph"), reason="optional AI packages are not installed")


@needs
def test_supported_numbers_pass():
    s = run(fake(call("lookup", q="x"), "It made 2,458 bets and returned -4.3%, or -4.29% exactly. The miss was 58.5.")[0])
    assert s["unsupported"] == [] and s["revisions"] == 0 and "2,458" in s["answer"]


@needs
def test_an_invented_number_is_sent_back_then_flagged():
    s = run(fake(call("lookup", q="x"), "It returned +31%.", "It returned -4.3%.")[0])
    assert s["revisions"] == 1 and s["answer"] == "It returned -4.3%."
    s = run(fake(call("lookup", q="x"), "It returned +31%.", "Still 31%.")[0])
    assert s["unsupported"] == ["31%"] and "do not rely on: 31%" in s["answer"]


@needs
def test_the_conversation_only_grows():
    m, seen = fake(call("lookup", q="x"), "It returned +31%.", "It returned -4.3%.")
    run(m)
    assert len(seen) == 3 and all(b[:len(a)] == a for a, b in zip(seen, seen[1:]))


@needs
def test_endless_lookups_stop():
    m, seen = fake(*[call("lookup", n, q="x") for n in range(20)])
    assert "too many lookups" in run(m)["answer"] and len(seen) < 10


@needs
def test_a_tool_that_does_not_exist_does_nothing():
    assert run(fake(call("place_order", q="x"), "I cannot do that.")[0])["answer"] == "I cannot do that."


@needs
def test_a_refusal_is_not_shown_as_an_answer():
    from langchain_core.messages import AIMessage
    s = run(fake(AIMessage("partial", response_metadata=dict(stop_reason="refusal")))[0])
    assert s["answer"].startswith("No answer") and "partial" not in s["answer"]


@needs
def test_nothing_is_sent_to_a_tracing_service():
    code = "import kalshiquant.ai.analyst; from langsmith.utils import tracing_is_enabled as t; print(t())"
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, env=os.environ | {"LANGSMITH_TRACING": "true", "LANGCHAIN_TRACING_V2": "true"})
    assert r.stdout.strip() == "False", r.stderr


@needs
def test_the_claude_request_fits_the_current_model(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder")
    from langchain_core.messages import HumanMessage
    from kalshiquant.ai.analyst import claude
    p = claude()._get_request_payload([HumanMessage("hi")])  # built, never sent
    assert p["model"] == "claude-opus-5-6" and p["thinking"]["type"] == "adaptive" and p["output_config"]["effort"] == "medium"
    assert not {"temperature", "top_p", "top_k", "tool_choice"} & set(p)


@needs
def test_mcp_server_offers_only_read_only_tools():
    mcp = pytest.importorskip("mcp")
    from kalshiquant.ai.mcp_server import build

    async def go():
        async with mcp.Client(build()) as c:
            return (await c.list_tools()).tools, await c.call_tool("search_docs", dict(query="risk limits per day"))
    listed, r = asyncio.run(go())
    assert {t.name for t in listed} == {f.__name__ for f in tools.TOOLS} and all(t.annotations.read_only_hint for t in listed)
    assert "RISK_POLICY" in r.content[0].text

"""v2.46.0 (2026-12-02) — Amazon Ergo 1.0 (Global, US) and the "Amazon" provider group (Nova 2.0 Lite + Ergo 1.0).

User request 2026-12-02: "amazon,aws를 만들고 그 하위에 Nova 2.0 Lite, Ergo를 추가합니다. 모든 기능에 ergo를 추가합니다."
Decisions the same day: the group is shown as "Amazon"; Ergo alone gets an output limit of at least 4096 tokens and
its TPS is output tokens over the whole response time; `/gpt-on-aws` and `/claude-features` stay as they are.

Live checks behind these pins (2026-12-02, host IAM credentials): FM `amazon.ergo-1.0` ACTIVE in ap-northeast-2,
us-east-1, us-east-2 and us-west-2, INFERENCE_PROFILE only; `global.amazon.ergo-1.0` (Seoul) and `us.amazon.ergo-1.0`
(us-east-1) converse_stream 200, the plain id is rejected, bedrock-mantle us-east-1 404. temperature 400 ("This model
doesn't support the temperature field"). The model always reasons first: Converse sends one
`reasoningContent.redactedContent` delta and then the whole text within 4 to 390 ms, reasoning tokens count against
maxTokens and `usage` has no reasoning split. With the presets' 80 to 512 tokens 8 of 12 runs ended without text; with
4096 every category but `reasoning` answered (TTFT 2.6 to 9.7 s). The old TPS formula gave 671 to 21,915 tok/s.
`list-foundation-model-agreement-offers` answers "Agreement not supported for this model", so prices come from the AWS
Price List like Nova: Global 1.00 / 3.00 (cache read 0.03, 30-minute cache write 1.25), US 1.10 / 3.30 (0.033, 1.375).
"""

import json
from datetime import date, datetime, timezone
from decimal import Decimal as D
from pathlib import Path
from queue import Queue

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import auto_prober
import models
import pricing_export
import pricing_seed
import pricing_sources
import pricing_sync
import prober
from price_history import current_rows
from pricing_parsers import parse_pricelist
from pricing_payload import build_pricing_payload
from pricing_sources import PriceIdentity, active_channels, price_identity, pricelist_source_id
from routers import cost
from routers.reliability import _parse_label

FIXTURES = Path(__file__).parent / "fixtures" / "pricing"
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)

E_G, E_US = "global.amazon.ergo-1.0", "us.amazon.ergo-1.0"
NOVA = "us.amazon.nova-2-lite-v1:0"
L_G, L_US = "Bedrock Ergo 1.0 (Global)", "Bedrock Ergo 1.0 (US)"


@pytest.fixture()
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    models.Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(models.ProbeRun(prompt="p", status="running", is_auto=1))
    session.commit()
    yield session
    session.close()
    engine.dispose()


class _Clock:
    """A monotonic clock the fake stream advances — the probe reads time.monotonic() at each text delta and at the end."""

    def __init__(self):
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class _ErgoStream:
    """converse_stream of a reasoning-first model: `think_s` of silence with one redacted reasoning delta, then the text
    in a `burst_s` burst. `text=None` is the run that spends the whole limit on reasoning (stopReason max_tokens)."""

    def __init__(self, clock: _Clock, *, think_s: float = 5.0, burst_s: float = 0.01, text: str | None = "OK",
                 output_tokens: int = 200):
        self.clock, self.think_s, self.burst_s, self.text, self.output_tokens = clock, think_s, burst_s, text, output_tokens
        self.calls: list[dict] = []

    def converse_stream(self, **kwargs):
        self.calls.append(kwargs)
        return {"stream": self._events()}

    def _events(self):
        yield {"messageStart": {"role": "assistant"}}
        self.clock.now += self.think_s
        yield {"contentBlockDelta": {"delta": {"reasoningContent": {"redactedContent": b"\x00\x01"}}}}
        if self.text is not None:
            yield {"contentBlockDelta": {"delta": {"text": self.text}}}
            self.clock.now += self.burst_s
        yield {"messageStop": {"stopReason": "end_turn" if self.text is not None else "max_tokens"}}
        yield {"metadata": {"usage": {"inputTokens": 20, "outputTokens": self.output_tokens},
                            "metrics": {"latencyMs": 5000}}}


def _probe(db, monkeypatch, model_id, label, *, max_tokens=80, **stream_kwargs):
    clock = _Clock()
    monkeypatch.setattr(prober.time, "monotonic", clock)
    client = _ErgoStream(clock, **stream_kwargs)
    prober._probe_single_model(client, model_id, label, "hi", 0.1, max_tokens, 1, Queue(), 1, db, "chat-short")
    [row] = db.query(models.ProbeResult).all()
    return client, row


# ---------------------------------------------------------------- prober channels

def test_ergo_channels_close_the_bedrock_block_after_nova():
    models_ = prober.AVAILABLE_MODELS
    assert (models_[E_G], models_[E_US]) == (L_G, L_US)
    keys = list(models_)
    assert keys[-3:] == [NOVA, E_G, E_US]  # the Amazon block: Nova 2.0 Lite, then Ergo 1.0 Global and US
    assert models_[NOVA] == "Bedrock Nova 2.0 Lite (US)"  # the stored label is unchanged
    # INFERENCE_PROFILE only — no in-region key, and the profiles of the other US regions are not separate channels
    assert not [k for k in keys if "ergo" in k and k not in (E_G, E_US)]


def test_ergo_region_and_model_id_follow_the_profile_prefix():
    assert prober._bedrock_target(E_G) == ("ap-northeast-2", E_G)
    assert prober._bedrock_target(E_US) == ("us-east-1", E_US)


def test_temperature_is_suppressed_for_ergo_and_kept_for_nova():
    assert prober._is_reasoning_model(E_G) and prober._is_reasoning_model(E_US)  # temperature 400 (2026-12-02)
    assert not prober._is_reasoning_model(NOVA)


def test_only_ergo_is_a_reasoning_first_model():
    assert prober._is_reasoning_first_model(E_G) and prober._is_reasoning_first_model(E_US)
    others = [m for m in prober.AVAILABLE_MODELS if m not in (E_G, E_US)]
    assert others and not any(prober._is_reasoning_first_model(m) for m in others)
    assert not prober._is_reasoning_first_model("openai:global:global.openai.gpt-6.2-sol")


# ---------------------------------------------------------------- output limit (user decision: Ergo only, 4096)

def test_output_budget_floors_ergo_at_4096_and_leaves_the_rest():
    assert prober.REASONING_FIRST_MIN_OUTPUT_TOKENS == 4096
    for preset in auto_prober.WORKLOAD_PRESETS:
        asked = preset["max_tokens"]
        assert asked < 4096  # every auto preset is below the floor (80 to 512)
        assert prober._output_budget(E_G, asked) == prober._output_budget(E_US, asked) == 4096
        assert prober._output_budget(NOVA, asked) == asked
        assert prober._output_budget("global.anthropic.claude-fable-5-2", asked) == asked
    assert prober._output_budget(E_G, 8192) == 8192  # a larger request (Comparison Lab) is not cut down


def test_probe_sends_the_floor_and_no_temperature_for_ergo(db, monkeypatch):
    client, row = _probe(db, monkeypatch, E_G, L_G, max_tokens=80)
    [kwargs] = client.calls
    assert kwargs["modelId"] == E_G
    assert kwargs["inferenceConfig"] == {"maxTokens": 4096}
    assert (row.status, row.model_id, row.model_name, row.output_text) == ("success", E_G, L_G, "OK")


def test_probe_keeps_the_preset_limit_for_nova(db, monkeypatch):
    client, _ = _probe(db, monkeypatch, NOVA, "Bedrock Nova 2.0 Lite (US)", max_tokens=80)
    assert client.calls[0]["inferenceConfig"] == {"maxTokens": 80, "temperature": 0.1}


def test_wall_clock_limit_still_comes_from_the_preset(db, monkeypatch):
    """The floor changes what is sent, not how long a cycle waits: 80 tokens keeps PROBE_WALL_CLOCK_S (90 s), where
    4096 would have been 205 s."""
    seen: list[float] = []
    real = prober._ProbeDeadline

    def spy(limit_s, *args, **kwargs):
        seen.append(limit_s)
        return real(limit_s, *args, **kwargs)

    monkeypatch.setattr(prober, "_ProbeDeadline", spy)
    _probe(db, monkeypatch, E_G, L_G, max_tokens=80)
    assert seen and all(limit == prober.PROBE_WALL_CLOCK_S for limit in seen)


def test_comparison_lab_applies_the_same_floor(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(prober.time, "monotonic", clock)
    client = _ErgoStream(clock)
    regions: list[str] = []
    monkeypatch.setattr(prober, "_get_bedrock_client", lambda region, model_id=None: regions.append(region) or client)

    prober._compare_single_model(E_US, "hi", 512, 0.1, Queue())

    assert regions == ["us-east-1"]
    assert client.calls[0]["modelId"] == E_US
    assert client.calls[0]["inferenceConfig"] == {"maxTokens": 4096}


# ---------------------------------------------------------------- TPS (user decision: output tokens / total time)

def test_tps_helper_uses_total_time_for_ergo_and_generation_time_for_the_rest():
    # 200 tokens, 5 s of reasoning, 10 ms of text
    assert prober._tps(E_G, 200, 100.0, 105.0, 105.01) == pytest.approx(200 / 5.01)
    assert prober._tps(NOVA, 200, 100.0, 105.0, 105.01) == pytest.approx(200 / 0.01)
    # no text at all: Ergo still has a throughput (the tokens were reasoning), the others have none
    assert prober._tps(E_G, 4096, 100.0, None, 115.0) == pytest.approx(4096 / 15)
    assert prober._tps(NOVA, 4096, 100.0, None, 115.0) is None
    # nothing produced or no elapsed time → None, never a division by zero
    assert prober._tps(E_G, 0, 100.0, 105.0, 106.0) is None
    assert prober._tps(E_G, 10, 100.0, None, 100.0) is None
    assert prober._tps(NOVA, 10, 100.0, 105.0, 105.0) is None


def test_ergo_row_records_total_time_tps_not_the_burst(db, monkeypatch):
    _, row = _probe(db, monkeypatch, E_G, L_G, think_s=5.0, burst_s=0.01, output_tokens=200)
    assert row.ttft_ms == pytest.approx(5000.0)
    assert row.total_latency_ms == pytest.approx(5010.0)
    assert row.tps == pytest.approx(round(200 / 5.01, 2))  # 39.92 tok/s, where the burst formula gave 20,000


def test_nova_row_keeps_the_generation_time_tps(db, monkeypatch):
    _, row = _probe(db, monkeypatch, NOVA, "Bedrock Nova 2.0 Lite (US)", think_s=1.0, burst_s=2.0, output_tokens=200)
    assert row.tps == pytest.approx(100.0)


def test_ergo_run_without_text_is_a_success_row_with_tps_and_no_ttft(db, monkeypatch):
    """The `reasoning` preset spends the whole 4096 on reasoning (2026-12-02, 13 to 20 s): a success row with
    stop_reason max_tokens, no TTFT and the throughput of the reasoning tokens."""
    _, row = _probe(db, monkeypatch, E_G, L_G, think_s=15.0, text=None, output_tokens=4096)
    assert (row.status, row.stop_reason, row.ttft_ms) == ("success", "max_tokens", None)
    assert row.tps == pytest.approx(round(4096 / 15, 2))


# ---------------------------------------------------------------- price identity and Price List usage types

G_UT = ("APN2-amazon.ergo-1.0-mantle-input-tokens-global-standard",
        "APN2-amazon.ergo-1.0-mantle-output-tokens-global-standard")
G_CACHE_UT = ("APN2-amazon.ergo-1.0-mantle-cache-read-tokens-global-standard",
              "APN2-amazon.ergo-1.0-mantle-cache-write-tokens-30m-global-standard")
US_UT = ("USE1-amazon.ergo-1.0-mantle-input-tokens-standard", "USE1-amazon.ergo-1.0-mantle-output-tokens-standard")
US_CACHE_UT = ("USE1-amazon.ergo-1.0-mantle-cache-read-tokens-standard",
               "USE1-amazon.ergo-1.0-mantle-cache-write-tokens-30m-standard")
G_SRC, US_SRC = pricelist_source_id(G_UT[0]), pricelist_source_id(US_UT[0])


def _ergo_items() -> list:
    """The 2026-12-02 Price List items: the Global usage types under APN2 and USE1 and the US ones under USE1."""
    return json.loads((FIXTURES / "pricelist_ergo-1.0.json").read_text(encoding="utf-8"))["PriceList"]


def test_ergo_price_identity_is_amazon_pricelist_with_one_source_per_channel():
    assert price_identity(E_G) == PriceIdentity("ergo-1.0", "Ergo 1.0", "amazon", "global", "pricelist", "ergo-1.0:global")
    assert price_identity(E_US) == PriceIdentity("ergo-1.0", "Ergo 1.0", "amazon", "us", "pricelist", "ergo-1.0:us")
    # Nova keeps its identity, source key included (the sync log and error lines name it)
    assert price_identity(NOVA) == PriceIdentity("nova-2-lite", "Nova 2.0 Lite", "amazon", "us", "pricelist", "nova-2-lite")
    # exact match only: no other profile, region or plain id is priced
    for other in ("amazon.ergo-1.0", "bedrock:ap-northeast-2:amazon.ergo-1.0", "us.amazon.ergo-1.1",
                  "global.amazon.ergo-1", "openai:global:global.amazon.ergo-1.0"):
        assert price_identity(other) is None, other


def test_pricelist_usagetypes_cover_nova_and_both_ergo_channels():
    """Global is the price of a call made from Seoul (APN2, where the monitor calls the global profile); US is the
    us-east-1 price. The cache write is the 30-minute one, the only cache write the Price List has for Ergo."""
    assert pricing_sources.PRICELIST_USAGETYPES == {
        "nova-2-lite": ("USE1-Nova2.0Lite-input-tokens", "USE1-Nova2.0Lite-output-tokens"),
        "ergo-1.0:global": G_UT, "ergo-1.0:us": US_UT,
    }
    assert pricing_sources.PRICELIST_CACHE_USAGETYPES == {
        "nova-2-lite": ("USE1-Nova2.0Lite-cache-read-input-token-count", "USE1-Nova2.0Lite-cache-write-input-token-count"),
        "ergo-1.0:global": G_CACHE_UT, "ergo-1.0:us": US_CACHE_UT,
    }
    # the Nova names other modules and tests import are the same entries
    assert pricing_sources.NOVA_USAGETYPES == {"nova-2-lite": pricing_sources.PRICELIST_USAGETYPES["nova-2-lite"]}
    assert set(pricing_sources.PRICELIST_CACHE_USAGETYPES) == set(pricing_sources.PRICELIST_USAGETYPES)
    # no flex or batch tier, and every source key belongs to a classified model id
    assert not [u for uts in pricing_sources.PRICELIST_USAGETYPES.values() for u in uts if "flex" in u or "batch" in u]
    refs = {price_identity(m).source_ref for m in (NOVA, E_G, E_US)}
    assert refs == set(pricing_sources.PRICELIST_USAGETYPES)


def test_ergo_pricelist_fixture_gives_the_model_card_prices():
    items = _ergo_items()
    g = parse_pricelist(items, *G_UT, *G_CACHE_UT)
    us = parse_pricelist(items, *US_UT, *US_CACHE_UT)
    assert (g.input, g.output, g.cache_read, g.cache_write) == (D("1"), D("3"), D("0.03"), D("1.25"))
    assert (us.input, us.output, us.cache_read, us.cache_write) == (D("1.1"), D("3.3"), D("0.033"), D("1.375"))
    assert g.cache_write_1h is None and g.long_input is None and us.long_output is None
    # the same Global price is published under USE1 too (the fixture keeps it): exact usage type match, one product each
    use1_global = tuple(u.replace("APN2-", "USE1-") for u in (*G_UT, *G_CACHE_UT))
    assert parse_pricelist(items, *use1_global) == g


def test_family_order_puts_ergo_right_after_nova():
    order = pricing_sources.FAMILY_ORDER
    assert order.index("Ergo 1.0") == order.index("Nova 2.0 Lite") + 1
    assert order[order.index("Ergo 1.0") + 1] == "GPT 6.3 Astra"  # "GPT 6.2 Astra" until v2.47.0 put GPT 6.3 Astra in front
    assert len(order) == 22  # 18 in v2.45.0, 19 in v2.46.0, 20 in v2.47.0; v2.49.0 added Claude Opus 5.6 and Sonnet 5.6
    assert not pricing_sources.keeps_long_context(price_identity(E_G))  # no long-context price is stored for Ergo


# ---------------------------------------------------------------- seeds

def test_ergo_seeds_and_cache_seeds():
    assert pricing_seed.SEED[E_G] == (1.0, 3.0, G_SRC)
    assert pricing_seed.SEED[E_US] == (1.1, 3.3, US_SRC)
    assert pricing_seed.SEED[NOVA] == (0.33, 2.75, "pricelist:USE1-Nova2.0Lite-input-tokens")
    extra_g = pricing_seed.seed_extra(E_G, price_identity(E_G))
    extra_us = pricing_seed.seed_extra(E_US, price_identity(E_US))
    assert (extra_g["cache_read"], extra_g["cache_write"]) == (0.03, 1.25)
    assert (extra_us["cache_read"], extra_us["cache_write"]) == (0.033, 1.375)
    for extra in (extra_g, extra_us):
        assert [k for k, v in extra.items() if v is not None] == ["cache_read", "cache_write"]
    assert pricing_seed.SEED_SOURCE_DATES[G_SRC] == pricing_seed.SEED_SOURCE_DATES[US_SRC] == date(2026, 12, 2)


# ---------------------------------------------------------------- one sync against the 2026-12-02 Price List

def _fail(*_):
    raise AssertionError("no such source in this test")


@pytest.fixture()
def engine():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    models.Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def _run(Session, run_id: int) -> models.PriceSyncRun:
    with Session() as db:
        run = db.get(models.PriceSyncRun, run_id)
        db.expunge(run)
        return run


def test_sync_confirms_the_ergo_seeds_with_one_price_list_query_per_channel(engine):
    active = active_channels({E_G: L_G, E_US: L_US}, [])
    assert list(active) == [E_G, E_US]
    assert pricing_seed.ensure_seed(engine, active) == 2
    Session = sessionmaker(bind=engine, autoflush=False)
    asked: list[tuple[str, ...]] = []

    def pricelist(*usagetypes):
        asked.append(usagetypes)
        return [it for it in _ergo_items() if json.loads(it)["product"]["attributes"]["usagetype"] in usagetypes]

    fetchers = pricing_sync.Fetchers(offers=_fail, pricelist=pricelist, anthropic_doc=_fail, openai_doc=_fail)
    run = _run(Session, pricing_sync.run_sync(Session, active, fetchers, now=lambda: NOW))

    assert asked == [(*G_UT, *G_CACHE_UT), (*US_UT, *US_CACHE_UT)]  # sorted source keys: ergo-1.0:global, ergo-1.0:us
    assert run.summary["sources"]["pricelist"] == {"calls": 2, "ok": 2, "failed": 0}
    assert run.summary["channels"] == {E_G: "unchanged", E_US: "unchanged"}
    with Session() as db:
        current = current_rows(db, active, now=NOW)
        assert db.query(models.PriceHistory).count() == 2  # the seeds were confirmed, no new row
        assert db.query(models.PriceHistory).filter(models.PriceHistory.status == "pending_review").count() == 0
        for mid, want, src in ((E_G, (1.0, 3.0, 0.03, 1.25), G_SRC), (E_US, (1.1, 3.3, 0.033, 1.375), US_SRC)):
            row = current[mid]
            assert (row.input_per_mtok, row.output_per_mtok, row.cache_read_per_mtok, row.cache_write_per_mtok) == want
            assert row.source_id == src and row.observed_at is not None, mid
        payload = build_pricing_payload(db, active, now=NOW)

    (family,) = payload["families"]
    assert (family["family_key"], family["family"], family["provider"]) == ("ergo-1.0", "Ergo 1.0", "amazon")
    assert family["tiers"]["cp"] is None and family["tiers"]["openai_list"] is None and family["tiers"]["in_region"] == []
    g, us = family["tiers"]["global"], family["tiers"]["us"]
    assert (g["input"], g["output"], g["cache_read"], g["cache_write"], g["model_ids"]) == (1.0, 3.0, 0.03, 1.25, [E_G])
    assert (us["input"], us["output"], us["cache_read"], us["cache_write"], us["model_ids"]) == (1.1, 3.3, 0.033, 1.375, [E_US])
    assert g["long"] is None and us["cache_write_1h"] is None
    titles = [r["title_en"] for r in payload["references"]]
    assert titles == [f"AWS Price List API, AmazonBedrock usage type {G_UT[0]} (Ergo 1.0)",
                      f"AWS Price List API, AmazonBedrock usage type {US_UT[0]} (Ergo 1.0)"]
    assert [r["kind"] for r in payload["references"]] == ["price_list", "price_list"]


def test_a_changed_ergo_price_touches_only_its_own_channel(engine):
    """Each channel has its own Price List products: a US price above the 50% gate waits for review, Global is confirmed."""
    active = active_channels({E_G: L_G, E_US: L_US}, [])
    pricing_seed.ensure_seed(engine, active)
    Session = sessionmaker(bind=engine, autoflush=False)

    def pricelist(*usagetypes):
        out = []
        for raw in _ergo_items():
            item = json.loads(raw)
            ut = item["product"]["attributes"]["usagetype"]
            if ut not in usagetypes:
                continue
            if ut == US_UT[0]:  # US input 1.1 → 2.2 per 1M (+100%)
                for term in item["terms"]["OnDemand"].values():
                    for dim in term["priceDimensions"].values():
                        dim["pricePerUnit"]["USD"] = "0.0022000000"
            out.append(json.dumps(item))
        return out

    fetchers = pricing_sync.Fetchers(offers=_fail, pricelist=pricelist, anthropic_doc=_fail, openai_doc=_fail)
    run = _run(Session, pricing_sync.run_sync(Session, active, fetchers, now=lambda: NOW))
    assert run.summary["channels"] == {E_G: "unchanged", E_US: "pending"} and run.pending == 1
    with Session() as db:
        current = current_rows(db, active, now=NOW)
        assert current[E_US].input_per_mtok == 1.1  # the seed stays in effect until an admin approves


# ---------------------------------------------------------------- the "Amazon" group in exports, cost and reliability

def test_provider_title_is_amazon_and_columns_are_unchanged():
    assert pricing_export.PROVIDER_TITLES == {"anthropic": "Anthropic Claude", "openai": "OpenAI", "amazon": "Amazon"}
    assert pricing_export.PROVIDER_COLUMNS["amazon"] == ("global", "us", "in_region")
    assert pricing_sources.PROVIDER_ORDER == ("anthropic", "openai", "amazon")
    for lang in ("ko", "en"):
        note = pricing_export._TEXT[lang]["fixed_notes"][3]
        assert "Nova" in note and "Ergo" in note and ("30분" in note or "30-minute" in note)
        assert len(pricing_export._TEXT[lang]["fixed_notes"]) == 9


def test_cost_channel_is_bedrock_amazon_for_nova_and_ergo():
    assert cost._channel(E_G) == cost._channel(E_US) == cost._channel(NOVA) == "Bedrock Amazon"
    assert cost._channel("global.anthropic.claude-opus-5") == "Bedrock Global"
    assert cost._channel("us.anthropic.claude-opus-5") == "Bedrock US"


def test_reliability_reads_ergo_labels_as_family_and_bedrock_channels():
    assert _parse_label(L_G) == ("Ergo 1.0", "Bedrock Global")
    assert _parse_label(L_US) == ("Ergo 1.0", "Bedrock US")


# ---------------------------------------------------------------- parity: three surfaces, the Ergo output floor, routing
#
# Live smoke 2026-12-02 (host IAM short-term Bedrock token, the parity probes themselves): with the parity budgets
# (256 / 512 / 2048) 8 Ergo cells came back broken on Global — Converse system_instructions, json_schema and
# strict_tool_use, Chat Completions system_instructions and strict_tool_use, Responses streaming, system_instructions and
# strict_tool_use — because the reasoning used up the limit. With every budget raised to 4096 no cell was broken on
# either channel and ten borderline cells passed 4 of 4 repeats. Converse accepts and ignores anything in
# additionalModelRequestFields (`reasoning_effort`, `reasoning.effort`), so Converse reasoning_effort and
# adaptive_thinking would be supported without evidence and stay skipped.

PARITY_SURFACES = ["converse", "chat_completions", "responses"]
GPT_SOL_G = "openai:global:global.openai.gpt-6-sol"
FABLE_52_G = "global.anthropic.claude-fable-5-2"


def test_parity_surfaces_are_converse_and_the_openai_compatible_pair():
    from parity.catalog import FEATURE_IDS, is_applicable, is_reasoning_capable, supports_forced_tool_choice, surfaces_for

    for mid in (E_G, E_US):
        assert surfaces_for(mid) == PARITY_SURFACES
        assert is_reasoning_capable(mid) and supports_forced_tool_choice(mid)
        plan = {s: [f for f in FEATURE_IDS if is_applicable(f, s, mid)] for s in PARITY_SURFACES}
        assert {s: len(fs) for s, fs in plan.items()} == {"converse": 10, "chat_completions": 11, "responses": 11}
        assert "reasoning" in plan["converse"] and "count_tokens" in plan["converse"]
        assert "reasoning_effort" not in plan["converse"] and "adaptive_thinking" not in plan["converse"]
        assert "reasoning_effort" in plan["chat_completions"] and "models_api" in plan["chat_completions"]
        assert "reasoning_effort" in plan["responses"] and "web_search" in plan["responses"]
        assert not is_applicable("basic", "invoke_model", mid) and not is_applicable("basic", "messages_mantle", mid)
    # the other rows keep their surfaces
    assert surfaces_for(NOVA) == ["converse"]
    assert surfaces_for(GPT_SOL_G) == ["chat_completions", "responses"]
    assert surfaces_for(FABLE_52_G) == ["converse", "invoke_model", "messages_mantle"]
    assert not is_reasoning_capable(NOVA)
    assert is_applicable("reasoning_effort", "converse", FABLE_52_G)


def test_parity_output_budget_is_the_prober_rule():
    from parity import catalog

    assert catalog.REASONING_FIRST_MIN_OUTPUT_TOKENS == prober.REASONING_FIRST_MIN_OUTPUT_TOKENS == 4096
    for mid in (E_G, E_US):
        assert [catalog.output_budget(mid, t) for t in (256, 512, 2048, 8000)] == [4096, 4096, 4096, 8000]
    for mid in (*prober.AVAILABLE_MODELS, GPT_SOL_G, "anthropic:claude-opus-5", "bedrock:ap-northeast-2:anthropic.claude-opus-5"):
        for tokens in (64, 256, 512, 2048, 4096, 8000):
            assert catalog.output_budget(mid, tokens) == prober._output_budget(mid, tokens), (mid, tokens)


def _sent_limits(calls, key):
    """Every output limit a fake client was asked for — `key` is a top-level kwarg or `inferenceConfig.maxTokens`."""
    out = []
    for call in calls:
        kw = call.kwargs
        if key == "maxTokens":
            if "inferenceConfig" in kw:
                out.append(kw["inferenceConfig"]["maxTokens"])
        elif key in kw:
            out.append(kw[key])
    return out


def _probe_all(fn, client, model_id, surface, catalog_id=None):
    from parity.catalog import FEATURE_IDS, is_applicable

    return {f: fn(client, model_id, f) for f in FEATURE_IDS if is_applicable(f, surface, catalog_id or model_id)}


def test_parity_converse_sends_at_least_4096_for_ergo_only():
    from unittest.mock import MagicMock

    from parity import probes as P

    client = MagicMock()
    outcomes = _probe_all(P.probe_converse, client, E_G, "converse")
    limits = _sent_limits(client.converse.call_args_list + client.converse_stream.call_args_list, "maxTokens")
    assert len(limits) == 10 and set(limits) == {4096}  # nine features, caching calls twice; count_tokens has no limit
    # the stored request evidence shows what was sent
    assert outcomes["basic"].evidence["request"]["inferenceConfig"] == {"maxTokens": 4096}
    assert outcomes["reasoning"].evidence["request"]["inferenceConfig"] == {"maxTokens": 4096}

    for mid, expected in ((NOVA, {256, 512}), (FABLE_52_G, {256, 512, 2048, 8000})):
        other = MagicMock()
        _probe_all(P.probe_converse, other, mid, "converse")
        assert set(_sent_limits(other.converse.call_args_list + other.converse_stream.call_args_list,
                                "maxTokens")) == expected, mid


@pytest.mark.parametrize("surface, fn_name, key, create", [
    ("chat_completions", "probe_chat_completions", "max_completion_tokens", lambda c: c.chat.completions.create),
    ("responses", "probe_responses", "max_output_tokens", lambda c: c.responses.create),
])
def test_parity_openai_compatible_surfaces_send_at_least_4096_for_ergo_only(surface, fn_name, key, create):
    from unittest.mock import MagicMock

    from parity import probes as P

    fn = getattr(P, fn_name)
    client = MagicMock()
    outcomes = _probe_all(fn, client, E_US, surface)
    limits = _sent_limits(create(client).call_args_list, key)
    assert limits and set(limits) == {4096}
    assert outcomes["basic"].evidence["request"][key] == 4096
    assert all(call.kwargs["model"] == E_US for call in create(client).call_args_list)

    gpt = MagicMock()  # an OpenAI channel reaches the executor with its native id
    _probe_all(fn, gpt, "global.openai.gpt-5.6-sol", surface, catalog_id="openai:global:global.openai.gpt-5.6-sol")
    assert set(_sent_limits(create(gpt).call_args_list, key)) == {256, 512, 2048}


@pytest.mark.parametrize("surface, probe_attr", [("chat_completions", "probe_chat_completions"),
                                                 ("responses", "probe_responses")])
@pytest.mark.parametrize("model_id, region", [(E_G, "ap-northeast-2"), (E_US, "us-east-1")])
def test_parity_execute_routes_ergo_to_the_bedrock_runtime_openai_path(monkeypatch, surface, probe_attr, model_id, region):
    from parity import runner
    from parity.probes import ProbeOutcome

    sentinel = object()
    urls: list[str] = []
    seen: list[tuple] = []
    monkeypatch.setattr(runner, "_parity_openai_client", lambda base_url: urls.append(base_url) or sentinel)
    monkeypatch.setattr(runner, probe_attr,
                        lambda client, actual_id, feature: seen.append((client, actual_id, feature))
                        or ProbeOutcome("supported"))

    assert runner._execute(model_id, surface, "basic").status == "supported"
    assert urls == [f"https://bedrock-runtime.{region}.amazonaws.com/openai/v1"]
    assert seen == [(sentinel, model_id, "basic")]  # the inference profile id, as on Converse


def test_parity_execute_keeps_the_other_routes(monkeypatch):
    from parity import runner
    from parity.probes import ProbeOutcome

    regions: list[str] = []
    urls: list[str] = []
    seen: list[tuple] = []
    monkeypatch.setenv("OPENAI_GLOBAL_BASE_URL", "https://bedrock-runtime.ap-northeast-2.amazonaws.com/openai/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "ABSK-fake")
    monkeypatch.setattr(prober, "_get_bedrock_client", lambda region, model_id=None: regions.append(region) or "bedrock")
    monkeypatch.setattr(runner, "_parity_openai_client", lambda base_url: urls.append(base_url) or "openai")
    for attr in ("probe_converse", "probe_responses"):
        monkeypatch.setattr(runner, attr, lambda client, mid, feature: seen.append((client, mid)) or ProbeOutcome("supported"))

    runner._execute(E_US, "converse", "basic")
    runner._execute(GPT_SOL_G, "responses", "basic")
    assert regions == ["us-east-1"]
    assert urls == ["https://bedrock-runtime.ap-northeast-2.amazonaws.com/openai/v1"]
    assert seen == [("bedrock", E_US), ("openai", "global.openai.gpt-6-sol")]
    # the bearer for the bedrock-runtime OpenAI path is the Bedrock key, never the 1P key
    assert prober._openai_api_key("https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1") == "ABSK-fake"


# ---------------------------------------------------------------- model explorer: three examples per Ergo channel
#
# The daily ExplorerVerify run executes the EN code, so each example has to print text. All three ask for the 4096 limit
# (the reasoning counts toward it) — the Responses example too, with its own lines: the shared `_responses_tail` belongs
# to the OpenAI examples and changing it would change their code_sha. InvokeModel takes the OpenAI Chat Completions body
# and answers with `choices` (2026-12-02); Responses goes to the bedrock-runtime OpenAI-compatible endpoint of the
# profile's region.

def test_explorer_gives_ergo_converse_invoke_model_and_responses():
    from model_explorer import examples as X
    from model_explorer.execute import PLACEHOLDERS, prepare

    for mid, region in ((E_G, "ap-northeast-2"), (E_US, "us-east-1")):
        found = X.code_examples(mid)
        assert [e["api_id"] for e in found] == ["converse", "invoke_model", "responses"]
        assert [e["label"] for e in found] == ["Python (boto3)", "Python (boto3)", "Python (openai SDK)"]
        converse, invoke, responses = (e["code"]["en"] for e in found)

        assert f'region_name="{region}"' in converse and f'modelId="{mid}"' in converse
        assert 'inferenceConfig={"maxTokens": 4096}' in converse and "temperature" not in converse

        assert f'region_name="{region}"' in invoke and f'modelId="{mid}"' in invoke
        assert '"max_tokens": 4096' in invoke and '"messages": [{"role": "user", "content": "Hello!"}]' in invoke
        assert "anthropic_version" not in invoke and 'result["choices"][0]["message"]["content"]' in invoke

        assert f'base_url="https://bedrock-runtime.{region}.amazonaws.com/openai/v1"' in responses
        assert f'model="{mid}"' in responses and '"<ABSK-...>"' in responses and "bedrock-mantle" not in responses
        assert "max_output_tokens=4096" in responses
        # the run can execute it: the only placeholder is the Bedrock bearer, read from the environment
        prepared = prepare(responses, {"OPENAI_API_KEY": "ABSK-fake"})
        assert prepared.skip_reason is None and 'os.environ["OPENAI_API_KEY"]' in prepared.source
        assert PLACEHOLDERS['"<ABSK-...>"'] == "OPENAI_API_KEY"

        for e in found:
            ko, en = e["code"]["ko"].split("\n"), e["code"]["en"].split("\n")
            assert len(ko) == len(en)
            assert all(a == b or (a.lstrip().startswith("#") and b.lstrip().startswith("#")) for a, b in zip(ko, en))
            assert e["description"]["ko"] and e["description"]["en"] and e["description"]["ko"] != e["description"]["en"]


def test_explorer_examples_of_the_other_bedrock_models_are_untouched():
    from model_explorer import examples as X

    nova = X.code_examples(NOVA)
    assert [e["api_id"] for e in nova] == ["converse"]
    assert 'inferenceConfig={"maxTokens": 512}' in nova[0]["code"]["en"]
    claude = X.code_examples("global.anthropic.claude-opus-5")
    assert [e["api_id"] for e in claude] == ["converse", "invoke_model", "messages"]
    assert '"anthropic_version": "bedrock-2023-05-31"' in claude[1]["code"]["en"]


def test_explorer_counts_89_examples_for_the_53_channels():
    from model_explorer import runner as explorer_runner
    from model_explorer.examples import code_examples

    assert sum(len(code_examples(mid)) for mid in prober.AVAILABLE_MODELS if "amazon.ergo" in mid) == 6
    jobs = explorer_runner.build_jobs({E_G: L_G, E_US: L_US})
    assert len(jobs) == 6

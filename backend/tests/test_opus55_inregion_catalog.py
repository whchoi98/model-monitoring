"""v2.48.0 (2026-12-18) — Claude Opus 5.5 Seoul in-region (bedrock:ap-northeast-2:anthropic.claude-opus-5-5).

AWS What's New of 2026-12-18: "Amazon Bedrock adds Claude Opus 5.5 in-region support in South Korea (Seoul)".
Live checks behind these pins (the same day): Seoul list-foundation-models shows anthropic.claude-opus-5-5 as ON_DEMAND
and INFERENCE_PROFILE (INFERENCE_PROFILE only until then, ADR-028); converse_stream 200 (first token after 467 ms),
converse 200, invoke_model 200; temperature 400 ("`temperature` is deprecated for this model."), forced tool_choice
(tool, any) 400 and auto 200 — what the Global and US channels do, so the substring rules ("opus-5", "opus-5-5") already
cover the key. Seoul still has no Geo profile for the model: list-inference-profiles gives global.anthropic.claude-opus-5-5 only.
Offer offer-7sp77cpl4rveu has a flat rate card since then (10 dimensions without a region prefix, 50 with prefixes on
2026-09-26): Global 4 / 20, Standard 4.4 / 22, cache read 0.22, 5m write 5.5, 1h write 8.8. The in-region channel reads
the flat Standard price, the value of the US channel.
No network: the Bedrock client is a fake; probe rows go to an in-memory SQLite DB.
"""

import json
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path
from queue import Queue

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models
import pricing_seed
import pricing_sources
import pricing_sync
import prober
from model_explorer import examples
from parity.catalog import FEATURE_IDS, is_applicable, is_reasoning_capable, supports_forced_tool_choice, surfaces_for
from price_history import current_rows
from pricing_parsers import UnitPrice, select_offer_price, single_public_offer
from pricing_payload import build_pricing_payload
from pricing_sources import active_channels, price_identity
from routers.reliability import _parse_label

FIXTURES = Path(__file__).parent / "fixtures" / "pricing"
O55_SEOUL = "bedrock:ap-northeast-2:anthropic.claude-opus-5-5"
O55_G, O55_US = "global.anthropic.claude-opus-5-5", "us.anthropic.claude-opus-5-5"
O5_SEOUL, S5_SEOUL = "bedrock:ap-northeast-2:anthropic.claude-opus-5", "bedrock:ap-northeast-2:anthropic.claude-sonnet-5"
LABEL = "Bedrock Claude Opus 5.5 (ap-northeast-2)"
NOW = datetime(2026, 12, 18, 22, 0, tzinfo=timezone.utc)


def U(inp, out, **extra):
    return UnitPrice(input=D(str(inp)), output=D(str(out)), **{k: D(str(v)) for k, v in extra.items()})


@pytest.fixture()
def engine():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    models.Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


class _RecordingBedrockClient:
    """Records converse_stream(**kwargs) and returns a stream that ends normally."""

    def __init__(self):
        self.calls: list[dict] = []

    def converse_stream(self, **kwargs):
        self.calls.append(kwargs)
        return {"stream": iter([
            {"messageStart": {"role": "assistant"}},
            {"contentBlockDelta": {"delta": {"text": "OK"}}},
            {"messageStop": {"stopReason": "end_turn"}},
            {"metadata": {"usage": {"inputTokens": 18, "outputTokens": 4}, "metrics": {"latencyMs": 466}}},
        ])}


# ---------------------------------------------------------------- prober channel

def test_seoul_opus55_opens_the_in_region_block():
    models_ = prober.AVAILABLE_MODELS
    assert models_[O55_SEOUL] == LABEL  # lower-case region code in the label, like the two v2.32.0 channels
    assert [k for k in models_ if k.startswith("bedrock:")] == [O55_SEOUL, O5_SEOUL, S5_SEOUL]  # newest first
    keys = list(models_)
    assert keys.index("us.anthropic.claude-haiku-5-5") + 1 == keys.index(O55_SEOUL)  # right after the US block
    # the Global and US channels of the family are untouched
    assert models_[O55_G] == "Bedrock Claude Opus 5.5 (Global)"
    assert models_[O55_US] == "Bedrock Claude Opus 5.5 (US)"
    # still INFERENCE_PROFILE only in Seoul on 2026-12-18
    for fm in ("anthropic.claude-sonnet-5-5", "anthropic.claude-haiku-5-5", "anthropic.claude-fable-5-2"):
        assert f"bedrock:ap-northeast-2:{fm}" not in models_, fm
    assert len(models_) == 24  # static Bedrock channels: Global 10 + US 11 + Seoul in-region 3 (20 in v2.48.0, 19 until v2.47.0)


def test_key_resolves_to_seoul_and_the_bare_fm_id():
    assert prober._bedrock_target(O55_SEOUL) == ("ap-northeast-2", "anthropic.claude-opus-5-5")
    assert prober._get_region_for_model(O55_SEOUL) == "ap-northeast-2"
    assert prober._is_bedrock_inregion(O55_SEOUL)


def test_temperature_is_suppressed():
    assert prober._is_reasoning_model(O55_SEOUL)  # "opus-5" covers the whole key — temperature 400 (2026-12-18)


def test_probe_sends_the_bare_fm_id_and_records_the_key(engine):
    db = sessionmaker(bind=engine)()
    db.add(models.ProbeRun(prompt="p", status="running", is_auto=1))
    db.commit()
    client = _RecordingBedrockClient()
    q: Queue = Queue()

    prober._probe_single_model(client, O55_SEOUL, LABEL, "hi", 0.1, 64, 1, q, 1, db, "chat-short")

    [kwargs] = client.calls
    assert kwargs["modelId"] == "anthropic.claude-opus-5-5"
    assert "temperature" not in kwargs["inferenceConfig"]
    [row] = db.query(models.ProbeResult).all()
    assert (row.status, row.model_id, row.model_name) == ("success", O55_SEOUL, LABEL)
    events = [q.get_nowait() for _ in range(q.qsize())]
    assert events and all(f'"model_id": "{O55_SEOUL}"' in ev for ev in events)
    db.close()


def test_comparison_lab_calls_seoul_with_the_bare_fm_id(monkeypatch):
    client = _RecordingBedrockClient()
    regions: list[str] = []
    monkeypatch.setattr(prober, "_get_bedrock_client", lambda region, model_id=None: regions.append(region) or client)

    prober._compare_single_model(O55_SEOUL, "hi", 64, 0.1, Queue())

    assert regions == ["ap-northeast-2"]
    assert client.calls[0]["modelId"] == "anthropic.claude-opus-5-5"
    assert "temperature" not in client.calls[0]["inferenceConfig"]


def test_reliability_puts_the_label_in_the_seoul_channel_of_the_family():
    assert _parse_label(LABEL) == ("Claude Opus 5.5", "Bedrock ap-northeast-2")
    assert _parse_label("Bedrock Claude Opus 5 (ap-northeast-2)") == ("Claude Opus 5", "Bedrock ap-northeast-2")


# ---------------------------------------------------------------- parity, model explorer

def test_parity_probes_the_two_runtime_surfaces_with_auto_tool_choice():
    assert surfaces_for(O55_SEOUL) == ["converse", "invoke_model"]  # no messages_mantle: that call goes to us-east-1 (D1)
    assert is_applicable("basic", "messages_mantle", O55_SEOUL) is False
    assert not supports_forced_tool_choice(O55_SEOUL)  # forced tool/any 400 in Seoul too (2026-12-18)
    # the Seoul Opus 5 and Sonnet 5 rows keep forced tool_choice (200 on 2026-09-30) — "opus-5-5" is not in their keys
    assert supports_forced_tool_choice(O5_SEOUL) and supports_forced_tool_choice(S5_SEOUL)
    assert is_reasoning_capable(O55_SEOUL) == is_reasoning_capable(O55_G)
    # the same cells as the Seoul Opus 5 row
    cells = [(f, s) for f in FEATURE_IDS for s in surfaces_for(O55_SEOUL)]
    assert sum(is_applicable(f, s, O55_SEOUL) for f, s in cells) == sum(is_applicable(f, s, O5_SEOUL) for f, s in cells) == 23


def test_explorer_builds_three_examples_for_the_seoul_region():
    built = examples.code_examples(O55_SEOUL)
    assert [e["api_id"] for e in built] == ["converse", "invoke_model", "messages"]
    for example in built:
        code = example["code"]["en"]
        assert "ap-northeast-2" in code and "anthropic.claude-opus-5-5" in code, example["api_id"]
        assert "bedrock:ap-northeast-2" not in code, example["api_id"]  # the channel key never reaches a request


# ---------------------------------------------------------------- pricing identity, seed, offer

def test_price_identity_is_the_in_region_channel_of_the_opus55_family():
    ident = price_identity(O55_SEOUL)
    assert (ident.family_key, ident.family, ident.provider, ident.channel, ident.source_kind, ident.source_ref) == (
        "claude-opus-5-5", "Claude Opus 5.5", "anthropic", "inregion:ap-northeast-2", "offer", "anthropic.claude-opus-5-5")
    assert pricing_sources.tier_of(ident.channel) == "in_region"
    assert pricing_sources.region_of(ident.channel) == "ap-northeast-2"
    assert not pricing_sources.keeps_long_context(ident)


def test_seed_is_the_us_price_from_the_same_offer():
    rows = pricing_seed.seed_rows(active_channels({m: m for m in (O55_G, O55_US, O55_SEOUL)}, []))
    assert rows[O55_G] == (4.0, 20.0, "offer:offer-7sp77cpl4rveu")
    assert rows[O55_US] == rows[O55_SEOUL] == (4.4, 22.0, "offer:offer-7sp77cpl4rveu")
    extra = pricing_seed.seed_extra(O55_SEOUL, price_identity(O55_SEOUL))
    assert (extra["cache_read"], extra["cache_write"], extra["cache_write_1h"]) == (0.22, 5.5, 8.8)
    assert extra == pricing_seed.seed_extra(O55_US, price_identity(O55_US))
    assert all(extra[f] is None for f in ("long_input", "long_output", "long_cache_read", "long_cache_write"))


def test_offer_of_20261218_is_flat_and_prices_the_seoul_channel():
    offer_id, card = single_public_offer(json.loads((FIXTURES / "offers_claude-opus-5-5_20261218.json").read_text()))
    assert offer_id == "offer-7sp77cpl4rveu"
    assert len(card) == 10 and not any(e["dimension"].startswith(("APN2_", "USE1_")) for e in card)
    regional = U("4.4", 22, cache_read="0.22", cache_write="5.5", cache_write_1h="8.8")
    assert select_offer_price(card, "inregion:ap-northeast-2") == regional
    assert select_offer_price(card, "us") == regional
    assert select_offer_price(card, "global") == U(4, 20, cache_read="0.2", cache_write=5, cache_write_1h=8)


def test_offer_of_20260926_had_no_seoul_in_region_price():
    """The prefixed rate card of the launch week: APN2 carried the Global dimensions only."""
    _, card = single_public_offer(json.loads((FIXTURES / "offers_claude-opus-5-5.json").read_text()))
    assert len(card) == 50
    assert select_offer_price(card, "inregion:ap-northeast-2") is None
    assert select_offer_price(card, "global") == U(4, 20, cache_read="0.2", cache_write=5, cache_write_1h=8)


# ---------------------------------------------------------------- one sync against the 2026-12-18 offer

def _fail(*_):
    raise AssertionError("no such source in this test")


def test_sync_verifies_the_seoul_seed_without_review(engine):
    active = active_channels({m: m for m in (O55_G, O55_US, O55_SEOUL)}, [])
    assert pricing_seed.ensure_seed(engine, active) == 3
    Session = sessionmaker(bind=engine, autoflush=False)
    fetchers = pricing_sync.Fetchers(
        offers=lambda fm: json.loads((FIXTURES / "offers_claude-opus-5-5_20261218.json").read_text(encoding="utf-8")),
        pricelist=_fail, openai_doc=_fail, anthropic_doc=_fail)
    pricing_sync.run_sync(Session, active, fetchers, now=lambda: NOW)

    with Session() as db:
        current = current_rows(db, active, now=NOW)
        assert db.query(models.PriceHistory).filter(models.PriceHistory.status == "pending_review").count() == 0
        for mid, want in ((O55_G, (4.0, 20.0, 0.2)), (O55_US, (4.4, 22.0, 0.22)), (O55_SEOUL, (4.4, 22.0, 0.22))):
            row = current[mid]
            assert (row.input_per_mtok, row.output_per_mtok, row.cache_read_per_mtok) == want, mid
            assert row.observed_at is not None, mid  # the sync observed the seed value, so the seed row is confirmed
        payload = build_pricing_payload(db, active, now=NOW)
    (family,) = [f for f in payload["families"] if f["family_key"] == "claude-opus-5-5"]
    (seoul,) = family["tiers"]["in_region"]
    assert seoul["regions"] == ["ap-northeast-2"] and seoul["model_ids"] == [O55_SEOUL]
    assert (seoul["input"], seoul["output"], seoul["cache_write_1h"]) == (4.4, 22.0, 8.8)
    assert family["tiers"]["global"]["input"] == 4.0 and family["tiers"]["us"]["output"] == 22.0

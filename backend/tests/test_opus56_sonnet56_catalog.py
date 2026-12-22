"""v2.49.0 (2026-12-21) — Claude Opus 5.6 and Claude Sonnet 5.6 (Global, US, CP each).

Live checks behind these pins (2026-12-21, the day of the AWS announcement): `global.`/`us.anthropic.claude-opus-5-6` and
`-sonnet-5-6` ACTIVE (Seoul, us-east-1) and converse_stream 200; the plain ids are INFERENCE_PROFILE only in both
regions, so there is no in-region channel. temperature 400, forced tool_choice (tool, any) 400 and auto 200 on Bedrock
Converse and CP. Mantle us-east-1 /anthropic 404 for both ids (claude-opus-5-5 and claude-sonnet-5 return 200 there).
OptimizePrompt in us-east-1 accepts both FM ids. CP /v1/models lists claude-sonnet-5-6 and claude-opus-5-6 first;
production v2.48.0 kept the Opus 5.5, Opus 5, Sonnet 5.5 and Sonnet 5 CP labels because the point-release guard skipped
the new ids before their targets existed. Offers offer-c24yh67zxp4hm (Opus 5.6: Global 4 / 20, US 4.4 / 22, cache read
0.2 / 0.22) and offer-fzx3gfvft66rs (Sonnet 5.6: Global 2 / 10, US 2.2 / 11, cache read 0.1 / 0.11) are flat rate cards
of 14 entries, four of them `_batch`. The Anthropic pricing table has the same CP prices.

Bedrock Converse answers a model-side validation failure of these two models with the generic text "The provided
request is not valid" (InvokeModel, the Bedrock Messages API and CP name the parameter). The Claude API Features smoke
of the 390 new cells gave the statuses of the production Opus 5.5 and Sonnet 5.5 cells (run 112) except the Mantle
column of Opus 5.6 and two Converse cells per model that judge by the rejection text: `effort` and `extended_thinking`.
Those two are recorded as inconclusive. The parity smoke of the six channels (280 cells) differed from the production
5.5 channels only in the Mantle cells of Opus 5.6.
"""

import json
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models
import pricing_seed
import pricing_sources
import pricing_sync
import prober
from claude_features import catalog as fcat, engine as fengine, probes as fprobes, runner as frunner, transports as ftransports
from model_explorer import examples
from parity.catalog import is_reasoning_capable, supports_forced_tool_choice, surfaces_for
from price_history import current_rows
from pricing_parsers import UnitPrice, parse_anthropic_pricing_md, select_offer_price, single_public_offer
from pricing_payload import build_pricing_payload
from pricing_sources import active_channels, price_identity
from routers.prompts import _normalize_target_model_id
from routers.reliability import _LABEL_RE
from tests.pricing_catalog import CP_MODEL_IDS_20261221

FIXTURES = Path(__file__).parent / "fixtures" / "pricing"
O_G, O_US, O_CP = "global.anthropic.claude-opus-5-6", "us.anthropic.claude-opus-5-6", "anthropic:claude-opus-5-6"
S_G, S_US, S_CP = "global.anthropic.claude-sonnet-5-6", "us.anthropic.claude-sonnet-5-6", "anthropic:claude-sonnet-5-6"
NEW = (O_G, O_US, O_CP, S_G, S_US, S_CP)
NOW = datetime(2026, 12, 21, 22, 0, tzinfo=timezone.utc)
GENERIC_400 = "ValidationException (Converse): The model returned the following errors: The provided request is not valid"


def U(inp, out, **extra):
    return UnitPrice(input=D(str(inp)), output=D(str(out)), **{k: D(str(v)) for k, v in extra.items()})


# ---------------------------------------------------------------- prober channels

def test_bedrock_channels_sit_in_front_of_the_55_models_in_both_blocks():
    models_ = prober.AVAILABLE_MODELS
    assert models_[O_G] == "Bedrock Claude Opus 5.6 (Global)" and models_[O_US] == "Bedrock Claude Opus 5.6 (US)"
    assert models_[S_G] == "Bedrock Claude Sonnet 5.6 (Global)" and models_[S_US] == "Bedrock Claude Sonnet 5.6 (US)"
    keys = list(models_)
    for new, old in ((O_G, "global.anthropic.claude-opus-5-5"), (O_US, "us.anthropic.claude-opus-5-5"),
                     (S_G, "global.anthropic.claude-sonnet-5-5"), (S_US, "us.anthropic.claude-sonnet-5-5")):
        assert keys.index(new) + 1 == keys.index(old), new
    # the plain FM ids are INFERENCE_PROFILE only in Seoul and us-east-1: no in-region channel
    assert not [k for k in keys if k.startswith("bedrock:") and ("opus-5-6" in k or "sonnet-5-6" in k)]
    static_bedrock = [k for k in keys if not k.startswith(("anthropic:", "openai:"))]
    assert len(static_bedrock) == 24  # Global 10 + US 11 + Seoul in-region 3 (20 until v2.48.0)
    # the older point releases keep their labels
    assert models_["global.anthropic.claude-opus-5-5"] == "Bedrock Claude Opus 5.5 (Global)"
    assert models_["us.anthropic.claude-sonnet-5"] == "Bedrock Claude Sonnet 5 (US)"


def test_temperature_is_suppressed_for_every_new_channel():
    for mid in NEW:
        assert prober._is_reasoning_model(mid), mid  # "opus-5" and "sonnet-5" cover them — temperature 400 (2026-12-21)


def test_cp_targets_list_the_56_models_in_front_of_their_tiers_and_pricing_mirrors_them():
    substrings = [s for s, _ in prober._ANTHROPIC_TARGETS]
    assert substrings == ["fable-5-2", "fable-5-1", "opus-5-6", "opus-5-5", "opus-5", "sonnet-5-6", "sonnet-5-5", "sonnet-5",
                          "haiku-5-5"]
    labels = dict(prober._ANTHROPIC_TARGETS)
    assert labels["opus-5-6"] == "Anthropic Claude Opus 5.6 (US)"
    assert labels["sonnet-5-6"] == "Anthropic Claude Sonnet 5.6 (US)"
    assert tuple(substrings) == pricing_sources._CP_TARGETS


def test_cp_discovery_with_20261221_model_order_labels_every_id_once():
    """claude-sonnet-5-6 and claude-opus-5-6 come first; every older target still finds its own id."""
    matched = {s: prober._match_anthropic_model(s, CP_MODEL_IDS_20261221) for s, _ in prober._ANTHROPIC_TARGETS}
    assert matched == {s: f"claude-{s}" for s, _ in prober._ANTHROPIC_TARGETS}
    assert len(set(matched.values())) == len(matched)
    # without their own targets the 5.6 ids never fell to an older label (what production v2.48.0 did)
    for older in ("opus-5", "opus-5-5"):
        assert prober._match_anthropic_model(older, ["claude-opus-5-6"]) is None
    for older in ("sonnet-5", "sonnet-5-5"):
        assert prober._match_anthropic_model(older, ["claude-sonnet-5-6"]) is None
    # a dated 5.6 id matches its own target, and a later point release never takes an existing label
    assert prober._match_anthropic_model("opus-5-6", ["claude-opus-5-6-20270115"]) == "claude-opus-5-6-20270115"
    assert prober._match_anthropic_model("sonnet-5-6", ["claude-sonnet-5-6-1"]) is None
    assert prober._match_anthropic_model("opus-5", ["claude-opus-5-7", "claude-opus-5"]) == "claude-opus-5"


def test_reliability_reads_the_new_labels():
    m = _LABEL_RE.match("Anthropic Claude Opus 5.6 (US)")
    assert m and m.group(2) == "Claude Opus 5.6" and m.group(3) == "US"
    m = _LABEL_RE.match("Bedrock Claude Sonnet 5.6 (Global)")
    assert m and m.group(1) == "Bedrock" and m.group(2) == "Claude Sonnet 5.6"


def test_optimize_prompt_gets_the_plain_fm_id():
    # OptimizePrompt in us-east-1 answered 200 for both FM ids (2026-12-21)
    assert _normalize_target_model_id(O_G) == "anthropic.claude-opus-5-6"
    assert _normalize_target_model_id(S_US) == "anthropic.claude-sonnet-5-6"


# ---------------------------------------------------------------- parity, Claude API Features, model explorer

def test_parity_uses_auto_tool_choice_and_the_55_reasoning_rules():
    for mid in NEW:
        assert not supports_forced_tool_choice(mid), mid  # forced tool/any 400 (2026-12-21)
    # the markers are the point releases only: Opus 5, Sonnet 5 (Seoul in-region too) and Haiku 5.5 keep forced tool_choice
    for mid in ("global.anthropic.claude-opus-5", "anthropic:claude-sonnet-5", "bedrock:ap-northeast-2:anthropic.claude-sonnet-5",
                "us.anthropic.claude-haiku-5-5"):
        assert supports_forced_tool_choice(mid), mid
    # "sonnet-5" covers Sonnet 5.6; Opus 5.6 stays out like Opus 5.5 and Opus 5
    assert all(is_reasoning_capable(mid) for mid in (S_G, S_US, S_CP))
    assert not any(is_reasoning_capable(mid) for mid in (O_G, O_US, O_CP))
    assert surfaces_for(O_G) == ["converse", "invoke_model", "messages_mantle"] and surfaces_for(S_CP) == ["messages"]


def test_features_take_both_models_without_mantle():
    assert fcat.MODEL_KEYS == ["fable-5-2", "fable-5-1", "opus-5-6", "opus-5-5", "opus-5", "sonnet-5-6", "sonnet-5-5", "sonnet-5",
                               "haiku-5-5"]
    by_key = {m["key"]: m for m in fcat.MODELS}
    for key, bedrock in (("opus-5-6", O_G), ("sonnet-5-6", S_G)):
        m = by_key[key]
        assert (m["cp"], m["bedrock"], m["mantle"]) == (f"claude-{key}", bedrock, None)
        assert f"anthropic.claude-{key}" in m["mantle_reason_en"] and "404" in m["mantle_reason"]
        assert "2026-12-21" in m["mantle_reason"] and "2026-12-21" in m["mantle_reason_en"]
    # the advisor is the top model of the same generation: Opus 5.6 pairs with itself (smoke supported on CP)
    assert fprobes._advisor_model("opus-5-6") == "claude-opus-5-6"
    assert fprobes._advisor_model("sonnet-5-6") == "claude-opus-5-6"
    jobs, decided = frunner.build_jobs(None, None, None)
    for key in ("opus-5-6", "sonnet-5-6"):
        shape = (sum(j["model_key"] == key for j in jobs), sum(d["model_key"] == key for d in decided))
        assert shape == (133, 62), key  # the whole Mantle column is decided, like Sonnet 5.5
        assert sum(1 for d in decided if d["model_key"] == key and d["surface"] == "mantle") == 39
    assert frunner.CATALOG_VERSION >= "2026-12-21"


class _ConverseT:
    """Bedrock Converse transport that answers the calls in order."""

    surface = "bedrock_converse"
    routes = frozenset({"messages", "count_tokens"})

    def __init__(self, *steps):
        self.steps, self.calls = list(steps), []

    def converse(self, model_id, **kw):
        self.calls.append(kw)
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def _pong():
    return ftransports.NormalizedResponse(content=[{"type": "text", "text": "pong"}], usage={"output_tokens": 4},
                                          stop_reason="end_turn")


def test_generic_rejection_is_told_apart_from_a_named_one():
    assert fengine.is_generic_model_rejection(f"HTTP 400: {GENERIC_400}")
    assert not fengine.is_generic_model_rejection("HTTP 400: output_config.effort: Input should be 'low', 'medium'")
    assert not fengine.is_generic_model_rejection('HTTP 400: "thinking.type.enabled" is not supported for this model.')
    assert not fengine.is_generic_model_rejection("HTTP 429: Too many requests")
    assert not fengine.is_generic_model_rejection(None)


def test_effort_negative_control_without_a_reason_is_inconclusive():
    """effort=low is accepted and the bad value is rejected, but Converse does not say which parameter it rejected."""
    t = _ConverseT(_pong(), ftransports.TransportError(400, GENERIC_400))
    out = fprobes.run_probe(fprobes.PROBES["effort"], t, S_G, "sonnet-5-6")
    assert out.status == "inconclusive"
    assert "does not name the parameter" in out.evidence["reason"]
    assert out.evidence["negative_control"].startswith("rejected: HTTP 400")
    assert out.evidence["output_tokens_low"] == 4 and len(t.calls) == 2
    assert fengine.verdict("ga", out.status) == "none"  # neither a match nor a drift


def test_effort_rules_for_named_and_unrelated_rejections_are_unchanged():
    named = ("ValidationException (Converse): unknown variant `ultra`, expected one of `low`, `medium`, `high`, `xhigh`, "
             "`max`")
    out = fprobes.run_probe(fprobes.PROBES["effort"], _ConverseT(_pong(), ftransports.TransportError(400, named)), O_G, "opus-5-6")
    assert out.status == "supported"
    # a 400 that is neither the generic text nor about effort is still a failed evidence check
    other = ftransports.TransportError(400, "ValidationException (Converse): messages.0.content: field required")
    out = fprobes.run_probe(fprobes.PROBES["effort"], _ConverseT(_pong(), other), O_G, "opus-5-6")
    assert out.status == "broken" and out.evidence["reason"] == "evidence check failed"
    # accepted bad value: inconclusive, as before
    out = fprobes.run_probe(fprobes.PROBES["effort"], _ConverseT(_pong(), _pong()), O_G, "opus-5-6")
    assert out.status == "inconclusive" and out.evidence["negative_control"].startswith("accepted")


def test_extended_thinking_rejection_without_a_reason_is_inconclusive():
    """The documented adaptive-only 400 names thinking; the generic Converse text cannot be told from another failure."""
    out = fprobes.run_probe(fprobes.PROBES["extended_thinking"], _ConverseT(ftransports.TransportError(400, GENERIC_400)),
                            O_G, "opus-5-6")
    assert out.status == "inconclusive"
    assert "does not name the parameter" in out.evidence["reason"] and "not valid" in out.evidence["error"]
    assert out.evidence["request"]["thinking"] == {"type": "enabled", "budget_tokens": 1024}
    # the named rejection is still the documented one
    named = ftransports.TransportError(400, '"thinking.type.enabled" is not supported for this model. Use "thinking.type.adaptive"')
    out = fprobes.run_probe(fprobes.PROBES["extended_thinking"], _ConverseT(named), O_G, "opus-5-6")
    assert out.status == "not_applicable"
    # any other error keeps the general classification
    out = fprobes.run_probe(fprobes.PROBES["extended_thinking"], _ConverseT(ftransports.TransportError(429, "Too many requests")),
                            O_G, "opus-5-6")
    assert out.status == "broken"


def test_explorer_builds_three_bedrock_examples_and_one_cp_example_per_model():
    by_api = {mid: [e["api_id"] for e in examples.code_examples(mid)] for mid in NEW}
    bedrock = ["converse", "invoke_model", "messages"]
    assert by_api == {O_G: bedrock, O_US: bedrock, O_CP: ["messages"], S_G: bedrock, S_US: bedrock, S_CP: ["messages"]}
    (cp,) = examples.code_examples(S_CP)
    assert '"claude-sonnet-5-6"' in cp["code"]["en"]
    assert '"us.anthropic.claude-opus-5-6"' in examples.code_examples(O_US)[0]["code"]["en"]


# ---------------------------------------------------------------- pricing identity, seeds, parsers

def test_price_identity_of_the_new_channels():
    want = {O_G: ("claude-opus-5-6", "Claude Opus 5.6", "global", "offer"), O_US: ("claude-opus-5-6", "Claude Opus 5.6", "us", "offer"),
            O_CP: ("claude-opus-5-6", "Claude Opus 5.6", "cp", "anthropic_doc"),
            S_G: ("claude-sonnet-5-6", "Claude Sonnet 5.6", "global", "offer"),
            S_US: ("claude-sonnet-5-6", "Claude Sonnet 5.6", "us", "offer"),
            S_CP: ("claude-sonnet-5-6", "Claude Sonnet 5.6", "cp", "anthropic_doc")}
    for mid, expected in want.items():
        ident = price_identity(mid)
        assert (ident.family_key, ident.family, ident.channel, ident.source_kind) == expected, mid
        assert not pricing_sources.keeps_long_context(ident), mid
    order = pricing_sources.FAMILY_ORDER
    assert len(order) == 22
    assert order.index("Claude Opus 5.6") + 1 == order.index("Claude Opus 5.5")
    assert order.index("Claude Sonnet 5.6") + 1 == order.index("Claude Sonnet 5.5")
    # Seoul serves the two FMs through inference profiles only: no in-region channel is seeded
    assert not [mid for mid in pricing_seed.SEED if mid.startswith("bedrock:") and ("opus-5-6" in mid or "sonnet-5-6" in mid)]


def test_new_seed_values():
    rows = pricing_seed.seed_rows(active_channels({m: m for m in NEW}, []))
    assert rows[O_G] == (4.0, 20.0, "offer:offer-c24yh67zxp4hm")
    assert rows[O_US] == (4.4, 22.0, "offer:offer-c24yh67zxp4hm")
    assert rows[O_CP] == (4.0, 20.0, pricing_sources.ANTHROPIC_SOURCE_ID)
    assert rows[S_G] == (2.0, 10.0, "offer:offer-fzx3gfvft66rs")
    assert rows[S_US] == (2.2, 11.0, "offer:offer-fzx3gfvft66rs")
    assert rows[S_CP] == (2.0, 10.0, pricing_sources.ANTHROPIC_SOURCE_ID)
    extra = {mid: pricing_seed.seed_extra(mid, price_identity(mid)) for mid in NEW}
    assert [(e["cache_read"], e["cache_write"], e["cache_write_1h"]) for e in extra.values()] == [
        (0.2, 5.0, 8.0), (0.22, 5.5, 8.8), (0.2, 5.0, 8.0), (0.1, 2.5, 4.0), (0.11, 2.75, 4.4), (0.1, 2.5, 4.0)]
    assert all(e[f] is None for e in extra.values() for f in ("long_input", "long_output"))
    for offer in ("offer-c24yh67zxp4hm", "offer-fzx3gfvft66rs"):
        assert pricing_seed.SEED_SOURCE_DATES[pricing_sources.offer_source_id(offer)].isoformat() == "2026-12-21"


@pytest.mark.parametrize("fixture,offer,global_price,us_price", [
    ("offers_claude-opus-5-6.json", "offer-c24yh67zxp4hm", U(4, 20, cache_read="0.2", cache_write=5, cache_write_1h=8),
     U("4.4", 22, cache_read="0.22", cache_write="5.5", cache_write_1h="8.8")),
    ("offers_claude-sonnet-5-6.json", "offer-fzx3gfvft66rs", U(2, 10, cache_read="0.1", cache_write="2.5", cache_write_1h=4),
     U("2.2", 11, cache_read="0.11", cache_write="2.75", cache_write_1h="4.4")),
])
def test_offer_fixtures_are_flat_and_give_the_seed_prices(fixture, offer, global_price, us_price):
    offer_id, card = single_public_offer(json.loads((FIXTURES / fixture).read_text()))
    assert offer_id == offer
    assert len(card) == 14 and not any(e["dimension"].startswith(("APN2_", "USE1_")) for e in card)
    # four batch entries carry half the price; the parser reads `_standard` entries only
    assert sorted(e["dimension"] for e in card if "batch" in e["dimension"]) == [
        "input_tokens_batch", "input_tokens_global_batch", "output_tokens_batch", "output_tokens_global_batch"]
    assert select_offer_price(card, "global") == global_price
    assert select_offer_price(card, "us") == us_price


def test_20261221_doc_lists_every_cp_family_and_the_new_prices():
    prices = parse_anthropic_pricing_md((FIXTURES / "anthropic_pricing_20261221.md").read_text(encoding="utf-8"))
    assert set(pricing_sources.ANTHROPIC_DOC_NAMES.values()) <= set(prices)
    assert prices["Claude Opus 5.6"] == U(4, 20, cache_read="0.20", cache_write=5, cache_write_1h=8)
    assert prices["Claude Sonnet 5.6"] == U(2, 10, cache_read="0.10", cache_write="2.50", cache_write_1h=4)
    # the same price as the 5.5 models
    assert prices["Claude Opus 5.5"] == prices["Claude Opus 5.6"]
    assert (prices["Claude Sonnet 5.5"].input, prices["Claude Sonnet 5.5"].output) == (D("2"), D("10"))


# ---------------------------------------------------------------- one sync against the 2026-12-21 sources

def _fail(*_):
    raise AssertionError("no such source in this test")


@pytest.fixture()
def engine():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    models.Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def test_sync_verifies_the_new_seeds_without_review(engine):
    active = active_channels({m: m for m in NEW}, [])
    assert pricing_seed.ensure_seed(engine, active) == 6
    Session = sessionmaker(bind=engine, autoflush=False)
    offers = {"anthropic.claude-opus-5-6": "offers_claude-opus-5-6.json", "anthropic.claude-sonnet-5-6": "offers_claude-sonnet-5-6.json"}
    fetchers = pricing_sync.Fetchers(
        offers=lambda fm: json.loads((FIXTURES / offers[fm]).read_text(encoding="utf-8")),
        pricelist=_fail, openai_doc=_fail,
        anthropic_doc=lambda: (FIXTURES / "anthropic_pricing_20261221.md").read_text(encoding="utf-8"))
    pricing_sync.run_sync(Session, active, fetchers, now=lambda: NOW)

    with Session() as db:
        current = current_rows(db, active, now=NOW)
        assert db.query(models.PriceHistory).filter(models.PriceHistory.status == "pending_review").count() == 0
        for mid, want in ((O_G, (4.0, 20.0, 0.2)), (O_US, (4.4, 22.0, 0.22)), (O_CP, (4.0, 20.0, 0.2)),
                          (S_G, (2.0, 10.0, 0.1)), (S_US, (2.2, 11.0, 0.11)), (S_CP, (2.0, 10.0, 0.1))):
            row = current[mid]
            assert (row.input_per_mtok, row.output_per_mtok, row.cache_read_per_mtok) == want, mid
            assert row.observed_at is not None, mid  # the sync observed the seed value, so the seed row is confirmed
        payload = build_pricing_payload(db, active, now=NOW)
    families = {f["family_key"]: f for f in payload["families"]}
    assert [f["family"] for f in payload["families"]] == ["Claude Opus 5.6", "Claude Sonnet 5.6"]
    assert families["claude-opus-5-6"]["tiers"]["global"]["input"] == 4.0
    assert families["claude-opus-5-6"]["tiers"]["us"]["output"] == 22.0
    assert families["claude-sonnet-5-6"]["tiers"]["cp"]["cache_write_1h"] == 4.0
    assert families["claude-opus-5-6"]["tiers"]["in_region"] == [] and families["claude-sonnet-5-6"]["tiers"]["in_region"] == []

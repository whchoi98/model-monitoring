"""OpenAI GPT 6.3 Astra 편입 (v2.47.0, ADR-043).

2026-12-11 확인(호스트 IAM 자격, 운영 계정):
  - FM `openai.gpt-6.3-astra`는 서울과 us-east-1에서 ACTIVE이고 `INFERENCE_PROFILE` 전용이다. 프로파일은 서울에 `global.`,
    us-east-1에 `us.`과 `global.`이 있다(GPT 6.2 Astra와 같다).
  - 오퍼 offer-o2oyxix362ndg: In-Region과 US CRIS $8.80/$44, Global $8/$40, 캐시 읽기 0.44/0.4, 30분 캐시 쓰기 11/10,
    긴 컨텍스트 17.6/66(0.88, 22)과 Global 16/60(0.8, 20) — GPT 6.2 Astra 오퍼와 같은 값이다. 차원은 40개이고
    `_standard` 16, `_priority` 8, `_flex` 16이다(6.2 Astra 오퍼의 `_ultrafast`는 없다). 파서는 `_standard`만 읽는다.
  - OpenAI 문서(2026-12-11): gpt-6.3-astra $8/$40, cached input 0.40, 30m write 10, 긴 컨텍스트 $16/$60(0.80, 20).
  - 단기 Bedrock 토큰과 Responses 스트리밍으로 부른 세 채널은 모두 429였다. 같은 스크립트의 GPT 6.2 Astra 세 채널은 200이다.
    이 계정에 적용된 GPT 6.3 Astra 할당량이 Global CRIS와 US CRIS 모두 0 TPM이다(AWS 기본값 2,000,000). Mantle us-east-1은
    적용 할당량이 입력 1,000,000 TPM으로 보이는데도 429 "Rate limit exceeded: tpm (InputTokens)"였다.
    그래서 지연 시간, 벤치 요청 형태, reasoning_tokens는 재지 못했다. 패리티 마커는 `gpt-6` 미포함 규칙을 그대로 둔다
    (할당량이 생기면 다시 잰다).
"""

import json
import logging
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import gptbench
import models
import pricing_seed
import pricing_sync
import prober
import visibility
from model_explorer import examples
from parity.catalog import is_reasoning_capable
from price_history import current_rows
from pricing_parsers import UnitPrice, parse_openai_pricing_md, select_offer_price, single_public_offer
from pricing_payload import build_pricing_payload
from pricing_seed import OPENAI_LIST_SEED, SEED, SEED_SOURCE_DATES, seed_extra
from pricing_sources import FAMILY_ORDER, active_channels, price_identity
from pricing_sync import _plausible_long
from routers.cost import _channel
from routers.reliability import _parse_label

FIXTURES = Path(__file__).parent / "fixtures" / "pricing"
NOW = datetime(2026, 12, 11, 23, 0, tzinfo=timezone.utc)

FAMILY = "GPT 6.3 Astra"
ENV = "BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID"
FM = "openai.gpt-6.3-astra"
FAMILY_KEY = "gpt-6.3-astra"
OFFER = "offer-o2oyxix362ndg"
GLOBAL_PRICE = (8.0, 40.0)
REGIONAL_PRICE = (8.8, 44.0)  # US CRIS와 in-region

_BASE_URLS = (
    ("OPENAI_GLOBAL_BASE_URL", "https://gl/openai/v1"),
    ("OPENAI_US_BASE_URL", "https://us/openai/v1"),
    ("OPENAI_US_EAST_1_BASE_URL", "https://e1/openai/v1"),
    ("OPENAI_US_EAST_2_BASE_URL", "https://e2/openai/v1"),
    ("OPENAI_US_WEST_2_BASE_URL", "https://w2/openai/v1"),
)
# 운영 CDK가 주입하는 모델 id env (v2.47.0)
_PRODUCTION_ENV = {
    ENV: FM,
    "BEDROCK_OPENAI_GPT_62_ASTRA_MODEL_ID": "openai.gpt-6.2-astra",
    "BEDROCK_OPENAI_GPT_62_SOL_MODEL_ID": "openai.gpt-6.2-sol",
    "BEDROCK_OPENAI_GPT_61_SOL_MODEL_ID": "openai.gpt-6.1-sol",
    "BEDROCK_OPENAI_GPT_61_TERRA_MODEL_ID": "openai.gpt-6.1-terra",
    "BEDROCK_OPENAI_GPT_6_ASTRA_MODEL_ID": "openai.gpt-6-astra",
    "BEDROCK_OPENAI_GPT_6_SOL_MODEL_ID": "openai.gpt-6-sol",
    "BEDROCK_OPENAI_GPT_6_LUNA_MODEL_ID": "openai.gpt-6-luna",
    "BEDROCK_OPENAI_GPT_56_SOL_MODEL_ID": "openai.gpt-5.6-sol",
    "BEDROCK_OPENAI_GPT_56_TERRA_MODEL_ID": "openai.gpt-5.6-terra",
    "BEDROCK_OPENAI_GPT_56_LUNA_MODEL_ID": "openai.gpt-5.6-luna",
}
KEYS = [f"openai:global:global.{FM}", f"openai:us:us.{FM}", f"openai:us-east-1:{FM}"]
LABELS = dict(zip(KEYS, (f"OpenAI {FAMILY} (Global)", f"OpenAI {FAMILY} (US)", f"OpenAI {FAMILY} (us-east-1)")))


def U(inp, out, **extra):
    return UnitPrice(input=D(str(inp)), output=D(str(out)), **{k: D(str(v)) for k, v in extra.items()})


GLOBAL_OFFER_PRICE = U(8, 40, cache_read="0.4", cache_write=10, long_input=16, long_output=60, long_cache_read="0.8",
                       long_cache_write=20)
REGIONAL_OFFER_PRICE = U("8.8", 44, cache_read="0.44", cache_write=11, long_input="17.6", long_output=66,
                         long_cache_read="0.88", long_cache_write=22)


def _register(monkeypatch, model_env):
    monkeypatch.setattr(prober, "AVAILABLE_MODELS", dict(prober.AVAILABLE_MODELS))
    monkeypatch.delenv("OPENAI_1P_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "ABSK-fake")
    for env, url in _BASE_URLS:
        monkeypatch.setenv(env, url)
    for env in _PRODUCTION_ENV:
        monkeypatch.delenv(env, raising=False)
    for env, value in model_env.items():
        monkeypatch.setenv(env, value)
    prober._register_openai_models()
    return {k: v for k, v in prober.AVAILABLE_MODELS.items() if k.startswith("openai:")}


def _offer_card():
    return single_public_offer(json.loads((FIXTURES / "offers_gpt-6.3-astra.json").read_text(encoding="utf-8")))


# ---------------------------------------------------------------- prober

def test_gpt63_astra_spec_comes_first():
    assert prober._OPENAI_MODEL_SPECS[0] == (ENV, FAMILY, ("global", "us", "us-east-1"))
    assert [family for _, family, _ in prober._OPENAI_MODEL_SPECS[1:3]] == ["GPT 6.2 Astra", "GPT 6.2 Sol"]
    assert prober._OPENAI_1P_MODEL_SPECS == []  # no 1P spec for the new model either


def test_gpt63_astra_registers_exactly_three_channels(monkeypatch):
    """Global CRIS + US CRIS + Mantle us-east-1 — us-east-2/us-west-2는 base URL env가 있어도 등록하지 않는다."""
    # 라벨은 DB model_name에 영구 기록 — frontend MODEL_COLORS 키와 바이트 단위로 일치해야 한다.
    assert _register(monkeypatch, {ENV: FM}) == LABELS


def test_gpt63_astra_is_skipped_without_its_model_id_env(monkeypatch):
    # env 누락이면 3채널이 조용히 빠진다 — CDK가 두 스택 모두에 주입해야 하는 이유.
    openai = _register(monkeypatch, {k: v for k, v in _PRODUCTION_ENV.items() if k != ENV})
    assert not [k for k in openai if FM in k]
    assert len(openai) == 27  # the v2.46.x channels


def test_production_env_registers_30_openai_channels(monkeypatch):
    openai = _register(monkeypatch, _PRODUCTION_ENV)
    regions = [k.split(":")[1] for k in openai]
    # Mantle us-east-1 11 + Global CRIS 11 + US CRIS 8 (27 in v2.45.0: 10 + 10 + 7)
    assert (len(openai), regions.count("us-east-1"), regions.count("global"), regions.count("us")) == (30, 11, 11, 8)
    assert sorted(k for k in openai if k.split(":")[1] not in prober._OPENAI_PSEUDO_REGIONS) == sorted(
        f"openai:us-east-1:{fm}" for fm in _PRODUCTION_ENV.values())
    assert {k: openai[k] for k in KEYS} == LABELS


def test_gpt63_astra_ids_and_labels_do_not_collide_with_other_family_markers(monkeypatch):
    for key, label in LABELS.items():
        # substring markers of the neighbours: the other Astra ids, the GPT 6.1 and 6.2 ids, the GPT 5.x reasoning marker
        for other in ("gpt-6-astra", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-sol", "gpt-6.1-terra", "gpt-5"):
            assert other not in key, (key, other)
        for other in ("GPT 6 Astra", "GPT 6.2 Astra"):
            assert other not in label, (label, other)
        assert is_reasoning_capable(key) is False  # the `gpt-6` rule; not measured on 2026-12-11 (quota 0)
        assert not any(p in label for p in visibility._DEFAULT_HIDDEN.split(",")), label  # no hide pattern matches
    # and the other way round: no stored label or id of the two older Astra models contains the new name
    others = _register(monkeypatch, {k: v for k, v in _PRODUCTION_ENV.items() if k != ENV})
    assert not [k for k, label in others.items() if FAMILY_KEY in k or FAMILY in label]


def test_reliability_cost_and_explorer_read_the_new_channels():
    assert _parse_label("OpenAI GPT 6.3 Astra (Global)") == (FAMILY, "OpenAI Global")
    assert _parse_label("OpenAI GPT 6.3 Astra (US)") == (FAMILY, "OpenAI US")
    assert _parse_label("OpenAI GPT 6.3 Astra (us-east-1)") == (FAMILY, "OpenAI us-east-1")
    g, us, e1 = KEYS
    assert {_channel(k) for k in KEYS} == {"OpenAI"}
    by_key = {k: examples.code_examples(k) for k in KEYS}
    assert all([e["api_id"] for e in ex] == ["responses"] for ex in by_key.values())  # one Responses example each
    assert f'model="global.{FM}"' in by_key[g][0]["code"]["en"]
    assert "bedrock-runtime.ap-northeast-2.amazonaws.com/openai/v1" in by_key[g][0]["code"]["en"]
    assert f'model="us.{FM}"' in by_key[us][0]["code"]["en"]
    assert "bedrock-runtime.us-east-1.amazonaws.com/openai/v1" in by_key[us][0]["code"]["en"]
    assert f'model="{FM}"' in by_key[e1][0]["code"]["en"]
    assert "bedrock-mantle.us-east-1.api.aws/openai/v1" in by_key[e1][0]["code"]["en"]


# ---------------------------------------------------------------- bench

def test_bench_appends_gpt63_astra_last_in_both_lanes(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "ABSK-fake")
    for env, url in _BASE_URLS:
        monkeypatch.setenv(env, url)
    for env, value in _PRODUCTION_ENV.items():
        monkeypatch.setenv(env, value)
    # new channels go last: a deadline cut falls on them first and the older series stay unbroken
    assert gptbench._BENCH_SPECS[-1] == (FAMILY, ENV, ("global", "us", "us-east-1"))
    chans = gptbench.bench_channels()
    assert [c["model_id"] for c in chans][-3:] == KEYS
    lanes = gptbench.bench_lanes(chans)
    assert {lane: len(items) for lane, items in lanes.items()} == {"cris": 17, "mantle-us-east-1": 9}  # 15 and 8 in v2.45.0
    assert [ch["family"] for _, ch in lanes["cris"]][-2:] == [FAMILY, FAMILY]
    assert [ch["family"] for _, ch in lanes["mantle-us-east-1"]][-1] == FAMILY
    # every bench channel is a prober channel with the same label (GPT 5.6 Sol and Luna are probed, not benched)
    registered = _register(monkeypatch, _PRODUCTION_ENV)
    assert {c["model_id"]: c["model_name"] for c in chans}.items() <= registered.items()
    assert len(chans) == 26 and len(registered) == 30


# ---------------------------------------------------------------- unit prices

def test_family_order_puts_gpt63_astra_in_front_of_gpt62():
    at = FAMILY_ORDER.index(FAMILY)
    assert FAMILY_ORDER[at - 1:at + 3] == ("Ergo 1.0", FAMILY, "GPT 6.2 Astra", "GPT 6.2 Sol")
    assert len(FAMILY_ORDER) == 22  # 19 in v2.46.0, 20 in v2.47.0; v2.49.0 added Claude Opus 5.6 and Sonnet 5.6


def test_price_identity_and_seed():
    g, us, e1 = KEYS
    for key, channel in ((g, "global"), (us, "us"), (e1, "inregion:us-east-1")):
        ident = price_identity(key)
        assert (ident.family_key, ident.family, ident.provider, ident.channel, ident.source_kind, ident.source_ref) == (
            FAMILY_KEY, FAMILY, "openai", channel, "offer", FM), key
    assert SEED[g] == (*GLOBAL_PRICE, f"offer:{OFFER}")
    assert SEED[us] == SEED[e1] == (*REGIONAL_PRICE, f"offer:{OFFER}")  # US CRIS = In Region (one offer dimension)
    assert SEED_SOURCE_DATES[f"offer:{OFFER}"].isoformat() == "2026-12-11"
    assert OPENAI_LIST_SEED[FAMILY_KEY] == (*GLOBAL_PRICE, "openai-pricing")  # OpenAI price = Bedrock Global CRIS
    ident = price_identity(f"openai-list:{FAMILY_KEY}")
    assert (ident.channel, ident.source_kind, ident.source_ref) == ("openai_list", "openai_doc", FAMILY_KEY)


def test_offer_fixture_gives_the_seed_prices():
    offer_id, card = _offer_card()
    assert offer_id == OFFER
    assert select_offer_price(card, "global") == GLOBAL_OFFER_PRICE
    assert select_offer_price(card, "us") == select_offer_price(card, "inregion:us-east-1") == REGIONAL_OFFER_PRICE
    assert (float(GLOBAL_OFFER_PRICE.input), float(GLOBAL_OFFER_PRICE.output)) == GLOBAL_PRICE
    assert (float(REGIONAL_OFFER_PRICE.input), float(REGIONAL_OFFER_PRICE.output)) == REGIONAL_PRICE
    g, us, e1 = KEYS
    for key, price in ((g, GLOBAL_OFFER_PRICE), (us, REGIONAL_OFFER_PRICE), (e1, REGIONAL_OFFER_PRICE)):
        extras = seed_extra(key, price_identity(key))  # the seed extras are the offer's extras
        assert {f: v for f, v in extras.items() if v is not None} == {
            f: float(getattr(price, f)) for f in extras if getattr(price, f) is not None}, key


def test_the_offer_has_priority_and_flex_dimensions_the_parser_never_reads():
    """The GPT 6.3 Astra rate card has 40 dimensions: 16 `_standard`, 8 `_priority` (2x) and 16 `_flex` (half), and no
    `_ultrafast` (the GPT 6.2 Astra card has those). Only `_standard` is an allow-listed suffix."""
    _, card = _offer_card()
    by_suffix = {s: [e for e in card if e["dimension"].endswith(s)] for s in ("_standard", "_priority", "_flex", "_ultrafast")}
    assert {s: len(v) for s, v in by_suffix.items()} == {"_standard": 16, "_priority": 8, "_flex": 16, "_ultrafast": 0}
    assert len(card) == 40
    standard_only = by_suffix["_standard"]
    for channel in ("global", "us", "inregion:us-east-1"):
        assert select_offer_price(card, channel) == select_offer_price(standard_only, channel)


def test_gpt63_astra_costs_what_gpt62_astra_costs():
    """Same Standard prices in both sources on 2026-12-11 — the seeds of the two models differ only in the offer id."""
    for region in ("global", "us", "us-east-1"):
        new = f"openai:{region}:{region}.{FM}" if region != "us-east-1" else f"openai:{region}:{FM}"
        old = new.replace("6.3", "6.2")
        assert SEED[new][:2] == SEED[old][:2], region
        assert seed_extra(new, price_identity(new)) == seed_extra(old, price_identity(old)), region
    assert OPENAI_LIST_SEED[FAMILY_KEY][:2] == OPENAI_LIST_SEED["gpt-6.2-astra"][:2]


def test_seed_keeps_the_plausible_long_context(caplog):
    """The offer's long-context output is above the short one (unlike the 6.1 Sol offer) — nothing is dropped."""
    for key in KEYS:
        extras = seed_extra(key, price_identity(key))
        inp, out, _ = SEED[key]
        assert extras["long_input"] == pytest.approx(inp * 2) and extras["long_output"] == pytest.approx(out * 1.5), key
        price = UnitPrice(input=inp, output=out, **{f: extras[f] for f in (
            "long_input", "long_output", "long_cache_read", "long_cache_write")})
        with caplog.at_level(logging.WARNING, logger="pricing_sync"):
            assert _plausible_long(price, FM) == price
    assert caplog.messages == []


def test_openai_doc_of_20261211_lists_the_model():
    """The 2026-12-11 OpenAI pricing doc: the Standard row gives the seeded input, output, cache read and long context.
    The cache-write columns are named "30m write" / "12h write" since 2026-10-27, so the parser leaves both cache-write
    fields None there (the stored seed value is kept — a None observation is not a change)."""
    prices = parse_openai_pricing_md((FIXTURES / "openai_pricing_20261211.md").read_text(encoding="utf-8"))
    p = prices[FAMILY_KEY]
    assert tuple(float(v) for v in (p.input, p.output, p.cache_read, p.long_input, p.long_output, p.long_cache_read)) == (
        8.0, 40.0, 0.4, 16.0, 60.0, 0.8)
    assert (p.cache_write, p.long_cache_write) == (None, None)
    # every other OpenAI family the monitor lists is still in the doc
    assert set(OPENAI_LIST_SEED) <= set(prices)


def test_openai_list_seed_extras_are_the_30m_write_column():
    """The older-layout fixture (cache writes = the doc's 30m write) carries the row with the seeded cache writes."""
    prices = parse_openai_pricing_md((FIXTURES / "openai_pricing.md").read_text(encoding="utf-8"))
    p = prices[FAMILY_KEY]
    assert (float(p.cache_write), float(p.long_cache_write)) == (10.0, 20.0)
    extras = seed_extra(f"openai-list:{FAMILY_KEY}", price_identity(f"openai-list:{FAMILY_KEY}"))
    assert (extras["cache_write"], extras["long_cache_write"]) == (10.0, 20.0)
    assert {f: v for f, v in extras.items() if v is not None} == {
        f: float(getattr(p, f)) for f in extras if getattr(p, f) is not None}


# ---------------------------------------------------------------- one sync against the 2026-12-11 sources

def _fail(*_):
    raise AssertionError("no such source in this test")


@pytest.fixture()
def engine():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    models.Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def test_sync_verifies_the_gpt63_astra_seeds_without_review(engine):
    active = active_channels(LABELS, [])
    assert sorted(m for m in active if m.startswith("openai-list:")) == [f"openai-list:{FAMILY_KEY}"]
    assert pricing_seed.ensure_seed(engine, active) == 4  # three channels + the OpenAI official price
    Session = sessionmaker(bind=engine, autoflush=False)

    def offers(fm):
        assert fm == FM
        return json.loads((FIXTURES / "offers_gpt-6.3-astra.json").read_text(encoding="utf-8"))

    fetchers = pricing_sync.Fetchers(
        offers=offers, pricelist=_fail, anthropic_doc=_fail,
        openai_doc=lambda: (FIXTURES / "openai_pricing_20261211.md").read_text(encoding="utf-8"))
    pricing_sync.run_sync(Session, active, fetchers, now=lambda: NOW)

    with Session() as db:
        assert db.query(models.PriceHistory).count() == 4  # no new row: every observation equals its seed
        assert db.query(models.PriceHistory).filter(models.PriceHistory.status == "pending_review").count() == 0
        current = current_rows(db, active, now=NOW)
        for mid, row in current.items():
            want = pricing_seed.seed_rows(active)[mid]
            assert (row.input_per_mtok, row.output_per_mtok) == want[:2], mid
            assert row.observed_at is not None, mid  # the sync observed the seed value, so the seed row is confirmed
        listed = current[f"openai-list:{FAMILY_KEY}"]
        # the doc's renamed column gives no cache write; the seeded 30m write stays
        assert (listed.cache_read_per_mtok, listed.cache_write_per_mtok) == (0.4, 10.0)
        payload = build_pricing_payload(db, active, now=NOW)
    assert [f["family_key"] for f in payload["families"]] == [FAMILY_KEY]
    (astra,) = payload["families"]
    assert astra["family"] == FAMILY
    assert (astra["tiers"]["global"]["input"], astra["tiers"]["us"]["output"], astra["tiers"]["openai_list"]["input"]) == (8, 44, 8)
    assert [c["regions"] for c in astra["tiers"]["in_region"]] == [["us-east-1"]]
    assert astra["tiers"]["in_region"][0]["long"] == {"input": 17.6, "output": 66, "cache_read": 0.88, "cache_write": 22}

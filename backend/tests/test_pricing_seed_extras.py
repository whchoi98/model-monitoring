"""단가 seed의 캐시, 긴 컨텍스트 단가 (v2.31.0) — 채널별 seed_extra 값, 새 seed 행, v2.30.0 seed 행의 NULL 채우기."""

import logging
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models
from pricing_parsers import EXTRA_FIELDS
from pricing_seed import ensure_seed, seed_extra, seed_rows
from pricing_sources import EPOCH, OPENAI_SOURCE_ID, active_channels
from tests.pricing_catalog import ACTIVE_MODELS

ACTIVE = active_channels(ACTIVE_MODELS, ["(1P)"])  # 활성 63채널 + OpenAI 공식 가격 11채널(openai-list:<family_key>, v2.49.0)
COLUMNS = [f"{f}_per_mtok" for f in EXTRA_FIELDS]
CACHE = ("cache_read", "cache_write", "cache_write_1h")
GPT = ("cache_read", "cache_write", "long_input", "long_output", "long_cache_read", "long_cache_write")
N = None

# Interface Contract C8 — pricing_seed의 표와 따로 적는다(표를 옮겨 적다 틀리면 여기서 잡힌다).
CLAUDE_GLOBAL = {  # 캐시 읽기, 5분 쓰기, 1시간 쓰기 — Bedrock Global = Claude Platform on AWS(Anthropic 문서), 예외는 CLAUDE_CP
    "claude-fable-5-2": (0.2, 10, 16), "claude-fable-5-1": (0.25, 12.5, 20),
    "claude-opus-5-6": (0.2, 5, 8), "claude-opus-5-5": (0.2, 5, 8),  # 5.6은 v2.49.0, 오퍼와 Anthropic 문서 모두 5.5와 같은 값
    "claude-opus-5": (0.5, 6.25, 10), "claude-sonnet-5-6": (0.1, 2.5, 4), "claude-sonnet-5-5": (0.1, 2.5, 4),
    "claude-sonnet-5": (0.2, 2.5, 4), "claude-haiku-5-5": (0.01, 0.125, 0.2),
}
# CP가 Bedrock Global과 다른 패밀리 — Sonnet 5.5 캐시 읽기는 2026-10-07 offer가 0.1로 내렸지만 Anthropic 문서 표는 0.2(v2.33.0)
CLAUDE_CP = {**CLAUDE_GLOBAL, "claude-sonnet-5-5": (0.2, 2.5, 4)}
CLAUDE_US = {  # US CRIS와 서울 in-region(APN2_*_standard, v2.32.0) — 같은 값
    "claude-fable-5-2": (0.22, 11, 17.6), "claude-fable-5-1": (0.275, 13.75, 22),
    "claude-opus-5-6": (0.22, 5.5, 8.8), "claude-opus-5-5": (0.22, 5.5, 8.8),
    "claude-opus-5": (0.55, 6.875, 11), "claude-sonnet-5-6": (0.11, 2.75, 4.4), "claude-sonnet-5-5": (0.11, 2.75, 4.4),
    "claude-sonnet-5": (0.22, 2.75, 4.4), "claude-haiku-5-5": (0.011, 0.1375, 0.22),
}
# 긴 컨텍스트(100K 토큰 초과) 입력, 출력, 캐시 읽기, 캐시 쓰기 — Claude는 Haiku 5.5만(v2.33.0), CP = Global
CLAUDE_LONG = {"claude-haiku-5-5": {"global": (0.5, 2.5, 0.05, 0.625), "cp": (0.5, 2.5, 0.05, 0.625),
                                    "us": (0.55, 2.75, 0.055, 0.6875)}}
LONG = ("long_input", "long_output", "long_cache_read", "long_cache_write")
GPT_STANDARD = {  # US CRIS와 모든 in-region 채널 — GPT 순서
    "gpt-6.3-astra": (0.44, 11, 17.6, 66, 0.88, 22),  # 2026-12-11 오퍼 — GPT 6.2 Astra와 같은 값
    "gpt-6.2-astra": (0.44, 11, 17.6, 66, 0.88, 22), "gpt-6.2-sol": (0.11, 2.75, 4.4, 16.5, 0.22, 5.5),  # 2026-11-17 오퍼
    "gpt-6.1-sol": (0.11, 2.75, N, N, N, N),  # 오퍼의 긴 컨텍스트 출력이 짧은 컨텍스트보다 낮다: 긴 컨텍스트 없음
    "gpt-6.1-terra": (0.055, 1.375, 2.2, 8.25, 0.11, 2.75),  # 2026-10-27 오퍼 — 긴 컨텍스트 출력 8.25 > 5.5, 정상값
    "gpt-6-astra": (1.1, 13.75, 22, 82.5, 2.2, 27.5), "gpt-6-sol": (0.22, 2.75, 4.4, 16.5, 0.44, 5.5),
    "gpt-6-luna": (0.011, 0.1375, 0.22, 0.825, 0.022, 0.275),
    # GPT 5.6 and 5.5 left in v2.43.0 (ADR-038); GPT 5.6 came back in v2.45.0 (ADR-040) — the offers read on 2026-11-25
    "gpt-5.6-sol": (0.44, 5.5, 8.8, 33, 0.88, 11), "gpt-5.6-terra": (0.22, 2.75, 4.4, 19.8, 0.44, 5.5),
    "gpt-5.6-luna": (0.022, 0.275, 0.44, 1.98, 0.044, 0.55),
}
GPT_GLOBAL = {  # Global CRIS
    "gpt-6.3-astra": (0.4, 10, 16, 60, 0.8, 20),
    "gpt-6.2-astra": (0.4, 10, 16, 60, 0.8, 20), "gpt-6.2-sol": (0.1, 2.5, 4, 15, 0.2, 5),
    "gpt-6.1-sol": (0.1, 2.5, N, N, N, N),
    "gpt-6.1-terra": (0.05, 1.25, 2, 7.5, 0.1, 2.5),
    "gpt-6-astra": (1, 12.5, 20, 75, 2, 25), "gpt-6-sol": (0.2, 2.5, 4, 15, 0.4, 5),
    "gpt-6-luna": (0.01, 0.125, 0.2, 0.75, 0.02, 0.25),
    "gpt-5.6-sol": (0.4, 5, 8, 30, 0.8, 10), "gpt-5.6-terra": (0.2, 2.5, 4, 18, 0.4, 5),
    "gpt-5.6-luna": (0.02, 0.25, 0.4, 1.8, 0.04, 0.5),
}
OPENAI_LIST = {  # 입력, 출력, 그다음 GPT 순서 — OpenAI 문서 Standard 표
    "gpt-6.3-astra": (8, 40, 0.4, 10, 16, 60, 0.8, 20),  # 2026-12-11 문서(캐시 쓰기 = "30m write" 열)
    "gpt-6.2-astra": (8, 40, 0.4, 10, 16, 60, 0.8, 20),  # 2026-11-17 문서(캐시 쓰기 = "30m write" 열)
    "gpt-6.2-sol": (2, 10, 0.1, 2.5, 4, 15, 0.2, 5),
    "gpt-6.1-sol": (2, 10, 0.1, 2.5, 4, 15, 0.2, 5),  # OpenAI 문서의 긴 컨텍스트 출력 15는 그대로
    "gpt-6.1-terra": (1, 5, 0.05, 1.25, 2, 7.5, 0.1, 2.5),  # 2026-10-27 문서(캐시 쓰기 = "30m write" 열)
    "gpt-6-astra": (10, 50, 1, 12.5, 20, 75, 2, 25), "gpt-6-sol": (2, 10, 0.2, 2.5, 4, 15, 0.4, 5),
    "gpt-6-luna": (0.1, 0.5, 0.01, 0.125, 0.2, 0.75, 0.02, 0.25),
    "gpt-5.6-sol": (4, 20, 0.4, 5, 8, 30, 0.8, 10), "gpt-5.6-terra": (2, 12, 0.2, 2.5, 4, 18, 0.4, 5),  # v2.45.0
    "gpt-5.6-luna": (0.2, 1.2, 0.02, 0.25, 0.4, 1.8, 0.04, 0.5),
}
NOVA = {"cache_read": 0.0825, "cache_write": 0}  # Nova 캐시 쓰기는 공식 $0 — None이 아니라 0
# Amazon Ergo 1.0 (v2.46.0, 2026-12-02 Price List) — 캐시 읽기, 30분 캐시 쓰기
ERGO = {"global": {"cache_read": 0.03, "cache_write": 1.25}, "us": {"cache_read": 0.033, "cache_write": 1.375}}

OPUS_G, OPUS_US = "global.anthropic.claude-opus-5-5", "us.anthropic.claude-opus-5-5"
# v2.38.x까지는 Opus 4.6 US, GPT 5.4 us-east-1, CP Haiku 4.5였고(v2.39.0에 모니터링에서 뺐다) v2.42.x까지는 Opus 4.8 US,
# GPT 5.6 Sol Global, GPT 5.5 us-east-1, CP Opus 4.8이었다(v2.43.0에 뺐다) — 같은 성질의 남은 채널로 바꿨다. GPT 6.1 Sol은
# 긴 컨텍스트 seed가 None인 채널이다(GPT 5.5는 캐시 쓰기도 None이었다).
OPUS5_US, SOL_G = "us.anthropic.claude-opus-5", "openai:global:global.openai.gpt-6-sol"
SOL61_E1, NOVA_ID, CP_OPUS5 = "openai:us-east-1:openai.gpt-6.1-sol", "us.amazon.nova-2-lite-v1:0", "anthropic:claude-opus-5"


def _expected(ident) -> dict:
    if ident.provider == "amazon":
        named = NOVA if ident.family_key == "nova-2-lite" else ERGO[ident.channel]
    elif ident.provider == "anthropic":
        table = {"global": CLAUDE_GLOBAL, "cp": CLAUDE_CP}.get(ident.channel, CLAUDE_US)
        named = dict(zip(CACHE, table[ident.family_key]))
        named.update(zip(LONG, CLAUDE_LONG.get(ident.family_key, {}).get(ident.channel, ())))
    elif ident.channel == "openai_list":
        named = dict(zip(GPT, OPENAI_LIST[ident.family_key][2:]))
    else:
        named = dict(zip(GPT, (GPT_GLOBAL if ident.channel == "global" else GPT_STANDARD)[ident.family_key]))
    return {**dict.fromkeys(EXTRA_FIELDS), **named}


@pytest.fixture()
def engine():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    models.Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def _rows(eng):
    with sessionmaker(bind=eng)() as s:
        return {r.model_id: r for r in s.execute(select(models.PriceHistory)).scalars()}


def _extras_of(row) -> dict:
    return {f: getattr(row, c) for f, c in zip(EXTRA_FIELDS, COLUMNS)}


def _add(eng, model_id, inp, out, status="seed", **extras):
    ident = ACTIVE[model_id]
    with sessionmaker(bind=eng)() as s:
        s.add(models.PriceHistory(model_id=model_id, family_key=ident.family_key, channel=ident.channel,
                                  input_per_mtok=inp, output_per_mtok=out, effective_from=EPOCH,
                                  source_id="offer:v2300-seed", status=status, **extras))
        s.commit()


def test_the_active_set_has_63_channels_plus_eleven_openai_list_channels():
    assert len(ACTIVE) == 74  # 63 in v2.46.0 (53 + 10), 67 in v2.47.0 (56 + 11), 68 in v2.48.0 (57 + 11)
    assert sorted(i.family_key for i in ACTIVE.values() if i.channel == "openai_list") == sorted(OPENAI_LIST)


@pytest.mark.parametrize("model_id", sorted(ACTIVE))
def test_every_active_channel_has_exactly_the_contract_extras(model_id):
    got = seed_extra(model_id, ACTIVE[model_id])
    assert got == _expected(ACTIVE[model_id]), model_id
    assert list(got) == list(EXTRA_FIELDS)
    assert all(v is None or type(v) is float for v in got.values()), got


def test_openai_list_seed_rows_are_the_openai_doc_input_and_output():
    rows = seed_rows(ACTIVE)
    for family_key, values in OPENAI_LIST.items():
        assert rows[f"openai-list:{family_key}"] == (values[0], values[1], OPENAI_SOURCE_ID), family_key


def test_seed_extra_returns_a_copy():
    first = seed_extra(OPUS_G, ACTIVE[OPUS_G])
    first["cache_read"] = 99.0
    assert seed_extra(OPUS_G, ACTIVE[OPUS_G])["cache_read"] == 0.2


def test_new_seed_rows_carry_the_extras_and_a_rerun_changes_nothing(engine, caplog):
    with caplog.at_level(logging.INFO, logger="pricing_seed"):
        assert ensure_seed(engine, ACTIVE) == 74
    rows = _rows(engine)
    assert set(rows) == set(ACTIVE)
    for model_id, row in rows.items():
        assert _extras_of(row) == _expected(ACTIVE[model_id]), model_id
        assert (row.status, row.observed_at) == ("seed", None)
    assert rows[NOVA_ID].cache_write_per_mtok == 0.0 and rows[SOL61_E1].long_cache_write_per_mtok is None
    assert "filled cache/long-context" not in caplog.text
    assert ensure_seed(engine, ACTIVE) == 0
    assert {m: _extras_of(r) for m, r in _rows(engine).items()} == {m: _extras_of(r) for m, r in rows.items()}


def test_v230_seed_rows_get_only_their_null_extras_filled(engine, caplog):
    _add(engine, OPUS_G, 4.0, 20.0)                              # v2.30.0 seed row: every extra NULL
    _add(engine, SOL61_E1, 2.2, 11.0)
    _add(engine, NOVA_ID, 0.33, 2.75)
    _add(engine, CP_OPUS5, 5.0000000004, 25.0)                   # equal to the seed at 6 decimals
    _add(engine, OPUS_US, 4.4, 22.0, cache_read_per_mtok=0.3)    # a value that is already set is never overwritten
    _add(engine, OPUS5_US, 5.0, 25.0)                            # not the seed value (5.5 / 27.5): left alone
    _add(engine, SOL_G, 2.0, 10.0, status="verified")            # only status='seed' rows are filled
    with caplog.at_level(logging.INFO, logger="pricing_seed"):
        assert ensure_seed(engine, ACTIVE) == 74 - 7              # the return value still counts inserted rows only
    assert "Price seed filled cache/long-context fields on 5 rows" in caplog.messages
    rows = _rows(engine)
    for model_id in (OPUS_G, SOL61_E1, NOVA_ID, CP_OPUS5):
        assert _extras_of(rows[model_id]) == _expected(ACTIVE[model_id]), model_id
    assert rows[SOL61_E1].long_input_per_mtok is None and rows[SOL61_E1].long_cache_write_per_mtok is None
    assert rows[NOVA_ID].cache_write_per_mtok == 0.0
    assert (rows[OPUS_US].cache_read_per_mtok, rows[OPUS_US].cache_write_per_mtok,
            rows[OPUS_US].cache_write_1h_per_mtok) == (0.3, 5.5, 8.8)
    assert _extras_of(rows[OPUS5_US]) == dict.fromkeys(EXTRA_FIELDS)
    assert _extras_of(rows[SOL_G]) == dict.fromkeys(EXTRA_FIELDS)
    assert (rows[OPUS_G].input_per_mtok, rows[OPUS_G].output_per_mtok, rows[OPUS_G].status) == (4.0, 20.0, "seed")
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="pricing_seed"):
        assert ensure_seed(engine, ACTIVE) == 0                   # idempotent: nothing left to insert or fill
    assert "filled cache/long-context" not in caplog.text
    assert _extras_of(_rows(engine)[OPUS_US])["cache_read"] == 0.3


def test_a_value_committed_between_the_snapshot_and_the_update_is_kept(engine):
    """The fill writes COALESCE(column, seed) — a concurrent sync that fills a column after the SELECT wins."""
    _add(engine, OPUS_G, 4.0, 20.0)                              # v2.30.0 seed row: every extra NULL in the snapshot
    raced: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def concurrent_sync(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("UPDATE price_history") and not raced:
            raced.append(statement)
            cursor.execute("UPDATE price_history SET cache_read_per_mtok = 0.3 WHERE model_id = ?", (OPUS_G,))

    assert ensure_seed(engine, ACTIVE) == 74 - 1
    event.remove(engine, "before_cursor_execute", concurrent_sync)
    assert raced, "the fill UPDATE never ran"
    row = _rows(engine)[OPUS_G]
    assert (row.cache_read_per_mtok, row.cache_write_per_mtok, row.cache_write_1h_per_mtok) == (0.3, 5.0, 8.0)


class _Begin:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self.conn

    def __exit__(self, *exc):
        return False


def test_postgres_fills_inside_the_seed_transaction_after_the_lock():
    log: list[str] = []
    old = SimpleNamespace(id=7, model_id=NOVA_ID, input_per_mtok=0.33, output_per_mtok=2.75,
                          **{c: None for c in COLUMNS})

    def execute(stmt, params=None):
        sql = str(stmt)
        log.append(sql)
        if sql.startswith("SELECT DISTINCT"):
            return SimpleNamespace(scalars=lambda: iter([NOVA_ID]))
        if sql.startswith("SELECT price_history.id"):
            return SimpleNamespace(all=lambda: [old])
        return SimpleNamespace()

    pg = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"),
                         begin=lambda: _Begin(SimpleNamespace(execute=execute)))
    assert ensure_seed(pg, {NOVA_ID: ACTIVE[NOVA_ID], OPUS_G: ACTIVE[OPUS_G]}) == 1
    assert log[:3] == ["SET LOCAL statement_timeout = '30000'", "SET LOCAL lock_timeout = '5000'",
                       "SELECT pg_advisory_xact_lock(917350003)"]
    assert [s.split()[0] + " " + s.split()[1] for s in log[3:]] == [
        "SELECT DISTINCT", "INSERT INTO", "SELECT price_history.id,", "UPDATE price_history"]
    assert "cache_read_per_mtok" in log[-1] and "cache_write_per_mtok" in log[-1] and "long_input" not in log[-1]
    for col in ("cache_read_per_mtok", "cache_write_per_mtok"):      # never a bare overwrite of a concurrent value
        assert f"{col}=coalesce(price_history.{col}, " in log[-1], log[-1]

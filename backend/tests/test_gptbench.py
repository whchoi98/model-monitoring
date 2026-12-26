"""GPT on AWS 벤치 (v2.18.0) — run_cycle 저장·데드라인, 호출 wall-clock 상한(v2.28.0)과 라우터 집계 회귀 테스트."""

import sys
import threading
import time
import types
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models


@pytest.fixture()
def engine():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    models.Base.metadata.create_all(engine)
    return engine


@pytest.fixture()
def session_factory(engine):
    return sessionmaker(bind=engine)


BENCH_ENV = {
    "OPENAI_API_KEY": "test",
    "OPENAI_US_EAST_1_BASE_URL": "http://e1",
    "OPENAI_US_EAST_2_BASE_URL": "http://e2",
    "OPENAI_US_WEST_2_BASE_URL": "http://w2",
    "OPENAI_GLOBAL_BASE_URL": "http://gl",
    "OPENAI_US_BASE_URL": "http://us",
    # GPT 5.4 (v2.39.0, ADR-034) and GPT 5.5 (v2.43.0, ADR-038): no production spec reads them; the frozen four-lane
    # spec (lane_env) still does, and an injected env must not bring their channels back. GPT 5.6 Terra left with
    # GPT 5.5 and came back in v2.45.0 (ADR-040), so the production spec reads its env again
    "BEDROCK_OPENAI_GPT_54_MODEL_ID": "openai.gpt-5.4",
    "BEDROCK_OPENAI_GPT_55_MODEL_ID": "openai.gpt-5.5",
    "BEDROCK_OPENAI_GPT_56_TERRA_MODEL_ID": "openai.gpt-5.6-terra",
    "BEDROCK_OPENAI_GPT_6_ASTRA_MODEL_ID": "openai.gpt-6-astra",
    "BEDROCK_OPENAI_GPT_6_SOL_MODEL_ID": "openai.gpt-6-sol",
    "BEDROCK_OPENAI_GPT_6_LUNA_MODEL_ID": "openai.gpt-6-luna",
    "BEDROCK_OPENAI_GPT_61_SOL_MODEL_ID": "openai.gpt-6.1-sol",
    "BEDROCK_OPENAI_GPT_61_TERRA_MODEL_ID": "openai.gpt-6.1-terra",
    "BEDROCK_OPENAI_GPT_62_ASTRA_MODEL_ID": "openai.gpt-6.2-astra",  # v2.44.0
    "BEDROCK_OPENAI_GPT_62_SOL_MODEL_ID": "openai.gpt-6.2-sol",  # v2.44.0
}


@pytest.fixture()
def bench_env(monkeypatch):
    for k, v in BENCH_ENV.items():
        monkeypatch.setenv(k, v)


def _fake_call(ttfb=800.0, ttft=1700.0, error=None):
    def call(region, actual_id):
        return dict(ttfb_ms=None if error else ttfb, ttft_ms=None if error else ttft,
                    cached_tokens=55646, reasoning_tokens=60, output_tokens=90,
                    input_tokens=55839, error=error)
    return call


def test_bench_channels_includes_gpt6_astra_three_channels(bench_env):
    """GPT 6 Astra 3채널 (v2.25.1 사용자 결정) — Global CRIS, US CRIS, Mantle us-east-1.

    Mantle 인리전은 v2.25.1~v2.37.x us-west-2(us-east-1/us-east-2 404, 2026-09-09·09-23)였고, 2026-10-27 us-east-1이 200이라
    같은 날 사용자 결정으로 us-east-1로 옮겼다(Mantle 인리전 us-east-1 일원화, v2.38.0).
    """
    import gptbench

    astra = [c for c in gptbench.bench_channels() if c["family"] == "GPT 6 Astra"]
    assert [(c["model_id"], c["model_name"]) for c in astra] == [
        ("openai:global:global.openai.gpt-6-astra", "OpenAI GPT 6 Astra (Global)"),
        ("openai:us:us.openai.gpt-6-astra", "OpenAI GPT 6 Astra (US)"),
        ("openai:us-east-1:openai.gpt-6-astra", "OpenAI GPT 6 Astra (us-east-1)"),
    ]
    assert not [c for c in astra if c["region"] in ("us-east-2", "us-west-2")]


def test_bench_channels_includes_gpt6_sol_luna_three_channels_each(bench_env):
    """GPT 6 Sol/Luna 각 3채널 편입 (v2.28.0 사용자 결정) — Global CRIS, US CRIS, Mantle us-east-1.

    Mantle 인리전은 us-east-1 단독(us-east-2/us-west-2는 현재 미지원 404 — 사용자 결정으로 제외). 라벨은 prober 등록
    라벨과 바이트 동일해야 한다(아래 test_bench_channel_keys_match_prober_registration이 교차 검증).
    """
    import gptbench

    chans = gptbench.bench_channels()
    new = [(c["family"], c["region"], c["model_id"], c["model_name"])
           for c in chans if c["family"] in ("GPT 6 Sol", "GPT 6 Luna")]
    assert new == [
        ("GPT 6 Sol", "global", "openai:global:global.openai.gpt-6-sol", "OpenAI GPT 6 Sol (Global)"),
        ("GPT 6 Sol", "us", "openai:us:us.openai.gpt-6-sol", "OpenAI GPT 6 Sol (US)"),
        ("GPT 6 Sol", "us-east-1", "openai:us-east-1:openai.gpt-6-sol", "OpenAI GPT 6 Sol (us-east-1)"),
        ("GPT 6 Luna", "global", "openai:global:global.openai.gpt-6-luna", "OpenAI GPT 6 Luna (Global)"),
        ("GPT 6 Luna", "us", "openai:us:us.openai.gpt-6-luna", "OpenAI GPT 6 Luna (US)"),
        ("GPT 6 Luna", "us-east-1", "openai:us-east-1:openai.gpt-6-luna", "OpenAI GPT 6 Luna (us-east-1)"),
    ]
    # GPT 6 Sol/Luna 6채널 뒤에 GPT 6.1 Sol 3채널(v2.32.0), GPT 6.1 Terra 3채널(v2.38.0), GPT 6.2 Astra와 GPT 6.2 Sol
    # 3채널씩(v2.44.0), 되살린 GPT 5.6 Terra 2채널(v2.45.0)이 목록 끝 — 데드라인 컷이 뒤쪽 채널부터 떨어진다.
    assert [c["family"] for c in chans[-20:-14]] == ["GPT 6 Sol"] * 3 + ["GPT 6 Luna"] * 3
    assert [c["family"] for c in chans[-14:-8]] == ["GPT 6.1 Sol"] * 3 + ["GPT 6.1 Terra"] * 3
    assert [c["family"] for c in chans[-8:-2]] == ["GPT 6.2 Astra"] * 3 + ["GPT 6.2 Sol"] * 3
    assert [c["family"] for c in chans[-2:]] == ["GPT 5.6 Terra"] * 2
    # GPT 5.x 중 벤치 대상은 5.6 Terra뿐이다 — 5.6 Sol/Luna는 처음부터 아니고, 5.5는 v2.43.0에 뺐다("6 Sol" 부분 문자열 혼동 방지).
    assert {c["family"] for c in chans if c["family"].startswith("GPT 5.")} == {"GPT 5.6 Terra"}


def test_bench_channels_includes_gpt61_sol_three_channels(bench_env):
    """GPT 6.1 Sol 3채널 편입 (v2.32.0, 2026-09-30 사용자 요청) — Global CRIS, US CRIS, Mantle us-east-1.

    Mantle us-east-2/us-west-2는 404 not_found_error(2026-09-30 실측)라 채널이 생기면 안 된다. 라벨은 prober 등록
    라벨과 바이트 동일(test_bench_channel_keys_match_prober_registration이 교차 검증).
    """
    import gptbench

    sol61 = [c for c in gptbench.bench_channels() if c["family"] == "GPT 6.1 Sol"]
    assert [(c["region"], c["actual_id"], c["model_id"], c["model_name"]) for c in sol61] == [
        ("global", "global.openai.gpt-6.1-sol", "openai:global:global.openai.gpt-6.1-sol", "OpenAI GPT 6.1 Sol (Global)"),
        ("us", "us.openai.gpt-6.1-sol", "openai:us:us.openai.gpt-6.1-sol", "OpenAI GPT 6.1 Sol (US)"),
        ("us-east-1", "openai.gpt-6.1-sol", "openai:us-east-1:openai.gpt-6.1-sol", "OpenAI GPT 6.1 Sol (us-east-1)"),
    ]
    assert not [c for c in sol61 if c["region"] in ("us-east-2", "us-west-2")]


def test_bench_channels_gpt61_sol_needs_its_env(bench_env, monkeypatch):
    """BEDROCK_OPENAI_GPT_61_SOL_MODEL_ID가 없으면(이미지만 배포) 6.1 Sol 3채널만 조용히 빠지고 20채널은 그대로다."""
    import gptbench

    monkeypatch.delenv("BEDROCK_OPENAI_GPT_61_SOL_MODEL_ID")
    chans = gptbench.bench_channels()
    assert len(chans) == 20
    assert not any(c["family"] == "GPT 6.1 Sol" for c in chans)


def test_bench_channels_gpt61_terra_needs_its_env(bench_env, monkeypatch):
    """BEDROCK_OPENAI_GPT_61_TERRA_MODEL_ID가 없으면(이미지만 배포) 6.1 Terra 3채널만 조용히 빠진다(v2.38.0)."""
    import gptbench

    monkeypatch.delenv("BEDROCK_OPENAI_GPT_61_TERRA_MODEL_ID")
    chans = gptbench.bench_channels()
    assert len(chans) == 20
    assert not any(c["family"] == "GPT 6.1 Terra" for c in chans)


@pytest.mark.parametrize("env, family, other", [
    ("BEDROCK_OPENAI_GPT_62_ASTRA_MODEL_ID", "GPT 6.2 Astra", "GPT 6.2 Sol"),
    ("BEDROCK_OPENAI_GPT_62_SOL_MODEL_ID", "GPT 6.2 Sol", "GPT 6.2 Astra"),
])
def test_bench_channels_gpt62_need_their_env(bench_env, monkeypatch, env, family, other):
    """GPT 6.2 Astra, GPT 6.2 Sol(v2.44.0)도 모델마다 env 하나다 — 없으면 그 모델 3채널만 조용히 빠진다."""
    import gptbench

    monkeypatch.delenv(env)
    chans = gptbench.bench_channels()
    assert len(chans) == 20
    assert not any(c["family"] == family for c in chans)
    assert sum(1 for c in chans if c["family"] == other) == 3


def test_bench_channels_gpt56_terra_is_back_with_two_channels_and_needs_its_env(bench_env, monkeypatch):
    """GPT 5.6 Terra 2채널 복귀 (v2.45.0, 2026-11-25 사용자 요청) — Global CRIS와 Mantle us-east-1, v2.42.x와 같은 채널.
    US CRIS 채널은 없다. BEDROCK_OPENAI_GPT_56_TERRA_MODEL_ID가 없으면 그 2채널만 조용히 빠진다."""
    import gptbench

    terra = [c for c in gptbench.bench_channels() if c["family"] == "GPT 5.6 Terra"]
    assert [(c["region"], c["actual_id"], c["model_id"], c["model_name"]) for c in terra] == [
        ("global", "global.openai.gpt-5.6-terra", "openai:global:global.openai.gpt-5.6-terra", "OpenAI GPT 5.6 Terra (Global)"),
        ("us-east-1", "openai.gpt-5.6-terra", "openai:us-east-1:openai.gpt-5.6-terra", "OpenAI GPT 5.6 Terra (us-east-1)"),
    ]
    monkeypatch.delenv("BEDROCK_OPENAI_GPT_56_TERRA_MODEL_ID")
    chans = gptbench.bench_channels()
    assert len(chans) == 21
    assert not any(c["family"] == "GPT 5.6 Terra" for c in chans)


def test_bench_channels_includes_gpt62_astra_and_sol_three_channels_each(bench_env):
    """GPT 6.2 Astra, GPT 6.2 Sol 각 3채널 (v2.44.0, 2026-11-17 사용자 요청) — Global CRIS, US CRIS, Mantle us-east-1.
    2026-11-17 벤치 요청 형태로 여섯 채널 모두 200, 둘째 호출 cached_tokens 55839."""
    import gptbench

    chans = gptbench.bench_channels()
    for family, fm in (("GPT 6.2 Astra", "openai.gpt-6.2-astra"), ("GPT 6.2 Sol", "openai.gpt-6.2-sol")):
        mine = [c for c in chans if c["family"] == family]
        assert [(c["region"], c["actual_id"], c["model_id"], c["model_name"]) for c in mine] == [
            ("global", f"global.{fm}", f"openai:global:global.{fm}", f"OpenAI {family} (Global)"),
            ("us", f"us.{fm}", f"openai:us:us.{fm}", f"OpenAI {family} (US)"),
            ("us-east-1", fm, f"openai:us-east-1:{fm}", f"OpenAI {family} (us-east-1)"),
        ]


def test_bench_channels_matrix(bench_env):
    """astra×3 + sol×3 + luna×3 + 6.1 sol×3 + 6.1 terra×3 + 6.2 astra×3 + 6.2 sol×3 (Global, US CRIS, us-east-1) + 5.6 terra×2
    (Global, us-east-1) = 23채널 (Mantle 인리전 us-east-1 8 + CRIS 15). v2.38.0(2026-10-27 사용자 결정)에서 Mantle 인리전을 us-east-1로 모았고 — v2.37.x는
    21채널(5.4 ×3 리전, 5.5 ×2, 5.6 Terra 인리전 ×3, Astra us-west-2) — v2.39.0(같은 날 사용자 결정)에서 GPT 5.4를,
    v2.43.0(2026-11-10 사용자 결정)에서 GPT 5.5(us-east-1)와 GPT 5.6 Terra(Global, us-east-1)를 뺐다(18 → 15채널). 그 env가
    있어도 채널은 없다. v2.44.0(2026-11-17 사용자 요청)에서 GPT 6.2 Astra와 GPT 6.2 Sol을 목록 끝에 더했다(15 → 21채널).
    v2.45.0(2026-11-25 사용자 요청)에서 GPT 5.6 Terra(Global, us-east-1)를 목록 끝에 되살렸다(21 → 23채널, GPT 5.5는 빠진 그대로)."""
    import gptbench

    chans = gptbench.bench_channels()
    assert [(c["model_id"], c["model_name"]) for c in chans] == [
        ("openai:global:global.openai.gpt-6-astra", "OpenAI GPT 6 Astra (Global)"),
        ("openai:us:us.openai.gpt-6-astra", "OpenAI GPT 6 Astra (US)"),
        ("openai:us-east-1:openai.gpt-6-astra", "OpenAI GPT 6 Astra (us-east-1)"),
        ("openai:global:global.openai.gpt-6-sol", "OpenAI GPT 6 Sol (Global)"),
        ("openai:us:us.openai.gpt-6-sol", "OpenAI GPT 6 Sol (US)"),
        ("openai:us-east-1:openai.gpt-6-sol", "OpenAI GPT 6 Sol (us-east-1)"),
        ("openai:global:global.openai.gpt-6-luna", "OpenAI GPT 6 Luna (Global)"),
        ("openai:us:us.openai.gpt-6-luna", "OpenAI GPT 6 Luna (US)"),
        ("openai:us-east-1:openai.gpt-6-luna", "OpenAI GPT 6 Luna (us-east-1)"),
        ("openai:global:global.openai.gpt-6.1-sol", "OpenAI GPT 6.1 Sol (Global)"),
        ("openai:us:us.openai.gpt-6.1-sol", "OpenAI GPT 6.1 Sol (US)"),
        ("openai:us-east-1:openai.gpt-6.1-sol", "OpenAI GPT 6.1 Sol (us-east-1)"),
        ("openai:global:global.openai.gpt-6.1-terra", "OpenAI GPT 6.1 Terra (Global)"),
        ("openai:us:us.openai.gpt-6.1-terra", "OpenAI GPT 6.1 Terra (US)"),
        ("openai:us-east-1:openai.gpt-6.1-terra", "OpenAI GPT 6.1 Terra (us-east-1)"),
        ("openai:global:global.openai.gpt-6.2-astra", "OpenAI GPT 6.2 Astra (Global)"),
        ("openai:us:us.openai.gpt-6.2-astra", "OpenAI GPT 6.2 Astra (US)"),
        ("openai:us-east-1:openai.gpt-6.2-astra", "OpenAI GPT 6.2 Astra (us-east-1)"),
        ("openai:global:global.openai.gpt-6.2-sol", "OpenAI GPT 6.2 Sol (Global)"),
        ("openai:us:us.openai.gpt-6.2-sol", "OpenAI GPT 6.2 Sol (US)"),
        ("openai:us-east-1:openai.gpt-6.2-sol", "OpenAI GPT 6.2 Sol (us-east-1)"),
        ("openai:global:global.openai.gpt-5.6-terra", "OpenAI GPT 5.6 Terra (Global)"),
        ("openai:us-east-1:openai.gpt-5.6-terra", "OpenAI GPT 5.6 Terra (us-east-1)"),
    ]
    assert len(chans) == 23
    assert sum(1 for c in chans if c["region"] in ("global", "us")) == 15
    assert {c["region"] for c in chans if c["region"] not in ("global", "us")} == {"us-east-1"}
    # pseudo-region 채널 id는 접두사 파생, 라벨은 "(Global)"/"(US)" 대문자 (prober 규약).
    glb = [c for c in chans if c["region"] == "global"]
    assert [c["family"] for c in glb] == ["GPT 6 Astra", "GPT 6 Sol", "GPT 6 Luna", "GPT 6.1 Sol", "GPT 6.1 Terra",
                                          "GPT 6.2 Astra", "GPT 6.2 Sol", "GPT 5.6 Terra"]
    assert not [c for c in chans if c["region"] == "us" and c["family"] == "GPT 5.6 Terra"]  # no US CRIS channel


def test_bench_channel_keys_match_prober_registration(bench_env, monkeypatch):
    """벤치 채널 키/라벨은 prober._register_openai_models 산출물과 바이트 동일해야 한다.

    gpt_bench_results.model_id/model_name은 대시보드 채널과 같은 스킴이어야 화면(MODEL_COLORS,
    channelRank)과 정렬되고, id 파생 규칙이 두 곳에 중복되면 조용히 드리프트한다.
    """
    import gptbench
    import prober

    monkeypatch.delenv("OPENAI_1P_API_KEY", raising=False)
    monkeypatch.setattr(prober, "AVAILABLE_MODELS", dict(prober.AVAILABLE_MODELS))
    prober._register_openai_models()

    for c in gptbench.bench_channels():
        assert prober.AVAILABLE_MODELS.get(c["model_id"]) == c["model_name"], c["model_id"]


def test_bench_channels_no_global_env(bench_env, monkeypatch):
    """OPENAI_GLOBAL_BASE_URL 미설정이면 Global 채널(Astra, Sol, Luna, 6.1 Sol, 6.1 Terra, 6.2 Astra, 6.2 Sol, 5.6 Terra)만
    조용히 빠진다."""
    import gptbench

    monkeypatch.delenv("OPENAI_GLOBAL_BASE_URL")
    chans = gptbench.bench_channels()
    assert len(chans) == 15
    assert not any(c["region"] == "global" for c in chans)


def test_bench_channels_no_us_env(bench_env, monkeypatch):
    """OPENAI_US_BASE_URL 미설정이면 US CRIS 채널(Astra, Sol, Luna, 6.1 Sol, 6.1 Terra, 6.2 Astra, 6.2 Sol)만 빠지고(KeyError
    없이) 나머지 16채널 유지(GPT 5.6 Terra는 US CRIS 채널이 없어 두 채널 그대로)."""
    import gptbench

    monkeypatch.delenv("OPENAI_US_BASE_URL")
    chans = gptbench.bench_channels()
    assert len(chans) == 16
    assert not any(c["region"] == "us" for c in chans)
    for fam in ("GPT 6 Astra", "GPT 6 Sol", "GPT 6 Luna", "GPT 6.1 Sol", "GPT 6.1 Terra", "GPT 6.2 Astra", "GPT 6.2 Sol",
                "GPT 5.6 Terra"):
        assert sum(1 for c in chans if c["family"] == fam) == 2


def test_run_cycle_persists_rows(bench_env, session_factory, monkeypatch):
    import database
    import gptbench

    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(gptbench, "one_call", _fake_call())
    monkeypatch.setattr(gptbench, "RUNS_PER_CHANNEL", 2)

    res = gptbench.run_cycle()
    assert res["rows"] == 46 and res["errors"] == 0  # 23ch × 2

    s = session_factory()
    rows = s.query(models.GptBenchResult).all()
    assert len(rows) == 46
    assert all(r.cycle_ts == rows[0].cycle_ts for r in rows)  # 사이클 그룹 키 동일
    assert rows[0].gap_ms == pytest.approx(900.0)
    s.close()


def test_run_cycle_deadline_skips_channels(bench_env, session_factory, monkeypatch):
    """데드라인 초과 시 남은 채널은 skip으로 보고 (15분 스케줄 겹침 방지)."""
    import database
    import gptbench

    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(gptbench, "one_call", _fake_call())
    monkeypatch.setattr(gptbench, "RUNS_PER_CHANNEL", 1)
    monkeypatch.setattr(gptbench, "CYCLE_DEADLINE_S", 0.0)  # 즉시 초과

    res = gptbench.run_cycle()
    assert res["rows"] == 0
    assert len(res["skipped_channels"]) == 23


def _seed(session_factory, cycles=3, channels=2, runs=3, base_ttfb=700.0, start_min_ago=20):
    """사이클 시드 — 기본은 모두 '완료'(14분 이상 경과) 사이클."""
    s = session_factory()
    now = datetime.now(timezone.utc)
    for c in range(cycles):
        cts = now - timedelta(minutes=start_min_ago + 15 * c)
        for ch in range(channels):
            for run_no in range(1, runs + 1):
                s.add(models.GptBenchResult(
                    cycle_ts=cts, timestamp=cts, model_id=f"openai:us-east-{ch+1}:m",
                    model_name=f"OpenAI GPT 6 Sol (us-east-{ch+1})", family="GPT 6 Sol",
                    region=f"us-east-{ch+1}", run_no=run_no, status="success",
                    ttfb_ms=base_ttfb + run_no, ttft_ms=base_ttfb + 900 + run_no,
                    gap_ms=900.0, input_tokens=55839, cached_tokens=55646,
                    reasoning_tokens=60, output_tokens=90,
                ))
    s.commit()
    s.close()


@pytest.fixture()
def client(session_factory):
    from database import get_db
    from routers import gptbench as gr

    app = FastAPI()
    app.include_router(gr.router)

    def override():
        s = session_factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override
    return TestClient(app)


def test_latest_aggregates_last_cycle_only(session_factory, client):
    _seed(session_factory, cycles=3, channels=2, runs=3)
    data = client.get("/api/gptbench/latest").json()
    assert len(data["channels"]) == 2
    card = data["channels"][0]
    assert card["runs"] == 3 and card["success"] == 3
    assert card["median_ttfb_ms"] == pytest.approx(702.0)  # 701/702/703의 median
    assert card["cache_hit_rate"] == 1.0


def test_trend_series_grouped_by_cycle(session_factory, client):
    _seed(session_factory, cycles=3, channels=2, runs=3)
    data = client.get("/api/gptbench/trend?hours=24").json()
    assert len(data["series"]) == 2
    assert all(len(sr["points"]) == 3 for sr in data["series"])
    p = data["series"][0]["points"][0]
    assert p["median_gap_ms"] == pytest.approx(900.0)


def test_trend_hours_capped_at_ui_max(client):
    """공개 엔드포인트 — hours 상한 168(UI 최대 7일). 720h 전체 ORM 로드는 21채널에서 ~1.2 GB RSS(OOM 위험)."""
    assert client.get("/api/gptbench/trend?hours=168").status_code == 200
    assert client.get("/api/gptbench/trend?hours=169").status_code == 422
    assert client.get("/api/gptbench/trend?hours=720").status_code == 422
    assert client.get("/api/gptbench/trend?hours=0").status_code == 422


def _seed_mixed_trend(session_factory):
    """성공/오류 혼합, None 지표, 라벨 변경, 범위 밖·진행 중 사이클을 포함한 trend 시드."""
    s = session_factory()
    now = datetime.now(timezone.utc)
    cycles = [now - timedelta(minutes=m) for m in (20, 35, 50, 65)] + [now - timedelta(hours=30)]
    in_progress = now - timedelta(minutes=3)
    for ci, cts in enumerate(cycles + [in_progress]):
        for ch in range(3):
            model_id = f"openai:r{ch}:m"
            # ch0은 오래된 사이클(ci>=2)에서 옛 라벨 — names[]는 cycle_ts 오름차순 마지막(최신) 라벨.
            name = f"OpenAI GPT 6 Sol (r{ch})" if not (ch == 0 and ci >= 2) else "OpenAI GPT 6 Sol old (r0)"
            for run_no in range(1, 5):
                err = (run_no + ci + ch) % 4 == 0
                s.add(models.GptBenchResult(
                    cycle_ts=cts, timestamp=cts, model_id=model_id, model_name=name,
                    family="GPT 6 Sol", region=f"r{ch}", run_no=run_no,
                    status="error" if err else "success",
                    ttfb_ms=None if err else 700.0 + 13 * run_no + 7 * ci + ch,
                    ttft_ms=None if (err or (run_no == 2 and ch == 1)) else 1600.0 + 17 * run_no + ci,
                    gap_ms=None if err else 900.0 + run_no * ch,
                    error_message="boom" if err else None,
                ))
    s.commit()
    s.close()


def _reference_trend(session_factory, hours):
    """v2.28.0 이전 구현(전체 ORM 행 로드)을 그대로 옮긴 기준 — 컬럼 튜플 조회가 응답을 바꾸지 않음을 고정."""
    from routers import gptbench as gr

    s = session_factory()
    try:
        since = datetime.now(timezone.utc) - timedelta(hours=hours)
        query = s.query(models.GptBenchResult).filter(models.GptBenchResult.cycle_ts >= since)
        cutoff = gr._latest_complete_cycle(s)
        if cutoff is not None:
            query = query.filter(models.GptBenchResult.cycle_ts <= cutoff)
        rows = query.order_by(models.GptBenchResult.cycle_ts.asc()).all()
        grouped, names = {}, {}
        for r in rows:
            grouped.setdefault(r.model_id, {}).setdefault(r.cycle_ts, []).append(r)
            names[r.model_id] = r.model_name
        series = []
        for model_id, cyc in grouped.items():
            points = []
            for cts in sorted(cyc.keys()):
                grp = cyc[cts]
                ok = [r for r in grp if r.status == "success"]
                points.append(gr.TrendPoint(
                    cycle_ts=gr._as_aware(cts),  # SQLite는 naive로 돌려준다 — 응답은 언제나 UTC(Z)다
                    median_ttfb_ms=gr._median([r.ttfb_ms for r in ok]),
                    median_ttft_ms=gr._median([r.ttft_ms for r in ok]),
                    median_gap_ms=gr._median([r.gap_ms for r in ok]),
                    errors=len(grp) - len(ok),
                ))
            series.append(gr.TrendSeries(model_id=model_id, model_name=names[model_id], points=points))
        series.sort(key=lambda x: x.model_name)
        return gr.TrendResponse(hours=hours, series=series).model_dump(mode="json")
    finally:
        s.close()


@pytest.mark.parametrize("hours", [24, 168])
def test_trend_column_select_matches_orm_reference(session_factory, client, hours):
    _seed_mixed_trend(session_factory)
    got = client.get(f"/api/gptbench/trend?hours={hours}").json()
    assert got == _reference_trend(session_factory, hours)
    # 시드 형태 확인: 3채널, 24h는 완료 4사이클, 168h는 30시간 전 사이클까지 5사이클 (진행 중 제외)
    assert len(got["series"]) == 3
    assert all(len(sr["points"]) == (4 if hours == 24 else 5) for sr in got["series"])
    assert any(p["errors"] > 0 for sr in got["series"] for p in sr["points"])
    assert {sr["model_name"] for sr in got["series"]} == {
        "OpenAI GPT 6 Sol (r0)", "OpenAI GPT 6 Sol (r1)", "OpenAI GPT 6 Sol (r2)"}


def test_latest_empty_db(client):
    data = client.get("/api/gptbench/latest").json()
    assert data["cycle_ts"] is None and data["channels"] == []


def test_latest_skips_in_progress_cycle(session_factory, client):
    """진행 중(14분 미경과·부분 커밋) 사이클은 건너뛰고 직전 완료 사이클을 반환.

    2026-07-22 실사고: 채널 단위 커밋 때문에 실행 중 사이클의 4채널만 노출됨.
    """
    _seed(session_factory, cycles=1, channels=8, runs=2, start_min_ago=20)  # 완료 사이클 (8채널)
    # 진행 중 사이클: 3분 전 시작, 4채널만 커밋된 상태
    s = session_factory()
    cts = datetime.now(timezone.utc) - timedelta(minutes=3)
    for ch in range(4):
        s.add(models.GptBenchResult(
            cycle_ts=cts, timestamp=cts, model_id=f"openai:us-east-{ch+1}:m",
            model_name=f"OpenAI GPT 6 Sol (r{ch})", family="GPT 6 Sol", region=f"r{ch}",
            run_no=1, status="success", ttfb_ms=800, ttft_ms=1700, gap_ms=900,
        ))
    s.commit()
    s.close()

    data = client.get("/api/gptbench/latest").json()
    assert len(data["channels"]) == 8  # 부분(4채널) 사이클이 아니라 완료 사이클

    # trend도 진행 중 사이클 끝점을 제외
    tr = client.get("/api/gptbench/trend?hours=24").json()
    assert all(len(sr["points"]) == 1 for sr in tr["series"])


def test_latest_uses_only_cycle_even_if_fresh(session_factory, client):
    """사이클이 하나뿐이면 진행 중이어도 그것을 반환 (첫 배포 직후 빈 화면 방지)."""
    _seed(session_factory, cycles=1, channels=2, runs=2, start_min_ago=3)
    data = client.get("/api/gptbench/latest").json()
    assert len(data["channels"]) == 2


def test_latest_orders_gpt6_family_first(session_factory, client):
    """카드 정렬은 family(최신 순) → region — 6.2 Astra → 6.2 Sol → 6.1 Sol → 6.1 Terra → Astra → Sol → Luna → 5.6 Terra,
    각 family 안에서 리전은 Global, US, 인리전 순.

    fam_rank에 누락된 family는 rank 9로 밀려 맨 뒤에 찍힌다 (v2.25.1 Astra, v2.28.0 Sol/Luna, v2.32.0 6.1 Sol,
    v2.38.0 6.1 Terra). 지난 사이클의 us-west-2 행(v2.37.x까지 수집)도 같은 규칙으로 정렬된다. 지난 사이클의
    GPT 5.4 행(v2.38.x까지 수집)은 숨김 패턴이 카드에서 뺀다(v2.39.0). GPT 5.5 행(v2.42.x까지 수집)도 같다(v2.43.0).
    GPT 5.6 Terra 행은 v2.43.0~v2.44.x에 숨겼다가 v2.45.0에 되살려 GPT 6 Luna 뒤에 찍힌다(fam_rank 7).
    """
    s = session_factory()
    cts = datetime.now(timezone.utc) - timedelta(minutes=20)  # 완료 사이클
    seeded = [
        ("GPT 5.4", "us-west-2", "openai:us-west-2:openai.gpt-5.4"),
        ("GPT 5.6 Terra", "us-east-1", "openai:us-east-1:openai.gpt-5.6-terra"),
        ("GPT 6 Astra", "us-west-2", "openai:us-west-2:openai.gpt-6-astra"),
        ("GPT 5.5", "us-east-1", "openai:us-east-1:openai.gpt-5.5"),
        ("GPT 6 Astra", "global", "openai:global:global.openai.gpt-6-astra"),
        ("GPT 5.6 Terra", "global", "openai:global:global.openai.gpt-5.6-terra"),
        ("GPT 6 Astra", "us", "openai:us:us.openai.gpt-6-astra"),
        ("GPT 6 Luna", "us-east-1", "openai:us-east-1:openai.gpt-6-luna"),
        ("GPT 6 Sol", "us", "openai:us:us.openai.gpt-6-sol"),
        ("GPT 6 Luna", "global", "openai:global:global.openai.gpt-6-luna"),
        ("GPT 6 Sol", "us-east-1", "openai:us-east-1:openai.gpt-6-sol"),
        ("GPT 6 Luna", "us", "openai:us:us.openai.gpt-6-luna"),
        ("GPT 6 Sol", "global", "openai:global:global.openai.gpt-6-sol"),
        ("GPT 6.1 Sol", "us-east-1", "openai:us-east-1:openai.gpt-6.1-sol"),
        ("GPT 6.1 Sol", "us", "openai:us:us.openai.gpt-6.1-sol"),
        ("GPT 6.1 Sol", "global", "openai:global:global.openai.gpt-6.1-sol"),
        ("GPT 6.1 Terra", "us-east-1", "openai:us-east-1:openai.gpt-6.1-terra"),
        ("GPT 6.1 Terra", "global", "openai:global:global.openai.gpt-6.1-terra"),
        ("GPT 6.1 Terra", "us", "openai:us:us.openai.gpt-6.1-terra"),
        ("GPT 6.2 Sol", "us", "openai:us:us.openai.gpt-6.2-sol"),  # v2.44.0 — 6.2 Astra, 6.2 Sol이 맨 앞에 온다
        ("GPT 6.2 Astra", "us-east-1", "openai:us-east-1:openai.gpt-6.2-astra"),
        ("GPT 6.2 Sol", "global", "openai:global:global.openai.gpt-6.2-sol"),
        ("GPT 6.2 Astra", "global", "openai:global:global.openai.gpt-6.2-astra"),
        ("GPT 6.2 Sol", "us-east-1", "openai:us-east-1:openai.gpt-6.2-sol"),
        ("GPT 6.2 Astra", "us", "openai:us:us.openai.gpt-6.2-astra"),
    ]
    for family, region, model_id in seeded:
        label = "Global" if region == "global" else ("US" if region == "us" else region)
        s.add(models.GptBenchResult(
            cycle_ts=cts, timestamp=cts, model_id=model_id,
            model_name=f"OpenAI {family} ({label})", family=family, region=region,
            run_no=1, status="success", ttfb_ms=800, ttft_ms=1700, gap_ms=900,
        ))
    s.commit()
    s.close()

    data = client.get("/api/gptbench/latest").json()
    assert [c["model_name"] for c in data["channels"]] == [
        "OpenAI GPT 6.2 Astra (Global)",
        "OpenAI GPT 6.2 Astra (US)",
        "OpenAI GPT 6.2 Astra (us-east-1)",
        "OpenAI GPT 6.2 Sol (Global)",
        "OpenAI GPT 6.2 Sol (US)",
        "OpenAI GPT 6.2 Sol (us-east-1)",
        "OpenAI GPT 6.1 Sol (Global)",
        "OpenAI GPT 6.1 Sol (US)",
        "OpenAI GPT 6.1 Sol (us-east-1)",
        "OpenAI GPT 6.1 Terra (Global)",
        "OpenAI GPT 6.1 Terra (US)",
        "OpenAI GPT 6.1 Terra (us-east-1)",
        "OpenAI GPT 6 Astra (Global)",
        "OpenAI GPT 6 Astra (US)",
        "OpenAI GPT 6 Astra (us-west-2)",
        "OpenAI GPT 6 Sol (Global)",
        "OpenAI GPT 6 Sol (US)",
        "OpenAI GPT 6 Sol (us-east-1)",
        "OpenAI GPT 6 Luna (Global)",
        "OpenAI GPT 6 Luna (US)",
        "OpenAI GPT 6 Luna (us-east-1)",
        "OpenAI GPT 5.6 Terra (Global)",  # back in v2.45.0, after the GPT 6 generation
        "OpenAI GPT 5.6 Terra (us-east-1)",
    ]  # GPT 5.4 (us-west-2) and GPT 5.5 (us-east-1) are seeded but hidden


def test_bench_channels_unknown_region_skipped(bench_env, monkeypatch):
    """_BENCH_SPECS에 프로버 테이블(_OPENAI_REGION_ENV)에 없는 리전이 들어가도 KeyError 없이
    그 채널만 건너뛴다 — 오타/선행 추가 한 줄이 15분 사이클 전체를 비우지 않도록 (v2.25.1 리뷰 Minor)."""
    import gptbench
    monkeypatch.setattr(gptbench, "_BENCH_SPECS",
                        [("GPT 6 Astra", "BEDROCK_OPENAI_GPT_6_ASTRA_MODEL_ID", ("global", "eu-typo", "us-west-2"))])
    chans = gptbench.bench_channels()
    assert [c["region"] for c in chans] == ["global", "us-west-2"]


# ---------------------------------------------------------------------------
# 호출 wall-clock 상한 + 무재시도 (v2.28.0 하드닝)
#   2026-09-16~17 GPT 5.4 us-east-2 워밍업 1회 ~3,540s — CALL_TIMEOUT_S는 read timeout일 뿐이었고
#   SDK 기본 max_retries=2가 실패를 숨겼다.
# ---------------------------------------------------------------------------

def _ev(type_, usage=None):
    return types.SimpleNamespace(type=type_, response=types.SimpleNamespace(usage=usage))


def _usage():
    return types.SimpleNamespace(
        input_tokens=55839, output_tokens=90,
        input_tokens_details=types.SimpleNamespace(cached_tokens=55646),
        output_tokens_details=types.SimpleNamespace(reasoning_tokens=40),
    )


class _HangingStream:
    """첫 이벤트 후 close()될 때까지 블로킹 — 실제 SDK처럼 끊긴 스트림은 읽기 오류를 던진다."""

    def __init__(self):
        self.closed = threading.Event()

    def __iter__(self):
        yield _ev("response.created")
        # 테스트 안전판 10s — watchdog이 동작하지 않으면 이 대기가 끝까지 가서 테스트가 실패한다.
        self.closed.wait(10)
        raise OSError("[Errno 9] Bad file descriptor")

    def close(self):
        self.closed.set()


class _SlowStream:
    """이벤트를 천천히(간격 delay) 내보내지만 상한 안에 정상 종료하는 스트림.

    buffered=True면 close() 뒤에도 남은 이벤트를 끝까지 내보낸다(버퍼에 이미 받아 둔 응답 모사).
    기본은 실제 SDK처럼 close() 뒤 다음 읽기에서 오류.
    """

    def __init__(self, delay=0.0, buffered=False):
        self.delay = delay
        self.buffered = buffered
        self.closed = False

    def __iter__(self):
        events = [_ev(et) for et in ("response.created", "response.output_text.delta",
                                     "response.output_text.delta")]
        events.append(_ev("response.completed", usage=_usage()))
        for ev in events:
            time.sleep(self.delay)
            if self.closed and not self.buffered:
                raise OSError("[Errno 9] Bad file descriptor")
            yield ev

    def close(self):
        self.closed = True


class _CompletedThenHangingStream:
    """종료 이벤트(response.completed)까지 받은 뒤 스트림 꼬리([DONE]/연결 종료)를 기다리며 멈춘다.

    이 상태에서 watchdog이 만료되면 abort가 끊은 스트림이 실제 SDK처럼 읽기 오류를 던진다 —
    측정은 이미 상한 안에 끝났으므로 오류 행이 되면 안 된다(경합 회귀).
    """

    def __init__(self):
        self.closed = threading.Event()

    def __iter__(self):
        for et in ("response.created", "response.output_text.delta"):
            yield _ev(et)
        yield _ev("response.completed", usage=_usage())
        # 테스트 안전판 10s — watchdog이 끊지 않으면 이 대기가 끝까지 간다.
        self.closed.wait(10)
        raise OSError("[Errno 9] Bad file descriptor")

    def close(self):
        self.closed.set()


class _FakeClient:
    def __init__(self, stream, create_delay=0.0):
        self.stream = stream
        self.create_delay = create_delay
        self.responses = types.SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        time.sleep(self.create_delay)
        return self.stream


def test_client_created_with_max_retries_zero(bench_env, monkeypatch):
    """(a) 측정 호출은 SDK 재시도 금지 — OpenAI(..., max_retries=0) + timeout=CALL_TIMEOUT_S."""
    import gptbench

    captured = []

    class FakeOpenAI:
        def __init__(self, **kwargs):
            captured.append(kwargs)

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(OpenAI=FakeOpenAI))
    monkeypatch.setattr(gptbench, "_client_cache", {})
    gptbench._client_for("us-east-1")
    gptbench._client_for("us-east-1")  # 캐시 — 재생성 없음
    gptbench._client_for("global")
    assert len(captured) == 2
    assert all(kw["max_retries"] == 0 for kw in captured)
    assert all(kw["timeout"] == gptbench.CALL_TIMEOUT_S for kw in captured)
    assert [kw["base_url"] for kw in captured] == ["http://e1", "http://gl"]


def test_watchdog_closes_hung_stream_within_cap(monkeypatch):
    """(b) 이벤트 후 멈춘 스트림은 상한 시점에 watchdog이 끊고 명확한 오류로 반환된다."""
    import gptbench

    stream = _HangingStream()
    monkeypatch.setattr(gptbench, "CALL_TIMEOUT_S", 0.2)
    monkeypatch.setattr(gptbench, "_client_for", lambda region: _FakeClient(stream))

    t0 = time.perf_counter()
    r = gptbench.one_call("us-east-2", "openai.gpt-5.4")
    elapsed = time.perf_counter() - t0

    assert stream.closed.is_set()
    assert elapsed < 2.0  # 안전판(10s)이 아니라 상한(0.2s) 근처에서 풀려야 한다
    assert r["error"] == "WallClockTimeout: wall-clock timeout after 0.2s"
    assert r["ttfb_ms"] is not None and r["ttft_ms"] is None  # 부분 측정은 남지만 오류 행


def test_watchdog_fires_before_stream_opens(monkeypatch):
    """응답 헤더 대기 중(스트림 열기 전)에 만료되면 스트림이 열리는 즉시 끊고 오류로 기록한다."""
    import gptbench

    stream = _SlowStream()
    monkeypatch.setattr(gptbench, "CALL_TIMEOUT_S", 0.05)
    monkeypatch.setattr(gptbench, "_client_for", lambda region: _FakeClient(stream, create_delay=0.3))

    r = gptbench.one_call("us-east-1", "openai.gpt-6-sol")
    assert stream.closed
    assert r["error"] == "WallClockTimeout: wall-clock timeout after 0.05s"


def test_completion_after_expiry_is_still_timeout(monkeypatch):
    """만료 뒤에 버퍼에 남은 completed 이벤트가 와도 상한을 넘긴 호출은 오류 행이다."""
    import gptbench

    stream = _SlowStream(buffered=True)
    monkeypatch.setattr(gptbench, "CALL_TIMEOUT_S", 0.05)
    monkeypatch.setattr(gptbench, "_client_for", lambda region: _FakeClient(stream, create_delay=0.3))

    r = gptbench.one_call("us", "us.openai.gpt-6-luna")
    assert stream.closed
    assert r["error"] == "WallClockTimeout: wall-clock timeout after 0.05s"


def test_abort_stream_shuts_down_socket_before_close():
    """close()만으로는 다른 스레드의 블로킹 recv가 안 깨지므로(Linux) 소켓 shutdown이 먼저다."""
    import socket

    import gptbench

    calls = []

    class Sock:
        def shutdown(self, how):
            calls.append(("shutdown", how))

    class NS:
        def get_extra_info(self, name):
            return Sock() if name == "socket" else None

    class Stream:
        response = types.SimpleNamespace(extensions={"network_stream": NS()})

        def close(self):
            calls.append(("close", None))

    gptbench._abort_stream(Stream())
    assert calls == [("shutdown", socket.SHUT_RDWR), ("close", None)]

    # 소켓 미노출(fake/HTTP2 등)이어도 close는 수행
    calls.clear()
    plain = _SlowStream()
    gptbench._abort_stream(plain)
    assert plain.closed


def test_normal_call_unaffected_by_watchdog(monkeypatch):
    """(c) 상한 안에 끝나는 호출(느린 이벤트 포함)은 성공이며 watchdog이 스트림을 건드리지 않는다."""
    import gptbench

    stream = _SlowStream(delay=0.02)
    monkeypatch.setattr(gptbench, "CALL_TIMEOUT_S", 2.0)
    monkeypatch.setattr(gptbench, "_client_for", lambda region: _FakeClient(stream))
    watchdogs = []

    class RecordingWatchdog(gptbench._CallWatchdog):
        def __init__(self, limit_s):
            super().__init__(limit_s)
            watchdogs.append(self)

    monkeypatch.setattr(gptbench, "_CallWatchdog", RecordingWatchdog)

    r = gptbench.one_call("global", "global.openai.gpt-6-luna")
    assert r["error"] is None
    assert r["ttfb_ms"] is not None and r["ttft_ms"] is not None and r["ttft_ms"] >= r["ttfb_ms"]
    assert (r["input_tokens"], r["cached_tokens"], r["reasoning_tokens"], r["output_tokens"]) == (
        55839, 55646, 40, 90)
    assert not stream.closed
    # 타이머는 finally에서 취소되어 남지 않는다 — 고정 대기 대신 타이머 스레드를 직접 join(상한 1s)해
    # CI 부하에서도 흔들리지 않게 한다 (취소된 Timer는 즉시 깨어나 종료한다; 2.0s 상한보다 짧다).
    [wd] = watchdogs
    wd._timer.join(timeout=1.0)
    assert not wd._timer.is_alive()
    assert not wd.fired


def test_completed_then_abort_keeps_measurement(monkeypatch):
    """상한 안에 response.completed를 받은 뒤 watchdog이 만료되어 스트림을 끊어도(abort가 던진
    읽기 오류) 끝난 측정은 오류 행으로 뒤집히지 않는다 — 상한 안에 못 끝난 호출만 WallClockTimeout."""
    import gptbench

    stream = _CompletedThenHangingStream()
    monkeypatch.setattr(gptbench, "CALL_TIMEOUT_S", 0.1)
    monkeypatch.setattr(gptbench, "_client_for", lambda region: _FakeClient(stream))

    t0 = time.perf_counter()
    r = gptbench.one_call("us-west-2", "openai.gpt-6-sol")
    assert time.perf_counter() - t0 < 2.0  # 안전판(10s)이 아니라 상한 근처에서 풀린다
    assert stream.closed.is_set()  # watchdog이 실제로 만료되어 abort했다
    assert r["error"] is None
    assert r["ttfb_ms"] is not None and r["ttft_ms"] is not None
    assert (r["input_tokens"], r["cached_tokens"], r["reasoning_tokens"], r["output_tokens"]) == (
        55839, 55646, 40, 90)


def test_run_cycle_records_wall_clock_timeout_row(bench_env, session_factory, monkeypatch):
    """멈춘 호출은 기존 오류 행 경로로 저장되고 사이클은 다음 run으로 진행한다(순차 유지)."""
    import database
    import gptbench

    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(gptbench, "CALL_TIMEOUT_S", 0.1)
    monkeypatch.setattr(gptbench, "RUNS_PER_CHANNEL", 2)
    monkeypatch.setattr(gptbench, "_BENCH_SPECS",
                        [("GPT 5.4", "BEDROCK_OPENAI_GPT_54_MODEL_ID", ("us-east-2",))])
    # 워밍업 정상 → run 1 멈춤 → run 2 정상
    streams = iter([_SlowStream(), _HangingStream(), _SlowStream()])
    monkeypatch.setattr(gptbench, "_client_for", lambda region: _FakeClient(next(streams)))

    t0 = time.perf_counter()
    res = gptbench.run_cycle()
    assert time.perf_counter() - t0 < 3.0
    assert res["rows"] == 2 and res["errors"] == 1

    s = session_factory()
    rows = s.query(models.GptBenchResult).order_by(models.GptBenchResult.run_no).all()
    assert [(r.run_no, r.status) for r in rows] == [(1, "error"), (2, "success")]
    assert rows[0].error_message == "WallClockTimeout: wall-clock timeout after 0.1s"
    assert rows[0].gap_ms is None
    s.close()


# ---------------------------------------------------------------------------
# 호스트별 갈래 병렬 (v2.32.0 두 갈래, v2.32.1 Mantle 리전별 분할 — 2026-09-30 사용자 결정)
#   cris = 유사 리전 global/us(bedrock-runtime), mantle-<region> = 인리전(bedrock-mantle.<region>) 리전마다 한 갈래.
#   갈래가 동시에 돌고 갈래 안은 순차, 데드라인은 공유 시각, 넘긴 갈래는 자기 남은 채널만 skip, DB는 메인 스레드만 쓴다.
#   v2.32.1 배경: GPT 5.4 (us-east-2) 한 채널이 느려지자 mantle 한 갈래가 783초, 802초로 데드라인을 넘겨
#   us-east-1 끝 채널(GPT 6 Sol, 6 Luna, 6.1 Sol)이 잘렸다 — 느린 호스트는 자기 갈래만 늦춰야 한다.
#   v2.38.0(2026-10-27 사용자 결정)부터 운영 스펙은 Mantle 인리전이 us-east-1 하나라 갈래가 cris, mantle-us-east-1 둘이다.
#   갈래 동작(여러 Mantle 리전 갈래 병렬, 느린 호스트 격리, 대기 상한)은 리전을 되살리면 그대로 쓰이므로, 이 절의 테스트는
#   v2.37.x의 21채널 네 갈래 스펙(FOUR_LANE_SPECS)을 lane_env로 고정해 검증한다. 운영 스펙의 두 갈래는
#   test_bench_lanes_production_spec_has_two_lanes와 test_gpt61_terra_catalog.py가 고정한다.
# ---------------------------------------------------------------------------

FOUR_LANE_SPECS = [  # v2.32.1~v2.37.x _BENCH_SPECS (21채널: cris 9, mantle-us-east-1 6, mantle-us-east-2 3, mantle-us-west-2 3)
    ("GPT 5.4", "BEDROCK_OPENAI_GPT_54_MODEL_ID", ("us-east-1", "us-east-2", "us-west-2")),
    ("GPT 5.5", "BEDROCK_OPENAI_GPT_55_MODEL_ID", ("us-east-1", "us-east-2")),
    ("GPT 5.6 Terra", "BEDROCK_OPENAI_GPT_56_TERRA_MODEL_ID", ("global", "us-east-1", "us-east-2", "us-west-2")),
    ("GPT 6 Astra", "BEDROCK_OPENAI_GPT_6_ASTRA_MODEL_ID", ("global", "us", "us-west-2")),
    ("GPT 6 Sol", "BEDROCK_OPENAI_GPT_6_SOL_MODEL_ID", ("global", "us", "us-east-1")),
    ("GPT 6 Luna", "BEDROCK_OPENAI_GPT_6_LUNA_MODEL_ID", ("global", "us", "us-east-1")),
    ("GPT 6.1 Sol", "BEDROCK_OPENAI_GPT_61_SOL_MODEL_ID", ("global", "us", "us-east-1")),
]


@pytest.fixture()
def lane_env(bench_env, monkeypatch):
    import gptbench

    monkeypatch.setattr(gptbench, "_BENCH_SPECS", FOUR_LANE_SPECS)



LANES_ORDER = ["cris", "mantle-us-east-1", "mantle-us-east-2", "mantle-us-west-2"]

CRIS_ORDER = [
    "openai:global:global.openai.gpt-5.6-terra",
    "openai:global:global.openai.gpt-6-astra",
    "openai:us:us.openai.gpt-6-astra",
    "openai:global:global.openai.gpt-6-sol",
    "openai:us:us.openai.gpt-6-sol",
    "openai:global:global.openai.gpt-6-luna",
    "openai:us:us.openai.gpt-6-luna",
    "openai:global:global.openai.gpt-6.1-sol",
    "openai:us:us.openai.gpt-6.1-sol",
]
MANTLE_ORDER = [
    "openai:us-east-1:openai.gpt-5.4",
    "openai:us-east-2:openai.gpt-5.4",
    "openai:us-west-2:openai.gpt-5.4",
    "openai:us-east-1:openai.gpt-5.5",
    "openai:us-east-2:openai.gpt-5.5",
    "openai:us-east-1:openai.gpt-5.6-terra",
    "openai:us-east-2:openai.gpt-5.6-terra",
    "openai:us-west-2:openai.gpt-5.6-terra",
    "openai:us-west-2:openai.gpt-6-astra",
    "openai:us-east-1:openai.gpt-6-sol",
    "openai:us-east-1:openai.gpt-6-luna",
    "openai:us-east-1:openai.gpt-6.1-sol",
]
# Mantle 리전 갈래 — 갈래 안 순서는 bench_channels 순서(MANTLE_ORDER를 리전으로 거른 것).
E1_ORDER = [k for k in MANTLE_ORDER if k.startswith("openai:us-east-1:")]
E2_ORDER = [k for k in MANTLE_ORDER if k.startswith("openai:us-east-2:")]
W2_ORDER = [k for k in MANTLE_ORDER if k.startswith("openai:us-west-2:")]
LANE_KEYS = {"cris": CRIS_ORDER, "mantle-us-east-1": E1_ORDER, "mantle-us-east-2": E2_ORDER,
             "mantle-us-west-2": W2_ORDER}


def _model_key(region, actual_id):
    return f"openai:{region}:{actual_id}"


class _LaneClock:
    """갈래(스레드)별 가상 시계 — 병렬 실행에서 각 갈래가 보는 경과는 자기 호출 시간의 합이다.

    메인 스레드는 0에 머문다(사이클 시작 시각 = 0).
    """

    def __init__(self):
        self._local = threading.local()

    def __call__(self):
        return getattr(self._local, "t", 0.0)

    def advance(self, seconds):
        self._local.t = self() + seconds


def _recording_session_factory(engine, seen_threads):
    from sqlalchemy.orm import Session

    class RecordingSession(Session):
        def add(self, instance, *a, **kw):
            seen_threads.add(threading.current_thread().name)
            return super().add(instance, *a, **kw)

        def commit(self):
            seen_threads.add(threading.current_thread().name)
            return super().commit()

    return sessionmaker(bind=engine, class_=RecordingSession)


def test_bench_lanes_split_by_host_cris_then_one_lane_per_mantle_region(lane_env):
    """CRIS 9 = Global 5 + US 4, Mantle 리전 갈래 us-east-1 6, us-east-2 3, us-west-2 3 (v2.32.1).

    갈래 순서는 cris 다음 Mantle 리전(첫 채널이 bench_channels에 나오는 순서), 갈래 안 순서는 bench_channels 순서.
    GPT 6.1 Sol은 자기가 있는 갈래(cris, mantle-us-east-1)의 끝이다.
    """
    import gptbench

    chans = gptbench.bench_channels()
    lanes = gptbench.bench_lanes(chans)
    assert list(lanes) == LANES_ORDER
    assert {lane: len(items) for lane, items in lanes.items()} == {
        "cris": 9, "mantle-us-east-1": 6, "mantle-us-east-2": 3, "mantle-us-west-2": 3}
    for lane, keys in LANE_KEYS.items():
        assert [ch["model_id"] for _, ch in lanes[lane]] == keys, lane
    assert lanes["cris"][-1][1]["family"] == "GPT 6.1 Sol"
    assert lanes["mantle-us-east-1"][-1][1]["family"] == "GPT 6.1 Sol"
    for items in lanes.values():
        idx = [i for i, _ in items]
        assert idx == sorted(idx)  # bench_channels 순서를 거른 것
        assert all(chans[i] is ch for i, ch in items)
    assert sorted(i for items in lanes.values() for i, _ in items) == list(range(21))  # 채널마다 정확히 한 갈래
    assert {gptbench.lane_of(c) for c in chans if c["region"] in ("global", "us")} == {"cris"}
    for c in chans:
        if c["region"] not in ("global", "us"):
            assert gptbench.lane_of(c) == gptbench.mantle_lane(c["region"]) == f"mantle-{c['region']}"


def test_bench_lanes_production_spec_has_two_lanes(bench_env):
    """v2.45.0 운영 스펙: cris 15(Global 8 + US 7), mantle-us-east-1 8 — 두 갈래(v2.44.0은 cris 14, mantle-us-east-1 7;
    v2.43.0은 cris 10, mantle-us-east-1 5; v2.39.0~v2.42.x는 cris 11, mantle-us-east-1 7, GPT 5.5가 첫 채널; v2.38.0은
    mantle-us-east-1 8, GPT 5.4가 첫 채널). 되살린 5.6 Terra가 두 갈래 각각의 끝이다(그 앞이 6.2 Sol, 6.2 Astra)."""
    import gptbench

    lanes = gptbench.bench_lanes(gptbench.bench_channels())
    assert list(lanes) == ["cris", "mantle-us-east-1"]
    assert {lane: len(items) for lane, items in lanes.items()} == {"cris": 15, "mantle-us-east-1": 8}
    assert [ch["family"] for _, ch in lanes["mantle-us-east-1"]] == [
        "GPT 6 Astra", "GPT 6 Sol", "GPT 6 Luna", "GPT 6.1 Sol", "GPT 6.1 Terra", "GPT 6.2 Astra", "GPT 6.2 Sol",
        "GPT 5.6 Terra"]
    assert [ch["family"] for _, ch in lanes["cris"][-5:]] == ["GPT 6.2 Astra"] * 2 + ["GPT 6.2 Sol"] * 2 + ["GPT 5.6 Terra"]


def test_bench_lanes_new_mantle_region_gets_its_own_lane(bench_env, monkeypatch):
    """새 Mantle 리전은 코드 수정 없이 자기 갈래를 얻는다 — 갈래 이름은 채널 리전에서 파생한다.

    갈래 순서는 cris가 맨 앞(첫 채널이 Mantle이어도), 그다음 Mantle 리전은 첫 채널이 나오는 순서다(이름순 아님).
    """
    import gptbench
    import prober

    monkeypatch.setitem(prober._OPENAI_REGION_ENV, "eu-north-1", "OPENAI_EU_NORTH_1_BASE_URL")
    monkeypatch.setenv("OPENAI_EU_NORTH_1_BASE_URL", "http://en1")
    monkeypatch.setattr(gptbench, "_BENCH_SPECS", [
        ("GPT 6 Sol", "BEDROCK_OPENAI_GPT_6_SOL_MODEL_ID", ("us-west-2", "global", "eu-north-1", "us-east-1")),
        ("GPT 6 Luna", "BEDROCK_OPENAI_GPT_6_LUNA_MODEL_ID", ("eu-north-1", "us", "us-west-2")),
    ])

    lanes = gptbench.bench_lanes(gptbench.bench_channels())
    assert list(lanes) == ["cris", "mantle-us-west-2", "mantle-eu-north-1", "mantle-us-east-1"]
    assert {lane: [(i, ch["model_id"]) for i, ch in items] for lane, items in lanes.items()} == {
        "cris": [(1, "openai:global:global.openai.gpt-6-sol"), (5, "openai:us:us.openai.gpt-6-luna")],
        "mantle-us-west-2": [(0, "openai:us-west-2:openai.gpt-6-sol"), (6, "openai:us-west-2:openai.gpt-6-luna")],
        "mantle-eu-north-1": [(2, "openai:eu-north-1:openai.gpt-6-sol"), (4, "openai:eu-north-1:openai.gpt-6-luna")],
        "mantle-us-east-1": [(3, "openai:us-east-1:openai.gpt-6-sol")],
    }


def test_bench_lanes_drop_empty_lane(lane_env, monkeypatch):
    """base URL이 없는 호스트의 갈래는 아예 없다 — 빈 갈래 스레드를 띄우지 않는다(CRIS, Mantle 리전 모두)."""
    import gptbench

    monkeypatch.delenv("OPENAI_GLOBAL_BASE_URL")
    monkeypatch.delenv("OPENAI_US_BASE_URL")
    lanes = gptbench.bench_lanes(gptbench.bench_channels())
    assert list(lanes) == ["mantle-us-east-1", "mantle-us-east-2", "mantle-us-west-2"]
    assert [len(items) for items in lanes.values()] == [6, 3, 3]

    monkeypatch.delenv("OPENAI_US_EAST_2_BASE_URL")
    lanes = gptbench.bench_lanes(gptbench.bench_channels())
    assert list(lanes) == ["mantle-us-east-1", "mantle-us-west-2"]


def test_run_cycle_runs_four_lanes_in_parallel_each_sequential(lane_env, engine, monkeypatch, caplog):
    """네 갈래(cris, mantle-us-east-1, mantle-us-east-2, mantle-us-west-2)가 동시에 호출 중인 순간이 있어야 한다(Barrier),
    갈래 안 호출 순서는 채널 순서 × (워밍업 1 + RUNS), 한 갈래의 호출은 한 스레드에서만 나오고, DB는 메인 스레드만
    쓴다. 행은 네 갈래 합쳐 정확히 한 번씩 저장되고, 갈래 구성 로그 한 줄과 갈래마다 종료 로그 한 줄이 남는다."""
    import database
    import gptbench

    seen_db_threads: set[str] = set()
    factory = _recording_session_factory(engine, seen_db_threads)
    monkeypatch.setattr(database, "SessionLocal", factory)
    monkeypatch.setattr(gptbench, "RUNS_PER_CHANNEL", 2)

    # 네 갈래의 첫 호출이 서로를 기다린다 — 갈래가 넷보다 적거나 순차면 5초 뒤 BrokenBarrierError로 사이클이 실패한다.
    barrier = threading.Barrier(4, timeout=5)
    first_call_done: set[str] = set()
    calls: list[tuple[str, str]] = []  # (thread name, model key)
    lock = threading.Lock()
    base = _fake_call()

    def call(region, actual_id):
        name = threading.current_thread().name
        with lock:
            first = name not in first_call_done
            first_call_done.add(name)
            calls.append((name, _model_key(region, actual_id)))
        if first:
            barrier.wait()
        return base(region, actual_id)

    monkeypatch.setattr(gptbench, "one_call", call)
    caplog.set_level("INFO", logger="gptbench")

    res = gptbench.run_cycle()

    assert res["rows"] == 42 and res["errors"] == 0 and res["skipped_channels"] == []
    assert res["channels"] == 21
    assert {n for n, _ in calls} == {f"gptbench-{lane}" for lane in LANES_ORDER}
    for lane, keys in LANE_KEYS.items():
        assert [k for t, k in calls if t == f"gptbench-{lane}"] == [k for k in keys for _ in range(3)], lane
    assert seen_db_threads == {threading.current_thread().name}

    s = factory()
    rows = s.query(models.GptBenchResult).all()
    assert len(rows) == 42
    assert sorted((r.model_id, r.run_no) for r in rows) == sorted(
        (k, n) for k in CRIS_ORDER + MANTLE_ORDER for n in (1, 2))
    assert len({r.cycle_ts for r in rows}) == 1
    s.close()

    messages = [r.getMessage() for r in caplog.records]
    done = [m for m in messages if m.startswith("GPT bench cycle done:")]
    assert len(done) == 1 and done[0].startswith("GPT bench cycle done: rows=42 errors=0 skipped=none elapsed=")
    assert [m for m in messages if m.startswith("GPT bench lanes:")] == [
        "GPT bench lanes: cris=9 mantle-us-east-1=6 mantle-us-east-2=3 mantle-us-west-2=3"]
    lane_done = sorted(m.split(" elapsed=")[0] for m in messages if m.startswith("GPT bench lane done:"))
    assert lane_done == [
        "GPT bench lane done: cris channels=9",
        "GPT bench lane done: mantle-us-east-1 channels=6",
        "GPT bench lane done: mantle-us-east-2 channels=3",
        "GPT bench lane done: mantle-us-west-2 channels=3",
    ]


def test_run_cycle_deadline_is_per_lane(lane_env, session_factory, monkeypatch):
    """Mantle 리전 갈래는 저마다 데드라인 전체를 쓴다 — 갈래마다 자기 셋째 채널에서 잘리고, CRIS 갈래는 끝까지 측정한다.

    가상 시계: Mantle 호출 100s, CRIS 호출 1s, RUNS=2(채널당 3호출), 데드라인 780s.
    Mantle 갈래마다 채널 1: 0→300, 2: 300→600, 3: 600 통과 → 워밍업 700 → run1 700 통과 → 800 → run2 800 초과 = "(run 2+)",
    그 뒤 채널은 채널 전체 skip(mantle-us-east-1의 GPT 6 Sol, 6 Luna, 6.1 Sol). CRIS: 9채널 × 3s = 27s, skip 없음.
    skipped_channels는 갈래가 섞여도 bench_channels 순서다.
    """
    import database
    import gptbench

    clock = _LaneClock()
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(gptbench, "_clock", clock)
    monkeypatch.setattr(gptbench, "RUNS_PER_CHANNEL", 2)
    monkeypatch.setattr(gptbench, "CYCLE_DEADLINE_S", 780.0)
    base = _fake_call()

    def call(region, actual_id):
        clock.advance(1.0 if region in ("global", "us") else 100.0)
        return base(region, actual_id)

    monkeypatch.setattr(gptbench, "one_call", call)

    res = gptbench.run_cycle()

    assert res["skipped_channels"] == [
        "OpenAI GPT 5.6 Terra (us-east-1) (run 2+)",
        "OpenAI GPT 5.6 Terra (us-east-2) (run 2+)",
        "OpenAI GPT 6 Astra (us-west-2) (run 2+)",
        "OpenAI GPT 6 Sol (us-east-1)",
        "OpenAI GPT 6 Luna (us-east-1)",
        "OpenAI GPT 6.1 Sol (us-east-1)",
    ]
    assert res["rows"] == 9 * 2 + 3 * (2 + 2 + 1)  # CRIS 전부 + Mantle 갈래마다 채널 1, 2 전부와 채널 3의 run 1

    assert _stored_runs(session_factory) == {
        **{k: [1, 2] for k in CRIS_ORDER},
        **{keys[0]: [1, 2] for keys in (E1_ORDER, E2_ORDER, W2_ORDER)},
        **{keys[1]: [1, 2] for keys in (E1_ORDER, E2_ORDER, W2_ORDER)},
        **{keys[2]: [1] for keys in (E1_ORDER, E2_ORDER, W2_ORDER)},
    }


def test_run_cycle_slow_us_east_2_host_does_not_cut_us_east_1(lane_env, session_factory, monkeypatch, caplog):
    """2026-09-30 운영 재현 — GPT 5.4 (us-east-2)가 느려져(호출당 70s, 11호출 770s) 데드라인을 거의 다 써도
    us-east-1 여섯 채널(GPT 6 Sol, 6 Luna, 6.1 Sol 포함)은 run 10개를 모두 저장한다. 느린 호스트의 컷은 자기 갈래
    (us-east-2) 뒤 채널에만 떨어지고, 그 갈래의 lane done elapsed만 780초 근처다.

    가상 시계(RUNS=10, 채널당 11호출, 데드라인 780s): us-east-1 호출 4s → 6채널 264s, us-west-2 호출 2s → 66s,
    CRIS 호출 3s → 297s, us-east-2의 GPT 5.5와 Terra 호출 3s.
    us-east-2: GPT 5.4 0→770, GPT 5.5 770 통과 → 워밍업 773 → run 1~3 (776, 779, 782) → run 4 판정 782 초과 = "(run 4+)",
    Terra (us-east-2)는 782에 시작 판정 초과 = 채널 전체 skip.
    v2.32.0 한 갈래 Mantle이었다면 GPT 5.4 (us-east-1) 44s + GPT 5.4 (us-east-2) 770s = 814s에서 뒤 채널이 모두 잘린다.
    """
    import database
    import gptbench

    clock = _LaneClock()
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(gptbench, "_clock", clock)
    monkeypatch.setattr(gptbench, "RUNS_PER_CHANNEL", 10)
    monkeypatch.setattr(gptbench, "CYCLE_DEADLINE_S", 780.0)
    base = _fake_call()
    per_call = {"us-east-1": 4.0, "us-west-2": 2.0, "global": 3.0, "us": 3.0, "us-east-2": 3.0}

    def call(region, actual_id):
        slow = _model_key(region, actual_id) == "openai:us-east-2:openai.gpt-5.4"
        clock.advance(70.0 if slow else per_call[region])
        return base(region, actual_id)

    monkeypatch.setattr(gptbench, "one_call", call)
    caplog.set_level("INFO", logger="gptbench")

    res = gptbench.run_cycle()

    assert res["skipped_channels"] == ["OpenAI GPT 5.5 (us-east-2) (run 4+)", "OpenAI GPT 5.6 Terra (us-east-2)"]
    stored = _stored_runs(session_factory)
    ten = list(range(1, 11))
    assert {k: stored.get(k) for k in E1_ORDER} == {k: ten for k in E1_ORDER}  # 운영에서 잘린 끝 채널 포함 전부
    assert {k: stored.get(k) for k in CRIS_ORDER + W2_ORDER} == {k: ten for k in CRIS_ORDER + W2_ORDER}
    assert stored["openai:us-east-2:openai.gpt-5.4"] == ten
    assert stored["openai:us-east-2:openai.gpt-5.5"] == [1, 2, 3]
    assert "openai:us-east-2:openai.gpt-5.6-terra" not in stored
    assert res["rows"] == 19 * 10 + 3

    lane_done = sorted(r.getMessage() for r in caplog.records if r.getMessage().startswith("GPT bench lane done:"))
    assert lane_done == [
        "GPT bench lane done: cris channels=9 elapsed=297s",
        "GPT bench lane done: mantle-us-east-1 channels=6 elapsed=264s",
        "GPT bench lane done: mantle-us-east-2 channels=3 elapsed=782s",
        "GPT bench lane done: mantle-us-west-2 channels=3 elapsed=66s",
    ]


def test_run_cycle_skipped_list_follows_channel_order_across_lanes(lane_env, session_factory, monkeypatch):
    """모든 갈래가 데드라인을 넘기면 skipped_channels는 도착 순서가 아니라 bench_channels 순서다(결정적 보고)."""
    import database
    import gptbench

    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(gptbench, "one_call", _fake_call())
    monkeypatch.setattr(gptbench, "RUNS_PER_CHANNEL", 1)
    monkeypatch.setattr(gptbench, "CYCLE_DEADLINE_S", -1.0)  # 즉시 초과 (가상 시계 없이도 결정적)

    res = gptbench.run_cycle()
    assert res["rows"] == 0
    assert res["skipped_channels"] == [c["model_name"] for c in gptbench.bench_channels()]


def test_run_cycle_abandons_lane_stuck_past_wait_cap(lane_env, session_factory, monkeypatch, caplog):
    """watchdog도 풀지 못한 정지 호스트(us-east-2)의 갈래는 데드라인 + 호출 상한 + 여유가 지나면 기다리지 않는다 —
    그 갈래의 남은 채널만 skip, 다른 세 갈래(cris, us-east-1, us-west-2)의 행은 모두 저장, 사이클은 끝난다.
    워밍업에서 멈춘 채널은 시작한 채널이라 "(run 1+)"이다."""
    import database
    import gptbench

    release = threading.Event()
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(gptbench, "RUNS_PER_CHANNEL", 1)
    monkeypatch.setattr(gptbench, "CYCLE_DEADLINE_S", 0.2)
    monkeypatch.setattr(gptbench, "CALL_TIMEOUT_S", 0.1)
    monkeypatch.setattr(gptbench, "LANE_JOIN_GRACE_S", 0.1)
    base = _fake_call()

    def call(region, actual_id):
        if region == "us-east-2":
            release.wait(10)  # 테스트 안전판 — 대기 상한(0.4s)이 동작하지 않으면 10초를 다 쓴다
        return base(region, actual_id)

    monkeypatch.setattr(gptbench, "one_call", call)
    caplog.set_level("INFO", logger="gptbench")
    try:
        t0 = time.perf_counter()
        res = gptbench.run_cycle()
        assert time.perf_counter() - t0 < 3.0
    finally:
        release.set()
        _join_lanes()

    assert res["rows"] == 9 + 6 + 3
    assert _stored_runs(session_factory) == {k: [1] for k in CRIS_ORDER + E1_ORDER + W2_ORDER}
    assert res["skipped_channels"] == [
        "OpenAI GPT 5.4 (us-east-2) (run 1+)", "OpenAI GPT 5.5 (us-east-2)", "OpenAI GPT 5.6 Terra (us-east-2)"]
    abandoned = [r.getMessage() for r in caplog.records if "did not finish within" in r.getMessage()]
    assert len(abandoned) == 1 and abandoned[0].startswith("GPT bench lane mantle-us-east-2 did not finish within")
    assert abandoned[0].endswith("- abandoning 3 channel(s)")


def _join_lanes():
    """포기한 갈래 스레드를 monkeypatch 복원 전에 끝낸다 — 복원된 데드라인(780s)으로 실제 one_call을 부르지 않도록."""
    for t in threading.enumerate():
        if t.name.startswith("gptbench-"):
            t.join(5)


def _stored_runs(session_factory):
    s = session_factory()
    got = {}
    for r in s.query(models.GptBenchResult).all():
        got.setdefault(r.model_id, []).append(r.run_no)
    s.close()
    return {k: sorted(v) for k, v in got.items()}


def test_run_cycle_wait_cap_keeps_finished_runs_of_the_stuck_channel(lane_env, session_factory, monkeypatch, caplog):
    """GPT 5.4 (us-east-2)가 워밍업과 run 1, 2를 끝낸 뒤 run 3에서 대기 상한을 넘겨 멈춘다(연결, 헤더 대기는 watchdog이
    못 끊는다). 끝난 run 1, 2는 저장되고 그 채널은 데드라인 skip처럼 "(run 3+)", 같은 갈래(mantle-us-east-2)에서
    시작하지 못한 뒤 채널은 라벨이다. 다른 Mantle 리전 갈래는 끝까지 측정한다."""
    import database
    import gptbench

    release = threading.Event()
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(gptbench, "RUNS_PER_CHANNEL", 3)
    monkeypatch.setattr(gptbench, "CYCLE_DEADLINE_S", 0.5)
    monkeypatch.setattr(gptbench, "CALL_TIMEOUT_S", 0.1)
    monkeypatch.setattr(gptbench, "LANE_JOIN_GRACE_S", 0.1)
    base = _fake_call()
    stuck_calls = []  # mantle-us-east-2 갈래 스레드만 쓴다

    def call(region, actual_id):
        if _model_key(region, actual_id) == MANTLE_ORDER[1]:
            stuck_calls.append(actual_id)
            if len(stuck_calls) == 4:  # 워밍업, run 1, run 2 다음의 run 3
                release.wait(10)  # 테스트 안전판 — 대기 상한(0.7s)이 동작하지 않으면 10초를 다 쓴다
        return base(region, actual_id)

    monkeypatch.setattr(gptbench, "one_call", call)
    caplog.set_level("INFO", logger="gptbench")
    try:
        res = gptbench.run_cycle()
    finally:
        release.set()
        _join_lanes()

    abandoned = [r.getMessage() for r in caplog.records if "did not finish within" in r.getMessage()]
    assert len(abandoned) == 1 and abandoned[0].startswith("GPT bench lane mantle-us-east-2 did not finish within")
    assert _stored_runs(session_factory) == {
        **{k: [1, 2, 3] for k in CRIS_ORDER + E1_ORDER + W2_ORDER}, MANTLE_ORDER[1]: [1, 2]}
    assert res["rows"] == 9 * 3 + 6 * 3 + 3 * 3 + 2
    assert res["skipped_channels"] == [
        "OpenAI GPT 5.4 (us-east-2) (run 3+)", "OpenAI GPT 5.5 (us-east-2)", "OpenAI GPT 5.6 Terra (us-east-2)"]


def test_run_cycle_wait_cap_stores_channels_already_queued(lane_env, engine, monkeypatch, caplog):
    """네 갈래는 일찍 끝났는데 메인의 첫 커밋이 대기 상한을 넘겨 멈춘다(RDS 지연, 잠금 대기 등). 이미 큐에 도착한
    채널은 포기하지 않고 모두 저장한다 — 상한은 기다림을 멈출 뿐 도착한 측정을 버리지 않는다."""
    import database
    import gptbench
    from sqlalchemy.orm import Session

    class StallingSession(Session):
        stalled = False

        def commit(self):
            if not StallingSession.stalled:
                StallingSession.stalled = True
                _join_lanes()  # 모든 갈래가 모든 진행을 큐에 넣고 끝난 뒤
                time.sleep(0.5)  # 대기 상한(0.4s)을 넘긴다
            return super().commit()

    factory = sessionmaker(bind=engine, class_=StallingSession)
    monkeypatch.setattr(database, "SessionLocal", factory)
    monkeypatch.setattr(gptbench, "RUNS_PER_CHANNEL", 1)
    monkeypatch.setattr(gptbench, "CYCLE_DEADLINE_S", 0.2)
    monkeypatch.setattr(gptbench, "CALL_TIMEOUT_S", 0.1)
    monkeypatch.setattr(gptbench, "LANE_JOIN_GRACE_S", 0.1)
    monkeypatch.setattr(gptbench, "one_call", _fake_call())
    caplog.set_level("INFO", logger="gptbench")

    res = gptbench.run_cycle()

    assert StallingSession.stalled
    assert res["rows"] == 21 and res["skipped_channels"] == []
    assert _stored_runs(factory) == {k: [1] for k in CRIS_ORDER + MANTLE_ORDER}
    assert not any("did not finish" in r.getMessage() for r in caplog.records)


def test_run_cycle_lane_crash_mid_channel_keeps_finished_runs(lane_env, session_factory, monkeypatch, caplog):
    """갈래가 채널 도중에 예외로 멈춰도 그 채널의 끝난 run은 저장되고 "(run N+)"로 보고된다(대기 상한과 같은 처리).
    멈춘 갈래(mantle-us-east-1)의 남은 채널만 라벨로 보고되고, 다른 Mantle 리전 갈래는 끝까지 저장된다."""
    import database
    import gptbench

    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(gptbench, "RUNS_PER_CHANNEL", 3)
    base = _fake_call()
    first_mantle_calls = []  # mantle-us-east-1 갈래 스레드만 쓴다

    def call(region, actual_id):
        if _model_key(region, actual_id) == MANTLE_ORDER[0]:
            first_mantle_calls.append(actual_id)
            if len(first_mantle_calls) == 3:  # 워밍업, run 1 다음의 run 2
                raise RuntimeError("client init failed")
        return base(region, actual_id)

    monkeypatch.setattr(gptbench, "one_call", call)
    caplog.set_level("INFO", logger="gptbench")
    with pytest.raises(RuntimeError, match="client init failed"):
        gptbench.run_cycle()

    assert _stored_runs(session_factory) == {
        **{k: [1, 2, 3] for k in CRIS_ORDER + E2_ORDER + W2_ORDER}, MANTLE_ORDER[0]: [1]}
    labels = {c["model_id"]: c["model_name"] for c in gptbench.bench_channels()}
    (done,) = [r.getMessage() for r in caplog.records if r.getMessage().startswith("GPT bench cycle done:")]
    skipped = ["OpenAI GPT 5.4 (us-east-1) (run 2+)"] + [labels[k] for k in E1_ORDER[1:]]
    assert done.startswith(f"GPT bench cycle done: rows={9 * 3 + 6 * 3 + 1} errors=0 skipped={skipped!r} elapsed=")
    assert any(r.getMessage().startswith("GPT bench lane mantle-us-east-1 stopped: RuntimeError") for r in caplog.records)


@pytest.mark.parametrize("stop", ["wait_cap", "crash"])
def test_run_cycle_lane_stopped_after_all_runs_is_not_skipped(lane_env, engine, monkeypatch, caplog, stop):
    """GPT 5.4 (us-east-2)가 run을 RUNS_PER_CHANNEL개 모두 끝낸 뒤 "done" 직전에 갈래가 멈춘다(대기 상한, 예외).
    측정은 다 끝났으므로 "done"을 받은 것과 같다 — run 1~3 저장, skipped_channels에 없고("(run 4+)" 아님),
    같은 갈래(mantle-us-east-2)에서 시작하지 못한 뒤 채널만 라벨이다. 다른 갈래는 끝까지 저장한다. DB는 메인 스레드만 쓴다."""
    import database
    import gptbench

    release = threading.Event()
    seen_db_threads: set[str] = set()
    factory = _recording_session_factory(engine, seen_db_threads)
    monkeypatch.setattr(database, "SessionLocal", factory)
    monkeypatch.setattr(gptbench, "RUNS_PER_CHANNEL", 3)
    monkeypatch.setattr(gptbench, "CYCLE_DEADLINE_S", 0.5)
    monkeypatch.setattr(gptbench, "CALL_TIMEOUT_S", 0.1)
    monkeypatch.setattr(gptbench, "LANE_JOIN_GRACE_S", 0.1)
    monkeypatch.setattr(gptbench, "one_call", _fake_call())
    bench_channel = gptbench._bench_channel

    def stop_before_done(ch, started, emit):
        skip = bench_channel(ch, started, emit)  # "start"와 "run" 3개는 이미 큐에 있다
        if ch["model_id"] == MANTLE_ORDER[1]:
            if stop == "crash":
                raise RuntimeError("lane stopped before done")
            release.wait(10)  # 테스트 안전판 — 대기 상한(0.7s)이 동작하지 않으면 10초를 다 쓴다
        return skip

    monkeypatch.setattr(gptbench, "_bench_channel", stop_before_done)
    caplog.set_level("INFO", logger="gptbench")
    try:
        if stop == "crash":
            with pytest.raises(RuntimeError, match="lane stopped before done"):
                gptbench.run_cycle()
        else:
            res = gptbench.run_cycle()
    finally:
        release.set()
        _join_lanes()

    labels = {c["model_id"]: c["model_name"] for c in gptbench.bench_channels()}
    skipped = [labels[k] for k in E2_ORDER[1:]]
    assert skipped == ["OpenAI GPT 5.5 (us-east-2)", "OpenAI GPT 5.6 Terra (us-east-2)"]
    rows = 9 * 3 + 6 * 3 + 3 * 3 + 3  # cris, us-east-1, us-west-2 전부 + GPT 5.4 (us-east-2) run 1~3
    if stop == "wait_cap":
        assert res["rows"] == rows and res["skipped_channels"] == skipped
        # 로그의 버린 채널 수는 skip으로 보고한 수와 같다 — 다 측정한 진행 중 채널은 세지 않는다.
        (abandon,) = [r.getMessage() for r in caplog.records if "did not finish within" in r.getMessage()]
        assert abandon.startswith("GPT bench lane mantle-us-east-2 did not finish within")
        assert abandon.endswith(f"- abandoning {len(skipped)} channel(s)")
    assert _stored_runs(factory) == {
        **{k: [1, 2, 3] for k in CRIS_ORDER + E1_ORDER + W2_ORDER}, MANTLE_ORDER[1]: [1, 2, 3]}
    assert seen_db_threads == {threading.current_thread().name}
    messages = [r.getMessage() for r in caplog.records]
    assert f"channel done: {labels[MANTLE_ORDER[1]]}" in messages
    assert not any("(run 4+)" in m for m in messages)
    (done,) = [m for m in messages if m.startswith("GPT bench cycle done:")]
    assert done.startswith(f"GPT bench cycle done: rows={rows} errors=0 skipped={skipped!r} elapsed=")


def test_default_wait_cap_stays_below_the_15_minute_schedule():
    """데드라인 + 호출 상한 + 여유(기본 885초)는 15분(900초) 스케줄보다 작다 — 다음 사이클과 겹치지 않게."""
    import gptbench

    assert gptbench.CYCLE_DEADLINE_S + gptbench.CALL_TIMEOUT_S + gptbench.LANE_JOIN_GRACE_S < 900


def test_run_cycle_lane_crash_keeps_other_lane_and_reraises(lane_env, session_factory, monkeypatch, caplog):
    """갈래가 예기치 않은 예외로 멈추면 다른 갈래를 끝까지 저장하고, 사이클 로그를 한 번 남긴 뒤 예외를 다시 던진다.

    Mantle 호출이 모두 실패하면 Mantle 리전 갈래 셋이 저마다 멈춘다 — 갈래마다 정지 로그 한 줄, 갈래마다 첫 채널은
    시작한 채널이라 "(run 1+)", 나머지는 라벨(bench_channels 순서), 다시 던지는 예외는 하나다."""
    import database
    import gptbench

    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(gptbench, "RUNS_PER_CHANNEL", 1)
    base = _fake_call()

    def call(region, actual_id):
        if region not in ("global", "us"):
            raise RuntimeError("client init failed")
        return base(region, actual_id)

    monkeypatch.setattr(gptbench, "one_call", call)
    caplog.set_level("INFO", logger="gptbench")

    with pytest.raises(RuntimeError, match="client init failed"):
        gptbench.run_cycle()

    s = session_factory()
    assert sorted(r.model_id for r in s.query(models.GptBenchResult).all()) == sorted(CRIS_ORDER)
    s.close()
    labels = {c["model_id"]: c["model_name"] for c in gptbench.bench_channels()}
    skipped = [f"{labels[k]} (run 1+)" for k in MANTLE_ORDER[:3]] + [labels[k] for k in MANTLE_ORDER[3:]]
    assert skipped[:3] == [
        "OpenAI GPT 5.4 (us-east-1) (run 1+)", "OpenAI GPT 5.4 (us-east-2) (run 1+)", "OpenAI GPT 5.4 (us-west-2) (run 1+)"]
    done = [r.getMessage() for r in caplog.records if r.getMessage().startswith("GPT bench cycle done:")]
    assert len(done) == 1 and done[0].startswith(f"GPT bench cycle done: rows=9 errors=0 skipped={skipped!r} elapsed=")
    stopped = sorted(r.getMessage().split(":")[0] for r in caplog.records if " stopped: " in r.getMessage())
    assert stopped == [f"GPT bench lane {lane} stopped" for lane in LANES_ORDER[1:]]


def test_client_cache_one_client_per_host_each_lane_uses_its_own(lane_env, session_factory, monkeypatch):
    """네 갈래가 동시에 돌아도 클라이언트는 base URL마다 하나이고, Mantle 리전 클라이언트는 그 리전 갈래만 쓴다
    (갈래끼리 클라이언트를 나눠 쓰지 않는다 — 같은 호스트 호출이 겹치지 않는다). cris 갈래는 global, us 두 개를 쓴다.
    실제 one_call(watchdog 포함) 경로로 사이클 하나를 돈다."""
    import database
    import gptbench

    created: dict[str, str] = {}  # base_url → 만든 스레드
    used: dict[str, set[str]] = {}  # base_url → 호출한 스레드
    lock = threading.Lock()

    class FakeOpenAI:
        def __init__(self, **kwargs):
            base_url = kwargs["base_url"]
            with lock:
                assert base_url not in created  # 캐시 — 같은 base URL을 두 번 만들지 않는다
                created[base_url] = threading.current_thread().name

            def create(**_):
                with lock:
                    used.setdefault(base_url, set()).add(threading.current_thread().name)
                return _SlowStream()

            self.responses = types.SimpleNamespace(create=create)

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(OpenAI=FakeOpenAI))
    monkeypatch.setattr(gptbench, "_client_cache", {})
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(gptbench, "RUNS_PER_CHANNEL", 1)

    res = gptbench.run_cycle()

    assert res["rows"] == 21 and res["errors"] == 0 and res["skipped_channels"] == []
    expected = {"http://gl": "gptbench-cris", "http://us": "gptbench-cris",
                "http://e1": "gptbench-mantle-us-east-1", "http://e2": "gptbench-mantle-us-east-2",
                "http://w2": "gptbench-mantle-us-west-2"}
    assert created == expected
    assert used == {url: {thread} for url, thread in expected.items()}


def test_client_cache_is_shared_safely_across_lanes(lane_env, monkeypatch):
    """여러 갈래가 같은 base URL을 동시에 처음 요청해도 클라이언트는 하나만 만든다(캐시 잠금)."""
    import gptbench

    created = []

    class FakeOpenAI:
        def __init__(self, **kwargs):
            time.sleep(0.05)  # 생성 중 다른 스레드가 끼어들 틈
            created.append(kwargs["base_url"])

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(OpenAI=FakeOpenAI))
    monkeypatch.setattr(gptbench, "_client_cache", {})
    got = []
    threads = [threading.Thread(target=lambda: got.append(gptbench._client_for("us-east-1"))) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert created == ["http://e1"]
    assert len(got) == 4 and all(c is got[0] for c in got)

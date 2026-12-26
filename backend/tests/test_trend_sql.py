"""추이 조회의 SQL 집계가 예전 Python 집계와 같은 값을 내는지 — ADR-046.

/api/auto-probe/trend(24h 초과), /api/cost/trend, /api/gptbench/trend는 행을 모두 가져와 Python으로 묶던 것을 DB의
GROUP BY로 바꿨다. 기준(_reference_*)은 바꾸기 전 구현을 옮긴 것이다. SQLite는 언제나 돌고, PostgreSQL은 TEST_PG_URL이
있을 때만 돈다 — gptbench의 median은 PostgreSQL에서만 percentile_cont를 쓰므로 이 파일이 그 경로의 유일한 테스트다.
"""

import os
import random
import statistics
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import models
from database import get_db
from routers import auto_probe, cost, gptbench, results
from time_bucket import bucket_start, epoch_bucket

PG_URL = os.environ.get("TEST_PG_URL")
_SCHEMA = "test_trend_sql"
UTC = timezone.utc
NOW = datetime.now(UTC)
# 앞의 두 이름은 DB의 문자 정렬 규칙(en_US)과 Python에서 순서가 반대다.
CHANNELS = [("openai:us-east-1:a", "Channel 6.1 (Global)"), ("bedrock:x:b", "Channel 6 (Global)"), ("m:c", "Channel C (US)")]
PRICED = {"openai:us-east-1:a": (2.0, 10.0), "bedrock:x:b": (0.1, 0.5)}  # m:c는 단가가 없다
CATEGORIES = ("chat-short", "code-gen", "reasoning")


def _sqlite_engine():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    models.Base.metadata.create_all(engine)
    return engine, lambda: engine.dispose()


def _pg_engine():
    if not PG_URL:
        pytest.skip("TEST_PG_URL이 없다 — 로컬 PostgreSQL이 있을 때만 돈다")
    observer = create_engine(PG_URL, isolation_level="AUTOCOMMIT", connect_args={"connect_timeout": 3})
    try:
        with observer.connect() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {_SCHEMA} CASCADE"))
            conn.execute(text(f"CREATE SCHEMA {_SCHEMA}"))
    except OperationalError as exc:
        observer.dispose()
        pytest.skip(f"PostgreSQL에 연결할 수 없다: {exc.orig}")
    # 세션 시간대를 UTC가 아닌 값으로 둔다 — 버킷이 시간대를 따르면 여기서 어긋난다(+05:30은 정시 경계도 다르다).
    engine = create_engine(PG_URL, connect_args={
        "options": f"-c search_path={_SCHEMA} -c timezone=Asia/Kolkata", "connect_timeout": 3})
    models.Base.metadata.create_all(engine)

    def close():
        engine.dispose()
        with observer.connect() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {_SCHEMA} CASCADE"))
        observer.dispose()

    return engine, close


@pytest.fixture(params=["sqlite", "postgresql"])
def env(request):
    engine, close = (_sqlite_engine if request.param == "sqlite" else _pg_engine)()
    Session = sessionmaker(bind=engine)
    app = FastAPI()
    for router in (auto_probe.router, cost.router, gptbench.router, results.router):
        app.include_router(router)

    def override():
        with Session() as db:
            yield db

    app.dependency_overrides[get_db] = override
    try:
        yield TestClient(app), Session, engine
    finally:
        close()


def _seed_probes(Session, days=4):
    """5시간 간격이 아니라 17분 간격 — 시간마다 들어가는 행 수가 3과 4로 갈린다. 실패 행, null metric, 실패만 있는 시간 포함."""
    rng = random.Random(7)
    with Session() as s:
        for i, (model_id, prices) in enumerate(PRICED.items()):
            for effective_from, factor in ((NOW - timedelta(days=90), 1.0), (NOW - timedelta(days=1, minutes=23), 0.5)):
                s.add(models.PriceHistory(
                    model_id=model_id, family_key=f"f{i}", channel="us", input_per_mtok=prices[0] * factor,
                    output_per_mtok=prices[1] * factor, effective_from=effective_from, source_id="t", status="seed"))
        ts, n = NOW - timedelta(days=days), 0
        while ts < NOW:
            run = models.ProbeRun(prompt="p", status="completed" if n % 11 else "failed", is_auto=1 if n % 13 else 0, created_at=ts)
            s.add(run)
            s.flush()
            for k, (model_id, name) in enumerate(CHANNELS):
                failed_hour = k == 1 and int(ts.timestamp()) // 3600 % 9 == 0
                failed = failed_hour or rng.random() < 0.1
                s.add(models.ProbeResult(
                    run_id=run.id, model_id=model_id, model_name=name, prompt="p", category=CATEGORIES[n % 3],
                    timestamp=ts + timedelta(seconds=k, microseconds=rng.randrange(10**6)),
                    status="error" if failed else "success",
                    ttft_ms=None if rng.random() < 0.1 else rng.uniform(100, 900),
                    total_latency_ms=rng.uniform(1000, 9000), tps=None if failed else rng.uniform(20, 90),
                    input_tokens=rng.randrange(50, 200), output_tokens=None if failed else rng.randrange(100, 500)))
            ts, n = ts + timedelta(minutes=17), n + 1
        s.commit()


def _rows(Session, model, order):
    with Session() as s:
        rows = s.query(model).order_by(order).all()
        s.expunge_all()
        return rows


def _aware(ts):
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


@pytest.mark.parametrize("category", [None, "reasoning"])
def test_hourly_trend_matches_the_python_downsampling(env, category):
    client, Session, _ = env
    _seed_probes(Session)
    runs = {r.id for r in _rows(Session, models.ProbeRun, models.ProbeRun.id) if r.is_auto == 1 and r.status == "completed"}
    groups = defaultdict(list)
    for r in _rows(Session, models.ProbeResult, models.ProbeResult.timestamp):
        ts = _aware(r.timestamp)
        if r.run_id in runs and ts >= datetime.now(UTC) - timedelta(hours=72) and category in (None, r.category):
            groups[(ts.replace(minute=0, second=0, microsecond=0).isoformat(), r.model_name)].append(r)

    params = {"hours": 72} | ({"category": category} if category else {})
    got = client.get("/api/auto-probe/trend", params=params).json()

    assert [r["timestamp"] for r in got] == sorted(r["timestamp"] for r in got)
    assert {(r["timestamp"], r["model_name"]) for r in got} == set(groups) and len(got) == len(groups)
    assert any(r["status"] == "error" for r in got)  # 실패만 있는 시간이 시드에 있다
    for r in got:
        rows = groups[(r["timestamp"], r["model_name"])]
        ok = [x for x in rows if x.status == "success"]
        assert r["status"] == ("success" if ok else "error")
        assert r["model_id"] == rows[0].model_id
        assert r["category"] in {x.category for x in rows}
        for name in ("ttft_ms", "total_latency_ms", "tps"):
            values = [getattr(x, name) for x in ok if getattr(x, name) is not None]
            expected = (sum(values) / len(values), min(values), max(values)) if values else (None, None, None)
            assert (r[name], r[f"{name}_min"], r[f"{name}_max"]) == pytest.approx(expected), (r["timestamp"], name)


@pytest.mark.parametrize(("window", "delta", "minutes"), [("6h", timedelta(hours=6), 5), ("3d", timedelta(days=3), 60)])
def test_cost_trend_matches_the_python_buckets(env, window, delta, minutes):
    client, Session, _ = env
    _seed_probes(Session)
    prices = _rows(Session, models.PriceHistory, models.PriceHistory.effective_from)
    expected = defaultdict(float)
    for r in _rows(Session, models.ProbeResult, models.ProbeResult.id):
        ts = _aware(r.timestamp)
        price = [p for p in prices if p.model_id == r.model_id and _aware(p.effective_from) <= ts]
        if r.status != "success" or ts < datetime.now(UTC) - delta or not price:
            continue
        epoch = int(ts.timestamp()) // (minutes * 60) * minutes * 60
        expected[(datetime.fromtimestamp(epoch, tz=UTC).isoformat(), r.model_name)] += (
            r.input_tokens * price[-1].input_per_mtok + r.output_tokens * price[-1].output_per_mtok) / 1e6

    body = client.get("/api/cost/trend", params={"window": window}).json()

    assert body["bucket_minutes"] == minutes
    keys = [(p["bucket"], p["model_name"]) for p in body["points"]]
    assert keys == sorted(expected)  # 순서까지 같다. 단가가 없는 Channel C는 없다
    assert [p["cost_usd"] for p in body["points"]] == pytest.approx([expected[k] for k in keys], abs=1.1e-6)


def test_bench_trend_matches_the_python_medians(env):
    client, Session, _ = env
    rng = random.Random(3)
    with Session() as s:
        for c in range(40):
            cycle = NOW - timedelta(minutes=16 + 15 * c)
            for model_id, name in CHANNELS:
                for run_no in range(1, 11):
                    failed = rng.random() < 0.15 or (c == 5 and model_id == "m:c")  # 전부 실패한 사이클도 하나
                    s.add(models.GptBenchResult(
                        cycle_ts=cycle, timestamp=cycle, model_id=model_id, model_name=name, family="f", region="r", run_no=run_no,
                        status="error" if failed else "success", ttfb_ms=rng.uniform(100, 900),
                        ttft_ms=None if rng.random() < 0.2 else rng.uniform(900, 4000), gap_ms=rng.uniform(100, 3000)))
        s.commit()
    grouped = defaultdict(lambda: defaultdict(list))
    for r in _rows(Session, models.GptBenchResult, models.GptBenchResult.id):
        grouped[r.model_name][_aware(r.cycle_ts)].append(r)

    body = client.get("/api/gptbench/trend?hours=24").json()

    assert body["hours"] == 24 and [s["model_name"] for s in body["series"]] == sorted(grouped)
    for series in body["series"]:
        cycles = grouped[series["model_name"]]
        assert [p["cycle_ts"] for p in series["points"]] == [c.isoformat().replace("+00:00", "Z") for c in sorted(cycles)]
        for point, cycle in zip(series["points"], sorted(cycles)):
            ok = [r for r in cycles[cycle] if r.status == "success"]
            assert point["errors"] == len(cycles[cycle]) - len(ok)
            for key in ("ttfb_ms", "ttft_ms", "gap_ms"):
                values = [getattr(r, key) for r in ok if getattr(r, key) is not None]
                # 소수 첫째 자리 반올림 — 정확히 .x5인 경우만 갈릴 수 있어 0.05보다 조금 넓게 본다.
                expected = None if not values else pytest.approx(statistics.median(values), abs=0.051)
                assert point[f"median_{key}"] == expected
    assert set(body["series"][0]["points"][0]) == set(gptbench.TrendPoint.model_fields)  # 문서 스키마와 같은 키


def test_results_latest_reads_only_the_last_day(env):
    client, Session, engine = env
    with Session() as s:
        run = models.ProbeRun(prompt="p", status="completed", is_auto=1, created_at=NOW)
        s.add(run)
        s.flush()
        for name, age in (("live", 5), ("live", 65), ("retired", 60 * 25)):
            s.add(models.ProbeResult(run_id=run.id, model_id=name, model_name=name, prompt="p", status="success",
                                     timestamp=NOW - timedelta(minutes=age), ttft_ms=float(age)))
            s.flush()
        s.commit()
    statements = []
    event.listen(engine, "before_cursor_execute", lambda *a: statements.append(a[2]))
    body = client.get("/api/results/latest").json()
    assert [r["model_name"] for r in body] == ["live"]
    assert all("timestamp >=" in sql for sql in statements if "GROUP BY" in sql) and statements


def test_epoch_bucket_floors_and_keeps_the_length_in_the_cache_key(env):
    """버킷 길이는 SQL 상수다. 문장 캐시 키에 들어가지 않으면 5분 버킷이 앞서 컴파일된 1시간 버킷의 SQL을 그대로 쓴다."""
    _, Session, _ = env
    ts = datetime(2026, 12, 26, 13, 59, 59, 999999, tzinfo=UTC)
    with Session() as s:
        s.add(models.ProbeRun(prompt="p", status="completed", is_auto=1, created_at=ts))
        s.commit()
        for seconds, expected in ((3600, (13, 0)), (300, (13, 55)), (3600, (13, 0))):
            start = bucket_start(s.query(epoch_bucket(models.ProbeRun.created_at, seconds)).scalar())
            assert (start.hour, start.minute, start.second) == (*expected, 0)

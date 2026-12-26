"""GPT on AWS 벤치 조회 API (v2.18.0) — /gpt-on-aws 페이지 데이터 소스.

gptbench.run_cycle()이 15분마다 저장한 gpt_bench_results를 집계해 제공:
  - /latest : 최신 사이클의 채널별 스코어 카드 (median TTFB/TTFT/GAP, 캐시 히트율, 성공률)
  - /trend  : 시간 범위(1~168h) 내 사이클×채널 median 시계열 (그래프용)
조회 전용·공개 (auto-probe 계열과 동일 정책).
두 조회 모두 visibility.visible_only로 숨김 라벨을 뺀다 — 모니터링에서 뺀 GPT 5.4의 지난 사이클(v2.39.0)이 그 예다.
"""

import statistics
from datetime import datetime, timedelta, timezone
from itertools import groupby
from typing import Iterator, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import get_db
from models import GptBenchResult
from visibility import visible_only

router = APIRouter(prefix="/api/gptbench", tags=["gptbench"])


class ChannelCard(BaseModel):
    model_id: str
    model_name: str
    family: str
    region: str
    runs: int
    success: int
    median_ttfb_ms: Optional[float] = None
    median_ttft_ms: Optional[float] = None
    median_gap_ms: Optional[float] = None
    p95_ttft_ms: Optional[float] = None
    cache_hit_rate: Optional[float] = None       # cached>0 비율
    median_reasoning_tokens: Optional[float] = None
    last_error: Optional[str] = None


class LatestResponse(BaseModel):
    cycle_ts: Optional[datetime] = None
    channels: list[ChannelCard] = []


class TrendPoint(BaseModel):
    cycle_ts: datetime
    median_ttfb_ms: Optional[float] = None
    median_ttft_ms: Optional[float] = None
    median_gap_ms: Optional[float] = None
    errors: int = 0


class TrendSeries(BaseModel):
    model_id: str
    model_name: str
    points: list[TrendPoint]


class TrendResponse(BaseModel):
    hours: int
    series: list[TrendSeries] = []


# 사이클은 채널 단위로 커밋되므로 실행 중(26채널 호스트별 갈래 병렬 — v2.47.0, v2.45.0은 23채널, v2.44.0은 21채널, v2.38.0부터 두 갈래, v2.32.1 네 갈래, 18채널 순차 실측 p50 620s)에는
# max(cycle_ts)가 부분 사이클이다. 데드라인(13분) + 여유 = 14분 이상 지난 사이클만 "완료"로 간주하고, 최신이 진행 중이면
# 직전 사이클로 폴백한다 (2026-07-22 "카드 4개만 보임" 실사고).
# 15분으로 늘리지 않는 이유(v2.32.0): 화면에 보이는 사이클 나이가 최대 "이 값 + 15분 + 기동 지연"이 되어 프런트
# STALE_AFTER_MS(30분)를 넘는 순간이 사이클마다 생긴다. 갈래가 호스트별로 나뉘어 한 호스트가 느려도 다른 갈래는 일찍 끝난다.
_CYCLE_COMPLETE_AFTER = timedelta(minutes=14)


def _as_aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _utc_z(dt: datetime) -> str:
    """pydantic이 응답에 쓰는 형식(끝이 Z)과 같은 UTC 문자열."""
    return _as_aware(dt).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _latest_complete_cycle(db: Session) -> Optional[datetime]:
    cycles = [r[0] for r in (db.query(GptBenchResult.cycle_ts).distinct()
                             .order_by(GptBenchResult.cycle_ts.desc()).limit(2))]
    if not cycles:
        return None
    newest = cycles[0]
    if datetime.now(timezone.utc) - _as_aware(newest) >= _CYCLE_COMPLETE_AFTER:
        return newest
    return cycles[1] if len(cycles) > 1 else newest


def _median(vals: list) -> Optional[float]:
    vals = [v for v in vals if v is not None]
    return round(statistics.median(vals), 1) if vals else None


def _p95(vals: list) -> Optional[float]:
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    k = max(0, min(len(vals) - 1, round(0.95 * (len(vals) - 1))))
    return round(vals[k], 1)


@router.get("/latest", response_model=LatestResponse)
def latest(db: Session = Depends(get_db)):
    """최신 **완료** 사이클의 채널별 집계 — 스코어 카드용 (진행 중 사이클은 직전으로 폴백)."""
    last_cycle = _latest_complete_cycle(db)
    if last_cycle is None:
        return LatestResponse()
    rows = (visible_only(db.query(GptBenchResult), GptBenchResult.model_name)
            .filter(GptBenchResult.cycle_ts == last_cycle).all())
    by_channel: dict[str, list[GptBenchResult]] = {}
    for r in rows:
        by_channel.setdefault(r.model_id, []).append(r)

    cards = []
    for model_id, grp in by_channel.items():
        ok = [r for r in grp if r.status == "success"]
        errs = [r for r in grp if r.error_message]
        cached_known = [r for r in ok if r.cached_tokens is not None]
        cards.append(ChannelCard(
            model_id=model_id,
            model_name=grp[0].model_name,
            family=grp[0].family,
            region=grp[0].region,
            runs=len(grp),
            success=len(ok),
            median_ttfb_ms=_median([r.ttfb_ms for r in ok]),
            median_ttft_ms=_median([r.ttft_ms for r in ok]),
            median_gap_ms=_median([r.gap_ms for r in ok]),
            p95_ttft_ms=_p95([r.ttft_ms for r in ok]),
            cache_hit_rate=(round(sum(1 for r in cached_known if r.cached_tokens > 0)
                                  / len(cached_known), 3) if cached_known else None),
            median_reasoning_tokens=_median([r.reasoning_tokens for r in ok]),
            last_error=(errs[-1].error_message if errs else None),
        ))
    # 정렬: family(최신 순, GPT 6.3 → GPT 6.2 → GPT 6.1 → GPT 6 세대 → GPT 5.6) → region. 누락된 family는 rank 9로 맨 뒤.
    # GPT 5.6 Terra, GPT 5.5는 v2.43.0에 벤치에서 뺐고, GPT 5.6 Terra는 v2.45.0에 되살렸다(GPT 5.5의 지난 사이클 행은
    # visible_only가 숨긴다). GPT 6.2 Astra, GPT 6.2 Sol은 v2.44.0에, GPT 6.3 Astra는 v2.47.0에 더했다(FAMILY_ORDER와 같은 순서).
    fam_rank = {"GPT 6.3 Astra": 0, "GPT 6.2 Astra": 1, "GPT 6.2 Sol": 2, "GPT 6.1 Sol": 3, "GPT 6.1 Terra": 4,
                "GPT 6 Astra": 5, "GPT 6 Sol": 6, "GPT 6 Luna": 7, "GPT 5.6 Terra": 8}
    cards.sort(key=lambda c: (fam_rank.get(c.family, 9), c.region))
    return LatestResponse(cycle_ts=last_cycle, channels=cards)


def _round1(value) -> Optional[float]:
    return None if value is None else round(float(value), 1)


def _cycle_medians(db: Session, since: datetime, cutoff: Optional[datetime]) -> Iterator[tuple]:
    """(model_id, model_name, cycle_ts, median ttfb, ttft, gap, 오류 수)를 사이클 오름차순으로 낸다.

    median은 성공 행만 센다. SQLite에는 percentile_cont가 없어 테스트와 로컬에서는 행을 읽어 Python으로 계산한다 —
    두 경로의 결과가 같은지는 tests/test_trend_sql.py가 TEST_PG_URL로 확인한다.
    """
    row = GptBenchResult

    def scoped(query):
        query = visible_only(query, row.model_name).filter(row.cycle_ts >= since)
        return query if cutoff is None else query.filter(row.cycle_ts <= cutoff)

    if db.get_bind().dialect.name == "postgresql":
        success = row.status == "success"

        def median(column):
            return func.percentile_cont(0.5).within_group(column).filter(success)

        rows = scoped(db.query(
            row.model_id, func.max(row.model_name), row.cycle_ts,
            median(row.ttfb_ms), median(row.ttft_ms), median(row.gap_ms),
            func.count().filter(row.status != "success"),
        )).group_by(row.model_id, row.cycle_ts).order_by(row.cycle_ts, row.model_id)
        for model_id, model_name, cycle_ts, ttfb, ttft, gap, errors in rows:
            yield model_id, model_name, cycle_ts, _round1(ttfb), _round1(ttft), _round1(gap), errors
        return

    rows = scoped(db.query(row.model_id, row.model_name, row.cycle_ts, row.status, row.ttfb_ms, row.ttft_ms, row.gap_ms))
    for (cycle_ts, model_id), group in groupby(rows.order_by(row.cycle_ts, row.model_id), key=lambda r: (r.cycle_ts, r.model_id)):
        group = list(group)
        ok = [r for r in group if r.status == "success"]
        yield (model_id, max(r.model_name for r in group), cycle_ts,
               *(_median([getattr(r, name) for r in ok]) for name in ("ttfb_ms", "ttft_ms", "gap_ms")),
               len(group) - len(ok))


@router.get("/trend", response_model=TrendResponse)
def trend(
    # 상한 168h = UI 최대 범위(GptOnAwsPanel RANGE_OPTIONS 7일). 공개 엔드포인트라 상한이 곧
    # 1요청 메모리 상한이다 — 720h(30일)는 21채널에서 ~1.2 GB RSS까지 올라 1 GiB 태스크 OOM 위험(v2.45.0부터 23채널, v2.47.0부터 26채널)
    # (2026-09-01 /api/results/stats OOM과 같은 패턴).
    hours: int = Query(24, ge=1, le=168),
    db: Session = Depends(get_db),
):
    """시간 범위 내 사이클별 median 시계열 — 그래프용.

    최대 범위(7일)는 96사이클/일 × 26채널 × 10행 ≈ 17만 행이다(v2.47.0). PostgreSQL에서는 DB가 사이클 × 채널 median을
    계산해 1만 7천 행만 넘긴다(ADR-046, _cycle_medians).
    """
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    # 진행 중 사이클의 부분 median이 그래프 끝점을 왜곡하지 않도록 완료 사이클까지만 포함.
    series: dict[str, dict] = {}
    for model_id, model_name, cycle_ts, ttfb, ttft, gap, errors in _cycle_medians(db, since, _latest_complete_cycle(db)):
        entry = series.setdefault(model_id, {"model_id": model_id, "points": []})
        entry["model_name"] = model_name  # 사이클 오름차순이라 마지막 사이클의 라벨이 남는다
        entry["points"].append({
            "cycle_ts": _utc_z(cycle_ts), "median_ttfb_ms": ttfb, "median_ttft_ms": ttft, "median_gap_ms": gap,
            "errors": errors,
        })
    # response_model은 문서용이다 — 이미 JSON 기본형이라 1만 7천 점을 pydantic으로 다시 검증하지 않는다.
    return JSONResponse({"hours": hours, "series": sorted(series.values(), key=lambda s: s["model_name"])})

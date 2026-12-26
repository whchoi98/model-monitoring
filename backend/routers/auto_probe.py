"""REST API endpoints for the auto-probe dashboard."""

from __future__ import annotations

import logging
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy import case, desc, func
from sqlalchemy.orm import Session

import auto_prober as prober_service
import probe_cadence
from auth import get_current_user
from auto_prober import auto_prober
from database import get_db
from latest_results import latest_auto_rows
from models import ProbeRun, ProbeResult
from time_bucket import bucket_start, epoch_bucket
from visibility import hidden_patterns, visible_only
from schemas import ProbeResultResponse

router = APIRouter(prefix="/api/auto-probe", tags=["auto-probe"])
logger = logging.getLogger(__name__)


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    # SQLite / legacy rows may be naive; stored monitoring timestamps are UTC.
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _utc_iso(value: datetime | None) -> str | None:
    value = _utc(value)
    return value.isoformat() if value is not None else None


def _result_response(row: ProbeResult) -> ProbeResultResponse:
    return ProbeResultResponse.model_validate(row).model_copy(
        update={"timestamp": _utc(row.timestamp)}
    )


def _trend_filters(query, cutoff: datetime, category: str | None):
    """추이 두 경로(원본 행, 시간 집계)가 같이 쓰는 조건 — 완료된 자동 run, 기간, 카테고리, 숨김 라벨."""
    query = query.join(ProbeRun, ProbeResult.run_id == ProbeRun.id).filter(
        ProbeRun.is_auto == 1,
        ProbeRun.status == "completed",
        ProbeResult.timestamp >= cutoff,
    )
    if category:
        query = query.filter(ProbeResult.category == category)
    return visible_only(query, ProbeResult.model_name)


def _raw_trend(db: Session, cutoff: datetime, category: str | None) -> list[dict]:
    """프로브 행 그대로(5분 해상도). min과 max는 없다 — 밴드는 집계 구간에서만 그린다."""
    # 성능 (2026-07-08): ORM 전체 컬럼 로드(output_text 응답 전문 포함) + run_id IN 리스트가
    # hours=24 기준 1.87MB DB I/O·수 초 지연을 유발 → 응답에 쓰는 컬럼만 SELECT + JOIN.
    rows = _trend_filters(
        db.query(
            ProbeResult.model_id,
            ProbeResult.model_name,
            ProbeResult.timestamp,
            ProbeResult.ttft_ms,
            ProbeResult.total_latency_ms,
            ProbeResult.tps,
            ProbeResult.status,
            ProbeResult.category,
        ),
        cutoff, category,
    ).order_by(ProbeResult.timestamp)
    return [
        {
            "model_id": model_id,
            "model_name": model_name,
            "timestamp": _utc_iso(timestamp),
            "ttft_ms": ttft,
            "total_latency_ms": latency,
            "tps": tps,
            "status": status,
            "category": row_category,
            "ttft_ms_min": None,
            "ttft_ms_max": None,
            "total_latency_ms_min": None,
            "total_latency_ms_max": None,
            "tps_min": None,
            "tps_max": None,
        }
        for model_id, model_name, timestamp, ttft, latency, tps, status, row_category in rows
    ]


def _hourly_trend(db: Session, cutoff: datetime, category: str | None) -> list[dict]:
    """(model_name, 정시 버킷)별 성공 행의 평균, 최소, 최대. null metric은 제외.

    실패 소요 시간은 성공 응답 지연과 섞지 않는다. 실패만 있는 버킷은 null metric으로 보존하고,
    status는 버킷 내 성공이 하나라도 있으면 success다.
    category는 필터를 지정하면 그 값이고, 지정하지 않으면 여러 카테고리가 섞인 버킷의 대표값(사전순 첫 값)일 뿐이다.

    집계는 DB가 한다(ADR-046). 168h의 11만 행을 Python으로 가져와 묶으면 0.5 vCPU 태스크에서 12초가 걸렸다.
    """
    bucket = epoch_bucket(ProbeResult.timestamp, 3600)
    success = ProbeResult.status == "success"

    def stats(column):
        value = case((success, column))
        return func.avg(value), func.min(value), func.max(value)

    rows = (
        _trend_filters(
            db.query(
                bucket.label("bucket"),
                ProbeResult.model_name,
                func.min(ProbeResult.model_id),
                func.min(ProbeResult.category),
                func.count(case((success, 1))),
                *stats(ProbeResult.ttft_ms),
                *stats(ProbeResult.total_latency_ms),
                *stats(ProbeResult.tps),
            ),
            cutoff, category,
        )
        .group_by(bucket, ProbeResult.model_name)
        # 버킷 안의 순서는 첫 프로브 시각 — 화면의 계열 순서가 수집 순서를 따른다.
        .order_by(bucket, func.min(ProbeResult.timestamp), ProbeResult.model_name)
    )
    return [
        {
            "model_id": model_id,
            "model_name": model_name,
            "timestamp": bucket_start(epoch).isoformat(),
            "ttft_ms": ttft,
            "total_latency_ms": latency,
            "tps": tps,
            "status": "success" if successes else "error",
            "category": row_category,
            "ttft_ms_min": ttft_min,
            "ttft_ms_max": ttft_max,
            "total_latency_ms_min": latency_min,
            "total_latency_ms_max": latency_max,
            "tps_min": tps_min,
            "tps_max": tps_max,
        }
        for (epoch, model_name, model_id, row_category, successes,
             ttft, ttft_min, ttft_max, latency, latency_min, latency_max, tps, tps_min, tps_max) in rows
    ]


@router.get("/status")
def get_status(db: Session = Depends(get_db)):
    """Observed activity, not Scheduler configuration; no provider calls."""
    now = datetime.now(timezone.utc)
    interval = prober_service.PROBE_INTERVAL_SECONDS
    # Select scalar fields to avoid ProbeRun.results' selectin relationship:
    # polling status must not load all output text from the latest cycle.
    runs = db.query(ProbeRun.id, ProbeRun.created_at, ProbeRun.status).filter(
        ProbeRun.is_auto == 1
    )
    last_run = (
        runs.order_by(desc(ProbeRun.created_at), desc(ProbeRun.id)).first()
    )
    completed = (
        runs.filter(ProbeRun.status == "completed")
        .order_by(desc(ProbeRun.created_at), desc(ProbeRun.id))
        .first()
    )
    completed_time = None
    if completed is not None:
        completed_time = (
            visible_only(db.query(func.max(ProbeResult.timestamp)), ProbeResult.model_name)
            .filter(ProbeResult.run_id == completed.id)
            .scalar()
        )
    active = prober_service.get_active_auto_run(db, now)
    started = _utc(last_run.created_at) if last_run else None
    if active is not None:
        state = "running"
    elif last_run is None:
        state = "never_run"
    elif started is None or (
        now - started
    ).total_seconds() >= prober_service.OVERDUE_AFTER_SECONDS:
        state = "overdue"
    else:
        state = "failed" if last_run.status == "failed" else "completed"

    hidden = hidden_patterns()
    expected_models = sum(
        not any(pattern in name for pattern in hidden)
        for name in prober_service.AVAILABLE_MODELS.values()
    )
    category_count = len(prober_service.WORKLOAD_PRESETS)
    # 채널별 주기 (v2.29.0) — 키는 model_id의 첫 ':' 앞 접두("anthropic" = Claude Platform on AWS).
    # 여기 없는 채널은 interval_seconds / category_interval_seconds를 따른다. v2.29.1 기본값에서는
    # {"anthropic": 300} / {"anthropic": 1800} — 기본 주기와 같아 대시보드는 채널 주기 안내를 숨긴다.
    channel_intervals = probe_cadence.channel_intervals()
    return {
        "cycle_state": state,
        "is_running": state in {"running", "completed"},
        "last_run_id": last_run.id if last_run else None,
        "last_run_status": last_run.status if last_run else None,
        "last_run_time": _utc_iso(started),
        "last_completed_run_id": completed.id if completed else None,
        "last_completed_time": _utc_iso(completed_time),
        "next_run_time": _utc_iso(started + timedelta(seconds=interval)) if started else None,
        "interval_seconds": interval,
        "current_cycle_running": active is not None,
        "expected_model_count": expected_models,
        "category_count": category_count,
        "category_interval_seconds": interval * category_count,
        "channel_intervals": channel_intervals,
        "channel_category_intervals": {
            channel: seconds * category_count for channel, seconds in channel_intervals.items()
        },
        "overdue_after_seconds": prober_service.OVERDUE_AFTER_SECONDS,
        "running_timeout_seconds": prober_service.RUNNING_TIMEOUT_SECONDS,
    }


# CloudFront 전용 단기 캐시 (max-age=0 → 브라우저 캐시 없음). 데이터는 5분 주기 갱신이므로
# s-maxage=30으로 다중 사용자·30초 자동새로고침의 중복 DB 조회를 edge에서 흡수.
# CloudFront가 이 헤더를 존중하려면 edge-stack의 /api/auto-probe/* behavior 필요.
_CACHE_CONTROL = "public, max-age=0, s-maxage=30"


@router.get("/latest", response_model=list[ProbeResultResponse])
def get_latest(
    response: Response,
    category: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    """Return each model's latest auto-probe result (v2.29.0: per model, not per run).

    category 미지정: 모델별로 자기 주기 3회 범위 안의 최신 행 — 매 사이클 채널은 최신 완료 run의 행이고,
                     CP 주기를 늘린 경우(ANTHROPIC_CP_PROBE_INTERVAL_S=600 등) CP를 건너뛴 사이클에도
                     직전 run의 행이 남는다. v2.29.1 기본값에서는 CP도 매 사이클이다.
    category 지정: 그 카테고리의 모델별 최신 행 — 카테고리 회전 2바퀴 범위(5분 채널 60분, CP 600초
                   설정이면 120분).
    기준 시각은 최신 완료 자동 run의 시작 시각 (latest_results 모듈 docstring).
    """
    response.headers["Cache-Control"] = _CACHE_CONTROL
    _, rows = latest_auto_rows(
        db, category=category or None, category_count=len(prober_service.WORKLOAD_PRESETS),
    )
    return [_result_response(r) for r in rows]


@router.get("/trend")
def get_trend(
    hours: float = Query(default=24, gt=0, le=168),
    category: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    """Return time-series data from auto-probe runs within the given time window.

    category 지정 시 그 카테고리의 결과만 반환. 24h를 넘으면 정시 버킷 집계다 — 168h 원본은 56k행/13MB JSON이라
    전송·Recharts 렌더링 모두 마비된다. 5분 해상도는 24h 이하에서만 유지한다.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    build = _hourly_trend if hours > 24 else _raw_trend
    # JSONResponse를 직접 돌려준다. 목록을 그대로 돌려주면 FastAPI의 jsonable_encoder가 1만여 행의 값을 하나씩 다시
    # 훑는다 — 값은 이미 JSON 기본형(str, float, None)이라 그 단계가 필요 없다.
    return JSONResponse(build(db, cutoff, category), headers={"Cache-Control": _CACHE_CONTROL})


@router.get("/categories")
def get_categories():
    """Workload preset 카테고리 목록 (id + 라벨)."""
    from auto_prober import WORKLOAD_PRESETS
    return [
        {"id": p["id"], "label_ko": p["label_ko"], "label_en": p["label_en"]}
        for p in WORKLOAD_PRESETS
    ]


@router.get("/anomalies")
def get_anomalies(
    response: Response,
    hours: int = Query(12, ge=1, le=168),
    category: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    """최근 N시간 프로브 실패 요약 — 대시보드 상단 이상 징후 박스용 (v2.12.0)."""
    from anomalies import summarize_anomalies

    response.headers["Cache-Control"] = "public, max-age=0, s-maxage=60"
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    query = (
        visible_only(db.query(ProbeResult.model_name, ProbeResult.status,
                              ProbeResult.error_message, ProbeResult.timestamp),
                     ProbeResult.model_name)
        .join(ProbeRun, ProbeRun.id == ProbeResult.run_id)
        .filter(ProbeRun.is_auto == 1, ProbeResult.timestamp >= since)
    )
    if category:
        query = query.filter(ProbeResult.category == category)
    rows = (
        (r.model_name, r.status, r.error_message, _utc(r.timestamp))
        for r in query.all()
    )
    return {"hours": hours, "category": category, **summarize_anomalies(rows)}


@router.post("/trigger", status_code=202)
def trigger_probe(user=Depends(get_current_user)):
    """Authenticate and reserve before accepting asynchronous probe work."""
    try:
        run_id = auto_prober.trigger()
    except prober_service.CycleAlreadyRunning as exc:
        raise HTTPException(status_code=409, detail={
            "code": "cycle_running", "run_id": exc.run_id,
            "message": "자동 프로브가 이미 실행 중입니다.",
        }) from exc
    except Exception as exc:
        logger.exception("Failed to accept manual auto-probe")
        raise HTTPException(status_code=503, detail={
            "code": "trigger_failed",
            "message": "프로브를 시작하지 못했습니다. 잠시 후 다시 시도하세요.",
        }) from exc
    return {
        "triggered": True, "run_id": run_id,
        "message": "프로브 실행을 접수했습니다.",
    }

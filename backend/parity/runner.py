"""패리티 런 오케스트레이터 (v2.11.0).

모델 × surface × 피처 매트릭스를 팬아웃해 실제 프로브를 실행하고 결과를 RDS에 저장한다.
- 대상 모델: prober.AVAILABLE_MODELS (모니터링 카탈로그와 동일 — 신규 모델 자동 반영)
- 동시성: ThreadPoolExecutor(4) — auto_prober와 같은 패턴 (스레드별 자체 DB 세션 금지,
  결과는 메인 스레드에서 일괄 저장해 커넥션 풀 부담 최소화)
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import bedrock_credentials
from database import SessionLocal
from models import ParityResult, ParityRun
from parity.catalog import FEATURE_IDS, is_applicable, is_bedrock_openai_compat, mantle_fm_id, surfaces_for
from parity.probes import (
    ProbeOutcome,
    probe_chat_completions,
    probe_converse,
    probe_invoke_model,
    probe_messages,
    probe_responses,
)

logger = logging.getLogger(__name__)

_MAX_WORKERS = 4
_PROBE_TIMEOUT_S = 120

_openai_client_cache: dict[str, object] = {}


def _parity_openai_client(base_url: str):
    """패리티 런 OpenAI 클라이언트 — SDK 기본값(timeout 600s, max_retries 2)을 그대로 쓴다.

    prober._get_openai_client의 v2.28.2 설정(max_retries=0, read 60s)은 대시보드 프로브 스트림
    hang 대책이라 패리티에는 적용하지 않는다. 패리티 OpenAI 프로브는 대부분 non-streaming이고
    engine.classify_error가 429/5xx/연결 오류/timeout을 broken으로 분류하므로, SDK 재시도가
    없어지면 일시 오류가 매트릭스의 broken 셀과 변경 배너로 드러난다(2026-09-22 /ecs/parityrun에
    SDK `Retrying request` 14건). 그래서 자격증명 선택(prober._openai_api_key)만 공유하고
    클라이언트는 따로 캐시한다. 스레드 경합으로 두 번 만들어져도 하나가 남을 뿐이라 무해하다.
    """
    if base_url not in _openai_client_cache:
        from openai import OpenAI
        from prober import _openai_api_key

        _openai_client_cache[base_url] = OpenAI(api_key=_openai_api_key(base_url), base_url=base_url)
    return _openai_client_cache[base_url]


# A dedicated-key client is reused for this long, then rebuilt with a new bearer. The bearer is valid for 12 hours and
# the manual trigger runs inside the long-lived backend process, so a client must not outlive its token.
DEDICATED_BEARER_REUSE_S = 1800.0
_dedicated_openai_cache: dict[tuple[str, str], tuple[float, object]] = {}


def _dedicated_openai_client(base_url: str, key: bedrock_credentials.DedicatedKey, region: str):
    """패리티 런 OpenAI 클라이언트 — 전용 access key를 가진 모델용 (Amazon Ergo 1.0, v2.46.1, ADR-042).

    Ergo의 `/openai/v1` 주소는 GPT Global, US CRIS 채널과 같아서 `_parity_openai_client`의 주소별 캐시를 같이 쓰면
    먼저 만들어진 쪽의 키로 양쪽을 부르게 된다. 그래서 (주소, 키 이름)으로 따로 캐시하고, bearer는 전용 키로 서명한
    단기 토큰이다(`bedrock_credentials.bearer_token`, 로컬 서명). SDK 기본값(timeout, max_retries)은
    `_parity_openai_client`와 같다.
    """
    cache_key = (base_url, key.name)
    now = time.monotonic()
    cached = _dedicated_openai_cache.get(cache_key)
    if cached is None or now - cached[0] >= DEDICATED_BEARER_REUSE_S:
        from openai import OpenAI

        cached = (now, OpenAI(api_key=bedrock_credentials.bearer_token(key, region), base_url=base_url))
        _dedicated_openai_cache[cache_key] = cached
    return cached[1]


def _execute(model_id: str, surface: str, feature: str) -> ProbeOutcome:
    """surface에 맞는 클라이언트를 준비해 프로브 1건 실행."""
    from prober import (  # 지연 import — 클라이언트 헬퍼 재사용
        _anthropic_actual_id,
        _get_anthropic_client,
        _bedrock_target,
        _get_bedrock_client,
        _openai_base_url,
        _openai_parts,
    )

    if surface in ("converse", "invoke_model"):
        # in-region 키(bedrock:<region>:<id>)는 리전과 실제 Bedrock id로 푼다(v2.32.0). CRIS 키는 그대로.
        region, bedrock_model_id = _bedrock_target(model_id)
        client = _get_bedrock_client(region, model_id)  # 전용 키 모델(Ergo)은 그 키의 클라이언트 (v2.46.1)
        fn = probe_converse if surface == "converse" else probe_invoke_model
        return fn(client, bedrock_model_id, feature)
    if surface == "messages":
        return probe_messages(_get_anthropic_client(), _anthropic_actual_id(model_id), feature)
    if surface == "messages_mantle":
        # Bedrock Mantle /anthropic (v2.13.0) — SigV4 파생 bearer + FM id. 리전은 env로 제어.
        import os

        import anthropic
        from aws_bedrock_token_generator import provide_token

        region = os.environ.get("MANTLE_ANTHROPIC_REGION", "ap-northeast-1")
        client = anthropic.Anthropic(
            api_key=provide_token(region=region),
            base_url=f"https://bedrock-mantle.{region}.api.aws/anthropic",
            timeout=60,
            max_retries=1,
        )
        return probe_messages(client, mantle_fm_id(model_id), feature)
    # chat_completions / responses
    if is_bedrock_openai_compat(model_id):
        # Amazon Ergo 1.0 (v2.46.0) — Bedrock 추론 프로파일을 그 프로파일 리전 bedrock-runtime의 OpenAI 호환 경로로 부른다.
        # 프로파일 id를 그대로 보낸다(Converse와 같다). bearer는 전용 키가 주입돼 있으면 그 키로 서명한 단기 토큰이고
        # (v2.46.1, ADR-042), 없으면 OpenAI CRIS 채널과 같은 OPENAI_API_KEY다.
        region, actual_id = _bedrock_target(model_id)
        base_url = f"https://bedrock-runtime.{region}.amazonaws.com/openai/v1"
        key = bedrock_credentials.dedicated_key(model_id)
        client = _parity_openai_client(base_url) if key is None else _dedicated_openai_client(base_url, key, region)
    else:
        region, actual_id = _openai_parts(model_id)
        base_url = _openai_base_url(region)
        client = _parity_openai_client(base_url)
    fn = probe_chat_completions if surface == "chat_completions" else probe_responses
    return fn(client, actual_id, feature)


def run_parity() -> int:
    """전체 패리티 런 1회 실행. run_id 반환."""
    from prober import AVAILABLE_MODELS

    db = SessionLocal()
    try:
        run = ParityRun(status="running", started_at=datetime.now(timezone.utc))
        db.add(run)
        db.flush()
        run_id = run.id
        # commit 뒤 refresh로 트랜잭션을 다시 열지 않는다 — 스윕(5~10분) 동안 parity_runs 락과 커넥션을 쥐지 않는다(v2.32.2).
        db.commit()
    except Exception:
        db.close()
        raise

    # 작업 목록 구성 — skipped는 프로브 없이 기록만.
    jobs: list[tuple[str, str, str, str]] = []  # (model_id, model_name, surface, feature)
    skipped: list[tuple[str, str, str, str]] = []
    for model_id, model_name in AVAILABLE_MODELS.items():
        for surface in surfaces_for(model_id):
            for feature in FEATURE_IDS:
                if is_applicable(feature, surface, model_id):
                    jobs.append((model_id, model_name, surface, feature))
                else:
                    skipped.append((model_id, model_name, surface, feature))

    logger.info("Parity run %d: %d probes (+%d skipped)", run_id, len(jobs), len(skipped))

    results: list[ParityResult] = [
        ParityResult(run_id=run_id, model_id=m, model_name=n, surface=s, feature=f,
                     status="skipped", evidence={})
        for m, n, s, f in skipped
    ]

    counts = {"supported": 0, "unsupported": 0, "broken": 0, "skipped": len(skipped)}
    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
        futures = {pool.submit(_execute, m, s, f): (m, n, s, f) for m, n, s, f in jobs}
        done = 0
        for fut in as_completed(futures):
            model_id, model_name, surface, feature = futures[fut]
            try:
                outcome = fut.result(timeout=_PROBE_TIMEOUT_S)
            except Exception as exc:  # noqa: BLE001
                outcome = ProbeOutcome("broken", error=f"executor: {exc}")
            counts[outcome.status] = counts.get(outcome.status, 0) + 1
            results.append(ParityResult(
                run_id=run_id, model_id=model_id, model_name=model_name,
                surface=surface, feature=feature, status=outcome.status,
                latency_ms=outcome.latency_ms, evidence=outcome.evidence or {},
                error_message=outcome.error,
            ))
            done += 1
            if done % 25 == 0:
                logger.info("Parity run %d: %d/%d done %s", run_id, done, len(jobs), counts)

    try:
        db.add_all(results)
        run = db.query(ParityRun).filter(ParityRun.id == run_id).first()
        run.status = "completed"
        run.finished_at = datetime.now(timezone.utc)
        run.totals = counts
        db.commit()
        logger.info("Parity run %d completed: %s", run_id, counts)
    finally:
        db.close()
    return run_id

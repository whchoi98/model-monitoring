from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    Index,
    Integer,
    BigInteger,
    String,
    Text,
    Float,
    DateTime,
    ForeignKey,
    JSON,
)
from sqlalchemy.orm import relationship
from sqlalchemy.schema import CreateIndex

from database import Base


class ProbeRun(Base):
    __tablename__ = "probe_runs"
    # trend/status/latest 공통 조건: WHERE is_auto=1 AND status='completed' + created_at 범위/정렬.
    # 등호 컬럼 앞, 범위/정렬 컬럼 뒤 순서.
    __table_args__ = (
        Index("ix_probe_runs_auto_status_created", "is_auto", "status", "created_at"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    prompt = Column(Text, nullable=False)
    temperature = Column(Float, default=0.1)
    max_tokens = Column(Integer, default=256)
    concurrency = Column(Integer, default=1)
    repeat_count = Column(Integer, default=1)
    status = Column(Text, default="running")  # running | completed | failed
    is_auto = Column(Integer, default=0)  # 0=manual, 1=auto

    results = relationship("ProbeResult", back_populates="run", lazy="selectin")


class ProbeResult(Base):
    __tablename__ = "probe_results"
    # run_id: trend/latest의 JOIN·IN 조회. timestamp: cost/reliability/efficiency/analysis의 범위 필터.
    # model_name: lifespan 마이그레이션의 라벨 rename/삭제(UPDATE/DELETE … WHERE model_name = :x)와
    #   label_repair가 매 기동마다 실행되는데, 인덱스가 없어 문장당 전수 스캔 → 기동 ~130s
    #   (2026-09-06 v2.23.1 롤아웃이 헬스체크 유예를 넘겨 롤백된 원인). 등호 조건 27문장을 ms 단위로.
    __table_args__ = (
        Index("ix_probe_results_run_id", "run_id"),
        Index("ix_probe_results_timestamp", "timestamp"),
        Index("ix_probe_results_model_name", "model_name"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("probe_runs.id"), nullable=False)
    model_id = Column(Text, nullable=False)
    model_name = Column(Text, nullable=False)
    timestamp = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    prompt = Column(Text, nullable=False)
    status = Column(Text, nullable=False)  # success | error
    ttft_ms = Column(Float, nullable=True)
    total_latency_ms = Column(Float, nullable=True)
    server_latency_ms = Column(Float, nullable=True)
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    tps = Column(Float, nullable=True)
    output_text = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)
    iteration = Column(Integer, default=1)
    # Phase 3 Workload Preset - auto-prober가 회전한 카테고리 식별자 (예: "chat-short", "reasoning").
    # nullable로 두어 기존 row 호환. 신규 row는 항상 채움.
    category = Column(Text, nullable=True)
    # Output Analysis - Bedrock messageStop.stopReason 또는 Anthropic final_message.stop_reason.
    # 값: end_turn | max_tokens | stop_sequence | tool_use | guardrail_intervened | content_filtered | null
    stop_reason = Column(Text, nullable=True)

    run = relationship("ProbeRun", back_populates="results")


class ProbeResultHourly(Base):
    """보존 기간(RETENTION_DAYS, 기본 60일)을 지난 probe_results의 시간 단위 집계 보관.

    retention.apply_retention()이 원본 삭제 전에 (model, category, 정시 버킷)별로 집계해
    이관한다. 장기 히스토리(비용 추정용 토큰 합계 포함)를 손실 없이 보존하면서
    원본 테이블 크기를 상수 수준으로 유지하는 것이 목적.
    """

    __tablename__ = "probe_results_hourly"
    __table_args__ = (
        Index("ix_probe_results_hourly_bucket_ts", "bucket_ts"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    bucket_ts = Column(DateTime(timezone=True), nullable=False)  # 정시(hour) 버킷 시작
    model_id = Column(Text, nullable=False)
    model_name = Column(Text, nullable=False)
    category = Column(Text, nullable=True)
    cnt = Column(Integer, nullable=False)          # 버킷 내 전체 probe 수
    success_cnt = Column(Integer, nullable=False)  # status == "success" 수
    avg_ttft_ms = Column(Float, nullable=True)     # null metric 제외 평균
    avg_total_latency_ms = Column(Float, nullable=True)
    avg_tps = Column(Float, nullable=True)
    sum_input_tokens = Column(Integer, nullable=True)   # 비용 재계산용
    sum_output_tokens = Column(Integer, nullable=True)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(Text, nullable=False, unique=True)
    password_hash = Column(Text, nullable=False)
    approved = Column(Integer, default=0)  # 0=pending, 1=approved
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class PromptSet(Base):
    __tablename__ = "prompt_sets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(Text, nullable=False, unique=True)
    prompts = Column(JSON, nullable=False)
    temperature = Column(Float, default=0.1)
    max_tokens = Column(Integer, default=256)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class Insight(Base):
    """주기 잡(insights_runner)이 생성한 모니터링 인사이트 (Sonnet 4.6 요약).

    한 row가 하나의 시간 윈도우에 대한 자연어 요약을 보관한다.
    """

    __tablename__ = "insights"

    id = Column(Integer, primary_key=True, autoincrement=True)
    window_start = Column(DateTime(timezone=True), nullable=False)
    window_end = Column(DateTime(timezone=True), nullable=False)
    summary_md = Column(Text, nullable=False)  # 한국어 마크다운 요약 (default)
    summary_md_en = Column(Text, nullable=True)  # 영문 마크다운 요약 (i18n 'en' 모드)
    model_breakdown = Column(JSON, nullable=True)  # 모델별 stats 스냅샷
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


_PERF_INDEXES = (*ProbeRun.__table__.indexes, *ProbeResult.__table__.indexes)


class ParityRun(Base):
    """패리티 런 1회 실행 기록 (v2.11.0)."""

    __tablename__ = "parity_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    started_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    finished_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(Text, default="running")  # running | completed | failed
    totals = Column(JSON, nullable=True)  # {supported, unsupported, broken, skipped}


class ParityResult(Base):
    """패리티 프로브 1건의 판정 + 실행 증거 (v2.11.0)."""

    __tablename__ = "parity_results"
    __table_args__ = (
        Index("ix_parity_results_run_id", "run_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("parity_runs.id"), nullable=False)
    model_id = Column(Text, nullable=False)
    model_name = Column(Text, nullable=False)
    surface = Column(Text, nullable=False)   # converse | invoke_model | messages | chat_completions | responses
    feature = Column(Text, nullable=False)   # catalog.FEATURE_IDS
    status = Column(Text, nullable=False)    # supported | unsupported | broken | skipped
    latency_ms = Column(Float, nullable=True)
    evidence = Column(JSON, nullable=True)   # 요청 요약·응답 스니펫·검사 결과
    error_message = Column(Text, nullable=True)


class FeatureRun(Base):
    """Claude API Features 검증 런 1회 (v2.23.0) — feature × surface × model 실행-증거 스윕."""

    __tablename__ = "feature_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    started_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    finished_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(Text, default="running")  # running | completed | failed
    totals = Column(JSON, nullable=True)  # {supported, unsupported, broken, inconclusive, skipped, not_applicable, drift}
    catalog_version = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)


class FeatureResult(Base):
    """Claude API Features 프로브 1건 — 판정 + 문서 기대치 + 증거 (v2.23.0)."""

    __tablename__ = "feature_results"
    __table_args__ = (
        Index("ix_feature_results_run_id", "run_id"),
        Index("ix_feature_results_run_feature", "run_id", "feature"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("feature_runs.id"), nullable=False)
    feature = Column(Text, nullable=False)      # claude_features.catalog.FEATURE_IDS
    surface = Column(Text, nullable=False)      # cp | mantle | bedrock_messages | bedrock_invoke | bedrock_converse
    model_key = Column(Text, nullable=False)    # fable-5-2 | fable-5-1 | opus-5-6 | opus-5-5 | opus-5 | sonnet-5-6 | sonnet-5 ...
    model_label = Column(Text, nullable=False)
    model_id = Column(Text, nullable=True)      # surface별 실제 id (not_applicable이면 None)
    status = Column(Text, nullable=False)       # supported | unsupported | broken | inconclusive | skipped | not_applicable
    documented = Column(Text, nullable=False)   # ga | beta | no | unknown
    verdict = Column(Text, nullable=False)      # match | drift | undocumented | none
    latency_ms = Column(Float, nullable=True)
    evidence = Column(JSON, nullable=True)
    error_message = Column(Text, nullable=True)


class ExplorerRun(Base):
    """Model Explorer 코드 예제 검증 런 1회 (v2.40.0, ADR-035) — ExplorerVerify 태스크가 매일 18:00 UTC에 기록."""

    __tablename__ = "explorer_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    started_at = Column(DateTime(timezone=True), nullable=False)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(Text, nullable=False)  # running | completed | failed
    totals = Column(JSON, nullable=True)   # {passed, failed, skipped}
    error_message = Column(Text, nullable=True)


class ExplorerResult(Base):
    """예제 1건(모델 × API)의 실행 결과 (v2.40.0). code_sha = 실행한 EN 예제 원문(치환 전)의 SHA-256."""

    __tablename__ = "explorer_results"
    __table_args__ = (
        Index("ix_explorer_results_run_id", "run_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("explorer_runs.id"), nullable=False)
    model_id = Column(Text, nullable=False)
    model_name = Column(Text, nullable=False)
    api_id = Column(Text, nullable=False)       # converse | invoke_model | messages | responses
    status = Column(Text, nullable=False)       # passed | failed | skipped
    latency_ms = Column(Float, nullable=True)
    attempts = Column(Integer, nullable=False, default=0)
    code_sha = Column(Text, nullable=False)
    output_excerpt = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)


class GptBenchResult(Base):
    """GPT on AWS 벤치 호출 1건 (v2.18.0) — gptbench.run_cycle()이 15분마다 채널당 10건 기록.

    probe_results와 분리: TTFB/GAP은 프로브에 없는 지표이고, ~55.8k 고정 프롬프트의
    비용·트래픽 프로파일이 달라 독립 보관·독립 보존정책이 가능해야 한다.
    """

    __tablename__ = "gpt_bench_results"
    __table_args__ = (
        Index("ix_gpt_bench_results_cycle_ts", "cycle_ts"),
        Index("ix_gpt_bench_results_model_cycle", "model_id", "cycle_ts"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    cycle_ts = Column(DateTime(timezone=True), nullable=False)   # 사이클 시작 시각 (그룹 키)
    timestamp = Column(DateTime(timezone=True), nullable=False)  # 개별 호출 시각
    model_id = Column(Text, nullable=False)     # openai:<region>:<actual_id>
    model_name = Column(Text, nullable=False)   # "OpenAI GPT 6 Sol (us-east-1)"
    family = Column(Text, nullable=False)       # "GPT 6 Astra" (v2.25.1) | "GPT 6 Sol" | "GPT 6 Luna" (v2.28.0) | "GPT 6.1 Sol" | "GPT 6.1 Terra" | "GPT 6.2 Astra" | "GPT 6.2 Sol" (v2.44.0) | "GPT 6.3 Astra" (v2.47.0) | "GPT 5.6 Terra" (v2.42.x까지, v2.45.0 복귀) — 지난 행에는 "GPT 5.4"(v2.38.x까지), "GPT 5.5"(v2.42.x까지)
    region = Column(Text, nullable=False)
    run_no = Column(Integer, nullable=False)    # 1..RUNS_PER_CHANNEL
    status = Column(Text, nullable=False)       # success | error
    ttfb_ms = Column(Float, nullable=True)
    ttft_ms = Column(Float, nullable=True)
    gap_ms = Column(Float, nullable=True)       # ttft - ttfb ≈ thinking
    input_tokens = Column(Integer, nullable=True)
    cached_tokens = Column(Integer, nullable=True)
    reasoning_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    error_message = Column(Text, nullable=True)


class PriceHistory(Base):
    """모델 채널(model_id)별 토큰 단가 이력 (v2.30.0, ADR-030).

    유효 행 = 같은 model_id에서 status IN ('seed','verified')이고 effective_from <= t인 행 중
    (effective_from, id)가 가장 늦은 행. 비용은 각 프로브 시각의 유효 단가로 계산한다
    (price_history.py). seed 행은 effective_from=1970-01-01Z, observed_at=NULL (pricing_seed.py).
    단가는 float로 저장한다 — numeric은 PostgreSQL에서 Decimal로 돌아와 float 누적과 섞이면 TypeError.
    """

    __tablename__ = "price_history"
    __table_args__ = (
        Index("ix_price_history_model_eff", "model_id", "effective_from"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    model_id = Column(Text, nullable=False)          # probe_results.model_id와 같은 값(openai_list는 합성 id openai-list:<family_key>, 프로브 행 없음)
    family_key = Column(Text, nullable=False)        # claude-opus-5-5 | gpt-6-sol | nova-2-lite ...
    channel = Column(Text, nullable=False)           # cp | openai_list | global | us | inregion:<aws-region>
    input_per_mtok = Column(Float, nullable=False)   # USD per 1M input tokens
    output_per_mtok = Column(Float, nullable=False)  # USD per 1M output tokens
    # v2.31.0 표시 전용 단가(비용 계산은 입력, 출력만 쓴다). 출처에 없는 항목은 NULL, 공식 값이 $0이면 0(Nova 캐시 쓰기).
    # 운영 DB의 기존 테이블에는 pricing_seed.ensure_price_columns가 ALTER TABLE로 더한다(create_all은 열을 더하지 않음).
    cache_read_per_mtok = Column(Float, nullable=True)        # 캐시 읽기(cache hit, cached input)
    cache_write_per_mtok = Column(Float, nullable=True)       # 캐시 쓰기(Claude 5분, OpenAI cache writes, Nova)
    cache_write_1h_per_mtok = Column(Float, nullable=True)    # Claude 1시간 캐시 쓰기
    long_input_per_mtok = Column(Float, nullable=True)        # GPT 긴 컨텍스트(짧은 컨텍스트 한도 초과) 입력
    long_output_per_mtok = Column(Float, nullable=True)       # GPT 긴 컨텍스트 출력
    long_cache_read_per_mtok = Column(Float, nullable=True)   # GPT 긴 컨텍스트 캐시 읽기
    long_cache_write_per_mtok = Column(Float, nullable=True)  # GPT 긴 컨텍스트 캐시 쓰기
    effective_from = Column(DateTime(timezone=True), nullable=False)
    source_id = Column(Text, nullable=False)         # offer:<offerId> | pricelist:<usagetype> | anthropic-pricing | openai-pricing
    status = Column(Text, nullable=False)            # seed | verified | pending_review | rejected
    observed_at = Column(DateTime(timezone=True), nullable=True)  # 출처에서 마지막으로 확인한 시각, seed는 NULL
    run_id = Column(Integer, nullable=True)          # 이 행을 만든(또는 마지막으로 관측한) price_sync_runs.id
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class SiteVisitor(Base):
    """Anonymous signed-cookie hashes; activity expires, first-visit identity persists."""

    __tablename__ = "site_visitors"

    visitor_hash = Column(String(64), primary_key=True)
    first_seen = Column(DateTime(timezone=True), nullable=False)
    last_seen = Column(DateTime(timezone=True), nullable=False, index=True)


class SitePresenceTotal(Base):
    __tablename__ = "site_presence_totals"

    id = Column(Integer, primary_key=True)
    initial_total = Column(BigInteger, nullable=False)
    total_visitors = Column(BigInteger, nullable=False)
    counting_since = Column(DateTime(timezone=True), nullable=False)


class PriceSyncRun(Base):
    """공식 단가 동기화 런 1회 (v2.30.0) — PricingSync 태스크가 12시간마다 기록.

    런을 시작할 때 status='running' 행을 먼저 넣고, 끝나면 completed | partial | failed로 닫는다.
    summary: {"sources": {출처: {"calls", "ok", "failed"}}, "channels": {model_id: 결과}, "errors": [...]}.
    """

    __tablename__ = "price_sync_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    started_at = Column(DateTime(timezone=True), nullable=False)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(Text, nullable=False)  # running | completed | partial | failed
    summary = Column(JSON, nullable=True)
    changes = Column(Integer, nullable=False, default=0)  # 적용한 새 행 수 (verified)
    # 이 런이 검토 대기로 분류한 채널 수 = 결과 pending 또는 no_baseline(새 pending_review 행, 또는 같은 값 대기 행 재관측).
    # /api/pricing pending_review(대기 행이 있는 활성 채널 전부)와 달리 이 런이 다시 관측하지 않은 대기 채널은 빠져 더 작을 수 있다.
    pending = Column(Integer, nullable=False, default=0)


def ensure_performance_indexes(engine) -> None:
    """기존 DB에 성능 인덱스를 멱등하게 생성 (main.py lifespan에서 호출).

    신규 DB는 create_tables()가 모델 선언 인덱스를 함께 만들지만, 이미 테이블이
    존재하는 운영 DB에는 create_all이 인덱스를 추가하지 않으므로 이 헬퍼가 필요하다.

    PG 경로 (2026-07-09 실사고 교훈): probe_results 22만 행에서 일반 CREATE INDEX가
    마이그레이션 트랜잭션의 statement_timeout(30s)을 초과해 실패했다. 그래서
    (1) 자체 AUTOCOMMIT 커넥션 (CONCURRENTLY는 트랜잭션 안에서 실행 불가),
    (2) statement_timeout 10분,
    (3) CREATE INDEX CONCURRENTLY — 쓰기(autoprober cycle) 블로킹 없음,
    (4) 이전 CONCURRENTLY 실패가 남긴 INVALID 인덱스는 드롭 후 재생성.
    (5) 끝나면(실패해도) RESET statement_timeout (v2.32.2). 이 커넥션은 풀로 돌아가는데, 트랜잭션 밖이라 SET LOCAL이 듣지
        않고 세션 SET이 남으면 이후 요청이 10분 상한으로 돈다(기동 뒤 쉬는 풀 커넥션에서 관측). RESET은 세션 기본값, 곧
        database.py가 커넥션 옵션(-c statement_timeout, DB_STATEMENT_TIMEOUT_MS)으로 건 값으로 돌리므로 설정값을 여기서 다시
        읽을 필요가 없다. AUTOCOMMIT이라 앞 문장이 실패해도 중단된 트랜잭션이 없어 RESET이 돈다. RESET조차 실패한 커넥션은
        상태를 알 수 없으니 풀로 돌려보내지 않고 버린다(invalidate). 항상 버리지 않는 것은 정상 경로의 커넥션을 살려 두기 위해서다.
    """
    from sqlalchemy import text  # 지역 import — models는 기본적으로 DDL-only 모듈

    if engine.dialect.name == "postgresql":
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(text("SET statement_timeout = '600000'"))
            try:
                for idx in _PERF_INDEXES:
                    invalid = conn.execute(
                        text(
                            "SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                            "WHERE c.relname = :name AND NOT i.indisvalid"
                        ),
                        {"name": idx.name},
                    ).first()
                    if invalid:
                        conn.execute(text(f"DROP INDEX CONCURRENTLY IF EXISTS {idx.name}"))
                    cols = ", ".join(c.name for c in idx.columns)
                    conn.execute(
                        text(
                            f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {idx.name} "
                            f"ON {idx.table.name} ({cols})"
                        )
                    )
            finally:
                try:
                    conn.execute(text("RESET statement_timeout"))
                except Exception:
                    conn.invalidate()
    else:
        # sqlite (로컬/테스트): CONCURRENTLY 미지원 — 일반 IF NOT EXISTS로 충분.
        with engine.begin() as conn:
            for idx in _PERF_INDEXES:
                conn.execute(CreateIndex(idx, if_not_exists=True))

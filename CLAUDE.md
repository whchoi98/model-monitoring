# CLAUDE.md — Project Context for Claude Code

## Project Overview / 프로젝트 개요

**Amazon Bedrock LLM Monitor** (v2.46.0 — 현재 버전은 `frontend/src/lib/version.ts`가 source of truth) — A real-time dashboard for response speed, throughput, reliability, cost, and output-quality monitoring of AWS Bedrock + Anthropic CP on AWS + OpenAI (Mantle/1P) LLM channels.

**Amazon Bedrock LLM 모니터** — Bedrock + Anthropic CP on AWS 채널의 응답 속도·처리량·신뢰성·비용·출력 품질을 실시간으로 모니터링하는 대시보드.

### Tech Stack

- **Backend**: FastAPI + SQLAlchemy + RDS PostgreSQL 16 (t4g.micro, Single-AZ) + AgentCore Memory
- **Frontend**: Next.js 16 standalone + React + Tailwind + Recharts + react-markdown + FloatingChat + PWA(iPhone/iPad 홈 화면 설치 — manifest.ts·앱 아이콘·safe-area, v2.21.0)
- **Infra**: CDK v2 TypeScript / 8 stacks (Network, Data, Cluster, AgentCore, AppServices, Edge, Scheduler, Observability)
- **Edge**: CloudFront VPC Origin → Internal ALB → ECS Fargate × 2 (backend, frontend). VPC Origin → ALB는 현재 VPC 내부 HTTP:80(`edge-stack.ts` `HTTP_ONLY`, 운영 cert 정착 전 임시 — ALB는 internal + private subnet + VPC CIDR SG), ALB에는 HTTPS:443 리스너도 있음
- **Scheduling**: EventBridge Scheduler → AutoProber + Insights (`rate(5 minutes)`, Claude Platform on AWS 채널도 매 사이클 — v2.29.1에서 v2.29.0의 10분 주기를 되돌림) + ParityRun (12시간 주기) + GptBench (`rate(15 minutes)`) + FeaturesVerify (매일 17:30 UTC) + PricingSync (`rate(12 hours)`, 공식 단가 동기화 — v2.30.0, OpenAI 공식 문서 출처와 캐시, 긴 컨텍스트 단가 v2.31.0) + ExplorerVerify (매일 18:00 UTC, 모델 탐색 코드 예제 실행 검증 — v2.40.0) Fargate Tasks — `cdk/lib/stacks/scheduler-stack.ts`
- **AI**: Claude Haiku 5.5 공개 챗봇 (4 tools) + Haiku 5.5 dynamic followups + Haiku 5.5 인사이트 잡 (KO·EN 요약) — 모델 ID는 `backend/agent/bedrock.py` `CHAT_MODEL_ID`/`INSIGHTS_MODEL_ID`, followups는 `backend/routers/chat.py` `_generate_followups`가 source of truth. Haiku 5.5 요청은 temperature를 보내지 않는다(v2.37.0). 인사이트는 확장 추론을 끄고 `INSIGHTS_MAX_TOKENS=16384`로 전체 표·설명을 완성한다. 챗봇도 확장 추론을 끄고 `CHAT_MAX_TOKENS=4096`을 쓰며, 출력 한도에서 끝난 답은 `warning` 이벤트로 알린다(2026-10-25 — 기본 추론이 도구 결과 뒤 1024토큰을 다 써 본문 없이 끝났다). 후속 질문은 기본 설정 그대로다

자세한 v2 설계는 [`docs/architecture.md`](./docs/architecture.md) / [`docs/decisions/ADR-*.md`](./docs/decisions/) / [`.kiro/specs/v2-upgrade/`](./.kiro/specs/v2-upgrade/) (v2.0.0 당시 설계 기록 — 9개 모델, 인사이트 30분 주기 기준이라 현행과 다름).

---

## Architecture / 아키텍처 (v2)

```text
CloudFront (d36s7ml54xwemr.cloudfront.net, alias llm-monitor.whchoi.net — edge-stack.ts가 소유)
  ↓  VPC Origin (HTTP:80, VPC 내부 — 임시 HTTP_ONLY)
Internal ALB
  ├── /api/*  → backend Fargate Task (FastAPI, port 8000)
  └── /*      → frontend Fargate Task (Next.js standalone, port 3000)
                ├── /             — Dashboard (status + named attention channels + 53 compact rows/cards + trend, fixed comparison controls)
                ├── /?view=manual — 수동 프로브 (ProbeConfigPanel + StreamingView, 결과/차트/비교 탭, auth)
                ├── /chat         — 챗봇 팝업 창 진입점 (Firefox/Safari, FloatingChat이 연다)
                ├── /prompts      — Prompt CRUD + Bedrock OptimizePrompt (auth)
                ├── /cost         — 30-day projection + per-model + channel compare (프로브 시각의 단가로 계산, v2.30.0)
                ├── /pricing      — 비용 단가 (표 순서 Anthropic → OpenAI → Amazon(Nova 2.0 Lite, Ergo 1.0 — v2.46.0, v2.45.x까지 제목은 "Amazon Nova"), 모델 패밀리 × 채널 Standard 입력/출력 단가 + 셀 둘째 줄 프롬프트 캐싱, GPT와 Claude Haiku 5.5 셋째 줄 긴 컨텍스트(표시 전용, Haiku 5.5 v2.33.0) + OpenAI 표 첫 열 OpenAI 공식 가격, Amazon 표 첫 열 빈칸 + 번호 각주 출처 + CSV/Markdown/JSON 다운로드 + 면책 문구, 12시간 자동 갱신, v2.30.0, 열 이름과 캐시 v2.31.0, 이전 동기화 대비 변경 배너와 셀 배지 v2.40.0)
                ├── /reliability  — Family/channel success rate + error buckets
                ├── /efficiency   — 0-100 Token Efficiency Score (weighted)
                ├── /analysis     — Stop reason 분포 + Output length 분포
                ├── /models       — Model Explorer (모델 카드 + 코드 예제 + 링크, v2.9.0; 코드 예제는 백엔드 단일 출처, 매일 실행 검증 배지, 이전 런 대비 변경 배너, 검증 실패만 필터 v2.40.0)
                ├── /parity       — Parity Run (모델×surface×피처 실행-증거 매트릭스, v2.11.0)
                ├── /gpt-on-aws   — GPT on AWS (GPT 23채널 TTFB/TTFT 벤치 — Mantle 인리전 us-east-1 8 + CRIS 15 — Terra Global 포함 v2.20.1, GPT-6 Astra 3채널 v2.25.1, GPT-6 Sol/Luna 6채널 v2.28.0, GPT-6.1 Sol 3채널 v2.32.0, CRIS와 Mantle 두 갈래 병렬 v2.32.0, Mantle 리전별 갈래 분할(cris + mantle-<region>, 네 갈래) v2.32.1, GPT-6.1 Terra 3채널과 Mantle 인리전 us-east-1 일원화(cris, mantle-us-east-1 두 갈래) v2.38.0, GPT 5.4 제외 v2.39.0, GPT 5.5와 5.6 Terra 제외 — GPT 6.x 세대 묶음 하나 v2.43.0, GPT 6.2 Astra와 GPT 6.2 Sol 6채널 v2.44.0, GPT 5.6 Terra 2채널 복귀 — GPT 5.x 세대 묶음 v2.45.0, 15분 주기)
                └── /claude-features — Claude API Features (33 문서 피처 × CP/Mantle/Bedrock(Messages API·InvokeModel·Converse) × 대표 7모델 실행-증거 + 문서 드리프트, v2.23.0; Opus 5.5 편입 v2.28.0, Sonnet 5.5 편입 v2.32.0, Haiku 5.5 편입 v2.33.0, Fable 5.2 편입 v2.41.0, Fable 5 제외 v2.42.0)

EventBridge Scheduler (rate 5 min)
  ├── AutoProber Fargate Task  → 1 cycle = 53 models × 1 workload preset (round-robin 6 categories — Amazon Ergo 1.0만 출력 한도 하한 4096, v2.46.0);
  │                              Claude Platform on AWS 7채널(anthropic:*)도 매 사이클 같은 카테고리 (v2.29.1 복귀; ANTHROPIC_CP_PROBE_INTERVAL_S=600이면 두 사이클에 한 번 + 자체 회전)
  ├── Insights Fargate Task    → Haiku 5.5 KO+EN summary (`INSIGHTS_MODEL_ID`), save Insight row — v2.32.2부터 스트리밍 요약, 한국어와 영어 동시, 호출당 180초 상한, 태스크 예산 240초, Bedrock 호출 전에 읽기 트랜잭션 종료
  ├── ParityRun Fargate Task   → 12시간 주기 모델×surface×피처 실행-증거 스윕 (v2.12.0)
  ├── GptBench Fargate Task    → 15분 주기 GPT 23채널(Mantle 인리전 us-east-1 8 + Global/US CRIS 15) × 10회 TTFB/TTFT 벤치 (v2.18.0; Terra Global CRIS 포함 v2.20.1, GPT-6 Astra 3채널 v2.25.1, GPT-6 Sol/Luna 6채널 v2.28.0, GPT-6.1 Sol 3채널 v2.32.0, GPT-6.1 Terra 3채널 v2.38.0, GPT 5.4 제외 v2.39.0, GPT 5.5와 GPT 5.6 Terra 제외 v2.43.0, GPT 6.2 Astra와 GPT 6.2 Sol 편입 v2.44.0, GPT 5.6 Terra 복귀 v2.45.0 — 로그 `GPT bench lanes: cris=15 mantle-us-east-1=8`, 사이클당 230행).
  │                              v2.32.1부터 호스트별 네 갈래(cris 9 = Global/US CRIS, mantle-us-east-1 6, mantle-us-east-2 3, mantle-us-west-2 3 = Mantle 리전마다 한 갈래)를 동시에 돌리고 갈래 안은 채널 하나씩 순차(워밍업 1 + GPT_BENCH_RUNS), 데드라인은 모든 갈래 공유, DB 저장은 메인 스레드.
  │                              v2.32.0은 cris 9, mantle 12 두 갈래였고, 2026-09-30 GPT 5.4 (us-east-2) 저하로 mantle 갈래가 데드라인을 넘겨 us-east-1 끝 채널이 잘리자 리전별로 나눴다 (사용자 결정, ADR-031)
  │                              v2.38.0부터 Mantle 인리전이 us-east-1 하나라 갈래도 둘이다(cris 11 = Global 6 + US 5, mantle-us-east-1 8 — 로그 `GPT bench lanes: cris=11 mantle-us-east-1=8`, 사용자 결정 2026-10-27, ADR-033). 리전을 되살리면 코드 수정 없이 그 리전 갈래가 다시 생긴다
  │                              v2.39.0에서 GPT 5.4(mantle-us-east-1 첫 채널)를 빼 mantle-us-east-1은 7채널이다(로그 `GPT bench lanes: cris=11 mantle-us-east-1=7`, 사이클당 180행, 사용자 결정 2026-10-27, ADR-034)
  │                              v2.43.0에서 GPT 5.5와 GPT 5.6 Terra를 빼 cris 10, mantle-us-east-1 5였고(사이클당 150행, ADR-038), v2.44.0에서 GPT 6.2 Astra와 GPT 6.2 Sol(각 3채널)을 목록 끝에 더해 cris 14, mantle-us-east-1 7이었다(로그 `GPT bench lanes: cris=14 mantle-us-east-1=7`, 사이클당 210행, 사용자 요청 2026-11-17, ADR-039)
  │                              v2.45.0에서 GPT 5.6 Terra(Global, us-east-1)를 목록 끝에 되살려 cris 15, mantle-us-east-1 8이다(로그 `GPT bench lanes: cris=15 mantle-us-east-1=8`, 사이클당 230행, 사용자 요청 2026-11-25, ADR-040)
  ├── FeaturesVerify Fargate Task → 일 1회(cron 17:30 UTC = 02:30 KST 고정, v2.29.0) Claude API Features 39행(= 문서 피처 33 + 코어 4 + Models API 1 + strict_tool_use 분할 1) × 5 surface × 대표 7모델 = 1365셀 실행-증거 스윕 (v2.23.0; Opus 5.5 편입 v2.28.0, Sonnet 5.5 편입 v2.32.0, Haiku 5.5 편입 v2.33.0, Fable 5.2 편입 v2.41.0, Fable 5 제외 v2.42.0)
  ├── ExplorerVerify Fargate Task → 일 1회(cron 18:00 UTC = 03:00 KST 고정, v2.40.0) 모델 탐색 코드 예제 89건(활성 53채널, v2.46.0 — v2.45.0은 83건, 51채널, v2.44.0은 77건, 45채널, v2.43.0은 71건, 39채널, v2.42.0은 85건, 49채널, v2.41.0은 92건, 52채널)을 예제마다 자식 Python(-I, 허용 목록 env)에서 실행 — explorer_runs/explorer_results, 동시 4(수동 트리거는 백엔드 태스크 안이라 2), 호출당 90초, 실패 1회 재시도 (ADR-035)
  └── PricingSync Fargate Task → 12시간 주기(rate(12 hours)) 공식 단가 동기화 — Bedrock agreement offer rate card + AWS Price List + Anthropic pricing.md + OpenAI pricing.md(v2.31.0) → price_history, 활성 53채널 + OpenAI 공식 가격 10채널(`openai-list:<family_key>`, 표시 전용, v2.46.0 — 로그 `63 active channels`, v2.45.0은 61, v2.44.0은 52, v2.43.0은 44, v2.42.0은 58, v2.41.0은 61)의 입력, 출력, 캐시, 긴 컨텍스트 단가 (어느 필드든 50% 초과 변경은 관리자 승인 대기, 빈 필드 첫 관측은 현재 행 채움 `enriched`, v2.30.0, ADR-030; 런마다 화면 값 스냅샷 `summary.snapshot` → `/api/pricing` `changes`, v2.40.0, ADR-035)

Backend ↔ Bedrock (Seoul region inference profiles us.*, global.* + 서울 in-region 온디맨드 FM bedrock:ap-northeast-2:* (v2.32.0)) + Anthropic CP on AWS + OpenAI (Bedrock Mantle + 1P direct api.openai.com)
                                  (aws-external-anthropic.us-east-2.api.aws, workspace-id header)
```

`/api/auto-probe/status`는 in-process state가 아닌 **DB의 최근 `ProbeRun(is_auto=1)` row를 source of truth**로 사용 (Fargate task 분리 이후 일관성 확보).

---

## Directory Structure / 디렉토리 구조

```text
model-monitoring/
├── backend/
│   ├── main.py              # FastAPI entrypoint + lifespan (DB migration: SET LOCAL statement_timeout/lock_timeout + pg_advisory_xact_lock + _STARTUP_COLUMNS catalog check, v2.32.2)
│   ├── auto_prober.py       # run_cycle() — EventBridge가 호출하는 1회성 함수 (NOT daemon); 멈춘 모델은 오류 행 + run completed (v2.28.2); _plan_cycle = CP 주기 노브(기본 매 사이클, 600이면 두 사이클에 한 번 + 자체 회전 — v2.29.0, 기본값 v2.29.1)
│   ├── probe_cadence.py     # 채널별 수집 주기 — ANTHROPIC_CP_PROBE_INTERVAL_S(기본 300 = 매 사이클, v2.29.1), interval_for(), channel_intervals() (v2.29.0)
│   ├── latest_results.py    # /latest와 챗봇 공용, 모델별 최신 자동 행 (모델 주기 기준 bounded 범위, v2.29.0)
│   ├── auto_prober_runner.py # CLI entry: `python -m auto_prober_runner --once`
│   ├── insights_runner.py   # CLI entry: `python -m insights_runner --window 6h` (Insights Fargate task)
│   ├── stream_watchdog.py   # 스트림 wall-clock watchdog — prober·gptbench 공용 (v2.28.2)
│   ├── label_repair.py      # 기동 시 저장 행 model_name을 카탈로그 라벨로 정정 (v2.22.1)
│   ├── visibility.py        # 조회 노출 필터 — HIDDEN_MODEL_PATTERNS (기본 `(1P)` v2.19.1 + v2.39.0에 모니터링에서 뺀 `Claude Opus 4.7`, `Claude Opus 4.6`, `Claude Sonnet 4.6`, `Claude Haiku 4.5`, `GPT 5.4` + v2.42.0에 뺀 `Claude Fable 5 (`(괄호까지 — 부분일치라 5.1, 5.2 라벨을 피한다) + v2.43.0에 뺀 `Claude Opus 4.8`, `GPT 5.5`(그때 함께 넣은 `GPT 5.6`은 v2.45.0에 그 계열을 되살리며 뺐다) — 모든 조회 라우터, 벤치(`/api/gptbench/*`)와 패리티(`/api/parity/latest`) 포함)
│   ├── streamed_read.py     # yield_per 조회 전체 시간 상한 stream_rows / stream_rows_or_503 — reliability, efficiency, cost trend, results stats, insights (v2.32.1)
│   ├── window_spec.py       # 공개 조회 ?window= 파서 parse_window(max_window) — 상한 초과, 0 이하, 읽을 수 없는 창, datetime 범위 초과는 422, 단위 없는 값은 24h (analysis와 cost 30d, reliability와 efficiency 7d, v2.32.1)
│   ├── tests/               # pytest (python3.12)
│   ├── prober.py            # Probe logic (Bedrock + Anthropic CP + OpenAI Mantle/Global/US/1P), AVAILABLE_MODELS (53개 활성 — v2.46.0, v2.45.0은 51개, v2.44.0은 45개, 1P 휴면 스펙은 v2.43.0부터 없음, Bedrock in-region 키 bedrock:<region>:<fm-id> v2.32.0, OpenAI Mantle 인리전은 us-east-1만 v2.38.0, Claude Opus 4.7, 4.6, Sonnet 4.6, Haiku 4.5와 GPT 5.4 제외 v2.39.0, Claude Fable 5.2 Global, US, CP v2.41.0, Claude Fable 5 Global, US, CP 제외 v2.42.0, Claude Opus 4.8 Global, US, CP와 GPT 5.6 Sol, Terra, Luna, GPT 5.5 제외 v2.43.0, GPT 6.2 Astra와 GPT 6.2 Sol Global, US, us-east-1 v2.44.0, GPT 5.6 Sol, Terra, Luna Global, us-east-1 복귀 v2.45.0, Amazon Ergo 1.0 Global, US v2.46.0 — 추론 우선 모델 규칙 `_output_budget`(출력 한도 하한 4096)과 `_tps`(출력 토큰 ÷ 전체 응답 시간)는 Ergo에만 적용), retry, stop_reason capture
│   ├── pricing_sources.py   # 단가 순수 데이터 — price_identity(model_id → family/채널/출처), 오퍼 FM id, Anthropic 문서 모델명, Price List usagetype 매핑(PRICELIST_USAGETYPES = Nova + Ergo — Ergo는 채널마다 usagetype이 달라 키가 `ergo-1.0:global`, `ergo-1.0:us`, v2.46.0, 캐시는 PRICELIST_CACHE_USAGETYPES), OpenAI 공식 가격 합성 채널(`openai-list:<family_key>`, channel `openai_list`, OPENAI_PRICING_URL), PROVIDER_ORDER(Anthropic → OpenAI → Amazon, v2.31.0), FAMILY_ORDER(프런트와 동일, pytest 고정), DISCLAIMER, OFFICIAL_LINKS(Markdown 머리말 공식 요금 링크 3개, `PricingPanel.tsx` `OFFICIAL_LINKS`와 같은 순서, pytest 고정 — v2.31.1에서 인용되지 않던 OFFICIAL_PAGES 대체), PRICE_NOTES(Sonnet 5.5 CP 캐시 읽기 `doc_conflict` 문서 본문과 표 불일치, v2.33.0 — GPT-5.6 Sol 프로모션 `promo`는 v2.43.0에 패밀리와 함께 지웠다가 v2.45.0에 되살렸다(OpenAI 문서 기준 2026-11-30까지, `min_until`)), CLAUDE_LONG_CONTEXT_FAMILIES와 keeps_long_context(긴 컨텍스트를 저장하는 Claude 패밀리 — Haiku 5.5, v2.33.0) (v2.30.0)
│   ├── pricing_seed.py      # 활성 53채널 + OpenAI 공식 가격 10채널(v2.46.0 — v2.45.0은 51 + 10, v2.44.0은 45 + 7, v2.43.0은 39 + 5, v2.41.0은 52 + 9) 공식 단가 seed(SEED, CP는 CP_SEED family_key 단위, OPENAI_LIST_SEED, 확장 필드는 seed_extra, 참고 자료 확인일 SEED_SOURCE_DATE 기본값과 출처별 SEED_SOURCE_DATES — 첫 동기화 전 as_of, v2.32.0 새 오퍼 2개는 2026-09-30, v2.41.0 Fable 5.2 오퍼는 2026-11-09, v2.44.0 GPT 6.2 Astra와 GPT 6.2 Sol 오퍼는 2026-11-17, v2.45.0에 되살린 GPT 5.6 오퍼 3개는 2026-11-25, v2.46.0 Ergo 1.0 Price List 출처 2개는 2026-12-02) + ensure_price_columns(v2.31.0, price_history에 빠진 캐시, 긴 컨텍스트 열만 ALTER ADD COLUMN IF NOT EXISTS) + ensure_seed(model_id 단위 멱등, 기존 seed 행의 빈 확장 열 채움(열마다 COALESCE, 동시 동기화 값은 덮어쓰지 않음), SET LOCAL statement_timeout 30초와 lock_timeout 5초 뒤 pg_advisory_xact_lock(917350003))
│   ├── pricing_parsers.py   # 출처별 순수 파서, UnitPrice(입력, 출력 + 확장 7필드) — offers rateCard(DIMENSION_RE 허용 목록, 캐시와 `_long_ctx` 차원, cache_read_tokens가 cached_input_tokens보다 우선), Price List(1K → 1M, 캐시 usagetype fail-soft), Anthropic markdown(헤더 이름, <sup> 제거, 정확 일치, 캐시 열, 같은 이름의 "(for prompts up to N tokens)" 표준 행과 "(for prompts over N tokens)" 긴 컨텍스트 행 병합 `_PROMPT_TIER_RE` — Haiku 5.5, v2.33.0), OpenAI markdown(`### Standard pricing data` 첫 표, v2.31.0). 문서 표 중복 모델 이름은 입력이나 출력이 다를 때만 버리고, 같으면 서로 다른 확장 필드만 None
│   ├── pricing_sync.py      # 12시간 동기화 — 가져오기, 관측 값 소수 6자리 정규화, 비교(classify_change — 9필드 필드별, CHANGE_THRESHOLD 0.5 경계 포함, 빈 필드 첫 관측은 새 행 없이 현재 행 채움 `enriched`), pending_review, price_sync_runs 기록, 상한 300초. 파서 예외는 종류와 상관없이 그 출처 채널만 skipped:parse_failed(v2.31.0: 문서 표는 찾는 모델 행만 하나씩 정규화해 값이 이상한 추적 모델은 자기 채널만 skipped:parse_failed, 긴 컨텍스트 필드는 `_long_context_gate`(v2.33.0, 구 `_gpt_long_only`)가 OpenAI 채널과 Claude Haiku 5.5 채널만 남김 — offer, 문서, Price List 경로 공통)
│   ├── pricing_sync_runner.py # CLI entry: `python -m pricing_sync_runner --once` (PricingSync Fargate task) — create_tables → ensure_price_columns(v2.31.0) → CP/OpenAI 등록 → ensure_seed → run_sync(pg_try_advisory_lock(917350004) — 점유 중이면 즉시 exit 1) → os._exit
│   ├── price_history.py     # 유효 단가 조회, 행 단위 비용 서브쿼리(with_row_cost — /api/cost/*, /api/efficiency/score), verification(seed_only/verified/stale)
│   ├── pricing_changes.py   # 런 대비 단가 변경 (v2.40.0, ADR-035) — build_snapshot(run_sync가 커밋 전에 저장하는 화면 값), compare_snapshots(channel, price, pending, check 항목, 표 순서), select_runs, latest_changes(/api/pricing `changes`)
│   ├── pricing_payload.py   # /api/pricing 응답 조립(표시 순서, tiers 5키 cp, openai_list, global, us, in_region, 셀 확장 필드 cache_read, cache_write, cache_write_1h, long, 각주 번호, 참고 자료 — 셀 각주나 메모가 인용한 출처만, 1..N 빈칸 없음, 운영 22개(오퍼 17, Price List 출처 3, v2.46.0 — v2.45.0은 20개, 오퍼 17, v2.44.0은 17개, 오퍼 14, v2.43.0은 15개, 오퍼 12, v2.42.0은 20개, 오퍼 17, v2.41.0은 21개, 오퍼 18, v2.39.0은 20개, 오퍼 17, v2.38.0은 25개, 오퍼 22, v2.33.0은 24개, 오퍼 21), v2.31.1, v2.32.0) + 숫자 직렬화
│   ├── pricing_export.py    # CSV(BOM + 따옴표로 감싼 면책 첫 줄, 확장 단가 7열), Markdown(제공사 제목 `PROVIDER_TITLES` — amazon은 "Amazon", v2.46.0, 머리말 공식 요금 페이지 링크 한 줄 v2.31.1, 제공사별 열 머리글, 셀 안 `<br>` 캐시와 긴 컨텍스트 줄, 고정 안내 9개 — 3번째 GPT US CRIS = In Region v2.31.1), JSON 내보내기 순수 함수
│   ├── chat_access.py       # 공개 챗봇의 서명 쿠키·사용자별 actor·Origin 검사·요청 제한 (v2.37.0)
│   ├── auth.py              # JWT + bcrypt + ADMIN_EMAIL=whchoi98@gmail.com
│   ├── models.py            # ProbeResult.stop_reason, .category 컬럼 포함
│   ├── schemas.py           # Pydantic; ProbeResultResponse.stop_reason Optional
│   ├── database.py          # pool_size=5, max_overflow=5, pool_recycle=300, pool_timeout=10
│   ├── retention.py         # RETENTION_DAYS 초과 probe_results → probe_results_hourly 집계 이관
│   ├── anomalies.py         # 최근 N시간 프로브 실패 요약 (대시보드 이상 징후 박스, v2.12.0)
│   ├── parity_runner.py     # CLI entry: `python -m parity_runner --once` (ParityRun Fargate task)
│   ├── gptbench.py          # GPT on AWS 벤치 사이클 (GPT 23채널 = Mantle 인리전 us-east-1 8 + CRIS 15, × 10회 — Terra Global 포함 v2.20.1, GPT-6 Astra 3채널 v2.25.1, GPT-6 Sol/Luna 6채널 v2.28.0, GPT-6.1 Sol 3채널 v2.32.0, GPT-6.1 Terra 3채널 v2.38.0, GPT-6.2 Astra와 GPT-6.2 Sol 6채널 v2.44.0(목록 끝), TTFB/TTFT/GAP; 호출당 wall-clock watchdog + max_retries=0 v2.28.0; 호스트별 갈래 병렬 + 메인 스레드 DB 커밋 v2.32.0(cris 9, mantle 12 두 갈래), Mantle 리전별 분할 v2.32.1(cris 9, mantle-us-east-1 6, mantle-us-east-2 3, mantle-us-west-2 3), Mantle 인리전 us-east-1 일원화 v2.38.0(cris 11, mantle-us-east-1 8), GPT 5.4 제외 v2.39.0(cris 11, mantle-us-east-1 7), GPT 5.5와 5.6 Terra 제외 v2.43.0(cris 10, mantle-us-east-1 5), GPT 6.2 Astra와 GPT 6.2 Sol 편입 v2.44.0(cris 14, mantle-us-east-1 7), GPT 5.6 Terra 복귀 v2.45.0(목록 끝, cris 15, mantle-us-east-1 8))
│   ├── gptbench_runner.py   # CLI entry: `python -m gptbench_runner --once` (15분 스케줄)
│   ├── requirements.txt     # email-validator 포함 (EmailStr)
│   ├── agent/               # 챗봇 core: bedrock.py(CHAT/INSIGHTS model ID), tools.py(4 tools), memory.py(AgentCore), streaming.py
│   ├── parity/              # 패리티 런 엔진: catalog.py(6 surface×20 피처), engine.py(판정 순수 로직), probes.py(surface별 실행기+요청 스냅샷), runner.py(오케스트레이터)
│   ├── claude_features/     # Claude API Features 검증 엔진: catalog.py(39행×5 surface), transports.py(raw httpx/boto3), probes.py, engine.py(판정 순수 로직), runner.py (v2.23.0)
│   ├── features_runner.py   # CLI entry: `python -m features_runner --once` (FeaturesVerify Fargate task)
│   ├── model_explorer/      # 모델 탐색 검증 (v2.40.0, ADR-035): examples.py(코드 예제 단일 출처 — v2.39.0 TS codeExamples와 바이트 일치, 골든 tests/fixtures/explorer_examples_v2390.json), execute.py(플레이스홀더 → os.environ, 자식 `python -I`, 허용 목록 env, 90초, 1회 재시도, 비밀 값 가림), runner.py(모델 × 예제, ThreadPoolExecutor 4(수동 트리거 2, with 블록 없이 shutdown(wait=False)), 런 상한 1200초, 60런 보존), diff.py(catalog, example, measured)
│   ├── explorer_runner.py   # CLI entry: `python -m explorer_runner --once` (ExplorerVerify Fargate task) / `--smoke [--models] [--json]` (DB 없이, venv에서)
│   └── routers/
│       ├── auth.py          # /api/auth/* — login(공개), register(EmailStr 강제), approve(이메일 토큰), me(인증)
│       ├── admin.py         # /api/admin/* — reset-monitoring-data, users CRUD (admin only)
│       ├── auto_probe.py    # /api/auto-probe/* — status(DB-sourced), latest, trend, categories, trigger, anomalies(12h 실패 요약)
│       ├── probes.py        # /api/probes/run — SSE streaming probe (auth)
│       ├── results.py       # /api/results/* — stored results query + stats
│       ├── models.py        # /api/models — AVAILABLE_MODELS list
│       ├── prompts.py       # /api/prompts/* — prompt set CRUD + Bedrock OptimizePrompt (auth)
│       ├── chat.py          # /api/chat/stream — Haiku 5.5 + 4 tools + dynamic followups (public)
│       ├── insights.py      # /api/insights/* — list/latest/stream-regenerate
│       ├── cost.py          # /api/cost/* — summary, channel-compare, trend (행 단위 시점 단가, v2.30.0; Amazon 모델 채널은 "Bedrock Amazon" — v2.45.x까지 "Bedrock Nova", v2.46.0)
│       ├── pricing.py       # /api/pricing(60초 캐시, `changes` v2.40.0), /api/pricing/export(csv|md|json, `changes` 제외) 공개 + admin_router /api/admin/pricing/pending, approve, reject (v2.30.0)
│       ├── explorer.py      # /api/explorer/latest(예제 KO/EN + 최근 완료 런 결과 + 변경 + DB 기준 running, s-maxage=60), /api/explorer/trigger(JWT) (v2.40.0)
│       ├── reliability.py   # /api/reliability/multi-channel — family/channel grouped
│       ├── efficiency.py    # /api/efficiency/score — 0-100 weighted score per category
│       ├── analysis.py      # /api/analysis/* — stop-reasons, output-length (v2.1.0)
│       ├── compare.py       # /api/compare/run — Comparison Lab: 1 prompt → N models 병렬, SSE (auth)
│       ├── parity.py        # /api/parity/* — catalog, latest(+직전 런 diff), evidence, trigger(auth)
│       ├── gptbench.py      # /api/gptbench/* — latest(스코어 카드), trend(사이클 시계열) (v2.18.0)
│       └── features.py      # /api/features/* — catalog, latest(+diff+drift), evidence, trigger(auth) (v2.23.0)
├── frontend/
│   ├── src/
│   │   ├── app/             # App Router pages (force-dynamic)
│   │   │   ├── page.tsx           # Dashboard (status + 53 cards + trend + workload filter)
│   │   │   ├── models/page.tsx    # Model Explorer (v2.9.0)
│   │   │   ├── parity/page.tsx    # Parity Run 매트릭스 (v2.11.0)
│   │   │   ├── gpt-on-aws/page.tsx # GPT on AWS 벤치 (v2.18.0)
│   │   │   ├── claude-features/page.tsx # Claude API Features 매트릭스 (v2.23.0)
│   │   │   ├── chat/page.tsx      # 챗봇 팝업 창 (ChatPanel variant="popup")
│   │   │   ├── prompts/page.tsx   # login-gate + PromptsPanel
│   │   │   ├── cost/page.tsx
│   │   │   ├── pricing/page.tsx   # 비용 단가 (v2.30.0)
│   │   │   ├── reliability/page.tsx
│   │   │   ├── efficiency/page.tsx
│   │   │   └── analysis/page.tsx  # v2.1.0
│   │   ├── components/
│   │   │   ├── AppShell.tsx             # 페이지 공용 셸 — AppHeader + FloatingChat
│   │   │   ├── Providers.tsx            # LanguageProvider + AuthProvider (layout.tsx)
│   │   │   ├── AppHeader.tsx            # 공용 헤더 — 데스크톱 내비 + 모바일 햄버거, `AppShell.tsx`가 렌더링 (v2.16.0)
│   │   │   ├── DataState.tsx / Dialog.tsx / RefreshControls.tsx / ThemeToggle.tsx  # 공용 로딩·오류·빈 상태, 모달, 새로고침, 테마 토글
│   │   │   ├── MonitoringOverview.tsx   # 대시보드 건강 요약 + HealthBadge (lib/monitoring.ts)
│   │   │   ├── ProbeConfigPanel.tsx / StreamingView.tsx / ComparisonView.tsx  # 수동 프로브 뷰 (`/?view=manual`)
│   │   │   ├── ComparePanel.tsx         # Comparison Lab (/api/compare/run) — 현재 어느 페이지에도 마운트되지 않음
│   │   │   ├── GptOnAwsPanel.tsx        # GPT on AWS 스코어 카드 + 시계열 (v2.18.0; GPT 6.x 세대 일곱 열 — 6.2 Astra, 6.2 Sol, 6.1 Sol, 6.1 Terra, Astra, Sol, Luna, lg 3열, 1480px부터 4열(4 + 3 두 줄) v2.44.0 — v2.38.0~v2.43.x는 다섯 열, lg 3열 두 줄, 1800px부터 5열; 선 패턴 8종(6.2 Astra 실선, 6.2 Sol 점선 `"2 4"`, 5.6 Terra 파선 `"7 4"`, v2.43.0은 5종), GPT 5.4 제외 v2.39.0; v2.43.0에 GPT 5.x 세대 묶음(5.6 Terra, 5.5)을 지웠고 v2.45.0에 5.6 Terra 한 열로 되살려 세대 묶음은 GPT 6.x와 GPT 5.x 둘)
│   │   │   ├── RumProvider.tsx          # RUM 수집 — 자체 호스팅 rum-sdk 로드, NEXT_PUBLIC_RUM_* 미설정 시 비활성 (v2.16.5)
│   │   │   ├── AutoDashboard.tsx        # workload category filter + multi-select model
│   │   │   ├── ModelStatusGrid.tsx      # family-grouped 53 cards (Bedrock prefix) + 지표 값 등급 색(양호 파랑/경고 호박 ▲/위험 장미 ◆, data-grade, 범례 + 접이식 기준표 — lib/metricGrade.ts, ADR-029, v2.28.0)
│   │   │   ├── TrendChart.tsx           # MODEL_COLORS 라벨 (19 Bedrock — Global 8(Claude 7 + Ergo 1) + US 9(Claude 7 + Nova 1 + Ergo 1) + 서울 in-region 2 — + 7 Anthropic CP + 27 OpenAI Mantle us-east-1/Global/US 활성 — v2.46.0; Amazon Ergo 1.0 노랑 계열(Global 카키 `#c0c080` 실선, US 노랑 `#f8f000` 파선, 같은 패턴 최근접 ΔE 17.2, 17.3) v2.46.0; v2.39.0에 Claude Opus 4.7, 4.6, Sonnet 4.6, Haiku 4.5와 GPT 5.4 색을 지움, Haiku 5.5 따뜻한 계열 3색과 Sonnet 5.5 US 올리브 v2.33.0, GPT 6.1 Terra 보라 3색과 GPT 6 Astra (us-east-1) 세룰리안 v2.38.0, Fable 5.2 청록 3색(Global `#245860`, US `#aed3e0`, CP `#47def5`) v2.41.0, v2.42.0에 Fable 5 색 3개를 지움, v2.43.0에 Opus 4.8, GPT 5.5, GPT 5.6 Sol, Terra, Luna 색을 모든 리전과 1P까지 지움, GPT 6.2 Astra 분홍 3색(Global `#ff1fa5`, US `#f4a6c6`, us-east-1 `#6a394e`)과 GPT 6.2 Sol 주황 3색(Global `#ff5500`, US `#7d4b36`, us-east-1 `#f5c09a`) v2.44.0, 되살린 GPT 5.6은 Sol 남보라와 파랑(Global `#594077`, us-east-1 `#0038e0`), Terra 올리브와 라임(`#3c5214`, `#d0f500`), Luna 모래색과 주홍(`#dbc6bd`, `#ff3b0a`) v2.45.0 — v2.42.x의 초록 계열은 GPT 6 계열과 같은 패턴에서 ΔE 4~5라 쓰지 않는다, 남은 패밀리의 수집을 멈춘 Mantle us-east-2/us-west-2 라벨은 지난 데이터용으로 색 유지)
│   │   │   ├── CostDashboardPanel.tsx   # 방법론 문단이 /pricing으로 연결 (v2.30.0)
│   │   │   ├── PricingPanel.tsx         # 비용 단가 표(제공사 섹션 Anthropic → OpenAI → Amazon, PROVIDER_COLUMNS 4열 — OpenAI 첫 열 OpenAI 공식 가격, Amazon 첫 열 빈칸(섹션 제목 "Amazon", v2.46.0), 모르는 제공사는 columnsFor 기본 열, 셀 둘째 줄 캐시, GPT와 Claude Haiku 5.5 셋째 줄 긴 컨텍스트, 각주 → #ref-n, 검토 배지 프로모션과 문서 불일치 v2.33.0) + 면책 상자 + 마지막 공식 단가 동기화 + 이전 동기화 대비 변경 배너(항목 → 셀 스크롤과 1.5초 강조, 셀 "이전 대비 변경" 배지, v2.40.0) + 다운로드 3종 + 참고 자료 (v2.30.0, 열과 캐시 v2.31.0)
│   │   │   ├── ReliabilityPanel.tsx
│   │   │   ├── EfficiencyPanel.tsx
│   │   │   ├── AnalysisPanel.tsx        # v2.1.0
│   │   │   ├── InsightsPanel.tsx        # SSE stream-regenerate
│   │   │   ├── PromptsPanel.tsx         # OptimizePrompt (대상 Bedrock 17개 — v2.46.0에 Ergo 1.0 Global, US를 더했다, v2.43.0~v2.45.x는 15개 — v2.39.0에 Claude 4.x 네 패밀리 8개를 뺐고, v2.41.0에 Fable 5.2 Global, US를 더했고, v2.42.0에 Fable 5 Global, US를, v2.43.0에 Opus 4.8 Global, US를 뺐다)
│   │   │   ├── ModelExplorer.tsx        # 모델 카드 + API 탭(Converse/InvokeModel/Messages/Responses) 코드 예제 (v2.9.x) — v2.40.0부터 예제와 검증 결과는 /api/explorer/latest: 머리글 최근 검증 런, 검증 배지, 변경 표지와 배너(항목 → 해당 API 탭 모달), 검증 실패만 필터, 모달 검증 상자
│   │   │   ├── ParityPanel.tsx          # 패리티 매트릭스 + 증거 모달 + 수동 트리거 (v2.11.0)
│   │   │   ├── EvidenceSection.tsx      # 증거 모달(/parity, /claude-features)의 접이식 JSON 영역 — 모듈 최상위 컴포넌트(렌더 함수 안에서 만들면 카운트다운 재렌더마다 재마운트돼 다시 접히고 포커스를 잃는다, v2.44.2)
│   │   │   ├── ClaudeFeaturesPanel.tsx  # Claude API Features 5열(CP/Mantle/Bedrock 3서브열) 매트릭스 + 헬스 카드(docHealth, 클릭 → Key Findings 드로어) + 모델 칩 + 드리프트/변경(kind) 배너 + 증거 모달 + 수동 트리거 (v2.24.0)
│   │   │   └── chat/                    # FloatingChat + ChatModal/Panel/Input
│   │   ├── hooks/                       # useAsyncResource, useAutoRefresh, useProbeStream, useChatStream, usePageTitle, useUaPopupStrategy, useChatFabVisibility(v2.31.1)
│   │   └── lib/
│   │       ├── api.ts                   # 모든 fetch 함수 (auth token mgmt)
│   │       ├── http.ts / auth-context.tsx / types.ts / format.ts  # fetchJson+ApiError, AuthProvider/useAuth, 공용 타입, 시각 포맷(UTC 파싱)
│   │       ├── monitoring.ts / trendSelection.ts / pivotTrend.ts / costProjection.ts  # 카드 건강·신선도, 트렌드 선택·URL 상태, 트렌드 피벗, 비용 외삽
│   │       ├── i18n.ts + i18n-context.tsx  # KO/EN
│   │       ├── sortModels.ts            # FAMILY_ORDER(19개 — v2.46.0에 Ergo 1.0을 Nova 2.0 Lite 바로 뒤에 더했다, v2.45.0은 18개 — GPT 5.6 Sol, Terra, Luna를 끝(GPT 6 Luna 뒤)에 되살렸다, v2.44.0은 15개(GPT 6.2 Astra, GPT 6.2 Sol을 Nova 2.0 Lite 다음, GPT 6.1 Sol 앞에), v2.43.0은 13개, Claude Fable 5.2가 첫 항목 v2.41.0, Fable 5 제외 v2.42.0), groupByFamily, channelRank, EXCLUDED_FAMILIES/isExcludedModel(v2.39.0 다섯 패밀리 + v2.42.0 `Claude Fable 5 (` 포함)
│   │       ├── pricing.ts               # formatCost만 (v2.30.0부터 단가 표는 backend /api/pricing — 프런트 미러 없음)
│   │       ├── pricingTable.ts          # /pricing 순수 함수 — tierLabel, PROVIDER_COLUMNS, columnsFor, headerParts, formatUnitPrice(소수 2~6자리, 예외 없음 — NaN, ±Infinity, 1e21 이상은 그대로), formatPricePair, cacheItems, longItems, pendingDetail, tierBadges, costFromPrices (정렬과 번호 매기기 없음, v2.30.0, v2.31.0)
│   │       ├── theme.ts + chartTheme.ts # 다크/화이트 테마 (v2.8.0)
│   │       ├── modelExplorer.ts         # 채널/네이티브ID/링크 유도 (lang 파라미터로 KO/EN, v2.16.2; 코드 예제는 v2.40.0부터 백엔드)
│   │       ├── explorerVerify.ts        # 모델 탐색 검증 순수 로직 — summarizeModel, badgeLabel, 변경 라벨, hasFailure, splitError, reasonText (v2.40.0)
│   │       ├── claudeFeatures.ts        # Claude API Features 매트릭스 순수 로직 — 셀 집계·그룹 구성(modelKey, modelOrder)·surfaceSummary/surfaceFindings·labelMaps·지연시간 헬퍼 (v2.24.0)
│   │       ├── fabVisibility.ts         # 챗봇 버튼 스크롤 숨김 규칙 nextFabState, isFabVisible (v2.31.1)
│   │       ├── metricGrade.ts           # 대시보드 카드 지표 등급 단일 출처 — 카테고리별 TTFT/총 응답시간 임계치, TPS 공통(<40 경고, <15 위험), roundForDisplay, 색·표지 (v2.28.0, ADR-029)
│   │       └── version.ts               # APP_VERSION (single source of truth)
│   └── next.config.mjs / src/proxy.ts
├── cdk/                                  # lib/stacks/ 8 stacks + lib/constructs/{fargate-service,pinned-image}.ts (TypeScript)
├── scripts/readme-art/                   # README 구성도와 인포그래픽 생성기 — build.sh(AWS_ICON_BUNDLE 필요), architecture.py, glance.py, infokit.py, render.js + 스크린샷 캡처 capture.js (v2.44.1)
└── docs/
    ├── architecture.md, api-reference.md
    ├── images/architecture/ # README와 architecture.md의 구성도(architecture-{en,ko}.svg, png)와 인포그래픽(infographic-{en,ko}-{light,dark}.svg, png) — scripts/readme-art/build.sh로 생성 (v2.44.1)
    ├── decisions/ADR-*.md   # 001~041 중 012, 014, 015, 016은 결번
    └── runbooks/deploy.md, rollback.md, troubleshooting.md
```

---

## Key Commands / 주요 명령어

```bash
# Local dev
cd backend && python -m uvicorn main:app --host 0.0.0.0 --port 8000
cd frontend && npm run dev

# Test
make verify                                            # CDK lint·typecheck·test·synth + backend + frontend (e2e 제외 — `make test-ui`)
cd backend && python3.12 -m pytest tests/ -q           # 3.10+ 필요 (dev 호스트 시스템 python3는 3.9)
cd frontend && npm test && npm run typecheck && npm run test:e2e   # vitest + tsc + Playwright
cd cdk && npm test                                     # jest

# Container build/push (production) — IMMUTABLE TAG REQUIRED
REGION=ap-northeast-2; ACCT=061525506239
TAG="v$(date +%s)"   # NEVER use :latest in production task def
docker build --no-cache --pull --platform linux/arm64 -t bedrock-monitor-backend:$TAG backend/
# frontend는 RUM build args 필수 (누락 시 RUM 꺼진 이미지) — 값은 .env.example/SSM 참고
# docker build --no-cache --pull --platform linux/arm64 \
#   --build-arg NEXT_PUBLIC_RUM_ENDPOINT=... --build-arg NEXT_PUBLIC_RUM_API_KEY=... \
#   -t bedrock-monitor-frontend:$TAG frontend/
aws ecr get-login-password --region $REGION | docker login --username AWS --password-stdin $ACCT.dkr.ecr.$REGION.amazonaws.com
docker tag bedrock-monitor-backend:$TAG $ACCT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-backend-v2:$TAG
docker push $ACCT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-backend-v2:$TAG

# Deploy (digest 고정 — cdk/lib/constructs/pinned-image.ts, 2026-07-09 CDK가 :latest로 되돌린 실사고 방지.
#   -c backendImage/-c frontendImage를 빼면 AppServices·Scheduler가 legacy repo :latest로 synth돼 서비스가 옛 이미지로 돌아간다)
# cd cdk && npx cdk deploy BedrockMonitor-AppServices BedrockMonitor-Scheduler --require-approval never \
#   -c backendImage="<repo>:$TAG@sha256:<digest>" -c frontendImage="<repo>:$TAG@sha256:<digest>"
#   ⚠️ <repo>는 레지스트리 호스트 포함 전체 URI ($ACCT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-backend-v2).
#      repo 이름만 넘기면 ECS가 docker.io/library/…로 해석 → pull 실패 → 서킷 브레이커 롤백 (2026-08-01 실사고)
# (see docs/runbooks/deploy.md for full procedure including autoprober/parityrun schedules)

# Verify
curl https://d36s7ml54xwemr.cloudfront.net/api/auto-probe/status
curl https://d36s7ml54xwemr.cloudfront.net/api/auto-probe/latest

# Admin operations (need SEED_ADMIN_PASSWORD)
TOKEN=$(curl -sX POST https://d36s7ml54xwemr.cloudfront.net/api/auth/login -H 'Content-Type: application/json' -d '{"username":"admin","password":"<pw>"}' | jq -r .access_token)
curl https://d36s7ml54xwemr.cloudfront.net/api/admin/users -H "Authorization: Bearer $TOKEN"
curl -X DELETE "https://d36s7ml54xwemr.cloudfront.net/api/admin/users/<username>" -H "Authorization: Bearer $TOKEN"
curl -X POST "https://d36s7ml54xwemr.cloudfront.net/api/admin/users/<username>/approve" -H "Authorization: Bearer $TOKEN"
```

---

## Monitored Models (53 active) / 모니터링 대상 모델 (활성 53개 — v2.46.0, v2.43.0부터 휴면 1P 스펙 없음, 카탈로그 53)

| Family | Global (ap-northeast-2 cross-region) | US (us-east-1 cross-region) | Anthropic CP on AWS | Seoul In-Region (ap-northeast-2 on-demand, v2.32.0) |
|--------|--------------------------------------|------------------------------|---------------------|------------------------------------------------------|
| Claude Fable 5.2 (v2.41.0) | ✅ | ✅ | ✅ | — (서울, us-east-1 평문 id는 추론 프로파일 전용) |
| Claude Fable 5.1 (v2.22.0) | ✅ | ✅ | ✅ (CP 서빙 시 자동 등록 — 선등록) | — |
| Claude Opus 5.5 (v2.27.0) | ✅ | ✅ | ✅ | — |
| Claude Opus 5 (v2.19.0) | ✅ | ✅ | ✅ (2026-07-29 조직 복구로 자동 등록) | ✅ (v2.32.0) |
| Claude Sonnet 5.5 (v2.32.0) | ✅ | ✅ (v2.33.0 — us. 프로파일 2026-10-07 등장) | ✅ | — (서울 평문 id는 추론 프로파일 전용) |
| Claude Sonnet 5 | ✅ | ✅ | ✅ | ✅ (v2.32.0) |
| Claude Haiku 5.5 (v2.33.0) | ✅ | ✅ | ✅ | — (서울 평문 id는 추론 프로파일 전용) |
| Amazon Nova 2.0 Lite | — | ✅ | — | — |
| Amazon Ergo 1.0 (v2.46.0) | ✅ | ✅ | — | — (평문 id는 추론 프로파일 전용, bedrock-mantle us-east-1은 404) |

**v2.39.0 제외 (사용자 결정 2026-10-27, ADR-034)**: "opus 4.6, 4.7, sonnet 4.6, haiku 4.5, gpt 5.4 계열은 더이상 모니터링하지 않습니다", "화면 메뉴들에서도 제거합니다". Claude Opus 4.7(Global, US, CP), Opus 4.6(Global, US), Sonnet 4.6(Global, US, CP), Haiku 4.5(Global, US, CP)와 GPT 5.4(Mantle us-east-1, 휴면 1P 스펙) 12채널을 카탈로그(`prober.AVAILABLE_MODELS`, `_ANTHROPIC_TARGETS`, `_OPENAI_MODEL_SPECS`, `_OPENAI_1P_MODEL_SPECS`, `gptbench._BENCH_SPECS`, `pricing_sources`, `pricing_seed`)와 화면 목록(`FAMILY_ORDER`, `TrendChart` 색, `StreamingView`, `/prompts` OptimizePrompt 대상, `/gpt-on-aws` 그룹)에서 뺐다. 저장 행(probe_results, gpt_bench_results, parity_results, price_history)은 지우지 않고 `visibility.py` 기본 숨김 패턴과 프런트 `EXCLUDED_FAMILIES`가 모든 조회 화면에서 가린다(2026-05-20 Opus 4.5, Sonnet 4.5 제외는 행을 DELETE했다). `prober._REASONING_MODEL_PATTERNS`와 패리티 `_REASONING_MARKERS`의 `"opus-4-7"`은 카탈로그가 아니라 모델 동작 기록이라 남긴다.

**v2.42.0 제외 (사용자 결정 2026-11-10, ADR-037)**: "Fable 5.0 는 deprecate 시킵니다." Claude Fable 5(Global `global.anthropic.claude-fable-5`, US `us.anthropic.claude-fable-5`, CP `anthropic:claude-fable-5`) 3채널을 v2.39.0과 같은 방식으로 카탈로그(`prober.AVAILABLE_MODELS`, `_ANTHROPIC_TARGETS`의 `fable-5`, `pricing_sources`, `pricing_seed`), Claude API Features 대표 모델(`claude_features.catalog.MODELS`, `probes._ADVISOR_FOR`)과 화면 목록(`FAMILY_ORDER`, `TrendChart` 색, `StreamingView`, `/prompts` OptimizePrompt 대상)에서 뺐다. AWS는 `anthropic.claude-fable-5`를 아직 ACTIVE로 표시하므로(2026-11-09) 모니터링 결정이고, CP `/v1/models`가 아직 돌려주는 `claude-fable-5`는 타깃이 없어 등록되지 않는다. 저장 행은 지우지 않고 숨긴다 — 숨김 패턴은 괄호까지 넣은 `Claude Fable 5 (`다(부분일치라 `Claude Fable 5`만 쓰면 `Claude Fable 5.1 (…)`, `Claude Fable 5.2 (…)` 라벨까지 숨긴다, 프런트 `EXCLUDED_FAMILIES`도 같다). Fable 5.1, 5.2에 필요한 `provider_data_share` 옵트인과 `_REASONING_MODEL_PATTERNS`, 패리티 `_REASONING_MARKERS`의 `"fable-5"`(5.1, 5.2를 덮는다)는 그대로다. 모델 탐색 예제 주석 "Opus 5 and Fable 5 return a thinking block first"는 예제 텍스트를 바꾸면 `code_sha`가 바뀌므로 남긴다.

**v2.43.0 제외 (사용자 결정 2026-11-10, ADR-038)**: "fable 5.0, opus 4.8, gpt 5.5, gpt 5.6 을 deprecate 합니다."(Fable 5는 v2.42.0에 이미 뺐다.) Claude Opus 4.8(Global, US, CP), GPT 5.6 Sol, Terra, Luna(Global CRIS, Mantle us-east-1), GPT 5.5(Mantle us-east-1) 10채널을 같은 방식으로 카탈로그(`prober.AVAILABLE_MODELS`, `_ANTHROPIC_TARGETS`의 `opus-4-8`, `_OPENAI_MODEL_SPECS`, `gptbench._BENCH_SPECS`, `pricing_sources`, `pricing_seed`, OpenAI 공식 가격 `openai-list:gpt-5.6-*`, `openai-list:gpt-5.5`), CDK 모델 id env(`BEDROCK_OPENAI_GPT_55_MODEL_ID`, `BEDROCK_OPENAI_GPT_56_{SOL,TERRA,LUNA}_MODEL_ID`와 휴면 `OPENAI_1P_GPT_55_MODEL_ID`, `OPENAI_1P_GPT_56_{SOL,TERRA,LUNA}_MODEL_ID`, 두 스택), 화면 목록(`FAMILY_ORDER`, `TrendChart` 색, `StreamingView`, `/prompts`의 Opus 4.8 대상, `/gpt-on-aws`의 GPT 5.x 세대 묶음)에서 뺐다. 휴면 1P 스펙(`_OPENAI_1P_MODEL_SPECS`)은 모두 GPT 5.5, 5.6이라 비었다(1P 경로와 `ENABLE_OPENAI_1P=false`는 남는다). GPT-5.6 Sol 프로모션 메모(`PRICE_NOTES` `promo`)도 지웠다. 저장 행은 지우지 않고 `_DEFAULT_HIDDEN`의 `Claude Opus 4.8`, `GPT 5.6`, `GPT 5.5`와 프런트 `EXCLUDED_FAMILIES`의 `Opus 4.8`, `GPT 5.6`, `GPT 5.5`가 숨긴다(남은 라벨과 겹치지 않는다). AWS는 2026-11-10 서울, us-east-1 모두 다섯 FM(`anthropic.claude-opus-4-8`, `openai.gpt-5.5`, `openai.gpt-5.6-{sol,terra,luna}`)을 ACTIVE로 표시한다 — 모니터링 범위 결정이다. 활성 49 → 39, 벤치 18 → 15채널, 예제 85 → 71. `prober._REASONING_MODEL_PATTERNS`의 `"opus-4-8"`과 패리티 `_REASONING_MARKERS`의 `"gpt-5"`는 모델 동작 기록이라 남긴다. 이 가운데 GPT 5.6 Sol, Terra, Luna는 v2.45.0에 되살렸다(아래 "v2.45.0 복귀", ADR-040) — Claude Opus 4.8과 GPT 5.5는 빠진 그대로다.

**v2.44.0 추가 (사용자 요청 2026-11-17, ADR-039)**: "메뉴에 모두 추가해주세요. GPT 6.2 Astra , GPT 6.2 Sol". GPT 6.2 Astra와 GPT 6.2 Sol을 모델마다 3채널(Global CRIS, US CRIS, Mantle us-east-1)로 카탈로그(`prober._OPENAI_MODEL_SPECS` 첫 두 항목, `gptbench._BENCH_SPECS` 끝 두 항목, `pricing_sources`, `pricing_seed`, OpenAI 공식 가격 `openai-list:gpt-6.2-astra`, `openai-list:gpt-6.2-sol`), CDK 모델 id env(`BEDROCK_OPENAI_GPT_62_ASTRA_MODEL_ID`, `BEDROCK_OPENAI_GPT_62_SOL_MODEL_ID`, 두 스택), 화면 목록(`FAMILY_ORDER`, `TrendChart` 색, `StreamingView`, `/gpt-on-aws` GPT 6.x 세대 묶음)에 더했다. 활성 39 → 45(Bedrock 17 + Claude Platform on AWS 7 + OpenAI 21), 벤치 15 → 21채널, 예제 71 → 77, `FAMILY_ORDER` 13 → 15, `/pricing` 패밀리 15개, 참고 자료 17개. Claude 채널(CP 호출 수, `/claude-features`, `/prompts`)과 IAM은 변하지 않는다. `test_gpt62_catalog.py`가 고정한다.

**v2.45.0 복귀 (사용자 요청 2026-11-25, ADR-040)**: "gpt 5.6을 다시 활성화해주세요." v2.43.0에 뺀 것 중 GPT 5.6 Sol, Terra, Luna를 v2.42.x와 같은 구성으로 되살렸다 — 모델마다 2채널(Global CRIS `openai:global:global.openai.gpt-5.6-*`, Mantle `openai:us-east-1:openai.gpt-5.6-*`), 벤치는 GPT 5.6 Terra 2채널. 카탈로그(`prober._OPENAI_MODEL_SPECS` 끝 세 항목, `gptbench._BENCH_SPECS` 끝 항목, `pricing_sources`, `pricing_seed`, OpenAI 공식 가격 `openai-list:gpt-5.6-*`, GPT-5.6 Sol 프로모션 메모), CDK 모델 id env(`BEDROCK_OPENAI_GPT_56_{SOL,TERRA,LUNA}_MODEL_ID`, 두 스택), 화면 목록(`FAMILY_ORDER` 끝 세 자리, `TrendChart` 색, `StreamingView`, `/gpt-on-aws` GPT 5.x 세대 묶음)에 다시 넣고, 숨김 패턴 `GPT 5.6`을 backend `_DEFAULT_HIDDEN`과 프런트 `EXCLUDED_FAMILIES`에서 뺐다(저장 행이 다시 보인다, 1P 라벨은 `(1P)`가 계속 숨긴다). 활성 45 → 51(Bedrock 17 + Claude Platform on AWS 7 + OpenAI 27), 벤치 21 → 23채널, 예제 77 → 83, `FAMILY_ORDER` 15 → 18, `/pricing` 패밀리 18개, 참고 자료 20개. 되살리지 않은 것: GPT 5.5, Claude Opus 4.8, 휴면 1P 스펙과 `OPENAI_1P_GPT_56_*` env, US CRIS 채널(`us.openai.gpt-5.6-*` 프로파일은 us-east-1에 있지만 v2.42.x에 없던 채널). Claude 채널(CP 호출 수, `/claude-features`, `/prompts`)과 IAM은 변하지 않는다. `test_reenable_gpt56.py`가 고정한다.

**v2.46.0 추가 (사용자 요청 2026-12-02, ADR-041)**: "amazon,aws를 만들고 그 하위에 Nova 2.0 Lite, Ergo를 추가합니다. 모든 기능에 ergo를 추가합니다." Amazon Ergo 1.0을 Bedrock 2채널(Global `global.amazon.ergo-1.0`, US `us.amazon.ergo-1.0`)로 카탈로그(`prober.AVAILABLE_MODELS`, `pricing_sources`, `pricing_seed`, 패리티 `parity/catalog.py`, 모델 탐색 `model_explorer/examples.py`)와 화면 목록(`FAMILY_ORDER`, `TrendChart` 색, `StreamingView`, `/prompts` OptimizePrompt 대상)에 더했다. 사용자 결정 네 가지(2026-12-02): 묶음 이름 "Amazon", "Ergo만 한도 4096", `/gpt-on-aws`와 `/claude-features`는 제외, PR 생성까지. Amazon 모델이 둘이 돼 묶음 이름을 "Nova"에서 "Amazon"으로 바꿨다 — `/pricing` 섹션과 내보내기 제목 "Amazon", 비용 채널 "Bedrock Amazon"(`routers/cost._channel`, 조회할 때 model_id로 계산하므로 저장 행은 그대로), 수동 프로브 선택기 "Bedrock Amazon (Global)", "Bedrock Amazon (US)", 패리티 제공사 카드 Amazon(`ParityPanel.providerOf` — id에 `amazon.`). 신뢰성 채널은 다른 Bedrock 프로파일처럼 "Bedrock Global", "Bedrock US"다. 활성 51 → 53(Bedrock 19 + Claude Platform on AWS 7 + OpenAI 27), 예제 83 → 89, `FAMILY_ORDER` 18 → 19, `/pricing` 패밀리 19개, 참고 자료 22개, 단가 채널 63개, OptimizePrompt 대상 15 → 17. 벤치(23채널), `/claude-features`(1365셀), Claude 채널, CDK env, IAM은 변하지 않는다. `test_ergo_catalog.py`가 고정한다.

**OpenAI (Bedrock Mantle, in-region)** (v2.4.0):

Mantle 인리전은 v2.38.0부터 모든 모델이 us-east-1 하나다(사용자 결정 2026-10-27 "gpt mantle은 모두 us-east-1 으로 변경", ADR-033). 같은 날 Mantle us-east-1이 10개 모델을 모두 200으로 서빙했다(GPT 6 Astra 포함). 아래 표의 "v2.38.0 제외"는 그 결정으로 수집을 멈춘 채널(8개)이고, 저장 행은 그대로 둔다. 같은 날 GPT 5.4 계열 전체를 모니터링에서 뺐다(v2.39.0, ADR-034 — 표에서 행을 지웠다). v2.43.0(2026-11-10, ADR-038)에 GPT 5.6 Sol, Terra, Luna와 GPT 5.5도 뺐다(표에서 행을 지웠다). v2.44.0(2026-11-17, ADR-039)에 GPT 6.2 Astra와 GPT 6.2 Sol을 더했다(표 첫 두 행). v2.45.0(2026-11-25, ADR-040)에 GPT 5.6 Sol, Terra, Luna를 되살렸다(표 끝 세 행, US CRIS 채널은 없다). OpenAI 활성 채널은 27개다(Mantle us-east-1 10 + Global CRIS 10 + US CRIS 7, v2.44.0은 21개, v2.43.0은 15개).

| Family | Global CRIS (v2.20.0) | US CRIS (v2.25.0) | us-east-1 | us-east-2 | us-west-2 | 1P direct (휴면) |
|--------|-----------------------|-------------------|-----------|-----------|-----------|-----------|
| GPT 6.2 Astra (v2.44.0) | ✅ | ✅ | ✅ | — 호출하지 않음(제외) | — 호출하지 않음(제외) | — |
| GPT 6.2 Sol (v2.44.0) | ✅ | ✅ | ✅ | — 호출하지 않음(제외) | — 호출하지 않음(제외) | — |
| GPT 6.1 Sol (v2.32.0) | ✅ | ✅ | ✅ | — 미지원(404, 제외) | — 미지원(404, 제외) | — |
| GPT 6.1 Terra (v2.38.0) | ✅ | ✅ | ✅ | — 미지원(404, 제외) | — 미지원(404, 제외) | — |
| GPT 6 Astra (v2.25.0) | ✅ | ✅ | ✅ (v2.38.0 — 2026-10-27 200, 그 전에는 404로 제외) | — 미지원(제외, 2026-09-23 사용자 결정) | — v2.38.0 제외(v2.25.0~v2.37.x 수집) | — |
| GPT 6 Sol (v2.27.0) | ✅ | ✅ | ✅ | — 미지원(제외, 2026-09-23 사용자 결정) | — 미지원(제외, 2026-09-23 사용자 결정) | — |
| GPT 6 Luna (v2.27.0) | ✅ | ✅ | ✅ | — 미지원(제외, 2026-09-23 사용자 결정) | — 미지원(제외, 2026-09-23 사용자 결정) | — |
| GPT 5.6 Sol (v2.17.0, v2.45.0 복귀) | ✅ | — 호출하지 않음 | ✅ | — v2.38.0 제외 | — | — |
| GPT 5.6 Terra (v2.17.0, v2.45.0 복귀) | ✅ | — 호출하지 않음 | ✅ | — v2.38.0 제외 | — v2.38.0 제외 | — |
| GPT 5.6 Luna (v2.17.0, v2.45.0 복귀) | ✅ | — 호출하지 않음 | ✅ | — v2.38.0 제외 | — v2.38.0 제외 | — |

- **Mantle (Path 4)** model_id 키: `openai:<region>:openai.gpt-5.x`. 라벨: `OpenAI GPT 5.x (<region>)`. OpenAI-compatible `/openai/v1` + Bedrock bearer 토큰(`OPENAI_API_KEY`, `ABSK-…`). 자세히는 ADR-019. **v2.38.0부터 Mantle 인리전 채널은 모델마다 us-east-1 하나다**(`prober._OPENAI_MODEL_SPECS`, `gptbench._BENCH_SPECS`, `pricing_seed._OPENAI`의 리전 튜플, 사용자 결정 2026-10-27, ADR-033). `OPENAI_US_EAST_2_BASE_URL`, `OPENAI_US_WEST_2_BASE_URL`은 CDK가 계속 주입하므로 리전을 되살릴 때는 스펙 튜플에 리전만 더한다.
- **Global CRIS (v2.20.0, 2026-08-18 — GPT-5.6 세대는 v2.43.0에 뺐다가 v2.45.0에 되살렸다. 지금 Global CRIS 채널은 GPT 6.x 일곱 모델과 GPT 5.6 세 모델이다 — v2.44.0에 GPT 6.2 Astra, GPT 6.2 Sol 합류)**: GPT-5.6 세대(Sol/Terra/Luna) 이상만 Bedrock global cross-region inference profile 지원 (2026-08-17 AWS 발표, GPT-6 Astra는 v2.25.0, GPT-6 Sol/Luna는 v2.27.0, GPT-6.1 Sol은 v2.32.0에서 합류 — ADR-027, ADR-028, ADR-031). 키: `openai:global:global.openai.gpt-5.6-*` (pseudo-region `global`, 프로파일 id는 in-region id에 `global.` 접두사를 prober가 파생 — 별도 model-id env 없음). 라벨: `OpenAI GPT 5.6 * (Global)`. **global 프로파일은 bedrock-mantle 호스트 미지원** — `OPENAI_GLOBAL_BASE_URL=https://bedrock-runtime.ap-northeast-2.amazonaws.com/openai/v1`(Seoul bedrock-runtime OpenAI-compat, 기존 `OPENAI_API_KEY` bearer 재사용)로만 호출. **단가가 in-region보다 저렴**해 채널마다 단가 행이 따로 있다(v2.30.0부터 `price_history`의 model_id 단위 행, ADR-030 — 이전의 `-global` suffix 키는 ADR-025). gptbench(`_BENCH_SPECS`)에는 GPT-5.6 세대 중 Terra Global만 포함(v2.20.1, 5.6 Sol/Luna Global 미포함)이며 GPT-6 Astra Global은 v2.25.1, GPT-6 Sol/Luna Global은 v2.28.0, GPT-6.1 Sol Global은 v2.32.0에서 포함 — 벤치 21채널 = Mantle 인리전 12 + CRIS 9(Global 5 + US 4). v2.38.0에서 GPT-6.1 Terra Global이 합류하고 Mantle 인리전이 us-east-1 하나가 돼 벤치 19채널 = Mantle us-east-1 8 + CRIS 11(Global 6 + US 5)이다. v2.39.0에서 GPT 5.4를 빼 벤치 18채널 = Mantle us-east-1 7 + CRIS 11이다(ADR-034).
- **GPT-6 Astra (v2.25.0, 2026-09-09)**: 채널 3개. 1. Global CRIS `openai:global:global.openai.gpt-6-astra`, 라벨 `OpenAI GPT 6 Astra (Global)`, 기존 `OPENAI_GLOBAL_BASE_URL`(Seoul bedrock-runtime) 재사용. 2. **US CRIS — 유사 리전 `us`** `openai:us:us.openai.gpt-6-astra`, 라벨 `OpenAI GPT 6 Astra (US)`, env `OPENAI_US_BASE_URL=https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1`. 3. Mantle 인리전 `openai:us-west-2:openai.gpt-6-astra`, 라벨 `OpenAI GPT 6 Astra (us-west-2)`. Responses API 전용(5.4/5.5/5.6과 동일). env: `BEDROCK_OPENAI_GPT_6_ASTRA_MODEL_ID=openai.gpt-6-astra` 하나만 주입하고 Global/US 프로파일 id는 prober가 `global.`/`us.` 접두로 파생한다. **실측(2026-09-09, 운영 Bedrock 장기 키 + Responses API)**: `bedrock-mantle.us-east-1`, `bedrock-mantle.us-east-2`는 404 `not_found_error`("The model does not exist") — Bedrock 모델 액세스는 전 리전 AVAILABLE/AUTHORIZED이므로 엔티틀먼트가 아니라 Mantle 호스트 온보딩 미완이며, 404 리전을 스펙에 넣으면 프로브가 전부 오류 행이 되므로 두 리전은 제외했다 — **2026-09-23 사용자 결정으로 "현재 미지원 — 제외" 확정**(정기 재확인 대상 아님, AWS가 지원을 발표하면 스펙 튜플에 리전만 추가, ADR-027 v2.28.0 후속). 접두사 없는 평문 id(`openai.gpt-6-astra`)는 온디맨드 호출 불가(추론 프로파일 필요). **단가 (v2.27.0에서 반영 — AWS 공식 모델 카드, Standard, 입력 272K 이하)**: `gpt-6-astra`(인리전 us-west-2) $11/$55, `gpt-6-astra-us`(US CRIS) $11/$55, `gpt-6-astra-global` $10/$50 per MTok — v2.30.0부터 `pricing_seed.SEED`에 model_id 단위로 두고 12시간마다 agreement offer로 확인한다(정확 일치라 prefix fallback 없음, ADR-030). 2026-09-23 재측정에서도 Mantle us-east-1/us-east-2는 404(위 사용자 결정의 근거). gptbench `_BENCH_SPECS` 포함(v2.25.1 — Global, US CRIS, us-west-2 3채널로 벤치 9 → 12채널, v2.28.0 Sol/Luna 합류로 18채널, v2.32.0 GPT-6.1 Sol 합류로 21채널), 1P 스펙 미추가. 자세히는 ADR-027. **패리티 `_REASONING_MARKERS`에 `gpt-6` 미포함**: Responses `reasoning.effort`/chat `reasoning_effort`를 수락하지만 `reasoning_tokens`를 0으로 보고해(2026-09-09 라이브) `reasoning`/`reasoning_effort` 12셀은 skipped 유지 — 판단 근거는 ADR-027. **v2.38.0(2026-10-27)**: Mantle us-east-1이 Astra를 200으로 서빙하고 같은 날 사용자 결정으로 Mantle 인리전을 us-east-1로 모아 인리전 채널은 `openai:us-east-1:openai.gpt-6-astra`(라벨 `OpenAI GPT 6 Astra (us-east-1)`)다. us-west-2 채널은 수집을 멈췄고 저장 행과 `price_history` 행은 그대로 둔다(단가 $11/$55 같음). 벤치도 us-west-2 대신 us-east-1로 잰다(ADR-033).
- **GPT-6 Sol / GPT-6 Luna (v2.27.0, 2026-09-23)**: 2026-09-22 출시(출시 당시 AWS 모델 카드 미게재 — 2026-09-26 게시 확인, 값은 오퍼와 일치). 모델마다 채널 3개: Global CRIS `openai:global:global.openai.gpt-6-{sol,luna}`(라벨 `OpenAI GPT 6 {Sol,Luna} (Global)`), US CRIS `openai:us:us.openai.gpt-6-{sol,luna}`(`(US)`), Mantle 인리전 `openai:us-east-1:openai.gpt-6-{sol,luna}`(`(us-east-1)`). env: `BEDROCK_OPENAI_GPT_6_{SOL,LUNA}_MODEL_ID` 하나씩, Global/US 프로파일 id는 prober가 파생. **실측(2026-09-23)**: Mantle us-east-2/us-west-2는 404 `not_found_error`("The model 'openai.gpt-6-sol' does not exist")라 제외 — Astra(Mantle us-west-2 단독)와 정반대. **2026-09-23 사용자 결정(v2.28.1): "현재 미지원 — 제외"**, 정기 재확인 대상 아님(AWS가 지원을 발표하면 스펙 튜플에 리전만 추가). Mantle us-east-1 첫 호출은 401 "Your subscription to the model is being set up"(Marketplace 구독 개시) → 수 분 뒤 200. 서울 기준 단건: Sol Global TTFB 559/TTFT 856ms, US 927/2059ms · Luna Global 591/857ms, US 919/1064ms. **단가 (v2.28.0에서 반영 — 출처: Bedrock `ListFoundationModelAgreementOffers` rate card, v2.30.0부터 PricingSync가 12시간마다 같은 API로 확인)**: `gpt-6-sol`(인리전 us-east-1)·`gpt-6-sol-us` $2.20/$11, `gpt-6-sol-global` $2/$10, `gpt-6-luna`·`gpt-6-luna-us` $0.11/$0.55, `gpt-6-luna-global` $0.10/$0.50 per MTok. offer: Sol `offer-pycji3sz5gpcc`, Luna `offer-gmo53nkzc5or6` — `*_standard` = In-Region + Geo CRIS, `*_global_standard` = Global CRIS. 같은 API의 Astra offer(`offer-7epta7rbw5aws`)가 Astra 공식 카드와 정확히 일치함을 교차 검증했고, 값은 OpenAI 정가 + In-Region/Geo 10%와도 같다. 모델 카드 게시 후 재대조 완료(2026-09-26, 일치 — ADR-028 후속). **패리티 `_REASONING_MARKERS`에 `gpt-6` 미포함**: 패리티 프로브(effort low, "17 x 23은?")에서 `reasoning_tokens=0`(effort high에서만 13/18) → 넣으면 미지원 오판. gptbench `_BENCH_SPECS`에는 v2.28.0에서 6채널 모두 편입(당시 목록 끝, v2.32.0부터는 GPT-6.1 Sol이 끝 — 데드라인 컷이 신규 채널에 먼저 떨어짐, 벤치 요청 형태 라이브 200, Sol `reasoning_tokens` 0, Luna 34~47), 1P 스펙 미추가. 자세히는 ADR-028(+ v2.28.0 후속).
- **GPT-6.1 Sol (v2.32.0, 2026-09-30)**: 채널 3개. 1. Global CRIS `openai:global:global.openai.gpt-6.1-sol`, 라벨 `OpenAI GPT 6.1 Sol (Global)`. 2. US CRIS `openai:us:us.openai.gpt-6.1-sol`, 라벨 `OpenAI GPT 6.1 Sol (US)`(유사 리전 `us`, 기존 `OPENAI_US_BASE_URL` 재사용). 3. Mantle 인리전 `openai:us-east-1:openai.gpt-6.1-sol`, 라벨 `OpenAI GPT 6.1 Sol (us-east-1)`. `prober._OPENAI_MODEL_SPECS`의 **첫 항목**이었다(v2.43.x까지 — v2.44.0부터 GPT 6.2 Astra, GPT 6.2 Sol이 앞에 와 셋째 항목이다). env는 `BEDROCK_OPENAI_GPT_61_SOL_MODEL_ID=openai.gpt-6.1-sol` 하나이고 Global/US 프로파일 id는 prober가 `global.`/`us.` 접두로 파생한다. 미주입이면 prober와 gptbench가 3채널을 조용히 건너뛰므로 AppServices와 Scheduler 양쪽 스택을 배포한다. **실측(2026-09-30)**: Global 200(TTFB 592ms), US 200(TTFB 950ms), Mantle us-east-1은 첫 호출 401 "subscription is being set up"(Marketplace 구독 개시 과도 상태) 뒤 200(TTFB 930ms, TTFT 1384ms), Mantle us-east-2와 us-west-2는 404라 제외한다. `reasoning_tokens`가 0이라 패리티 `_REASONING_MARKERS`에 넣지 않는다(`gpt-6` 미포함 규칙 그대로). **단가**: in-region(us-east-1)과 US CRIS $2.20/$11, Global $2/$10 per MTok(offer `offer-wbhj4kycntgkk`, `*_standard`와 `*_global_standard`). 이 offer의 긴 컨텍스트 출력(2.2 / 2)은 짧은 컨텍스트 출력보다 낮은 출처 이상값이라 `pricing_sync._plausible_long`이 그 관측의 long_* 4필드를 버리고 WARNING 로그만 남긴다(run errors에 넣지 않는다). 그래서 `/pricing`의 GPT 6.1 Sol Bedrock 셀에는 긴 컨텍스트 줄이 없고, OpenAI 공식 가격 `openai-list:gpt-6.1-sol`은 문서 값 $2/$10, 긴 컨텍스트 $4/$15다. gptbench `_BENCH_SPECS`의 마지막 항목이었다(v2.32.0~v2.37.x, 6.1 Sol이 있는 cris 갈래와 mantle-us-east-1 갈래 각각의 끝이라 데드라인 컷이 신규 채널부터 떨어진다. 벤치 요청 형태 라이브 200, 두 번째 호출 `cached_tokens` 55837 — v2.38.0부터는 GPT-6.1 Terra가 끝). 1P 스펙은 추가하지 않는다. 자세히는 ADR-031.
- **GPT-6.1 Terra (v2.38.0, 2026-10-27)**: 채널 3개. 1. Global CRIS `openai:global:global.openai.gpt-6.1-terra`, 라벨 `OpenAI GPT 6.1 Terra (Global)`. 2. US CRIS `openai:us:us.openai.gpt-6.1-terra`, 라벨 `OpenAI GPT 6.1 Terra (US)`. 3. Mantle 인리전 `openai:us-east-1:openai.gpt-6.1-terra`, 라벨 `OpenAI GPT 6.1 Terra (us-east-1)`. `prober._OPENAI_MODEL_SPECS`에서 6.1 Sol 바로 뒤이고(v2.43.x까지 둘째 항목, v2.44.0부터 넷째) `FAMILY_ORDER`도 `"GPT 6.1 Sol"` 바로 뒤다(23개, 프런트와 백엔드 바이트 동일). env는 `BEDROCK_OPENAI_GPT_61_TERRA_MODEL_ID=openai.gpt-6.1-terra` 하나이고(AppServices `backendEnv`와 Scheduler `buildTaskDef`, jest 고정) Global/US 프로파일 id는 prober가 파생한다. 미주입이면 prober와 gptbench가 3채널을 조용히 건너뛰므로 양쪽 스택을 배포한다. **실측(2026-10-27)**: Global 200(TTFB 597ms, TTFT 965ms), US 200(TTFB 937ms, TTFT 1351ms), Mantle us-east-1은 첫 호출 401 "subscription is being set up" 뒤 약 2분 만에 200(TTFB 938ms, TTFT 1373ms), Mantle us-east-2와 us-west-2는 404 `not_found_error`. 패리티 reasoning 프로브 형태(effort low, "17 x 23은?")에서 Responses와 Chat Completions 모두 `reasoning_tokens` 0(각 3회)이라 `_REASONING_MARKERS`에 넣지 않는다(effort 기본값에서는 12~21을 보고한다). **단가**: offer `offer-34pzbdgg26ley`(확인일 2026-10-27, `pricing_seed.SEED_SOURCE_DATES`) — in-region(us-east-1)과 US CRIS $1.10/$5.50, Global $1/$5 per MTok, 캐시 읽기 0.055/0.05, 30분 캐시 쓰기 1.375/1.25, 긴 컨텍스트 2.2/8.25(캐시 0.11, 쓰기 2.75)와 Global 2/7.5(0.1, 2.5). 6.1 Sol 오퍼와 달리 긴 컨텍스트 출력이 짧은 컨텍스트 출력보다 높아 `_plausible_long`이 버리지 않고 `/pricing` 셀에 긴 컨텍스트 줄이 나온다. OpenAI 공식 가격 `openai-list:gpt-6.1-terra`는 $1/$5, 캐시 읽기 0.05, 쓰기 1.25, 긴 컨텍스트 $2/$7.50(캐시 0.1, 쓰기 2.5). gptbench `_BENCH_SPECS`의 마지막 항목이었다(v2.38.0~v2.43.x, cris 갈래와 mantle-us-east-1 갈래 각각의 끝, 벤치 요청 형태 세 채널 200, 사용자 결정 2026-10-27, 추가 비용 하루 약 $10 — 대부분 캐시 읽기 — v2.44.0부터는 GPT 6.2 Sol이 끝). 추세 차트 색은 보라 계열(Global `#d633ff`, US `#5f4266`, us-east-1 `#9b3eb2`), 벤치 선 패턴은 `"16 4 4 4 4 4"`. 1P 스펙은 추가하지 않는다. 자세히는 ADR-033.
- **GPT-6.2 Astra / GPT-6.2 Sol (v2.44.0, 2026-11-17)**: 사용자 요청 "astra 6.2, sol 6.2 확인", "현재 모니터링 중인 리전에서 확인" 뒤 "메뉴에 모두 추가해주세요". 모델마다 채널 3개: Global CRIS `openai:global:global.openai.gpt-6.2-{astra,sol}`(라벨 `OpenAI GPT 6.2 {Astra,Sol} (Global)`), US CRIS `openai:us:us.openai.gpt-6.2-{astra,sol}`(`(US)`), Mantle 인리전 `openai:us-east-1:openai.gpt-6.2-{astra,sol}`(`(us-east-1)`). `prober._OPENAI_MODEL_SPECS`의 첫 두 항목(6.2 Astra, 6.2 Sol 순)이고 `FAMILY_ORDER`는 `"Nova 2.0 Lite"` 다음, `"GPT 6.1 Sol"` 앞이다(15개, 프런트와 백엔드 바이트 동일). `"gpt-6.2-astra"`는 `"gpt-6-astra"`를, `"GPT 6.2 Astra"`는 `"GPT 6 Astra"`를 포함하지 않아 substring 규칙이 겹치지 않는다(Sol도 같다). env는 `BEDROCK_OPENAI_GPT_62_ASTRA_MODEL_ID=openai.gpt-6.2-astra`, `BEDROCK_OPENAI_GPT_62_SOL_MODEL_ID=openai.gpt-6.2-sol` 두 개이고(AppServices `backendEnv`와 Scheduler `buildTaskDef`, jest 고정) Global/US 프로파일 id는 prober가 파생한다. 미주입이면 prober와 gptbench가 그 모델 3채널을 조용히 건너뛰므로 양쪽 스택을 배포한다. **실측(2026-11-17, 호스트 IAM 자격의 단기 Bedrock 토큰, Responses 스트리밍 — 운영 장기 키로는 호출하지 않았다)**: 여섯 채널 모두 첫 호출부터 200(401 "subscription is being set up" 과도 상태 없음). 배포 뒤 운영 장기 키의 첫 회차(2026-11-18 02:07 UTC, run 50026)에서는 Mantle us-east-1 두 채널이 오류였고(GPT 6.2 Sol 401 "Your subscription to the model is being set up", GPT 6.2 Astra 61초 뒤 "Request timed out") 다음 회차(run 50027)부터 여섯 채널 모두 success였다 — 단기 토큰으로 미리 확인해도 운영 키의 구독 개시 과도 상태는 따로 생긴다. 단건 TTFB/TTFT는 Astra Global 385/1082ms, US 744/1281ms, Mantle us-east-1 848/1399ms, Sol Global 420/685ms, US 373/608ms, Mantle us-east-1 303/513ms. Mantle us-east-2와 us-west-2는 호출하지 않았다(Mantle 인리전은 us-east-1만 쓴다). FM은 서울, us-east-1, us-east-2, us-west-2에서 ACTIVE이고 `INFERENCE_PROFILE` 전용이며, 프로파일은 us-east-1에 `us.`과 `global.`, 서울에 `global.`만 있다. Mantle us-east-1 `GET /v1/models` 목록(61개)에는 두 모델이 아직 없고 단건 조회는 503이라 `allowed_modes`는 조회되지 않는다. 패리티 reasoning 프로브 형태("17 x 23은?")에서 effort low 각 3회, effort high 각 1회 모두 `reasoning_tokens` 0(Responses와 Chat Completions)이라 `_REASONING_MARKERS`에 넣지 않는다(`gpt-6` 미포함 규칙 그대로), `_NO_FORCED_TOOL_CHOICE_MARKERS`도 그대로다. **단가(USD/MTok, Standard, 확인일 2026-11-17 `pricing_seed.SEED_SOURCE_DATES`)**: GPT 6.2 Astra offer `offer-i5wczxyjg7weu` — in-region(us-east-1)과 US CRIS $8.80/$44, Global $8/$40, 캐시 읽기 0.44/0.4, 30분 캐시 쓰기 11/10, 긴 컨텍스트 17.6/66(캐시 0.88, 쓰기 22)과 Global 16/60(0.8, 20). GPT 6.2 Sol offer `offer-7vsvjk6xmsl7c` — in-region과 US CRIS $2.20/$11, Global $2/$10, 캐시 읽기 0.11/0.1, 30분 캐시 쓰기 2.75/2.5, 긴 컨텍스트 4.4/16.5(0.22, 5.5)와 Global 4/15(0.2, 5). 두 오퍼 모두 긴 컨텍스트 출력이 짧은 컨텍스트 출력보다 높아 `_plausible_long`이 버리지 않고 `/pricing` 셀에 긴 컨텍스트 줄이 나온다. Astra 오퍼의 `_ultrafast` 차원 16개는 파서가 읽지 않는다(`_standard`만 읽는다). OpenAI 공식 가격 `openai-list:gpt-6.2-astra`는 $8/$40, 캐시 읽기 0.4, 쓰기 10, 긴 컨텍스트 $16/$60(0.8, 20), `openai-list:gpt-6.2-sol`은 $2/$10, 0.1, 2.5, 긴 컨텍스트 $4/$15(0.2, 5). gptbench `_BENCH_SPECS`의 마지막 두 항목이다(6.2 Astra, 6.2 Sol 순 — cris 갈래와 mantle-us-east-1 갈래 각각의 끝, 벤치 요청 형태 여섯 채널 200, 둘째 호출 `cached_tokens` 55839, 추가 비용은 캐시 읽기 단가 기준 추정 하루 약 $100 — 6.2 Astra 약 $79, 6.2 Sol 약 $20). 추세 차트 색은 6.2 Astra 분홍 계열(Global `#ff1fa5`, US `#f4a6c6`, us-east-1 `#6a394e`), 6.2 Sol 주황 계열(Global `#ff5500`, US `#7d4b36`, us-east-1 `#f5c09a`), 벤치 선 패턴은 6.2 Astra 실선, 6.2 Sol 점선 `"2 4"`. `/gpt-on-aws`의 GPT 6.x 세대 묶음은 일곱 열이고 1480px부터 4열(4 + 3)이다. 1P 스펙은 추가하지 않는다. 자세히는 ADR-039.
- **1P direct (Path 5, v2.6.0 — v2.19.1부터 휴면/비노출, v2.43.0부터 스펙 없음)** v2.43.0(ADR-038)에 남은 1P 스펙(GPT 5.5, 5.6 Sol, Terra, Luna)이 패밀리와 함께 빠져 `_OPENAI_1P_MODEL_SPECS`는 빈 목록이고 CDK의 `OPENAI_1P_GPT_5*_MODEL_ID` env도 없다 — 재노출하려면 아래 조건에 더해 새 모델의 1P 스펙과 env부터 만든다. model_id 키: `openai:1p:gpt-5.x`. 라벨: `OpenAI GPT 5.x (1P)`. `https://api.openai.com/v1` 직접 호출 + **OpenAI platform 키**(`OPENAI_1P_API_KEY`, `sk-proj-…` — Mantle bearer와 호환 불가). native id(`gpt-5.x`, 접두사 없음). 리전 개념 없음(글로벌 라우팅). env: `OPENAI_1P_API_KEY`(SSM `/bedrock-monitor/openai-1p-api-key`), 모델 id env(`OPENAI_1P_GPT_54_MODEL_ID`는 v2.39.0에, `OPENAI_1P_GPT_55_MODEL_ID`, `OPENAI_1P_GPT_56_*`은 v2.43.0에 스펙과 함께 뺐다), `OPENAI_1P_BASE_URL`(선택). 자세히는 ADR-020. **2026-07-31 사용자 결정으로 비교에서 제외(비노출)**: 코드·DB 행은 보존, CDK `ENABLE_OPENAI_1P=false`로 env 미주입(등록 skip) + backend `visibility.py` `(1P)` 라벨 조회 필터 + frontend `EXCLUDED_FAMILIES` 하드필터. 재노출 = CDK 플래그 true + 유효 키 SSM 저장 + `HIDDEN_MODEL_PATTERNS=""` env + EXCLUDED_FAMILIES에서 제거 + **1P 단가 출처 설계 선행** (v2.30.0부터 단가는 `price_history` model_id 단위이고 `pricing_sources.price_identity`가 1P id를 분류하지 않아 1P 비용은 "-"다(`/pricing`의 OpenAI 공식 가격 열은 OpenAI 문서 값을 보여 주는 표시 전용 채널 `openai-list:<family_key>`이고 1P 프로브 채널과 무관하다, v2.31.0). 재노출하려면 `pricing_sources.py` 분류, `pricing_seed.py` 1P 정가 seed, 1P 공식 출처 동기화를 함께 추가한다 — 1P 정가는 in-region 단가와 다르다: Terra/Luna는 in-region이 10% 높고 Sol은 in-region 프로모션 단가($4.40/$22)가 1P 정가($5/$30)보다 낮다, ADR-020, ADR-030).
- **GPT-5.6 세대 (v2.17.0, 2026-07-14 — v2.43.0에 세 모델 모두 모니터링에서 뺐다가(ADR-038) v2.45.0에 Global CRIS와 Mantle us-east-1로 되살렸다(ADR-040); 휴면 1P 스펙과 env는 되살리지 않았다)**: Sol(최상위)/Terra(균형)/Luna(저비용) — Mantle native id `openai.gpt-5.6-{sol,terra,luna}`, 1P native id `gpt-5.6-{sol,terra,luna}`. **Sol은 us-west-2 미제공**. v2.38.0부터 Mantle 인리전은 세 모델 모두 us-east-1 하나다(us-east-2, us-west-2 채널은 사용자 결정 2026-10-27로 수집 중단, GPT 5.5도 같다, ADR-033 — GPT 5.4는 같은 날 계열 전체를 뺐다, v2.39.0, ADR-034). Responses API 전용(5.4/5.5와 동일). env: `BEDROCK_OPENAI_GPT_56_{SOL,TERRA,LUNA}_MODEL_ID` + `OPENAI_1P_GPT_56_{SOL,TERRA,LUNA}_MODEL_ID`. **현행 단가 (v2.20.0에서 교정 — 2026-07-30 AWS 인하 Luna -80%·Terra -20% 반영, 공식 모델 카드 Standard tier 기준)**: in-region/Geo Sol $4.40/$22(**v2.28.1 프로모션 단가 — "최소 2026-11-21까지"는 OpenAI 공식 요금 문서 기재이고 `pricing_sources.PRICE_NOTES`가 그 문서를 출처로 인용한다(v2.31.0, 이전에는 수동 메모, 동기화는 이 문장을 읽지 않으므로 문구에 "2026-09-27 기준"을 적는다), 구 $5.50/$33. 종료로 구 단가에 돌아오면 +25%/+50%라 50% 경계 포함으로 자동 적용**), Terra $2.20/$13.20, Luna $0.22/$1.32 · Global CRIS Sol $4/$20(프로모션, 구 $5/$30), Terra $2/$12, Luna $0.20/$1.20 per MTok. **v2.45.0 복귀(2026-11-25 실측, 호스트 IAM 자격의 단기 Bedrock 토큰, Responses 스트리밍)**: FM은 서울과 us-east-1에서 ACTIVE(`INFERENCE_PROFILE` 전용), 여섯 채널 모두 첫 호출부터 200(단건 TTFB/TTFT는 Sol Global 369/621ms, us-east-1 832/1106ms, Terra 391/575ms, 272/446ms, Luna 364/446ms, 274/370ms). 오퍼(Sol `offer-gnqokrqqvdbgw`, Terra `offer-3dvyrx3okd4lq`, Luna `offer-bklbyf2ewuawu`)와 OpenAI 문서 단가는 위 값 그대로이고 seed 확인일은 2026-11-25다(`pricing_seed.SEED_SOURCE_DATES`). 프로모션 문장은 2026-11-17 문서부터 "GPT-5.6 Sol's promotional pricing is available until November 30, 2026"이라 메모의 `min_until`은 2026-11-30, 문구의 확인일은 2026-11-25다. `prober._OPENAI_MODEL_SPECS`의 끝 세 항목(GPT 6 Luna 뒤, `("global", "us-east-1")`)이고 `FAMILY_ORDER`도 끝 세 자리다. 패리티 `_REASONING_MARKERS`의 `"gpt-5"`가 그대로 덮는다. gptbench에는 GPT 5.6 Terra만 Global과 us-east-1로 `_BENCH_SPECS` 끝에 돌아왔다(벤치 요청 형태 두 채널 200, 둘째 호출 `cached_tokens` 55837, 추가 비용은 캐시 읽기 단가 기준 추정 하루 약 $25). 추세 차트 색은 Sol 남보라 `#594077`과 파랑 `#0038e0`, Terra 올리브 `#3c5214`와 라임 `#d0f500`, Luna 모래색 `#dbc6bd`와 주홍 `#ff3b0a`(Global 실선, us-east-1 일점쇄선), 벤치 선 패턴은 5.6 Terra 파선 `"7 4"`다.

- **Claude Fable 5.2 (v2.41.0, 2026-11-09)**: 2026-11-09 Bedrock 등장(같은 날 사용자 요청으로 편입). Bedrock `global.anthropic.claude-fable-5-2`(Seoul Global CRIS, 라벨 `Bedrock Claude Fable 5.2 (Global)`) + `us.anthropic.claude-fable-5-2`(us-east-1, `Bedrock Claude Fable 5.2 (US)`) + CP `anthropic:claude-fable-5-2`(`Anthropic Claude Fable 5.2 (US)`, 타깃 `fable-5-2`가 `_ANTHROPIC_TARGETS` 첫 항목, `pricing_sources._CP_TARGETS`도 같은 순서 — pytest 고정). 세 키 모두 Global, US 블록과 타깃 목록에서 Fable 5.1 바로 앞이다. 서울과 us-east-1 평문 id `anthropic.claude-fable-5-2`는 `INFERENCE_PROFILE` 전용이라 in-region 채널은 없다. CP `/v1/models`가 `claude-fable-5-2`를 첫 항목으로 돌려줬지만(Models API `max_input_tokens` 1,000,000, `max_tokens` 128,000) 타깃이 생기기 전에도 `_is_point_release_of()` 가드가 Fable 5, 5.1 오등록을 막아 운영 CP 라벨은 그대로였다(설계대로 fail-closed). **라이브(2026-11-09)**: converse_stream 200(TTFT Global 약 2.1초, US 2.6초), temperature 400("deprecated", `_REASONING_MODEL_PATTERNS`의 `"fable-5"`가 substring으로 포함), forced `tool_choice`(tool, any)는 Bedrock Converse와 CP 모두 400이고 auto 200 → 패리티 `_NO_FORCED_TOOL_CHOICE_MARKERS`에 `"fable-5-2"`(`"fable-5"`는 넣지 않는다 — Fable 5는 forced를 받는다), `thinking.type.enabled` 400과 adaptive + effort 200(`_REASONING_MARKERS`의 `"fable-5"`가 포함), CountTokens 미지원, Mantle us-east-1 `/anthropic` 404. Fable 5, 5.1과 같은 Covered Model이고 서울과 us-east-1의 기존 `provider_data_share` 옵트인이 덮는다. **단가(USD/MTok, Standard)**: offer `offer-agsprgw6z3dg6`(확인일 2026-11-09, `pricing_seed.SEED_SOURCE_DATES`) — Global $8/$40(캐시 읽기 0.2, 5분 쓰기 10, 1시간 쓰기 16), US $8.80/$44(0.22, 11, 17.6), CP $8/$40(Anthropic 문서 "Claude Fable 5.2", 캐시는 Global과 같다). 캐시 읽기는 Fable 5.1처럼 입력의 0.025배이고 긴 컨텍스트 단가는 없다. Fable 5.1($10/$50)보다 싸다. `/claude-features` 첫 대표 모델(8종 — v2.42.0에 Fable 5를 빼 7종, Mantle 열 404 사유로 N/A, advisor 자기 페어링 `claude-fable-5-2`, 스모크 195셀이 운영 Fable 5.1 런 70과 상태가 모두 같았다), 모델 탐색 예제 7건(Global 3, US 3, CP 1, 라이브 첫 시도 통과), us-east-1 OptimizePrompt가 `anthropic.claude-fable-5-2`를 받아 `/prompts` 대상에 `Bedrock Claude Fable 5.2 (Global)`, `(US)`가 있다. 추세 차트 색은 청록 계열(Global `#245860` 실선, US `#aed3e0` 파선, CP `#47def5` 점선 — Lab 한 색조로 묶으면 실선이나 점선이 Fable 5, 5.1과 ΔE 15 안쪽이 된다), `FAMILY_ORDER` 첫 항목(19개, v2.42.0에 Fable 5를 빼 18개). 새 env와 IAM 변경은 없다. 자세히는 ADR-036.
- **Claude Fable 5.1 (v2.22.0, 2026-09-01)**: 2026-08-31 출시. Bedrock 프로파일 `global.`/`us.anthropic.claude-fable-5-1` (Seoul·us-east-1 모두 ACTIVE, 라이브 converse 검증). Fable 5와 동일 Covered Model 제약(provider_data_share 리전 opt-in 기존 적용) + 동일 단가 $10/$50(US $11/$55 — v2.30.0 교정). **forced `tool_choice`(type tool/any)는 400 거부** → 패리티 `tool_use` 프로브는 `parity/catalog.py` `supports_forced_tool_choice()`로 `auto`+프롬프트 지시로 대체. CP 채널은 `_ANTHROPIC_TARGETS` 선등록(`fable-5-1`) — `fable-5` substring 접두 충돌은 `_match_anthropic_model()`이 처리.
- **Claude Opus 5.5 (v2.27.0, 2026-09-23)**: 2026-09-22 출시([AWS 모델 카드](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-opus-5-5.html)). Bedrock `global.anthropic.claude-opus-5-5`(Seoul — Seoul은 Global CRIS만, Geo 없음) + `us.anthropic.claude-opus-5-5`(us-east-1) + CP `anthropic:claude-opus-5-5`(타깃 `opus-5-5`를 `opus-5` 앞에). 라이브 converse_stream 200(TTFT 약 2.8s), CP 200. **temperature 400 + forced `tool_choice` 400** → `_REASONING_MODEL_PATTERNS`의 `"opus-5"`가 substring으로 포함, 패리티 `_NO_FORCED_TOOL_CHOICE_MARKERS`에 `"opus-5-5"` 추가(Opus 5는 forced 유지). 단가 $4/$20(US $4.40/$22 — v2.30.0 교정). v2.30.0부터 model_id 정확 일치라 prefix fallback이 없고, Anthropic 문서 표도 "Claude Opus 5.5"가 "Claude Opus 5"보다 먼저 나오므로 CP 매핑은 정확 일치만 쓴다(ADR-030). **CP 오등록 실사고(2026-09-23)**: CP `/v1/models`가 `claude-opus-5-5`를 `claude-opus-5`보다 먼저 반환해 구 코드가 5.5 id를 `Anthropic Claude Opus 5 (US)`로 프로빙(실제 Opus 5 CP 미측정) → 타깃 추가 + `_is_point_release_of()` 가드(substring 뒤 `-<1~2자리 숫자>`가 오는 id는 자기 타깃 없으면 제외, 8자리 날짜 서픽스는 매칭 유지)로 **다음 점 버전(예: sonnet-5-5)도 fail-closed**. 저장 행은 backend 기동 시 `label_repair.py`가 정정. v2.28.0부터 `/claude-features` 5번째 대표 모델(ADR-026 부록). 자세히는 ADR-028.
- **Claude Sonnet 5.5 (v2.32.0, 2026-09-30)**: Bedrock `global.anthropic.claude-sonnet-5-5`(Seoul Global CRIS) + `us.anthropic.claude-sonnet-5-5`(us-east-1, 라벨 `Bedrock Claude Sonnet 5.5 (US)`, v2.33.0) + CP `anthropic:claude-sonnet-5-5`(타깃 `sonnet-5-5`를 `sonnet-5` 바로 앞에, `pricing_sources._CP_TARGETS`도 같은 순서 — pytest 고정). `us.` 프로파일은 2026-09-30에는 네 리전 어디에도 없었고 2026-10-07에 us-east-1, us-east-2, us-west-2에 생겨 v2.33.0에서 US 채널을 더했다(forced `tool_choice` 400은 같고 기존 `"sonnet-5-5"` 마커가 덮는다, 단가 $2.20/$11 — offer `USE1_*_standard`, 캐시 0.11/2.75/4.4). 서울 평문 id `anthropic.claude-sonnet-5-5`는 `INFERENCE_PROFILE` 전용이라 in-region 채널은 없다. **라이브(2026-09-30)**: converse_stream 200, temperature 400(`_REASONING_MODEL_PATTERNS`의 `"sonnet-5"`가 substring으로 포함), forced `tool_choice`(tool, any) 400과 auto 200 → 패리티 `_NO_FORCED_TOOL_CHOICE_MARKERS`에 `"sonnet-5-5"`를 넣었다(`"sonnet-5"`는 넣지 않는다 — substring이라 Sonnet 5 채널 전부(서울 in-region 포함)가 auto로 바뀐다), `thinking.type.enabled` 400은 Sonnet 5와 같고 adaptive + effort는 200. CP `/v1/models`가 `claude-sonnet-5-5`를 첫 항목으로 돌려줬지만 `_is_point_release_of()` 가드가 Sonnet 5 오등록을 막았다(설계대로 fail-closed, ADR-028). 단가 $2/$10(Global offer `offer-5fu2rhus3byrs`, CP는 Anthropic 문서 "Claude Sonnet 5.5"). **캐시 읽기 인하(2026-10-07 Haiku 5.5 발표와 함께)**: Bedrock offer는 0.2 → 0.1(US 0.11)이고 정확히 50% 변화라 다음 PricingSync가 관리자 승인 없이 자동 적용한다(0.5 경계 포함, seed `_CLAUDE_CACHE`도 Global 0.1, US 0.11). Claude Platform on AWS는 Anthropic `pricing.md` 본문이 $0.10이라 적었지만 요금 표는 아직 $0.20이라 사용자 결정으로 표를 따르고, `pricing_sources.PRICE_NOTES`의 `doc_conflict` 메모(`expected: {"cp": {"cache_read": 0.1}}`)를 단다 — 동기화가 CP 셀에서 0.1을 관측하면 `pricing_payload._note_resolved`가 메모를 뺀다(ADR-032). `/claude-features` 6번째 대표 모델(`sonnet-5` 앞)이고 Mantle us-east-1 `/anthropic`은 404라 `mantle: None`, advisor는 `claude-opus-5-5` 페어링 지원, Models API `max_input_tokens` 1,000,000과 `max_tokens` 128,000, computer use는 toolset 전용(`computer_20251124` 400, `computer_toolset_20260801` 지원). us-east-1 OptimizePrompt가 `anthropic.claude-sonnet-5-5`를 받으므로 `/prompts` 대상에 `Bedrock Claude Sonnet 5.5 (Global)`, `Bedrock Claude Sonnet 5.5 (US)`(v2.33.0)가 있다. 자세히는 ADR-031, US 채널은 ADR-032.
- **Claude Haiku 5.5 (v2.33.0, 2026-10-07)**: Bedrock `global.anthropic.claude-haiku-5-5`(Seoul Global CRIS, 라벨 `Bedrock Claude Haiku 5.5 (Global)`) + `us.anthropic.claude-haiku-5-5`(us-east-1, `Bedrock Claude Haiku 5.5 (US)`) + CP `anthropic:claude-haiku-5-5`(`Anthropic Claude Haiku 5.5 (US)`, 타깃 `haiku-5-5`를 `haiku-4-5` 바로 앞에). CP `/v1/models`는 `claude-haiku-5-5`를 첫 항목으로 돌려줬다. 서울 평문 id `anthropic.claude-haiku-5-5`는 `INFERENCE_PROFILE` 전용이라 in-region 채널은 없다. **라이브(2026-10-07)**: temperature 400("temperature is deprecated") → `_REASONING_MODEL_PATTERNS`에 `"haiku-5"` 추가(haiku-4-5는 영향 없음), forced `tool_choice`(tool, any)는 Bedrock과 CP 모두 200이라 패리티 `_NO_FORCED_TOOL_CHOICE_MARKERS`에 넣지 않는다, `thinking.type.enabled` 400과 adaptive + effort 200(Sonnet 5.5처럼 adaptive 전용) → 패리티 `_REASONING_MARKERS`에 `"haiku-5"` 추가, CountTokens 미지원, Mantle us-east-1 `/anthropic` 404. Models API `max_input_tokens` 1,000,000과 `max_tokens` 128,000, advisor는 `claude-opus-5-5` 페어링. **단가(USD/MTok, Standard)**: Global $0.10/$0.50(캐시 읽기 0.01, 5분 쓰기 0.125, 1시간 쓰기 0.2), US $0.11/$0.55(0.011, 0.1375, 0.22), CP $0.10/$0.50(Anthropic 문서 행 "Claude Haiku 5.5 (for prompts up to 100,000 tokens)"), offer `offer-u3aih6zr7uw5u`. 100K 토큰을 넘는 프롬프트는 5배라 Claude 중 처음으로 긴 컨텍스트 단가를 저장하고 표시한다(Global과 CP 0.5/2.5, 캐시 읽기 0.05, 캐시 쓰기 0.625, US 0.55/2.75, 0.055, 0.6875 — `pricing_sources.CLAUDE_LONG_CONTEXT_FAMILIES`, `keeps_long_context`, `pricing_sync._long_context_gate`, 문서 파서의 up to/over 행 병합). us-east-1 OptimizePrompt가 `anthropic.claude-haiku-5-5`를 받아 `/prompts` 대상에 `Bedrock Claude Haiku 5.5 (Global)`, `(US)`가 있다. `/claude-features` 7번째 대표 모델(`sonnet-5` 뒤, 사용자 결정 2026-10-07 — 2026-09-05에는 Haiku를 대표 모델에서 뺐지만 새 결정으로 Haiku 5.5를 넣었다). 새 env와 IAM 변경은 없다. 자세히는 ADR-032.
- **Bedrock 서울 In-Region (v2.32.0, 2026-09-30)**: 서울 리전 온디맨드 FM `anthropic.claude-opus-5`, `anthropic.claude-sonnet-5`(ListFoundationModels `ON_DEMAND`)를 채널 2개로 모니터링한다. 키는 `bedrock:<aws-region>:<Bedrock FM id>`(예: `bedrock:ap-northeast-2:anthropic.claude-opus-5`, `split(":", 2)`라 FM id 안의 `:`는 보존), 라벨은 `Bedrock Claude Opus 5 (ap-northeast-2)`, `Bedrock Claude Sonnet 5 (ap-northeast-2)`(소문자 리전 코드). **호출 규칙**: `prober._bedrock_target()`이 bedrock-runtime client 리전(키의 리전)과 호출용 modelId(접두를 벗긴 FM id)를 함께 돌려준다. 둘 중 하나만 고치면 us-east-1 폴백으로 잘못된 리전을 서울 라벨로 측정하거나 ValidationException이 나므로 따로 고치지 않는다. `ProbeResult.model_id`, SSE 이벤트, 패리티 행에는 키를 그대로 기록하고, `_get_region_for_model` 이름은 유지한다(테스트가 monkeypatch). env는 없고(리전이 키에 있다) IAM도 그대로다(두 역할 모두 `arn:aws:bedrock:*::foundation-model/*`). 주기는 채널 키가 `bedrock`이라 기본 300초다. **라이브(2026-09-30)**: converse, invoke_model, invoke_model_with_response_stream 200, forced `tool_choice` tool, any, auto 모두 200(forced 유지), temperature 400(`"opus-5"`, `"sonnet-5"` substring). CountTokens는 평문 FM id에서도 "The provided model doesn't support counting tokens"다(관찰만). 단가 채널은 `inregion:ap-northeast-2`(offer `APN2_*_standard` — Opus 5 $5.50/$27.50, Sonnet 5 $2.20/$11, US CRIS와 같은 값, `/pricing` Claude 표 In Region 열), reliability와 cost 채널은 `Bedrock ap-northeast-2`, 패리티는 converse + invoke_model만 돈다(`messages_mantle`은 us-east-1에 같은 FM id를 보내 Global 행과 중복). `/claude-features`에는 서울 변형을 넣지 않는다. 자세히는 ADR-031.
- **Amazon Ergo 1.0 (v2.46.0, 2026-12-02)**: Bedrock `global.amazon.ergo-1.0`(Seoul Global CRIS, 라벨 `Bedrock Ergo 1.0 (Global)`) + `us.amazon.ergo-1.0`(us-east-1, `Bedrock Ergo 1.0 (US)`). `prober.AVAILABLE_MODELS`의 Bedrock 블록 끝(Nova 2.0 Lite 다음)이고 `FAMILY_ORDER`도 `"Nova 2.0 Lite"` 바로 뒤 `"Ergo 1.0"`이다(19개, 프런트와 백엔드 바이트 동일). FM `amazon.ergo-1.0`은 서울, us-east-1, us-east-2, us-west-2에서 ACTIVE이고 `INFERENCE_PROFILE` 전용이라 in-region 채널이 없고, bedrock-mantle us-east-1은 404라 Mantle 채널도 없다. env는 없다(키가 프로파일 id). **실측(2026-12-02, 호스트 IAM 자격과 단기 Bedrock 토큰 — 운영 장기 키로는 호출하지 않았다)**: temperature 400(`_REASONING_MODEL_PATTERNS`의 `"amazon.ergo"`), **본문 전에 항상 추론하고 끌 수 없다** — Converse 스트림은 첫 바이트 0.3~0.4초, 5~11초 뒤 가려진 추론 델타(`reasoningContent.redactedContent`) 하나, 그 직후 본문 전체를 4~390ms 안에 보낸다. 추론 토큰이 출력 한도에 들어가고 Converse는 `additionalModelRequestFields`에 무엇을 넣어도 200으로 받고 무시한다(OpenAI 호환 경로의 `reasoning_effort: "none"`은 400). CountTokens 미지원, forced `tool_choice`는 받는다, us-east-1 OptimizePrompt는 `amazon.ergo-1.0`을 받는다. InvokeModel 본문은 OpenAI Chat Completions 형식(`messages`, `max_tokens` → `choices`)이고, OpenAI 호환 경로는 프로파일을 호출하는 리전의 `https://bedrock-runtime.<region>.amazonaws.com/openai/v1` + Bedrock bearer + 프로파일 id다. **추론 우선 모델 규칙(사용자 결정 "Ergo만 한도 4096", Ergo에만 적용)**: `prober._REASONING_FIRST_MODEL_PATTERNS = ("amazon.ergo",)`. 1. `_output_budget`이 보내는 출력 한도를 `max(프리셋 한도, 4096)`으로 올린다 — 프리셋 한도(80~512)로는 12회 중 8회가 본문 없이 `max_tokens`로 끝났다. 4096에서도 reasoning 프리셋은 한도를 추론에 다 써 본문 없이 `max_tokens`로 끝난다(성공 행, TTFT 빈 값). 2. `_tps`가 출력 토큰 ÷ 전체 응답 시간으로 계산한다 — 첫 토큰 이후 시간으로 나누면 671~21,915 tok/s가 나온다. wall-clock 상한은 프리셋 한도로 계산한 값 그대로다(하한으로 계산하면 90초가 205초가 된다). 자동 프로브, 수동 프로브, Comparison Lab이 같은 경로다. TTFT가 추론 시간이고 TPS가 전체 시간 기준이라 카드 값이 ADR-029 임계치에서 자주 경고색이나 위험색이다(임계치는 바꾸지 않았다). **패리티**: surface는 `converse`, `chat_completions`, `responses`(`catalog.surfaces_for`, `is_bedrock_openai_compat`), OpenAI 호환 두 surface는 `runner._execute`가 프로파일 리전의 bedrock-runtime으로 보낸다. 세 실행기가 `catalog.output_budget`으로 한도를 4096 이상으로 올린다(피처 예산 그대로는 Global 스모크 8셀 broken). `_REASONING_MARKERS`에 `"amazon.ergo"`, Converse `reasoning_effort`는 건너뛴다(Converse는 어떤 값이든 200이라 증거가 아니다). 채널당 프로브 32셀(converse 10, chat_completions 11, responses 11). 스모크(2026-12-02): Global 지원 29, 미지원 3(`count_tokens`, `models_api`, Responses `web_search`), US 지원 30, 미지원 2(`web_search`는 US에서 지원), broken 0. **모델 탐색**: 채널마다 예제 3개(Converse, InvokeModel, Responses), 모두 4096을 요청하고 `explorer_runner --smoke`로 6건 첫 시도 통과. **단가(USD/MTok, Standard, 확인일 2026-12-02)**: 약정 오퍼가 없어("Agreement not supported for this model") AWS Price List가 출처다. 채널마다 usagetype이 달라 출처 키가 둘이다 — Global `ergo-1.0:global`(`APN2-amazon.ergo-1.0-mantle-{input,output}-tokens-global-standard`) $1.00/$3.00, 캐시 읽기 0.03, 30분 캐시 쓰기 1.25, US `ergo-1.0:us`(`USE1-amazon.ergo-1.0-mantle-{input,output}-tokens-standard`) $1.10/$3.30, 0.033, 1.375. 모델 카드와 같은 값이다. 추세 차트 색은 노랑 계열(Global 카키 `#c0c080` 실선, US 노랑 `#f8f000` 파선). `/gpt-on-aws`와 `/claude-features`에는 넣지 않는다(사용자 결정). **배포 뒤 확인**: 패리티와 모델 탐색의 OpenAI 호환 호출은 운영 `OPENAI_API_KEY`를 쓰는데 이 키로 Ergo를 호출해 보지 않았다 — 첫 ParityRun의 Ergo `chat_completions`, `responses` 셀과 첫 ExplorerVerify 런의 Responses 예제를 본다. 자세히는 ADR-041.

**제외 모델 (2026-05-20부터)**: Opus 4.5, Sonnet 4.5 — 사용자 요청으로 모니터링 대상에서 제외. Frontend hard-filter(`lib/sortModels.ts` `EXCLUDED_FAMILIES`/`isExcludedModel` — AutoDashboard, ModelExplorer, `lib/monitoring.ts`가 사용)도 적용해서 backend silent bug 대비. 이때는 기동 마이그레이션이 옛 `probe_results` 행을 지웠다(`main.py`).

**제외 모델 (v2.39.0, 2026-10-27)**: Claude Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5와 GPT 5.4 — 위 표 아래 "v2.39.0 제외" 참고. 이번에는 행을 지우지 않는다. backend `visibility.py` `_DEFAULT_HIDDEN`(`(1P),Claude Opus 4.7,Claude Opus 4.6,Claude Sonnet 4.6,Claude Haiku 4.5,GPT 5.4`)이 결과, 신뢰성, 효율성, 비용, 분석, auto-probe, 인사이트 잡, 챗봇 도구, 단가 활성 집합, GPT on AWS 벤치(`/api/gptbench/latest`, `/trend`), 패리티(`/api/parity/latest` 현재 런 — 직전 런에만 있는 셀은 `diff_statuses`가 원래 무시)에서 숨기고, 프런트 `EXCLUDED_FAMILIES`에도 다섯 이름을 더했다. 그래서 배포 직후 대시보드, 신뢰성(7일), 비용(30일), 효율성, 분석, 이력, AI 인사이트, 챗봇, `/gpt-on-aws` 추세(7일), `/parity`에서 바로 사라진다. env `HIDDEN_MODEL_PATTERNS`는 기본값 전체를 대신하므로 1P만 다시 보이려면 나머지 다섯 패턴을 그대로 적는다. 활성 라벨과 `FAMILY_ORDER`가 이 패턴에 걸리지 않음은 tests가 고정한다(`test_visibility.py`, `sortModels.test.ts`).

**제외 모델 (v2.42.0, 2026-11-10)**: Claude Fable 5 — 위 표 아래 "v2.42.0 제외" 참고. 행은 지우지 않고 `_DEFAULT_HIDDEN`에 `Claude Fable 5 (`를 더했다. `/claude-features`는 셀이 라벨이 아니라 `model_key`로 저장되므로 `GET /api/features/latest`가 카탈로그 `MODEL_KEYS`에 없는 모델의 셀을 빼고, 뺀 셀이 있으면 `run.totals`를 남은 셀로 다시 센다(v2.42.0) — 그래서 다음 일일 런(17:30 UTC)을 기다리지 않고 배포 직후 사라진다. 배포 뒤 첫 PricingSync는 Fable 5가 있던 스냅샷과 비교하므로 `/pricing` 변경 목록에 채널 제외 3건이 한 번 나온다. env `HIDDEN_MODEL_PATTERNS`를 주입하면 기본값 전체를 대신하므로 이 패턴도 함께 적는다. `test_retire_fable5.py`가 고정한다.

**제외 모델 (v2.43.0, 2026-11-10 — GPT 5.6 Sol, Terra, Luna는 v2.45.0에 되살려 숨김 패턴 `GPT 5.6`을 뺐다, 아래는 v2.43.0 기록)**: Claude Opus 4.8, GPT 5.6 Sol, Terra, Luna, GPT 5.5 — 위 표 아래 "v2.43.0 제외" 참고. 행은 지우지 않고 `_DEFAULT_HIDDEN`에 `Claude Opus 4.8`, `GPT 5.6`, `GPT 5.5`를 더했다(남은 라벨과 겹치지 않는다). `/gpt-on-aws`는 GPT 5.x 세대 묶음이 없어지고 15채널(GPT 6.x 세대 하나), `/pricing`은 패밀리 13개, 참고 자료 15개다. 배포 뒤 첫 PricingSync는 이 채널들이 있던 스냅샷과 비교하므로 `/pricing` 변경 목록에 채널 제외 14건(10채널 + OpenAI 공식 가격 4)이 한 번 나온다. CDK에서 모델 id env 8개를 뺐으므로 두 스택을 digest 고정 CDK로 배포한다. `test_retire_opus48_gpt55.py`가 남은 제외(Claude Opus 4.8, GPT 5.5)를 고정한다(v2.45.0에 파일 이름에서 `_56`을 뺐다).

**Claude API Features (v2.23.0)**: `/claude-features` 페이지는 위 53개 모니터링 모델과 별개로 대표 7모델(Claude Fable 5.2, Fable 5.1, Opus 5.5, Opus 5, Sonnet 5.5, Sonnet 5, Haiku 5.5 — Opus 5.5는 v2.28.0, Sonnet 5.5는 v2.32.0, Haiku 5.5는 v2.33.0, Fable 5.2는 v2.41.0 편입, Fable 5는 v2.42.0 제외, 카탈로그 `MODELS` 순서가 UI 순서)만 고정 사용해 39행(= 문서 피처 33 + 코어 4 + Models API 1 + strict_tool_use 분할 1) × 5 surface(CP on AWS/Mantle `/anthropic`/Bedrock runtime Messages API/Bedrock InvokeModel/Bedrock Converse)를 일 1회 실행-증거로 검증한다(1런 = 프로브 1042 + 사전판정 323 = 1365셀, Haiku 5.5와 Fable 5.2 몫은 각각 133 + 62, `CATALOG_VERSION` `2026-11-10`). Opus 5.5는 forced `tool_choice` 400이라 `tool_use`를 auto + 지시로, advisor는 자기 페어링(`claude-opus-5-5`), computer use는 toolset 전용. Sonnet 5.5도 forced `tool_choice` 400이라 auto + 지시로, advisor는 `claude-opus-5-5` 페어링, computer use는 toolset 전용이다. Haiku 5.5는 forced `tool_choice`를 받고(200) advisor는 `claude-opus-5-5` 페어링이다. Fable 5.2는 Fable 5.1처럼 forced `tool_choice` 400이라 auto + 지시로, advisor는 자기 페어링(`claude-fable-5-2`)이다. `fallback_credit` beta 이름은 CP `2026-07-01`, Mantle과 Bedrock `2026-06-01`. Mantle 열은 Fable 5.2(Mantle us-east-1 404, 2026-11-09 실측), Fable 5.1(US GovCloud 전용), Sonnet 5.5(Mantle us-east-1 404, 2026-09-30 실측, 2026-10-07에도 404), Haiku 5.5(404, 2026-10-07 실측)를 제외한다(`not_applicable`, 사유는 카탈로그 `mantle_reason`, `mantle_reason_en`이고 프런트가 그대로 표시). Mantle us-east-1이 서빙하던 Fable은 Fable 5뿐이라 v2.42.0부터 Mantle 열은 Opus 5.5, Opus 5, Sonnet 5만 잰다. **실측(2026-09-05)**: Mantle 리전 `ap-northeast-1`은 이 계정에서 `anthropic.claude-{fable-5,opus-5,sonnet-5}`를 서빙하지 않음(`not_found_error`) — Opus 4.8만 서빙, sonnet-5는 `us-east-1`에서 서빙(200 확인) → **사용자 결정으로 Mantle 열 리전을 `us-east-1`로 전환**(`MANTLE_ANTHROPIC_REGION` 기본값, CDK 주입). 패리티 런 `messages_mantle` surface도 같은 env를 공유해 배포 환경에서는 `us-east-1`을 프로빙한다(`parity/runner.py` 코드 기본값은 `ap-northeast-1`, CDK가 명시 주입으로 override). 자세한 드리프트는 ADR-026. **v2.24.0 UI 상세도 보강(패리티 수준)**: 헬스 카드 헤드라인은 문서 기준 헬스(docHealth = 문서상 GA/Beta ∧ 실측 셀 중 supported 비율) + 6상태 분포 막대, 카드 클릭 → Key Findings 드로어(6섹션), 모델 칩(전체/모델별), 변경 배너 `kind`(카탈로그 규칙/실측) 태그, 셀 툴팁 모델별 지연시간; 백엔드는 실패 셀에도 요청 스냅샷 보존(스레드 로컬 recorder), 오류 문자열에 boto operation/빈 본문 라우트 표기(`engine.classify` 판정 불변, 회귀 핀 38건). ADR-026 부록 참조.

**라벨 정책**: DB의 `model_name`은 항상 `"Bedrock <family> (<channel>)"` 또는 `"Anthropic <family> (<channel>)"` prefix. Bedrock 서울 in-region 라벨은 `"Bedrock <family> (<aws-region>)"`(소문자 리전 코드, 예: `(ap-northeast-2)`, v2.32.0). OpenAI 라벨은 `"OpenAI <family> (<region>)"`(Mantle 인리전) / `"OpenAI <family> (Global)"`(Global CRIS, v2.20.0) / `"OpenAI <family> (US)"`(US CRIS, v2.25.0) / `"OpenAI <family> (1P)"`(1P direct) prefix. Frontend `MODEL_COLORS`/`FAMILY_ORDER`는 이 prefix를 expected. 정렬 순서: **Anthropic → Global(Bedrock, OpenAI 공통, `(Global)` 서픽스) → US(Bedrock US, OpenAI US CRIS, `(US)` 서픽스) → 리전(Bedrock in-region, OpenAI Mantle)** (`channelRank` 함수). Bedrock in-region은 소문자 AWS 리전 서픽스 정규식(`/\([a-z]{2}(?:-[a-z]+)+-\d+\)$/`)으로 rank 3이 된다(v2.32.0) — 이 분기가 없으면 기본값 2(Bedrock US)와 동률이 되어 `localeCompare`가 `(ap-northeast-2)`를 `(US)`보다 앞에 둔다. OpenAI US CRIS는 `channelRank`에서 리전 채널보다 앞선 US 티어로 분기한다(v2.25.0) — 이 분기가 없으면 ICU `localeCompare`가 `(us-west-2)`를 `(US)`보다 앞에 놓으므로 `sortModels.ts`의 분기 순서를 바꾸지 말 것.

**단가 (v2.30.0, v2.31.0, ADR-030)**: 단가의 단일 출처는 backend `price_history` 테이블이다(`backend/pricing.py`와 `frontend/src/lib/pricing.ts`의 `PRICE_TABLE`, `get_pricing`, `estimate_cost_usd`, `getPricing`, `estimateCost`는 삭제 — 프런트 미러 없음). PricingSync 태스크가 12시간마다 공식 출처 4개(Bedrock agreement offer rate card — Bedrock Claude 16(Global 7 + US 7 + 서울 in-region 2) + OpenAI 27(Mantle us-east-1 10, Global 10, US 7), FM 17개 — v2.45.0, AWS Price List — Nova 2.0 Lite와 Ergo 1.0 Global, US(v2.46.0, 출처 키 3개 — Ergo는 약정 오퍼가 없고 채널마다 usagetype이 다르다), Anthropic `pricing.md` — Claude Platform on AWS 7, OpenAI `pricing.md` — OpenAI 공식 가격 10(v2.45.0), v2.31.0)에서 Standard 입력/출력 단가와 프롬프트 캐싱 단가(캐시 읽기, 캐시 쓰기, Claude 1시간 캐시 쓰기), GPT와 Claude Haiku 5.5(v2.33.0) 긴 컨텍스트 단가를 읽어 model_id 단위로 기록한다(v2.31.0 확장 7필드, `price_history`의 `*_per_mtok` 열). 어느 필드든 변화율이 0.5를 넘으면(0.5는 자동 적용) `pending_review`로 두고 관리자 승인(`POST /api/admin/pricing/pending/{id}/approve`)을 기다리고, 비어 있던 필드를 처음 관측하면 새 행 없이 현재 행을 채운다(`enriched`). 캐시와 긴 컨텍스트 단가, OpenAI 공식 가격(합성 model_id `openai-list:<family_key>`, `/api/pricing` `models`에서 제외)은 표시 전용이고 비용에 쓰지 않는다. 비용(`/api/cost/*`, `/api/efficiency/score`)은 각 프로브 시각에 유효했던 단가로 계산한다 — ADR-025의 "조회 시점 소급 계산"은 폐기됐다. 첫 동기화 이전 구간은 seed(`pricing_seed.py`, effective_from 1970-01-01)로 계산하고 v2.30.0 이전 단가 변경은 재구성하지 않았다. 코드 단가 오류 11채널(Bedrock Claude US 10 = Global × 1.1, Nova 2.0 Lite $0.33/$2.75)은 seed로 과거까지 교정했다. **모델을 추가하면** `pricing_sources.py`(`price_identity` 분류, 오퍼 FM id 또는 Anthropic 문서 모델명 매핑, 새 패밀리면 `FAMILY_ORDER`)와 `pricing_seed.py`(`SEED`, CP는 `CP_SEED`, 캐시와 긴 컨텍스트 seed 표, 새 OpenAI 패밀리면 `OPENAI_LIST_SEED`)를 함께 고친다 — "활성 채널 전부가 분류되고 seed 단가가 있다" 테스트가 누락을 잡고, 운영에서는 `no_baseline` 검토 대기로 드러난다. 새 패밀리는 프런트 `lib/sortModels.ts` `FAMILY_ORDER`와 백엔드 `pricing_sources.FAMILY_ORDER`가 바이트 단위로 같아야 한다(pytest 고정). 화면 `/pricing`, API `GET /api/pricing`(태스크마다 60초 캐시), `GET /api/pricing/export?format=csv|md|json&lang=ko|en`. **OpenAI 문서 머리글 드리프트(2026-10-27 확인, 미수정)**: 라이브 OpenAI `pricing.md`의 Standard 표가 "cache writes" 열을 "30m write"와 "12h write"로 바꿔 `parse_openai_pricing_md`가 라이브 문서에서 `cache_write`, `long_cache_write`를 None으로 읽는다. None 관측은 변경이 아니라 저장된 seed 값이 그대로 남는다(fixture `tests/fixtures/pricing/openai_pricing_20261027.md`가 고정, ADR-033 후속).

---

## Workload Preset (6 categories, round-robin) / 워크로드 프리셋

매 cycle마다 다음 카테고리 하나를 선택 — 같은 카테고리는 30분(5분 × 6)마다 회전. `probe_results.category` 컬럼으로 필터링.
Amazon Ergo 1.0은 프리셋의 출력 한도 대신 `max(프리셋 한도, 4096)`을 보낸다(추론 토큰이 한도에 들어간다, `prober._output_budget`, v2.46.0, ADR-041). 다른 모델은 프리셋 한도 그대로다.
Claude Platform on AWS 채널(anthropic:*)도 기본값에서는 매 사이클 같은 카테고리를 쓴다(v2.29.1 — v2.29.0의 10분 주기를 되돌림). `ANTHROPIC_CP_PROBE_INTERVAL_S`를 600으로 올리면 CP만 두 사이클에 한 번이 되고 채널마다 자기 직전 카테고리의 다음 것을 쓴다 — 그때는 같은 카테고리가 약 60분마다 돌아오고, 한 run 안에서 다른 모델과 카테고리가 다를 수 있다(나머지 모델의 회전은 CP 행을 제외하고 읽으므로 어느 모드든 같다).

| id | label_ko | 용도 |
|----|----------|------|
| chat-short | 짧은 대화 | TTFT-sensitive 짧은 응답 |
| reasoning | 추론 | 복잡 추론 (max_tokens 큼) |
| code-gen | 코드 생성 | 코드 출력 |
| summarize | 요약 | 긴 입력 → 짧은 출력 |
| structured | JSON 추출 | 텍스트 → JSON-only 추출 |
| translate | 번역 | 영→한 기술 번역 (뉘앙스 보존) |

정의는 `backend/auto_prober.py` `WORKLOAD_PRESETS`가 source of truth.

---

## Metrics / 측정 지표

| Metric | Unit | 설명 |
|--------|------|------|
| TTFT | ms | 요청 → 첫 토큰 |
| Total Latency | ms | 요청 → 마지막 토큰 (클라이언트 측) |
| Server Latency | ms | Bedrock 보고 내부 처리 (network overhead 제외) |
| TPS | tok/s | 첫 토큰 이후 출력 처리량 (Amazon Ergo 1.0만 출력 토큰 ÷ 전체 응답 시간 — 본문이 한 번에 온다, v2.46.0, ADR-041) |
| Input/Output Tokens | count | 비용 산정, 효율성 지표 |
| Stop Reason | enum | end_turn / max_tokens / tool_use / stop_sequence / guardrail_intervened / content_filtered |

**카드 지표 등급 (v2.28.0, ADR-029)**: 대시보드 모델 카드의 TTFT·총 응답시간·TPS **값 텍스트**를 워크로드 카테고리별 절대 임계치로 양호(파랑)/경고(호박, ▲)/위험(장미, ◆)으로 칠한다(사용자 요청 — 선택지 "카테고리별 절대 기준"). KO 등급 이름은 "양호"다 — 채널 건강 배지가 "정상"이라 같은 단어를 쓰면 "✓ 정상" 배지 옆 ◆ 위험 값이 모순처럼 읽힌다(EN은 Healthy/Normal로 이미 구분). `frontend/src/lib/metricGrade.ts`가 단일 출처(임계치 표, `roundForDisplay` 표시 정밀도 판정, 색 클래스, 표지) — 기준을 바꿀 때는 이 표만 고친다. TPS는 낮을수록 나쁨(경고 <40, 위험 <15 tok/s, 전 카테고리 공통). 임계치는 2026-09-23 운영 48시간 p90/p99 기반(카드 단위 시뮬레이션 — 카드처럼 표시 정밀도로 판정 — 양호 89.0%, 경고 9.6%, 위험 1.4%)이라 주기적 재도출이 필요하며, 원래 느린 모델(GPT-6 Astra, Fable 5/5.1)이 자주 경고색인 것은 의도된 동작이다. 각 값에 `data-grade` 속성, 경고/위험만 sr-only 설명 연결, 카드 위 범례 + 접이식 기준표. 건강 배지(emerald/amber/rose)와 팔레트가 다르다.

---

## Authentication / 인증

- **JWT Bearer** (24h), `JWT_SECRET_KEY` 32자 이상 강제
- **Password**: passlib bcrypt (`bcrypt>=4.0,<4.1` 고정)
- **Register**: `username`은 **EmailStr** 검증 강제 (v2.1.0). approved=0 → admin SES → approved=1 → login
- **Admin email**: `whchoi98@gmail.com` (`backend/auth.py:ADMIN_EMAIL`)
  - SES region: `us-east-1`. **Sandbox 모드 시 sender/recipient 둘 다 verified identity 필요**
- **Public**: `/api/health`, `/api/auth/{login,register,approve}`, 모든 조회 GET — `/api/auto-probe/*`, `/api/results/*`, `/api/models`, `/api/cost/*`, `/api/reliability/*`, `/api/efficiency/*`, `/api/analysis/*`, `/api/parity/{catalog,latest,evidence}`, `/api/features/{catalog,latest,evidence}`, `/api/explorer/latest`, `/api/gptbench/*`, `/api/pricing`, `/api/pricing/export`, `/api/insights`·`/latest`, `GET /api/prompts`, `GET /api/probes/{run_id}`
- **Auth required** (`Depends(get_current_user)`): `/api/auth/me`, `/api/auto-probe/trigger` (202 accepted / 409 active reservation), `/api/probes/run`, `/api/compare/run`, `/api/parity/trigger`, `/api/features/trigger`, `/api/explorer/trigger`, `/api/prompts` (POST/DELETE, `/optimize`), `/api/insights/regenerate`·`/stream-regenerate`
- **Admin only**: `/api/admin/*` (username == "admin") — `/api/admin/pricing/*` 검토 대기 단가 승인/거부 포함 (v2.30.0). admin 비밀번호는 `SEED_ADMIN_PASSWORD` env var (8자 이상)
- **Public chat** (`POST /api/chat/stream`, v2.37.0): JWT 없이 이용한다. 유효한 로그인은 사용자별 해시 actor, 비회원은 별도 서명 HttpOnly 쿠키의 해시 actor로 대화를 분리한다. `session_id`만 복사해 다른 사용자 대화를 읽을 수 없다. 성공·실패의 `final` 이벤트에 세션 ID를 담고 AgentCore는 필수 `eventTimestamp`, `includePayloads=True`로 대화를 기록·조회한다. 브라우저 Origin은 사이트 별칭만 허용하며 비회원은 백엔드 프로세스당 브라우저 6회/분·전체 30회/분을 초과하면 `429`와 `Retry-After: 60`을 받는다. 수동 프로브·프롬프트·인사이트 재생성의 인증은 그대로다.
- **Visitor counts**: `GET /api/presence`는 공개 집계 조회와 서명된 HttpOnly 방문자 쿠키 준비, `POST /api/presence`는 JWT 없이 같은 Origin·전용 클라이언트 헤더·유효한 쿠키·빈 JSON 본문을 확인한 접속 신호다. 최근 90초의 브라우저를 접속자로 세고 누적값은 10,000부터 시작한다. `site_visitors`, `site_presence_totals`에 저장해 재배포와 여러 태스크에서 공유한다. IP나 브라우저 지문을 저장하지 않는다.

---

## Important Constraints / 중요 제약사항

### Version strings (릴리스 시 함께 범프 — /release 스킬 참조)

버전이 표기되는 위치 전부. 하나라도 빠지면 사용자/문서에 stale 버전이 남는다 (v2.21.0 릴리스에서 FastAPI가 2.0.0으로 고착돼 있던 실사례):

| 위치 | 노출 경로 |
|------|-----------|
| `frontend/src/lib/version.ts` `APP_VERSION` | **canonical** — 모든 페이지 헤더 |
| `backend/main.py` `FastAPI(version=…)` | OpenAPI `/docs`·openapi.json |
| `frontend/package.json` `version` (+ `frontend/package-lock.json` 루트 `version` 2곳) | 앱 manifest |
| `README.md` 버전 배지 | GitHub 첫 화면 |
| `CLAUDE.md` 상단 개요 | 이 파일 |
| `CHANGELOG.md` 최신 엔트리 + git tag `vX.Y.Z` | 릴리스 기록 |

(`cdk/package.json`은 인프라 패키지 버전이라 앱 버전과 무관 — 범프 대상 아님.)

**README 그림 (v2.44.1)**: README 아키텍처 절과 `docs/architecture.md`가 쓰는 `docs/images/architecture/`의 구성도와 인포그래픽에는 채널 수(53 = Bedrock 19 + OpenAI 27 + Claude Platform on AWS 7, v2.46.0), 패밀리 19개의 채널 행렬, 예약 태스크 7개와 산출 수치(사이클당 53행, 230행, 1,365셀, 예제 89건, 단가 채널 63개), 화면 11개, 버전(`VERSION`)과 기준일(`AS_OF`)이 들어 있다. 모델, 예약 태스크, 화면을 더하거나 빼면 `scripts/readme-art/architecture.py`의 `T`와 `glance.py`의 행렬(`CLAUDE`, `AMAZON`, `GPT` — v2.46.0에 `NOVA`를 `AMAZON`으로 바꿨다)과 `T`를 고치고 `AWS_ICON_BUNDLE=<aws-diagram 스킬>/assets/icons.json scripts/readme-art/build.sh`로 다시 만든 뒤, README 아키텍처 절의 예약 태스크 표와 CDK 스택 표도 함께 고친다. `glance.py`의 assert가 채널 합계 53과 열 합계(7, 18, 16, 12)를 고정하므로 행렬을 고치면 이 값도 고친다. 빌드에는 `frontend/node_modules`의 Playwright Chromium과 글꼴(Amazon Ember, NanumSquareOTF, D2Coding)이 필요하고, 인포그래픽은 문구 lint와 배치 QA(넘침, 겹침) 0건이어야 끝난다. README 스크린샷(`docs/images/ui/`, 아홉 화면의 EN과 KO)은 `cd frontend && node ../scripts/readme-art/capture.js ../docs/images/ui`로 운영 화면에서 다시 찍는다(2026-11-21 v2.44.0 캡처, 모델 카드 화면은 카드 보기, `networkidle`을 기다리지 않는다 — v2.46.0에는 다시 찍지 않았다, 배포 전 운영에 Ergo 행이 없다).

**Claude API Features 카탈로그 규칙 변경 시 `CATALOG_VERSION` 범프** (`backend/claude_features/runner.py`): `backend/claude_features/catalog.py`의 `_NOT_APPLICABLE_BY_DOC`, `documented` 기대치, `_CONVERSE_NOT_EXPRESSIBLE`, `is_applicable` 규칙이 바뀌면 함께 범프한다 — v2.23.1에서 누락돼 run #2→#3 변경 15건을 버전 비교로 식별할 수 없었고, 그래서 `/api/features/latest` `changes[].kind`는 `latency_ms IS NULL AND error_message IS NULL`(러너 사전판정 행)로 카탈로그 변경을 식별한다. **대표 `MODELS` 변경**(모델 추가/제거 — 런 형태가 달라짐, v2.28.0 Opus 5.5 편입 시 `2026-09-23`으로 범프)도 범프 트리거다. label/desc 문구만 바뀐 릴리스(v2.24.0)는 범프 대상이 아니다.

### ECR Image Tag Policy

**`:latest` 태그는 production task definition에서 절대 사용 금지.** ECR이 같은 digest로 새 push를 layer-dedupe하면 ECS는 manifest digest만 보고 "동일 image"로 판단해 옛 container를 cache. 새 코드가 production에 silent 반영 안 되는 함정.

**규칙**: 모든 backend image는 `v<timestamp>` 같은 immutable tag + image URI에 `@sha256:<digest>` 직접 명시 (CDK 배포는 `-c backendImage/-c frontendImage`로 주입). 불변성은 CDK가 강제하지 않는다 — `bedrock-monitor-backend-v2`는 CDK 밖에서 만든 **IMMUTABLE** repo이고, CDK(`cluster-stack.ts` `createImageRepo`)가 관리하는 `bedrock-monitor-backend`(legacy)·`bedrock-monitor-frontend`는 **MUTABLE**이라 frontend는 태그 규칙을 지켜야 한다.

### ECR Repository (현재 사용 중)

| Image | Repository | 사유 |
|-------|------------|------|
| backend | `bedrock-monitor-backend-v2` (CDK 외부 생성, IMMUTABLE) | 옛 `bedrock-monitor-backend`에 ECS Fargate silent image cache bug 발생 — repository path 변경으로 우회 (ADR-018) |
| frontend | `bedrock-monitor-frontend` (CDK 관리, MUTABLE) | 변경 없음 |
| autoprober (별도 task) | backend image 공용 — `bedrock-monitor-backend-v2` |

### EventBridge Scheduler IAM

Scheduler role의 `ecs:RunTask` Resource는 **task def family `:*` wildcard** 사용 (revision 번호 박지 말 것). 박으면 새 revision으로 schedule을 update해도 권한 거부로 silent fail. EventBridge metric이 empty라 디버깅 어려움.

### `:latest` 함정 디버깅 표지
- `/api/auto-probe/status`에 `last_run_time`이 N시간 전 → autoprober task 실행 실패
- Scheduler IAM policy → `ecs:RunTask` Resource에 task def `:*` 있는지 확인
- 또는 `aws logs tail /ecs/autoprober` 5분 이내 entries 0개

### Python 3.11 + FastAPI
- FastAPI 의존성 typehint에 `X | Y`는 OK (Python 3.10+). `from __future__ import annotations`도 쓸 수 있다(routers 대부분이 사용). 다만 그 파일에서는 엔드포인트와 `Depends` 시그니처의 타입이 모듈 전역 이름이어야 한다 — 함수 안에서 정의한 모델이나 `TYPE_CHECKING` 전용 import는 문자열 주석이 해석되지 않아 FastAPI가 body 파라미터를 필수 query 파라미터로 오인한다(422).

### bcrypt 4.0.x 고정
- 5.x는 passlib과 호환 안 됨.

### Korean UI Default
- 사용자 화면 텍스트는 `frontend/src/lib/i18n.ts` KO/EN 두 언어 지원. 기본 KO. 헤더 우측 토글.

### DB 마이그레이션 패턴 (`main.py` lifespan)
- `engine.begin()` (자동 commit/rollback + connection return)
- `SET LOCAL statement_timeout = '30000'` + `SET LOCAL lock_timeout = '5000'` + `pg_advisory_xact_lock(917350001)` (다중 task 동시 마이그레이션 deadlock 방지; 5초 안에 락을 못 잡으면 블록 포기, 다음 기동에 재시도). v2.32.2부터 트랜잭션 한정 — 커밋이나 롤백에 락과 설정이 함께 풀려, 실패해도 풀 커넥션에 advisory 락이나 세션 SET이 남지 않는다(v2.32.1까지는 실패 시 락이 새어 다음 기동도 5초 뒤 실패, 성공해도 lock_timeout 5초가 풀 커넥션에 남았다). 풀 커넥션에 세션 SET을 남기지 않는다 — 트랜잭션 안은 `SET LOCAL`, AUTOCOMMIT 인덱스 경로(`models.ensure_performance_indexes`)는 finally에서 `RESET statement_timeout`
- 열 추가는 카탈로그를 먼저 본다 — `main._STARTUP_COLUMNS`를 `sqlalchemy.inspect`로 확인하고 빠진 열에만 `ALTER TABLE ... ADD COLUMN IF NOT EXISTS`를 낸다(v2.32.2). PostgreSQL의 이 ALTER는 열이 이미 있어도 AccessExclusiveLock부터 요청하므로, 확인 없이 내면 다른 세션의 열린 읽기 트랜잭션(예: Bedrock 요약 동안의 Insights)에 막혀 블록 전체가 `lock_timeout`으로 롤백된다(2026-09-30 기동 4번 중 2번). 새 열은 이 목록에 더한다
- 예: `probe_results.stop_reason TEXT`
- 기동 마이그레이션이 ~130s 걸릴 수 있어 backend 헬스체크 유예는 300s (`app-services-stack.ts` `healthCheckGracePeriod`, 2026-09-06 서킷 브레이커 롤백 실사고)
- 새 테이블(`price_history`, `price_sync_runs`, v2.30.0)은 `models.py` ORM + `create_all`로 만든다 — lifespan ALTER 블록에 넣지 않는다. seed(`pricing_seed.ensure_seed`)는 마이그레이션 트랜잭션과 분리된 자체 트랜잭션에서 `SET LOCAL statement_timeout = '30000'`, `lock_timeout = '5000'`을 건 뒤 `pg_advisory_xact_lock(917350003)`, 동기화 런은 `pg_try_advisory_lock(917350004)`(기다리지 않음 — 점유 중이면 즉시 exit 1, 런 행 없음). 모든 시각은 timezone-aware datetime 바인드 파라미터로 넣는다(SQLite는 DateTime을 문자열로 비교하므로 raw 시각 리터럴 금지). `price_history`의 캐시, 긴 컨텍스트 열 7개(v2.31.0)는 이미 있는 테이블의 새 열이라 `pricing_seed.ensure_price_columns`가 추가한다 — `sqlalchemy.inspect`로 빠진 열이 있을 때만 자체 트랜잭션에서 `SET LOCAL statement_timeout = '30000'`, `lock_timeout = '5000'` 뒤 `ALTER TABLE price_history ADD COLUMN IF NOT EXISTS`(열이 다 있으면 DDL 없음), lifespan은 price seed 바로 앞의 자체 try 블록(`_ensure_price_schema`, 열 추가나 seed가 실패하면 데몬 스레드 `price-schema-retry`가 30초 간격으로 최대 3번 다시 하고 기동은 기다리지 않는다), 러너는 `create_tables()` 바로 뒤에서 부른다

### Auto-Prober는 daemon thread 아님
- v1: backend 프로세스 안의 thread. v2: **별도 Fargate Task** (EventBridge Scheduler가 5분마다 RunTask). backend의 `auto_prober.py`는 `run_cycle()` 함수만 export, daemon 로직 없음. `auto_prober_runner.py`가 CLI entrypoint.
- **Claude Platform on AWS 주기 노브 (v2.29.0 도입, v2.29.1에서 매 사이클로 복귀)**: v2.29.0은 사용자 결정 2026-09-23("API 스로틀링 이슈, 1P만 해당")으로 CP 채널을 10분 주기로 늘렸고, v2.29.1은 사용자 결정 2026-09-26("원래대로 복귀")으로 기본값을 되돌렸다. 이제 기본 `ANTHROPIC_CP_PROBE_INTERVAL_S=300`에서는 CP도 매 사이클, 사이클 카테고리로 프로빙하고 `_plan_cycle`은 CP 이력 조회를 하지 않는다(시간당 CP 호출 84회 — 7채널 × 12, v2.43.0, v2.42.0은 8채널 96회, v2.41.0은 9채널 108회, v2.39.0~v2.40.x는 8채널 96회, v2.33.0~v2.38.x는 11채널 132회, v2.32.0은 10채널 120회). 월간 사용량 상한이 다시 걸리면 AutoProber task env를 600으로 올리는 것이 운영 레버다(backend 서비스에도 같은 값 — `/status` 표시용). 기본 주기(300)보다 클 때만 적용되는 규칙: `_plan_cycle`이 CP 채널을 직전 CP 자동 프로브 **run의 시작 시각**(`ProbeRun.created_at`) 기준 `ANTHROPIC_CP_PROBE_INTERVAL_S − 150`초가 지났을 때만 프로빙하고 채널마다 카테고리를 따로 회전한다 — 결과 행 timestamp로 바꾸지 말 것(CP 행은 사이클 1~2분 뒤에 찍혀 600 설정이 실제로는 15분 주기가 된다). Bedrock Claude, Nova, OpenAI는 항상 매 사이클. `/api/auto-probe/latest`는 run 단위가 아니라 모델별 최신 행이고(`latest_results.py`), `/status`의 `channel_intervals`로 프런트엔드가 카드 신선도와 추세 끊김을 채널별 주기로 판정한다.
- **월간 사용량 상한 429는 재시도하지 않는다 (v2.29.0)**: 메시지 "usage limits" / "usage threshold" / `enforced_spend_limit_reached`(`prober._is_usage_cap_error`) — 프로브당 요청 1회, 오류 행 1개, 경고 한 줄. CP 프로브 클라이언트(`_get_anthropic_probe_client`)는 `max_retries=0`이고 SDK가 하던 일시 오류 재시도(408/409/429/5xx, 연결 오류)는 prober 루프가 맡는다. Comparison Lab과 패리티 런은 SDK 기본값 클라이언트(`_get_anthropic_client`) 그대로.
- **Probe wall-clock watchdog (v2.28.2)**: 프로브 스트림은 `PROBE_WALL_CLOCK_S`(기본 90초, `backend/stream_watchdog.py`) 상한 — 만료 모델은 오류 행 `WallClockTimeout: …`, 모델별 사이클 타임아웃(max(120, 상한 + 30)초) 초과 모델은 `… (cycle timeout)` 오류 행이고 run은 **completed**로 끝난다. executor `shutdown(wait=False)` + 러너 `os._exit` — `with ThreadPoolExecutor`/`sys.exit`로 되돌리지 말 것 (2026-09-23 대시보드 동결, [`docs/runbooks/troubleshooting.md`](./docs/runbooks/troubleshooting.md)).

---

## Environment Variables / 환경 변수

| Variable | Default / 기본값 | 설명 |
|----------|------------------|------|
| `JWT_SECRET_KEY` | (필수, 32자 이상) | placeholder 거부 |
| `SEED_ADMIN_USERNAME` | `admin` | 시드 admin username |
| `SEED_ADMIN_PASSWORD` | (필수, 8자 이상) | admin 시드 비번 (변경 시 자동 rotate) |
| `PUBLIC_BASE_URL` | `https://d36s7ml54xwemr.cloudfront.net` | 승인 이메일 링크 base |
| `PRESENCE_ALLOWED_ORIGINS` | CDK `presenceAllowedOrigins` context | 방문 확인 POST를 허용할 Origin의 쉼표 구분 목록. 운영 별칭과 CloudFront 도메인을 함께 지정한다. 값은 백엔드와 여섯 예약 태스크에 공통 주입한다 |
| `DATABASE_URL` / `DB_*` | (CDK 주입) | RDS 연결 |
| `ANTHROPIC_API_KEY` | (CDK 주입, secret) | CP on AWS envelope key |
| `ANTHROPIC_WORKSPACE_ID` | (CDK 주입, secret) | CP on AWS workspace |
| `ANTHROPIC_AWS_REGION` | `us-east-2` | CP on AWS endpoint region |
| `NEXT_PUBLIC_RUM_ENDPOINT` / `_API_KEY` | (선택) | RUM 수집 — **빌드 타임 주입** (frontend docker build `--build-arg`), 미설정 시 수집 비활성 (v2.16.5) |
| `RETENTION_DAYS` | `60` | 원본 probe_results 보존 일수 (초과분은 probe_results_hourly 집계 이관, 0 이하=비활성) |
| `ANTHROPIC_CP_PROBE_INTERVAL_S` | `300` (AutoProber task CDK 주입, 코드 기본값도 300 — v2.29.1) | Claude Platform on AWS 채널(anthropic:*) 수집 주기(초) — 읽을 때 5분 사이클 단위로 반올림(동률 내림, due 판정과 같은 결과 — 400은 300, 700은 600), 300(기본)과 300 미만은 매 사이클(다른 채널과 같은 카테고리), 600 = 두 사이클에 한 번 + CP 자체 카테고리 회전(v2.29.0 동작, 사용량 상한 대응 레버). backend 서비스는 미주입(코드 기본값으로 `/status` `channel_intervals` 표시) — 값을 바꿀 때는 backend에도 같은 값 주입 (v2.29.0 도입, 기본값 v2.29.1) |
| `PROBE_WALL_CLOCK_S` | `90` (선택, 미주입) | 프로브 1회(재시도 포함) wall-clock 상한 — 만료 시 그 모델만 `WallClockTimeout` 오류 행, 모델별 사이클 타임아웃은 max(120, 값 + 30)초로 따라감 (v2.28.2) |
| `MANTLE_ANTHROPIC_REGION` | `us-east-1` (CDK 주입) | Claude API Features + 패리티 런 `messages_mantle` 공용 Mantle `/anthropic` surface 리전. ap-northeast-1은 Opus 4.8만 서빙(2026-09-05 실측) → 대표 모델이 서빙되는 us-east-1로 전환(사용자 결정, v2.23.0). env 미주입 시 코드 기본값은 패리티 ap-northeast-1(`parity/runner.py`), Claude API Features us-east-1(`claude_features/catalog.py`) |
| `FEATURES_MCP_SERVER_URL` | (선택) | Claude API Features MCP connector 프로브용 공개 MCP 서버 URL (v2.23.0, 장애 시 inconclusive로 격리) |
| `EXPLORER_CALL_TIMEOUT_S` / `EXPLORER_RUN_DEADLINE_S` | `90` / `1200` (선택, 미주입) | 모델 탐색 검증 런의 예제 1건 실행 상한(초, 넘으면 자식 프로세스를 죽이고 failed "시간 초과") / 런 전체 상한(초, 넘으면 시작하지 못한 예제를 skipped "런 시간 상한") (v2.40.0, ADR-035) |
| `OPENAI_API_KEY` | (CDK 주입, SSM `/bedrock-monitor/openai-api-key` secret) | Bedrock bearer 키(`ABSK-…`) — Mantle 인리전·Global·US CRIS·gptbench 공용. 미설정 시 OpenAI Mantle 채널 전체 skip |
| `OPENAI_US_EAST_1_BASE_URL` / `OPENAI_US_EAST_2_BASE_URL` / `OPENAI_US_WEST_2_BASE_URL` | `https://bedrock-mantle.<region>.api.aws/openai/v1` (CDK 주입) | Mantle 인리전 엔드포인트 (`prober._OPENAI_REGION_ENV`) — 미주입 리전의 채널은 조용히 skip. v2.38.0부터 us-east-2, us-west-2를 쓰는 채널은 없지만(Mantle 인리전 us-east-1 일원화, ADR-033) 리전을 되살릴 때를 위해 주입은 남긴다 |
| `OPENAI_GLOBAL_BASE_URL` | `https://bedrock-runtime.ap-northeast-2.amazonaws.com/openai/v1` (CDK 주입) | OpenAI Global CRIS(`global.openai.*`) 유사 리전 `global` 라우팅 (v2.20.0, ADR-025). 미주입 시 Global 채널 skip |
| `OPENAI_US_BASE_URL` | `https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1` (CDK 주입) | OpenAI US CRIS(`us.openai.*`) 유사 리전 `us` 라우팅 — bedrock-mantle 호스트 미지원, 기존 `OPENAI_API_KEY` bearer 재사용 (v2.25.0, ADR-027). 미주입 시 prober가 US 채널을 조용히 skip |
| `BEDROCK_OPENAI_GPT_6_ASTRA_MODEL_ID` | `openai.gpt-6-astra` (CDK 주입) | GPT-6 Astra Mantle 인리전 native id — Global/US 프로파일 id는 prober가 `global.`/`us.` 접두로 파생 (v2.25.0) |
| `BEDROCK_OPENAI_GPT_6_SOL_MODEL_ID` / `BEDROCK_OPENAI_GPT_6_LUNA_MODEL_ID` | `openai.gpt-6-sol` / `openai.gpt-6-luna` (CDK 주입) | GPT-6 Sol/Luna Mantle 인리전(us-east-1) native id — Global/US 프로파일 id는 prober가 `global.`/`us.` 접두로 파생. 미주입 시 해당 모델 3채널을 조용히 skip하므로 AppServices+Scheduler 양 스택 배포 필수 (v2.27.0, ADR-028) |
| `BEDROCK_OPENAI_GPT_61_SOL_MODEL_ID` | `openai.gpt-6.1-sol` (CDK 주입 — AppServices `backendEnv`와 Scheduler `buildTaskDef` 공용 environment) | GPT-6.1 Sol Mantle 인리전(us-east-1) native id — Global/US 프로파일 id는 prober가 `global.`/`us.` 접두로 파생. 미주입 시 prober와 gptbench가 3채널을 조용히 skip하므로 **양쪽 스택 배포 필수**, 이미지만 배포하면 안 된다 (v2.32.0, ADR-031). Bedrock 서울 in-region 채널(`bedrock:ap-northeast-2:*`)은 리전이 키에 있어 env가 없다 |
| `BEDROCK_OPENAI_GPT_61_TERRA_MODEL_ID` | `openai.gpt-6.1-terra` (CDK 주입 — AppServices `backendEnv`와 Scheduler `buildTaskDef` 공용 environment, jest 고정) | GPT-6.1 Terra Mantle 인리전(us-east-1) native id — Global/US 프로파일 id는 prober가 파생. 미주입 시 prober와 gptbench가 3채널을 조용히 skip하므로 **양쪽 스택 배포 필수** (v2.38.0, ADR-033) |
| `BEDROCK_OPENAI_GPT_62_ASTRA_MODEL_ID` / `BEDROCK_OPENAI_GPT_62_SOL_MODEL_ID` | `openai.gpt-6.2-astra` / `openai.gpt-6.2-sol` (CDK 주입 — AppServices `backendEnv`와 Scheduler `buildTaskDef` 공용 environment, jest 고정) | GPT-6.2 Astra, GPT-6.2 Sol Mantle 인리전(us-east-1) native id — Global/US 프로파일 id는 prober가 파생. 미주입 시 prober와 gptbench가 그 모델 3채널을 조용히 skip하므로 **양쪽 스택 배포 필수** (v2.44.0, ADR-039) |
| `BEDROCK_OPENAI_GPT_56_SOL_MODEL_ID` / `BEDROCK_OPENAI_GPT_56_TERRA_MODEL_ID` / `BEDROCK_OPENAI_GPT_56_LUNA_MODEL_ID` | `openai.gpt-5.6-sol` / `openai.gpt-5.6-terra` / `openai.gpt-5.6-luna` (CDK 주입 — AppServices `backendEnv`와 Scheduler `buildTaskDef` 공용 environment, jest 고정) | GPT-5.6 Sol, Terra, Luna Mantle 인리전(us-east-1) native id — Global 프로파일 id는 prober가 `global.` 접두로 파생(US CRIS 채널은 없다). 미주입 시 prober가 그 모델 2채널을, gptbench가 GPT 5.6 Terra 2채널을 조용히 skip하므로 **양쪽 스택 배포 필수** (v2.17.0 도입, v2.43.0 제거, v2.45.0 복귀 — ADR-040) |
| `GPT_BENCH_RUNS` / `GPT_BENCH_DEADLINE` / `GPT_BENCH_CALL_TIMEOUT` | `10` / `780` / `90` (선택, 미주입) | GPT on AWS 벤치 채널당 호출 수(워밍업 1회 별도) / 사이클 데드라인(초, 모든 갈래가 같은 시각을 공유하고 넘긴 갈래는 자기 남은 채널만 skip — 갈래는 v2.32.1부터 cris와 Mantle 리전마다 한 갈래 — v2.38.0부터 Mantle 리전이 us-east-1 하나라 cris, mantle-us-east-1 두 갈래, v2.32.0은 CRIS와 Mantle 두 갈래) / 호출당 wall-clock 상한(초). 갈래 대기 상한은 데드라인 + 호출 상한 + `LANE_JOIN_GRACE_S`(15초) = 기본 885초다. 대기 상한이 지나면 갈래를 기다리지 않는다 — 이미 큐에 도착한 진행은 모두 저장하고, 진행 중 채널은 끝난 회차를 저장해 `라벨 (run N+)`, 시작하지 못한 채널은 `라벨`로 skip에 보고한다(예외로 멈춘 갈래도 같다). 여유 15초는 최선의 상한이다 — watchdog은 스트림이 붙은 뒤에만 끊을 수 있어 연결, 요청 쓰기, 응답 헤더 대기 구간은 클라이언트 timeout이 상한이다. 합계는 15분(900초) 스케줄보다 작게 유지한다 (`gptbench.py`) |
| `INSIGHTS_CALL_WALL_CLOCK_S` / `INSIGHTS_TASK_BUDGET_S` | `180` / `240` (선택, 미주입) | Insights 요약 호출 1회의 wall-clock 상한(초, 스트리밍 `converse_stream_collect` + `CallWatchdog`) / Insights 스케줄 태스크(CLI) 전체 예산(초, 프로세스 시작부터 — 5분 주기와 겹치지 않게). 한국어와 영어는 동시에 호출하고, 영어가 실패하면 한국어만 저장한다 (`insights_runner.py`, v2.32.2) |
| `HIDDEN_MODEL_PATTERNS` | `(1P),Claude Opus 4.7,Claude Opus 4.6,Claude Sonnet 4.6,Claude Haiku 4.5,GPT 5.4,Claude Fable 5 (,Claude Opus 4.8,GPT 5.5` (v2.45.0 — v2.43.0~v2.44.x는 `GPT 5.6`도 있었다, v2.42.0은 `Claude Opus 4.8,GPT 5.6,GPT 5.5` 없음, v2.39.0~v2.41.x는 `Claude Fable 5 (`도 없음, v2.19.1~v2.38.x는 `(1P)`) | 조회 API에서 숨길 `model_name` 부분 문자열, 쉼표 구분 (`visibility.py`). 괄호도 패턴의 일부다(`Claude Fable 5 (`는 5.1, 5.2 라벨에 걸리지 않는다). 주입하면 기본값 전체를 대신한다. `""` = 전부 노출 (v2.19.1) |
| `AGENTCORE_MEMORY_ID` | (CDK 주입, SSM) | 챗봇 AgentCore Memory ID (`agent/memory.py`) — 미설정 시 Memory 기록 skip |
| `DB_STATEMENT_TIMEOUT_MS` | `30000` | 런타임 쿼리 `statement_timeout` (`database.py`) |
| `BEDROCK_OPTIMIZE_REGION` | `us-east-1` | `/api/prompts/optimize` Bedrock OptimizePrompt 호출 리전 (`routers/prompts.py`) |
| `BACKEND_INTERNAL_URL` | `http://localhost:8000` | frontend `next.config.mjs` `/api/*` rewrite 대상 (로컬 개발용) — 운영은 ALB가 `/api/*`를 backend로 직접 라우팅해 미주입 |

---

## Git

- Remote: `https://github.com/whchoi98/model-monitoring.git`
- Branch: `main`
- 운영 환경: ap-northeast-2 (Seoul). RDS / ECS / ALB / EventBridge 모두 Seoul.
- CloudFront distribution ID: `E3JNKTNZGS3NX2`. Invalidation `/*` 자주 호출.

# ADR-043: OpenAI GPT 6.3 Astra 채널

- **Status**: Accepted
- **Date**: 2026-12-11
- **Related**: ADR-019 (Bedrock Mantle 경로), ADR-027 (GPT 6 Astra, US CRIS), ADR-030 (단가 자동 동기화), ADR-031 (호스트별 벤치 갈래), ADR-033 (Mantle 인리전 us-east-1 일원화), ADR-035 (모델 탐색 일일 검증 런), ADR-039 (GPT 6.2 Astra, GPT 6.2 Sol), ADR-044 (v2.48.0 배포, 2026-12-19), v2.47.0(env 미배포)

## Context

사용자 요청(2026-12-11): "GPT 6.3 ASTAR 추가." Bedrock FM `openai.gpt-6.3-astra`가 있어 GPT 6.3 Astra로 읽었다.
범위는 같은 이름의 직전 모델인 GPT 6.2 Astra(v2.44.0, ADR-039)와 같게 잡았다.

2026-12-11에 호스트 IAM 자격으로 확인했다. 호스트 계정은 운영 계정과 같다. 호출은 단기 Bedrock 토큰
(`aws_bedrock_token_generator.provide_token`, Bearer)과 Responses API 스트리밍으로 했고, 운영 장기 키(`OPENAI_API_KEY`)는 쓰지 않았다.

| 경로 | model | 결과 |
|------|-------|------|
| `list-foundation-models` (서울, us-east-1) | `openai.gpt-6.3-astra` | 두 리전 ACTIVE, `INFERENCE_PROFILE`만 |
| `list-inference-profiles` (서울, us-east-1) | `global.`/`us.openai.gpt-6.3-astra` | 서울은 `global.`만, us-east-1은 `us.`와 `global.` 둘 다 ACTIVE(GPT 6.2 Astra와 같다) |
| Global CRIS (서울 bedrock-runtime `/openai/v1`) | `global.openai.gpt-6.3-astra` | **429** "Too many tokens, please wait before trying again." (2회) |
| US CRIS (us-east-1 bedrock-runtime) | `us.openai.gpt-6.3-astra` | **429** 같은 메시지 (2회) |
| Mantle us-east-1 | `openai.gpt-6.3-astra` | **429** "Rate limit exceeded: tpm (InputTokens)" (2회) |
| 같은 스크립트, 같은 토큰 방식 대조 호출 | GPT 6.2 Astra 세 채널 | 모두 **200** (TTFB / TTFT: Global 441 / 1196ms, US 700 / 1323ms, Mantle 800 / 1373ms) |
| Service Quotas (us-east-1) `L-490FC1B8` Cross-region model inference tokens per minute for GPT-6.3 Astra | — | 적용값 **0**, AWS 기본값 2,000,000, 조정 가능 |
| Service Quotas (us-east-1) `L-1A0A5807` Global cross-region model inference tokens per minute for GPT-6.3 Astra | — | 적용값 **0**, AWS 기본값 2,000,000, 조정 가능 |
| Service Quotas (us-east-1) Mantle 입력 `L-69D02AF3`, 출력 `L-847533F4` | — | 적용값 1,000,000 / 100,000 TPM(그런데도 Mantle 호출은 429) |
| Service Quotas (서울), 2026-12-11 22:18 UTC | — | GPT-6.3 Astra 항목이 없다(적용값 목록과 AWS 기본값 목록 모두) |
| Service Quotas (서울) `L-1A0A5807` Global cross-region model inference tokens per minute for GPT-6.3 Astra, 2026-12-12 02:24 UTC | — | 항목이 생겼다. 적용값 **0**, AWS 기본값 2,000,000, 조정 가능 |
| 할당량 변경 요청 이력 | — | 없다 |

세 채널 모두 429라 **지연 시간, 벤치 요청 형태(`cached_tokens`), 패리티 reasoning 형태(`reasoning_tokens`)를 측정하지 못했다.**
원인은 이 계정에 적용된 교차 리전 할당량이 0 TPM인 것이다. Mantle us-east-1은 적용값이 0이 아닌데도 429였고 그 원인은 확인하지 못했다.

**2026-12-12 다시 확인**: 01:28, 02:08, 02:24 UTC에 세 채널을 두 번씩 호출했고 모두 429였다(오류 문구는 위와 같다). 같은 스크립트의
GPT 6.2 Astra 세 채널은 매번 200이었다. us-east-1의 두 할당량은 그대로 0이고 변경 요청 이력도 없다. 서울에는 전날 없던 `L-1A0A5807`
항목이 생겼고 적용값은 0이다. 글로벌 교차 리전 할당량은 호출하는 리전(source region)의 Service Quotas에서 관리한다
([Global cross-Region inference](https://docs.aws.amazon.com/bedrock/latest/userguide/global-cross-region-inference.html)).
이 프로젝트는 Global 프로파일을 서울에서만 호출하므로 Global 채널에는 서울의 `L-1A0A5807`이, us-east-1에서 호출하는 US 채널에는
us-east-1의 `L-490FC1B8`이 적용된다. us-east-1의 `L-1A0A5807`은 us-east-1에서 Global 프로파일을 호출할 때의 할당량이라 이 프로젝트의
채널과는 관계가 없다. 서울의 GPT 6.2 Astra 글로벌 교차 리전 할당량(`L-F0746FB6`)은 적용값이 10,000,000이다.

**2026-12-18 다시 확인**: 23:35 UTC에 세 채널을 두 번씩 호출했고(호스트 IAM 단기 토큰, Responses API 스트리밍) 모두 429였다. 오류 문구는
Global과 US CRIS가 "Too many tokens, please wait before trying again.", Mantle us-east-1이 "Rate limit exceeded: tpm (InputTokens)"로
위와 같다. 같은 방법으로 호출한 GPT 6.2 Astra 세 채널은 모두 200이었다. us-east-1의 `L-490FC1B8`과 서울의 `L-1A0A5807`은 적용값이 그대로
0이고 두 코드 모두 증가 요청 이력이 없다. 사용자가 같은 날 GPT 6.3 Astra 배포를 대기하기로 했다("GPT 6.3 Astra는 대기 합니다.").
2026-12-19에 v2.48.0 이미지를 배포하면서 이 ADR의 코드는 운영 이미지에 들어갔다. env `BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID`는 배포하지
않아 세 채널이 등록되지 않는다(ADR-044, `docs/runbooks/deploy.md` §5-20과 §5-21).

단가 출처:

- Bedrock agreement offer `offer-o2oyxix362ndg`: `*_standard`(In-Region, Geo CRIS) 8.8 / 44, 캐시 읽기 0.44, 30분 캐시 쓰기 11,
  긴 컨텍스트 17.6 / 66(캐시 0.88, 쓰기 22). `*_global_standard` 8 / 40, 0.4, 10, 긴 컨텍스트 16 / 60(0.8, 20). GPT 6.2 Astra 오퍼와 같은 값이다.
  차원은 40개다: `_standard` 16, `_priority` 8, `_flex` 16. GPT 6.2 Astra 오퍼의 `_ultrafast`는 없다. 파서는 `_standard`로 끝나는 차원만 읽는다.
- 긴 컨텍스트 출력이 짧은 컨텍스트 출력보다 높은 정상값이라 `pricing_sync._plausible_long`이 버리지 않는다.
- OpenAI `pricing.md` "### Standard pricing data"(2026-12-11): `gpt-6.3-astra` $8 / $40, cached input 0.40, 30m write 10, 긴 컨텍스트
  $16 / $60, cached 0.80, 30m write 20.

## Decision

1. **채널 3개 추가(활성 53 → 56)** — `openai:global:global.openai.gpt-6.3-astra`, `openai:us:us.openai.gpt-6.3-astra`,
   `openai:us-east-1:openai.gpt-6.3-astra`(라벨 `OpenAI GPT 6.3 Astra (Global|US|us-east-1)`). `prober._OPENAI_MODEL_SPECS`의 첫 항목이다.
   env는 `BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID=openai.gpt-6.3-astra` 하나이고(AppServices `backendEnv`, Scheduler `buildTaskDef`, jest 고정)
   Global, US 프로파일 id는 prober가 파생한다. 1P 스펙은 추가하지 않는다.
   활성 56 = Bedrock 19(Global 8, US 9, 서울 in-region 2) + Claude Platform on AWS 7 + OpenAI 30(Mantle us-east-1 11, Global 11, US 8).
2. **이름 충돌 없음** — `"gpt-6.3-astra"`는 `"gpt-6.2-astra"`, `"gpt-6-astra"`와 서로 포함하지 않는다. 라벨 `"GPT 6.3 Astra"`도
   `"GPT 6.2 Astra"`, `"GPT 6 Astra"`와 서로 포함하지 않아 `FAMILY_ORDER`와 `FAMILY_FALLBACK`의 includes 매칭이 겹치지 않는다.
   기본 숨김 패턴에도 걸리지 않는다.
3. **`FAMILY_ORDER` 20개** — "Ergo 1.0" 다음, "GPT 6.2 Astra" 앞에 "GPT 6.3 Astra"(백엔드 `pricing_sources`, 프런트 `sortModels` 바이트 동일).
4. **단가** — `SEED`(CP 제외 46 → 49), `OPENAI_LIST_SEED` + `openai-list:gpt-6.3-astra`(10 → 11), `_OPENAI_EXTRA`, `_OPENAI_LIST_EXTRA`,
   `SEED_SOURCE_DATES`에 오퍼 확인일 2026-12-11. 오퍼 FM 17 → 18, 단가 채널 63 → 67(활성 56 + OpenAI 공식 가격 11),
   `/pricing` 패밀리 19 → 20, 참고 자료 22 → 23(오퍼 18).
5. **패리티** — `_REASONING_MARKERS`는 그대로다(`gpt-6` 미포함 규칙). `reasoning_tokens`를 측정하지 못했으므로 호출이 되면 다시 확인한다.
   `_NO_FORCED_TOOL_CHOICE_MARKERS`도 그대로다. OpenAI 채널은 카탈로그에서 자동으로 패리티에 들어온다.
6. **GPT on AWS 벤치** — GPT 6.2 Astra와 같게 벤치에도 넣는다. `_BENCH_SPECS` 끝에 둔다(데드라인 컷이 신규 채널부터 떨어진다).
   23 → 26채널(Mantle us-east-1 9 + CRIS 17 = Global 9 + US 8), 로그 `GPT bench lanes: cris=17 mantle-us-east-1=9`, 사이클당 260행.
   `routers/gptbench.fam_rank`는 6.3 Astra 0, 6.2 Astra 1, 6.2 Sol 2, 6.1 Sol 3, 6.1 Terra 4, Astra 5, Sol 6, Luna 7, 5.6 Terra 8.
7. **모델 탐색** — 예제는 백엔드가 채널에서 만든다(ADR-035). 채널마다 Responses 예제 1건이라 일일 런은 89 → 92건이다.
8. **화면**
   - GPT on AWS: `FAMILY_GROUPS` GPT 6.x 세대가 여덟 열(6.3 Astra, 6.2 Astra, 6.2 Sol, 6.1 Sol, 6.1 Terra, Astra, Sol, Luna)이다.
     열이 6개 이상인 묶음의 배치 규칙(md 2열, lg 3열, 1480px부터 4열)은 그대로이고 8열은 4 + 4 두 줄이 된다.
     e2e가 1100px과 1479px 3 + 3 + 2, 1480px과 1800px 4 + 4, 1480px 카드 폭 300px 이상을 고정한다.
   - 선 패턴은 9종이다. 기존 여덟 패턴은 그대로 두고 6.3 Astra는 짧은 파선 둘 묶음 `"4 3 4 9"`(주기 20px)를 쓴다.
   - `familyOf`의 정규식에 `6\.3 Astra`를 더했다. "GPT 6.3 Sol", "GPT 6.3 Astral", "GPT 6.31 Astra"는 모르는 family다.
   - `StreamingView` 배지는 green-700, green-800, lime-950이고 `extractModelName`은 `gpt-6.3-astra` 분기가 맨 앞이다.
9. **추세 차트 색**
   - 연두 계열이다(Global `#9dff00` 실선, US `#ddf1c6` 파선, us-east-1 `#4d7000` 일점쇄선, 같은 패턴 최근접 ΔE 19.6, 15.4, 15.6,
     Lab 색조 차이 7.2°).
   - `FAMILY_FALLBACK`에 `["GPT 6.3 Astra", "#9dff00"]`.
   - `TrendChart.test.ts`가 세 시리즈의 같은 패턴 ΔE 15 이상, 카드 대비 하한, Global 실선(계열 기본 선택)과 CP Sonnet 5.5의 거리,
     패밀리 안 세 단계(ΔE 12 이상)와 색조 범위 10° 미만을 고정한다.
10. **배포는 할당량이 생긴 뒤에 한다** — 코드와 문서는 v2.47.0에 넣고, 운영 배포는 아래 "배포 조건"이 맞을 때 한다.

## Alternatives

- **할당량이 생길 때까지 코드 추가를 미루기** — 요청이 추가이고 단가, 프로파일, 오퍼는 확인됐다. 코드는 넣고 배포만 미룬다.
  env가 없으면 세 채널이 등록되지 않으므로 코드 병합만으로는 운영이 바뀌지 않는다.
- **벤치에서 제외** — GPT 6.2 Astra의 전례를 따라 넣었다. 추가 비용은 캐시 읽기 단가 기준 추정으로 하루 약 $79다
  (GPT 6.2 Astra와 단가가 같다 — 채널당 11호출 × 96사이클 × 약 55.8k 캐시 토큰). 줄이려면 `_BENCH_SPECS`의 마지막 줄을 뺀다.
- **추세 차트 색**
  - 격자 탐색에서 실선 자리(Global)는 연두, 회갈색, 연보라 구간만 같은 패턴 ΔE 15 이상이 나왔다.
  - 회갈색은 GPT 6.2 Sol(주황, 갈색, 살구색)과 Haiku 5.5(적갈색)의 계열과 겹쳐 보이고, 연보라는 Sonnet 계열의 남보라와 겹쳐 보인다.
  - 연두는 패턴이 다른 두 선과 색만으로는 가깝다: GPT 5.6 Terra us-east-1(라임 일점쇄선)과 ΔE 7.0, Nova US(라임 파선)와 11.3.
    선 패턴이 달라 구분된다. 두 선과도 15 이상 떨어지는 초록 실선은 탐색에서 나오지 않았다.
- **벤치 선 패턴** — 가장 새 모델에 실선을 주고 GPT 6.2 Astra의 패턴을 바꾸는 안은 7일 추세에서 기존 선의 모양이 바뀌어 기각했다.

## Consequences

- AutoProber 한 사이클의 OpenAI 호출이 27 → 30회, 벤치는 사이클당 23 → 26채널 × 11호출, ExplorerVerify 1런 3건, 패리티 런 3행이 는다.
  Claude 쪽(CP 호출 수, `/claude-features`, `/prompts`)은 변하지 않는다.
- 새 env가 하나라 이미지와 함께 AppServices, Scheduler 두 스택을 digest 고정 CDK로 배포한다. 이미지만 배포하면 3채널이 조용히 빠진다.
  IAM 변경은 없다.
- **배포 조건** — 아래가 맞기 전에 배포하면 세 채널이 매 회차 오류 행만 남긴다.
  - Service Quotas의 적용값이 0보다 크다: US 채널은 us-east-1의 `L-490FC1B8`, Global 채널은 서울의 `L-1A0A5807`.
  - 세 채널의 단건 호출이 200이다(Mantle us-east-1 포함).
  - 조건 전에 배포했을 때 생기는 일(코드에서 읽은 것이고 운영에서 본 것은 아니다): AutoProber는 일시 429로 보고 2, 4, 8초 간격으로
    세 번 다시 부른 뒤 오류 행을 남긴다(`_should_retry_probe`). 벤치는 채널마다 11호출이 429로 끝난다. 대시보드의 확인 필요 수가 3 늘고
    신뢰성 화면의 GPT 6.3 Astra 성공률이 0%가 된다.
- 배포 뒤 확인할 것(이 ADR을 쓴 시점에는 배포하지 않았다):
  - `/api/models`는 56개, `/api/auto-probe/latest`의 `openai:` 행은 30개여야 한다.
  - 벤치 로그는 `GPT bench lanes: cris=17 mantle-us-east-1=9`, rows 260(`GPT_BENCH_RUNS` 10)이어야 한다.
  - PricingSync 로그는 `67 active channels`여야 한다. 첫 동기화는 새 채널이 없던 스냅샷과 비교하므로 `/pricing` 변경 목록에 신규 채널 4건
    (3채널 + OpenAI 공식 가격 1)이 한 번 나온다.
  - 운영 장기 키(`OPENAI_API_KEY`)의 첫 회차에서 세 채널이 success인지 본다. GPT 6.2 때는 Mantle us-east-1 첫 회차가
    401 "subscription is being set up"과 timeout이었고 다음 회차부터 성공했다(ADR-039).
- 남은 일:
  - Service Quotas 상향 요청(us-east-1 `L-490FC1B8`, 서울 `L-1A0A5807`). Mantle us-east-1의 429 원인 확인.
  - 호출이 되면 지연 시간 단건, 벤치 요청 형태(둘째 호출 `cached_tokens`), 패리티 reasoning 형태(`reasoning_tokens`)를 측정하고
    `reasoning_tokens`가 0보다 크면 `_REASONING_MARKERS`를 고친다.
  - 벤치 `cris` 갈래가 15 → 17채널이다. 14채널일 때 갈래 소요는 중앙값 381초, 최대 539초였고 데드라인은 780초다. 배포 뒤 갈래 소요를 본다.
  - OpenAI `pricing.md`의 "30m write" 열 이름 드리프트(ADR-033 후속)는 그대로다. `tests/fixtures/pricing/openai_pricing_20261211.md`도
    `cache_write`, `long_cache_write`를 None으로 읽는 현재 동작을 고정한다. 저장된 seed 값(문서의 30m write)은 남는다.
  - README의 아키텍처 그림과 인포그래픽(`docs/images/architecture/`, 생성기 `scripts/readme-art`)에는 GPT 6.3 Astra가 없다
    (2026-12-19에 v2.48.0 운영 기준 54채널, 패밀리 19개로 다시 만들었다). 운영 구성을 표현한 그림이라 env를 배포한 뒤에 다시 만든다. 인포그래픽은 패밀리 행이 20개가 되어 행 높이를 다시 맞춰야 한다.

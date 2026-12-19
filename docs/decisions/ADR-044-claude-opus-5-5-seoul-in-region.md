# ADR-044: Claude Opus 5.5 서울 In-Region 채널

- **Status**: Accepted
- **Date**: 2026-12-18
- **Related**: ADR-028 (Claude Opus 5.5), ADR-030 (단가 자동 동기화), ADR-031 (Bedrock 서울 In-Region 채널), ADR-035 (모델 탐색 일일 검증 런), ADR-043 (GPT 6.3 Astra, v2.47.0, env 미배포), v2.48.0(2026-12-19 배포)

## Context

사용자 요청(2026-12-18): AWS What's New 글 주소와 "추가."
글은 2026-12-18에 게시된 "Amazon Bedrock adds Claude Opus 5.5 in-region support in South Korea (Seoul)"이다
(<https://aws.amazon.com/ko/about-aws/whats-new/2026/12/bedrock-claude-opus-5-5-seoul/>). 서울 리전에서 Claude Opus 5.5 추론을
in-region으로 제공한다는 내용이고, 모델 id와 추론 프로파일 id는 글에 없다. 이 요청을 "Claude Opus 5.5의 서울 in-region 채널을
모니터링에 추가한다"로 읽었다. Opus 5.5는 v2.27.0(ADR-028)부터 Global, US, Claude Platform on AWS 세 채널로 모니터링하고 있었다.
서울 평문 FM id는 on-demand로 호출할 수 없었다. 2026-09-30 확인에서 서울의 `ON_DEMAND` Claude 모델은 Opus 5와 Sonnet 5뿐이었다(ADR-031).

2026-12-18에 호스트 IAM 자격으로 확인했다. 호스트 계정은 운영 계정과 같다.

| 경로 | 대상 | 결과 |
|------|------|------|
| `list-foundation-models` (서울) | `anthropic.claude-opus-5-5` | ACTIVE, `ON_DEMAND`와 `INFERENCE_PROFILE` (2026-09-30 확인에서는 `ON_DEMAND`가 아니었다, ADR-031) |
| 같은 호출 | 다른 Claude 5.x | Opus 5, Sonnet 5는 `ON_DEMAND` 포함(v2.32.0과 같다). Sonnet 5.5, Haiku 5.5, Fable 5.2, Fable 5.1은 `INFERENCE_PROFILE`만 |
| `list-inference-profiles` (서울) | Opus 5.5 | `global.anthropic.claude-opus-5-5`뿐이다. Geo 프로파일은 없다 |
| `converse_stream` (서울 bedrock-runtime, 평문 FM id) | `anthropic.claude-opus-5-5` | **200**, TTFB 466ms, 첫 토큰 467ms, 입력 18과 출력 4 토큰 (1회) |
| `converse` + `temperature` 0.5 | 같음 | **400** "`temperature` is deprecated for this model." |
| `converse` + `toolChoice` tool, any | 같음 | **400** `tool_choice: type "tool" and "any" are not supported for this model.` |
| `converse` + `toolChoice` auto | 같음 | **200**, `stopReason` `tool_use` |
| `invoke_model` (Messages 본문) | 같음 | **200**, 응답의 `model`은 `claude-opus-5-5`, `service_tier`는 `standard` |
| `parity.runner._execute`의 `json_schema`, `strict_tool_use` (converse, invoke_model, 각 1회) | 같음 | 네 셀 모두 **supported**. `json_schema`는 스키마의 키 `city`만 돌려줬다 |
| `list-foundation-model-agreement-offers` (us-east-1) | `anthropic.claude-opus-5-5` | 오퍼 `offer-7sp77cpl4rveu`, rate card 10개 항목 |

temperature와 forced tool_choice 결과는 Global, US 채널과 같다(v2.27.0, 2026-09-23 측정).

구조화 출력 결과는 서울의 다른 두 in-region 채널과 다르다. 서울 Opus 5와 Sonnet 5는 2026-10-20에 `output_config.format`과 도구 `strict`를
400 "Extra inputs are not permitted"로 거부했다(v2.34.0, `backend/parity/CLAUDE.md`). 그 두 채널은 이번에 다시 호출하지 않았다.
패리티 카탈로그는 이 셀들을 사전 판정하지 않고 런마다 프로브하므로 코드 규칙은 이 차이와 관계가 없다.

오퍼의 rate card 형식이 바뀌어 있었다. 2026-09-26 fixture는 리전 접두(`APN2_`, `USE1_` 등)가 붙은 50개 항목이었고 `APN2_`에는 Global
항목만 있어서 서울 in-region 단가를 읽을 수 없었다. 2026-12-18 응답은 리전 접두가 없는 10개 항목이다.

| 항목 | Global (`*_global_standard`) | Standard (`*_standard`) |
|------|------------------------------|--------------------------|
| 입력 / 출력 (USD per 1M tokens) | 4 / 20 | 4.4 / 22 |
| 캐시 읽기 | 0.2 | 0.22 |
| 5분 캐시 쓰기 | 5 | 5.5 |
| 1시간 캐시 쓰기 | 8 | 8.8 |

## Decision

1. **채널 1개를 더한다.** 키 `bedrock:ap-northeast-2:anthropic.claude-opus-5-5`, 라벨 `Bedrock Claude Opus 5.5 (ap-northeast-2)`.
   v2.32.0(ADR-031)의 키 형식과 라벨 규칙 그대로다. `prober.AVAILABLE_MODELS`의 In-Region 블록 맨 앞에 둔다(블록 순서는 Opus 5.5,
   Opus 5, Sonnet 5로 최신 모델 먼저).
2. **판정 규칙은 바꾸지 않는다.** 키 전체 문자열에 기존 substring 규칙이 적용된다.
   - `prober._REASONING_MODEL_PATTERNS`의 `"opus-5"`: temperature를 보내지 않는다.
   - `parity.catalog._NO_FORCED_TOOL_CHOICE_MARKERS`의 `"opus-5-5"`: tool_use 프로브를 auto와 지시문으로 대체한다. 서울 Opus 5와
     Sonnet 5 행은 forced tool_choice를 그대로 쓴다(키에 `opus-5-5`가 없다).
   - 패리티 surface는 `converse`와 `invoke_model` 둘이다(ADR-031 결정 D1, `messages_mantle`은 us-east-1 호출이라 뺀다).
   - 모델 탐색 예제는 Converse, InvokeModel, Messages 3건이고 리전은 키의 `ap-northeast-2`, 모델 id는 평문 FM id다.
   - 안정성 화면의 채널은 `Bedrock ap-northeast-2`, 단가 채널은 `inregion:ap-northeast-2`다.
3. **단가는 같은 오퍼의 Standard 값을 쓴다.** `pricing_seed._CLAUDE["anthropic.claude-opus-5-5"]`의 채널 튜플에 `"ap-northeast-2"`를
   더한다. seed 값은 입력 4.4, 출력 22, 캐시 읽기 0.22, 5분 캐시 쓰기 5.5, 1시간 캐시 쓰기 8.8로 US 채널과 같다. 리전 접두가 없는
   rate card에서 in-region 채널은 접두 없는 Standard 항목을 읽는다(`pricing_parsers._order_for`, 코드 변경 없음).
   `SEED_SOURCE_DATES`에 이 오퍼의 확인일 2026-12-18을 더한다. 서울 in-region 값은 이날 오퍼에서 처음 확인했기 때문이다.
   2026-12-18 응답을 `backend/tests/fixtures/pricing/offers_claude-opus-5-5_20261218.json`으로 둔다.
4. **프론트엔드는 색 두 곳만 더한다.** `TrendChart.MODEL_COLORS`에 `#ff3385`(일점쇄선), `StreamingView`에 `bg-red-900`.
   추세 차트 색은 같은 선 패턴의 다른 채널과 CIEDE2000 18.7 이상, 같은 패밀리의 다른 세 채널과 14.1 이상 떨어진다.
   정렬(`sortModels.ts`), 모델 선택 묶음(`ModelSelector.tsx`), 모델 탐색(`modelExplorer.ts`)은 규칙이 일반형이라 바꾸지 않는다.
5. **`/claude-features`는 그대로 둔다.** 대표 7모델과 1,365셀, `CATALOG_VERSION`이 그대로다(ADR-031의 "하지 않은 것"과 같은 이유로
   서울 in-region 변형을 두지 않는다).
6. **CDK는 주석만 고친다.** 새 env가 없고 IAM도 그대로다. 두 스택의 `arn:aws:bedrock:*::foundation-model/*`이 서울 FM을 이미 허용한다.
7. **v2.48.0으로 낸다.** 아직 커밋과 배포를 하지 않은 v2.47.0(GPT 6.3 Astra, ADR-043) 작업 트리 위에 올렸다.

## Alternatives

- **v2.47.0에 합친다**: 하지 않았다. v2.47.0은 문서와 ADR-043까지 끝난 상태에서 할당량 때문에 배포를 기다리고 있고, 이번 채널은
  그 이유와 관계가 없다. 릴리스를 나누면 변경 기록도 나뉜다.
- **서울 Geo 프로파일 채널을 둔다**: 서울에는 Opus 5.5의 Geo 프로파일이 없다(`global.` 프로파일뿐이다).
- **추세 차트 색을 빨강으로 둔다**: 같은 선 패턴과는 17.6까지 떨어졌지만 이 패밀리의 US 파선, CP 점선과 4~9라 범례에서 구분하기 어렵다.
- **`/claude-features`에 서울 변형을 더한다**: 런 형태와 카탈로그 버전이 바뀐다. 요청 범위 밖이다.

## Consequences

| 항목 | v2.47.0 코드 | v2.48.0 코드 | 결정 시점의 운영 (v2.46.1) |
|------|--------------|--------------|----------------|
| 활성 채널 | 56 | 57 (Bedrock 20 + Claude Platform on AWS 7 + OpenAI 30) | 53 |
| Bedrock 채널 | 19 | 20 (Global 8 + US 9 + 서울 in-region 3) | 19 |
| 서울 in-region 채널 | 2 | 3 (Opus 5.5, Opus 5, Sonnet 5) | 2 |
| AutoProber 사이클당 행 | 56 | 57 | 53 |
| 모델 탐색 예제 | 92 | 95 | 89 |
| 단가 채널 (활성 + OpenAI 공식 가격) | 67 | 68 | 63 |
| 패리티 런 셀 (프로브) | 2,400 (1,450) | 2,440 (1,473) | — |
| 패밀리, `/pricing` 참고 자료, 오퍼 FM | 20, 23, 18 | 그대로 | — |
| GPT 벤치 채널, `/claude-features` 셀 | 26, 1,365 | 그대로 | — |

- (+) Opus 5.5를 Bedrock Global, Bedrock US, Claude Platform on AWS, 서울 in-region 네 경로로 비교한다. Opus 5와 채널 구성이 같아진다.
- (+) 코드 변경은 `AVAILABLE_MODELS` 한 줄, 단가 seed 두 곳, 색 두 곳이다. ADR-031의 키 형식이 FM을 더하는 경우에도 그대로 쓰였다.
- 패리티 화면에서 서울 세 행의 `json_schema`, `strict_tool_use` 판정이 다르게 나올 것으로 본다(Opus 5.5 supported, Opus 5와 Sonnet 5 unsupported).
  Opus 5와 Sonnet 5의 현재 값은 확인하지 않았으므로 추정이다.
- (−) Opus 5.5 호출이 는다. AutoProber는 5분마다 1회, ParityRun은 12시간마다 프로브 23셀, ExplorerVerify는 하루 3건이다.
- 테스트: `backend/tests/test_opus55_inregion_catalog.py`(13건)가 이 결정을 고정한다. 백엔드 `pytest` 2,013건 통과(18건 건너뜀),
  프론트엔드 `vitest` 426건, CDK `jest` 115건, 브라우저 회귀(`e2e/visibility.spec.ts`, `e2e/channel-labels.spec.ts`, Chromium) 8건 통과.

**2026-12-19에 배포했다(UTC 00:01:45부터 00:05:27까지).** 사용자가 2026-12-18에 "커밋, 푸쉬, 배포. GPT 6.3 Astra는 대기 합니다."라고
지시했다. 운영은 v2.48.0, 54채널이다(Bedrock 20 = Global 8 + US 9 + 서울 in-region 3, Claude Platform on AWS 7, OpenAI 27). 이미지 태그는
`v64a9bee`이고 브랜치 `feat/claude-opus-5-5-seoul`에서 빌드했다(backend는 커밋 `64a9bee`, frontend는 `frontend/` 트리가 같은 한 커밋 앞 `2b1425b`). 배포할 때는 main 병합과 태그가 없었고 같은 날 PR #94로 main에 병합했다(태그는 만들지 않았다).

v2.48.0 자체에는 CDK 변경과 DB 변경이 없다. 다만 v2.48.0은 v2.47.0 위에 있어서
현재 `cdk/`로 배포하면 v2.47.0의 CDK 변경(GPT 6.3 Astra 모델 id env)이 함께 배포되어 GPT 6.3 Astra 세 채널도 등록된다. 그래서 digest 고정
CDK(`BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`)를 v2.46.1의 `cdk/`(커밋 `0592668`)로 배포했다. `cdk diff`의 변경은
task definition 9개의 이미지 교체뿐이었고 GPT 6.3 Astra 세 채널은 등록되지 않았다. 배포 직후 `/api/models`가 54개였고 그중 서울 키가 1개,
GPT 6.3 Astra 키가 0개였다. 이 경로는 배포 전에 적어 둔 두 경로(두 릴리스를 함께 배포, 서울 채널을
먼저 배포)와 다른 셋째 경로이고 앞의 두 경로는 실행한 적이 없다(`docs/runbooks/deploy.md` §5-21). 배포 기록은
`docs/reviews/2026-12-19-v248-deployment.md`에 있다.

위 표의 운영 컬럼은 결정 시점(v2.46.1)의 값이다. 배포 뒤 운영은 AutoProber 사이클당 54행, 모델 탐색 예제 92건, 단가 채널 64개,
GPT 벤치 23채널이다. 2026-12-19 배포 뒤에 운영에서 확인한 값이고 자세한 결과는 배포 기록에 있다.

### 남은 일

- 배포는 2026-12-19에 했다. 배포 후 확인(`docs/runbooks/deploy.md` §5-21)의 결과는 배포 기록에 적는다. 문서의 v2.48.0 미배포 문구는
  배포 뒤에 고쳤고 GPT 6.3 Astra env의 미배포 문구는 남겼다.
- 2026-12-19에 PR #94로 main에 병합했다(v2.47.0 커밋도 이 PR에 들어 있다). 태그 `v2.47.0`과 `v2.48.0`은 만들지 않았다.
- README 그림(`docs/images/architecture/`)은 2026-12-19에 운영 기준으로 다시 만들었다(사용자 요청). `scripts/readme-art/glance.py`의
  `CLAUDE` 행렬 Opus 5.5 행에 서울 in-region 칸을 더했고 채널 합계 54, 컬럼 합계(7, 18, 16, 13), `T`의 수치(사이클당 54행, 예제 92건,
  단가 채널 64개)다. README 스크린샷 18장도 같은 날 운영 v2.48.0 화면에서 다시 캡처했다. GPT 6.3 Astra env를 배포하면 채널 합계 57,
  컬럼 합계(7, 19, 17, 14), `T`의 수치(사이클당 57행, 예제 95건, 단가 채널 68개)로 다시 만든다.
- 서울 in-region 채널의 CountTokens는 미지원이다. 2026-12-19에 패리티 프로브 `count_tokens`를 Converse와 InvokeModel에서 한 번씩 실행했고
  둘 다 `ValidationException`("The provided model doesn't support counting tokens")이었다(v2.32.0의 Opus 5, Sonnet 5도 미지원이었다).

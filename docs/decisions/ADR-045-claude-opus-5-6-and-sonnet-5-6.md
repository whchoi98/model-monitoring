# ADR-045: Claude Opus 5.6, Claude Sonnet 5.6 (Bedrock Global, Bedrock US, Claude Platform on AWS)

- **Status**: Accepted
- **Date**: 2026-12-21
- **Related**: ADR-026 (Claude API 기능 검증 매트릭스), ADR-028 (Claude Opus 5.5), ADR-030 (단가 자동 동기화), ADR-031 (Sonnet 5.5, 서울 In-Region 채널), ADR-035 (모델 탐색 일일 검증 런), ADR-036 (Claude Fable 5.2), ADR-043 (GPT 6.3 Astra, env 미배포), ADR-044 (Opus 5.5 서울 In-Region), v2.49.0(2026-12-22 배포)

## Context

사용자 요청(2026-12-21): AWS What's New 글 주소와 "1P 도 추가".
글은 2026-12-21에 게시된 "Claude Sonnet 5.6 and Claude Opus 5.6 are now available on AWS"다
(<https://aws.amazon.com/ko/about-aws/whats-new/2026/12/claude-sonnet-opus-5-6-aws/>). 두 모델을 Amazon Bedrock과 Claude Platform on AWS에서
쓸 수 있다는 내용이고 모델 id, 리전, 단가, 한도는 글에 없다.

이 요청을 "Claude Opus 5.6과 Claude Sonnet 5.6을 모니터링에 추가하고 Claude Platform on AWS 채널도 함께 추가한다"로 읽었다.
"1P"를 Claude Platform on AWS 채널(`anthropic:*`)로 읽은 것은 작성자의 해석이다. 이 저장소에서 사용자가 2026-11에 "1P만 해당"이라고 한 말이
Claude Platform on AWS 채널에 적용됐고(월간 사용량 상한, `ANTHROPIC_CP_PROBE_INTERVAL_S`), OpenAI 1P 직접 채널은 v2.19.1부터 숨겨져 있다.

2026-12-21에 호스트 IAM 자격으로 확인했다. 호스트 계정은 운영 계정과 같다. Claude Platform on AWS 키는 SSM에서 프로세스 메모리로만 읽었다.

| 경로 | 대상 | 결과 |
|------|------|------|
| `list-inference-profiles` (서울, us-east-1) | 두 모델 | `global.anthropic.claude-opus-5-6`, `global.anthropic.claude-sonnet-5-6`은 두 리전에서 ACTIVE. `us.` 프로파일은 us-east-1에서 ACTIVE |
| `list-foundation-models` (서울, us-east-1) | `anthropic.claude-opus-5-6`, `anthropic.claude-sonnet-5-6` | 두 리전 모두 `INFERENCE_PROFILE`만 지원한다. 평문 FM id의 on-demand 호출 경로는 없다 |
| `converse_stream` (Global은 서울, US는 us-east-1) | 프로파일 4개 | 모두 **200**, 첫 토큰 0.91초에서 1.27초(각 1회) |
| `converse` + `temperature` | 같음 | **400** `The model returned the following errors: The provided request is not valid` |
| `converse` + `toolChoice` tool, any | 같음 | **400**, 같은 문구 |
| `converse` + `toolChoice` auto | 같음 | **200** |
| Claude Platform on AWS `/v1/models` | 전체 목록 | 16개 id, `claude-sonnet-5-6`과 `claude-opus-5-6`이 맨 앞. 입력 1M, 출력 128K |
| Claude Platform on AWS Messages (스트리밍) | `claude-opus-5-6`, `claude-sonnet-5-6` | **200**. `temperature` 400, `tool_choice` tool과 any 400(파라미터 이름이 오류에 나온다), auto 200 |
| Bedrock Mantle us-east-1 `/anthropic` | `anthropic.claude-opus-5-6`, `anthropic.claude-sonnet-5-6` | **404** `not_found_error`. 같은 호출에서 `anthropic.claude-opus-5-5`와 `anthropic.claude-sonnet-5`는 200 |
| OptimizePrompt (us-east-1) | 두 FM id | **200**, `analyzePromptEvent`와 `optimizedPromptEvent` |
| `list-foundation-model-agreement-offers` (us-east-1) | 두 FM id | Opus 5.6 `offer-c24yh67zxp4hm`, Sonnet 5.6 `offer-fzx3gfvft66rs`. rate card는 리전 접두 없는 14개 항목(배치 4개 포함) |
| Anthropic 가격 문서 (`pricing.md`) | 두 모델 행 | 아래 표의 Claude Platform on AWS 값 |

단가(USD per 1M tokens)는 두 모델 모두 같은 계열의 5.5 모델과 같다.

| 항목 | Opus 5.6 Global, Claude Platform on AWS | Opus 5.6 US | Sonnet 5.6 Global, Claude Platform on AWS | Sonnet 5.6 US |
|------|------|------|------|------|
| 입력 / 출력 | 4 / 20 | 4.4 / 22 | 2 / 10 | 2.2 / 11 |
| 캐시 읽기 | 0.2 | 0.22 | 0.1 | 0.11 |
| 5분 캐시 쓰기 | 5 | 5.5 | 2.5 | 2.75 |
| 1시간 캐시 쓰기 | 8 | 8.8 | 4 | 4.4 |

Bedrock Converse의 오류 문구가 이전 모델과 다르다. Opus 5.5까지는 Converse도 거부한 파라미터를 문구에 적었다
("`temperature` is deprecated for this model."). 두 5.6 모델은 Converse에서 모델 쪽 검증 실패를 모두 위 표의 일반 문구로 돌려준다.
`temperature`, forced `toolChoice`, 잘못된 effort 값, `thinking.type.enabled`가 같은 문구였다. InvokeModel, bedrock-runtime Messages API,
Claude Platform on AWS는 파라미터 이름을 적는다.

## Decision

1. **채널 6개를 더한다.** 모델마다 Bedrock Global, Bedrock US, Claude Platform on AWS 세 채널이다. Fable 5.2(ADR-036)와 같은 구성이다.

   | 키 | 라벨 | 호출 리전 |
   |----|------|-----------|
   | `global.anthropic.claude-opus-5-6` | Bedrock Claude Opus 5.6 (Global) | ap-northeast-2 |
   | `us.anthropic.claude-opus-5-6` | Bedrock Claude Opus 5.6 (US) | us-east-1 |
   | `anthropic:claude-opus-5-6` | Anthropic Claude Opus 5.6 (US) | Claude Platform on AWS |
   | `global.anthropic.claude-sonnet-5-6` | Bedrock Claude Sonnet 5.6 (Global) | ap-northeast-2 |
   | `us.anthropic.claude-sonnet-5-6` | Bedrock Claude Sonnet 5.6 (US) | us-east-1 |
   | `anthropic:claude-sonnet-5-6` | Anthropic Claude Sonnet 5.6 (US) | Claude Platform on AWS |

   패밀리 순서는 새 모델이 같은 계열의 5.5 앞이다(`FAMILY_ORDER` 22개, 백엔드와 프론트엔드가 같은 목록).
2. **서울 in-region 채널은 두지 않는다.** 두 FM 모두 서울에서 `INFERENCE_PROFILE`만 지원한다.
3. **프로버.** `_ANTHROPIC_TARGETS`에 `opus-5-6`, `sonnet-5-6`을 각각 `opus-5-5`, `sonnet-5-5` 앞에 둔다. substring 매칭이라 긴 이름이 먼저다.
   `_REASONING_MODEL_PATTERNS`는 그대로다. 기존 `"opus-5"`, `"sonnet-5"`가 새 id에 적용되어 temperature를 보내지 않는다.
4. **패리티.** `_NO_FORCED_TOOL_CHOICE_MARKERS`에 `opus-5-6`, `sonnet-5-6`을 더한다. tool_use 프로브를 auto와 지시문으로 실행한다.
   Bedrock 채널의 surface는 `converse`, `invoke_model`, `messages_mantle`이고 Claude Platform on AWS 채널은 `messages`다.
   `messages_mantle` 셀은 Mantle이 두 모델을 서빙하지 않아 404로 판정된다.
5. **단가.** `pricing_sources`에 두 FM과 두 Claude Platform on AWS 타깃을 더하고, `pricing_seed`에 위 표의 값을 넣는다. 오퍼 두 개의
   `SEED_SOURCE_DATES`는 2026-12-21이다. 파서는 바꾸지 않는다. 접두 없는 rate card를 이미 읽고 배치 항목은 건너뛴다.
   오퍼 응답 두 개와 2026-12-21의 Anthropic 가격 문서를 `backend/tests/fixtures/pricing/`에 둔다(`offerToken`, 약관 항목은 뺐다).
6. **`/claude-features` 대표 모델에 두 모델을 더한다(7개에서 9개).** Fable 5.2 때와 같은 범위다(ADR-036). `CATALOG_VERSION`은 `2026-12-21`,
   런은 1,755셀이다(프로브 1,308, 호출 없이 판정 447). Mantle surface는 두 모델 모두 측정 불가로 두고 사유(404, 측정일)를 적는다.
   advisor 짝은 Opus 5.6이 자기 자신, Sonnet 5.6이 Opus 5.6이다. 이 범위를 넣은 것은 작성자의 판단이다. 하루 390셀이 늘고 그중 Claude
   Platform on AWS surface 호출이 월간 사용량에 더해진다. 빼려면 `claude_features.catalog.MODELS`의 두 항목을 지우고 `CATALOG_VERSION`을 되돌린다.
7. **사유를 알 수 없는 Converse 거부는 `inconclusive`로 판정한다.** `engine.is_generic_model_rejection()`이 위 일반 문구를 찾는다.
   `probe_effort`의 음성 대조(잘못된 effort 값)와 `probe_extended_thinking`은 거부 문구에 파라미터 이름이 있을 때만 판정하고, 일반 문구면
   `inconclusive`(판정 없음)로 기록한다. 규칙을 그대로 두면 두 모델의 `effort × bedrock_converse`가 `broken`, `extended_thinking × bedrock_converse`가
   `unsupported`와 drift로 매일 기록된다. 원인은 모델 기능이 아니라 Converse 오류 문구다. 이 판정 변경도 작성자의 판단이다.
8. **프론트엔드.** `sortModels.ts`의 `FAMILY_ORDER`, 추세 차트 색 6개와 `FAMILY_FALLBACK`, Comparison Lab 배지와 `extractModelName` 분기,
   `/prompts` 최적화 대상 4개(Global, US), `/claude-features` 주석. 추세 차트 색은 아래와 같다. 같은 선 패턴의 다른 모델과 CIEDE2000 15 이상,
   패밀리 안에서 12 이상, 카드 배경 대비 하한(다크 4.5:1, 라이트 3:1)을 두 테마에서 지킨다.

   | 채널 | 색 | 선 | 같은 패턴 최근접 |
   |------|----|----|------------------|
   | Opus 5.6 Global | `#f8a000` | 실선 | 16.2 |
   | Opus 5.6 US | `#f8e0d8` | 파선 | 17.0 |
   | Opus 5.6 Claude Platform on AWS | `#c05000` | 점선 | 18.3 |
   | Sonnet 5.6 Global | `#c8c8f8` | 실선 | 16.0 |
   | Sonnet 5.6 US | `#f808f8` | 파선 | 18.6 |
   | Sonnet 5.6 Claude Platform on AWS | `#901898` | 점선 | 16.1 |

9. **CDK 리소스, IAM, DB 스키마는 바꾸지 않는다.** 새 env가 없다. `scheduler-stack.ts`는 주석의 수치 두 곳만 바뀐다. 이미지를 배포하면 Bedrock 4채널은 정적 목록에서, Claude Platform on AWS 2채널은
   `/v1/models` 탐색에서 등록된다.
10. **v2.49.0으로 낸다.** 브랜치 `feat/claude-sonnet-opus-5-6`은 v2.48.1 브랜치(`fix/trend-bridge-valueless-success`, 운영 frontend) 위에 만들었다.

## Alternatives

- **Bedrock 채널만 더한다**: 사용자가 "1P 도 추가"라고 했다.
- **`/claude-features`는 7모델로 둔다**: 호출과 Claude Platform on AWS 사용량이 늘지 않는다. Fable 5.2 때 대표 모델에 넣은 선례를 따랐고,
  새 모델의 기능 지원을 5.5와 비교할 수 있다. 결정 6에 빼는 방법을 적었다.
- **프로브 판정 규칙을 그대로 둔다**: 코드 변경이 없다. 대신 `/claude-features`에 두 모델의 `broken` 2셀과 drift 2셀이 매일 나오고
  원인이 오류 문구라는 설명이 화면에 없다.
- **일반 문구 거부를 `supported`로 판정한다**(effort는 정상 값이 통과하고 잘못된 값이 거부됐다): 거부 사유를 확인할 수 없어 쓰지 않았다.
- **패밀리마다 추세 차트 색을 한 색조로 묶는다**: 실선 자리에서 15 이상이 나오는 구간이 호박색, 연보라, 짙은 회갈색뿐이었고 같은 색조의
  파선, 점선 조합은 패밀리 안 거리 12를 넘지 못했다. Opus 5.6은 따뜻한 색(Lab 색조 45°에서 73°), Sonnet 5.6은 보라에서 자홍(−68°에서 −32°)으로 넓혔다.
- **서울 in-region 채널을 둔다**: on-demand 경로가 없다.

## Consequences

| 항목 | v2.48.0 코드 | v2.49.0 코드 | 결정 시점의 운영 | 배포 뒤 운영 (GPT 6.3 Astra env 미배포) |
|------|--------------|--------------|------------------|------------------|
| 활성 채널 | 57 | 63 (Bedrock 24 + Claude Platform on AWS 9 + OpenAI 30) | 54 | 60 (24 + 9 + 27) |
| Bedrock 채널 | 20 | 24 (Global 10 + US 11 + 서울 in-region 3) | 20 | 24 |
| 패밀리 (`FAMILY_ORDER`, `/pricing`) | 20 | 22 | 19 | 21 |
| AutoProber 사이클당 행 | 57 | 63 | 54 | 60 |
| 단가 채널 (활성 + OpenAI 공식 가격) | 68 | 74 | 64 | 70 |
| `/pricing` 참고 자료 (약정 오퍼) | 23 (18) | 25 (20) | 22 (17) | 24 (19) |
| 모델 탐색 예제 | 95 | 109 | 92 | 106 |
| `/claude-features` 모델, 셀 | 7, 1,365 | 9, 1,755 | 7, 1,365 | 9, 1,755 |
| 패리티 런 셀 (프로브) | 2,440 (1,473) | 2,720 (1,681) | 2,320 (1,419) | 2,600 (1,627) |
| `/prompts` 최적화 대상 | 17 | 21 | 17 | 21 |
| GPT 벤치 채널 | 26 | 그대로 | 23 | 그대로 |

- (+) 발표 당일에 두 모델을 5.5와 같은 세 경로로 비교한다. 단가, 패리티, 기능 검증, 모델 탐색 예제에 함께 들어간다.
- (−) 호출이 는다. AutoProber는 5분마다 6회, Claude Platform on AWS는 시간당 84회에서 108회(9채널, 5분 주기)가 된다. FeaturesVerify는 하루 390셀,
  ParityRun은 12시간마다 프로브 208셀, ExplorerVerify는 하루 14건이 는다. Claude Platform on AWS의 월간 사용량 상한에 다시 걸리면
  `ANTHROPIC_CP_PROBE_INTERVAL_S`로 주기를 늘린다(`docs/runbooks/deploy.md` §5-2).
- `/claude-features`에서 두 모델의 `effort`, `extended_thinking`은 `bedrock_converse` surface에서 `inconclusive`다(4셀). Converse가 사유를
  적기 시작하면 다음 런부터 판정이 나온다.
- 2026-12-21 스모크(DB에 쓰지 않음): 기능 검증 390셀에서 Sonnet 5.6은 운영 런 112의 Sonnet 5.5와 위 2셀만 달랐고, Opus 5.6은 그 2셀과
  Mantle 37셀(Opus 5.5는 Mantle이 서빙한다)이 달랐다. 판정 변경 뒤 그 4셀만 다시 실행했고 모두 `inconclusive`였다. 패리티 280셀은
  supported 105, unsupported 103, skipped 72, broken 0이고 운영 런 342의 5.5 채널과 다른 것은 Opus 5.6 Bedrock 두 채널의 `messages_mantle` 20셀이다.
  모델 탐색 예제 14건은 모두 통과했다.
- 건드리지 않은 것: seed의 Claude Platform on AWS Sonnet 5.5 캐시 읽기는 0.2이고 `doc_conflict` 메모가 함께 있다(v2.33.0). 운영 DB는
  PricingSync가 관측한 0.1이고 메모가 없다(2026-12-21 `/api/pricing`). 2026-12-21 Anthropic 가격 문서도 $0.10이다. Sonnet 5.6의 seed는 그 문서의 0.1이다.
- 테스트: `backend/tests/test_opus56_sonnet56_catalog.py`(19건)가 이 결정을 고정한다. 백엔드 `pytest` 2,057건 통과(18건 건너뜀, python3.12),
  프론트엔드 `vitest` 434건과 타입 검사 통과, 운영 빌드에서 Playwright Chromium 161건 통과(`visibility.spec.ts`의 모의 카탈로그는 63채널).
  CDK는 주석만 바꿨고 `jest` 115건이 통과했다. `ruff check backend/`도 통과했다.
- 확인하지 않은 것: 빌드한 backend 이미지 안의 Python 3.11 전체 `pytest`(이미지를 만들 때 실행한다, `docs/runbooks/deploy.md` §5-23),
  운영 화면, 두 모델의 지연 시간 분포(스트리밍 1회씩만 호출했다).

**GPT 6.3 Astra는 계속 대기한다.** 2026-12-21 21:42 UTC에 세 채널을 다시 호출했고 모두 429였다. 적용 할당량 `L-490FC1B8`(us-east-1)과
`L-1A0A5807`(서울)은 0이고 증가 요청 이력은 없다. 같은 방법으로 호출한 GPT 6.2 Astra 세 채널은 200이었다. 그래서 v2.49.0도 v2.46.1의
`cdk/`(커밋 `0592668`)로 배포한다(`docs/runbooks/deploy.md` §5-23).

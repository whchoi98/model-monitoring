# ADR-041: Amazon Ergo 1.0 채널과 Amazon 묶음

- **Status**: Accepted
- **Date**: 2026-12-02
- **Related**: ADR-029 (카드 지표 등급), ADR-030 (단가 자동 동기화), ADR-031 (Bedrock 채널 키와 리전), ADR-035 (모델 탐색 일일 검증 런), ADR-039 (GPT 6.2 Astra, Sol), ADR-040 (GPT 5.6 복귀), v2.46.0(예정)

## Context

사용자 요청(2026-12-02): AWS 모델 카드 `model-card-amazon-ergo-1-0.html`과 함께 "amazon,aws를 만들고 그 하위에 Nova 2.0 Lite, Ergo를 추가합니다.
모든 기능에 ergo를 추가합니다."

같은 날 호스트 IAM 자격과 그 자격으로 만든 단기 Bedrock 토큰(`aws_bedrock_token_generator.provide_token`, Bearer)으로 실측했다.
운영 장기 키(`OPENAI_API_KEY`, `ABSK-…`)는 읽지 않았고 그 키로는 호출하지 않았다.

| 경로 | 대상 | 결과 |
|------|------|------|
| `list-foundation-models` (서울, us-east-1, us-east-2, us-west-2) | `amazon.ergo-1.0` | 네 리전 ACTIVE, `INFERENCE_PROFILE`만(온디맨드 평문 id 호출 불가) |
| 추론 프로파일 | `global.amazon.ergo-1.0`, `us.amazon.ergo-1.0` | Global은 서울에서, US는 us-east-1에서 200 |
| Converse 스트리밍 (서울, Global) | 짧은 답 프롬프트, `maxTokens` 200~2048 | 200. 첫 바이트 0.3~0.4초, 첫 델타는 5~11초 뒤 `reasoningContent.redactedContent` 한 개, 본문은 그 직후 한 번에 온다 |
| Converse, `maxTokens` 80 | 같은 프롬프트 | `stop_reason: max_tokens`, 본문 0자. 추론 토큰이 한도에 포함된다 |
| Converse `temperature` | — | 400 ("doesn't support the temperature field") |
| Converse `additionalModelRequestFields` | `reasoning_effort`, `reasoning`, `reasoningConfig` 등 | 무엇을 넣어도 200이고 동작이 같다(무시된다) |
| OpenAI 호환 `bedrock-runtime.<region>.amazonaws.com/openai/v1` | Chat Completions, Responses, 모델 = 프로파일 id | 200. `reasoning_effort: "none"`은 400 |
| InvokeModel | 본문 `{"messages": [...], "max_tokens": N}` | 200, 응답은 OpenAI Chat Completions 형식(`choices`) |
| `bedrock-mantle.us-east-1` | `amazon.ergo-1.0` | 404 |
| CountTokens | 프로파일 id | 미지원 |
| OptimizePrompt (us-east-1) | `amazon.ergo-1.0` | 200 |
| `list-foundation-model-agreement-offers` | `amazon.ergo-1.0` | "Agreement not supported for this model" (오퍼 없음) |
| AWS Price List `AmazonBedrock` | `APN2-amazon.ergo-1.0-mantle-*-global-standard`, `USE1-amazon.ergo-1.0-mantle-*-standard` | Global 입력 $1.00, 출력 $3.00, 캐시 읽기 $0.03, 30분 캐시 쓰기 $1.25. US $1.10, $3.30, $0.033, $1.375 (1M 토큰당, 모델 카드와 같은 값) |

핵심은 두 가지다.

1. **Ergo는 본문 전에 항상 추론하고, 끌 수 없다.** 추론 토큰이 출력 한도에 들어가므로 워크로드 프리셋의 작은 한도(예: 짧은 대화)로는
   본문이 한 글자도 오지 않고 `max_tokens`로 끝난다.
2. **본문이 한 번에 온다.** 첫 본문 토큰 시각과 마지막 토큰 시각이 수십 ms 차이라, "첫 토큰 이후 시간"으로 나누는 기존 TPS는
   수천 tok/s가 된다.

화면에서는 Amazon 모델이 Nova 2.0 Lite 하나뿐이라 묶음 이름이 곳곳에서 "Nova"였다(`/pricing` 섹션 "Amazon Nova", 비용 채널
"Bedrock Nova", 수동 프로브 선택기 "Bedrock Nova (US)", 패리티의 Amazon 판정 `includes("nova")`).

## Decision

사용자 결정 네 가지(2026-12-02, 모두 권장안 선택):

| 질문 | 결정 |
|------|------|
| 묶음 이름 | "Amazon" (선택기와 비용 채널은 "Bedrock Amazon") |
| 프로브 규칙 | Ergo만 출력 한도 하한 4096, Ergo의 TPS는 출력 토큰 ÷ 전체 응답 시간 |
| 적용 범위 | `/gpt-on-aws` 벤치와 `/claude-features`는 제외, 나머지 화면에는 모두 추가 |
| 진행 범위 | PR 생성까지. 머지, 릴리스, 배포는 별도 지시 |

1. **채널 2개 추가(활성 51 → 53)** — `global.amazon.ergo-1.0`(라벨 `Bedrock Ergo 1.0 (Global)`, 서울 bedrock-runtime),
   `us.amazon.ergo-1.0`(`Bedrock Ergo 1.0 (US)`, us-east-1). `prober.AVAILABLE_MODELS`의 Bedrock 블록 끝, Nova 2.0 Lite 다음이다.
   활성 53 = Bedrock 19(Global 8, US 9, 서울 in-region 2) + Claude Platform on AWS 7 + OpenAI 27. env와 IAM 변경은 없다
   (두 역할 모두 `foundation-model/*`와 `inference-profile/*`를 이미 허용한다). Mantle과 in-region 채널은 없다.
2. **추론 우선 모델 규칙(Ergo에만)** — `prober._REASONING_FIRST_MODEL_PATTERNS = ("amazon.ergo",)`.
   - `_output_budget`: 보내는 출력 한도를 `max(프리셋 한도, 4096)`으로 올린다. wall-clock 상한은 프리셋 기준 그대로다.
   - `_tps`: 출력 토큰 ÷ 전체 응답 시간. 다른 모델은 첫 토큰 이후 시간 기준 그대로다.
   - `temperature`는 보내지 않는다(`_REASONING_MODEL_PATTERNS`에 `"amazon.ergo"`).
   - 자동 프로브, 수동 프로브, Comparison Lab이 같은 prober 경로를 쓰므로 세 곳에 함께 적용된다.
   - 본문 없이 끝난 실행은 성공 행이고 TTFT는 비며 TPS는 기록한다.
   - 근거: 프리셋 한도(80~512)로는 12회 중 8회가 본문 없이 끝났다. 4096이면 reasoning 프리셋을 뺀 다섯 카테고리가 본문을 낸다.
     reasoning 프리셋은 4096을 모두 추론에 써 본문 없이 `max_tokens`로 끝난다. 첫 토큰 이후 시간으로 나눈 TPS는
     671~21,915 tok/s였다(본문 전체가 4~390ms 안에 온다).
3. **패리티** — surface는 `converse`, `chat_completions`, `responses`(`catalog.surfaces_for`, `_BEDROCK_OPENAI_COMPAT_MARKERS`).
   OpenAI 호환 두 surface는 프로파일을 호출하는 리전의 `bedrock-runtime.<region>.amazonaws.com/openai/v1`로 보낸다
   (`runner._execute`). 세 실행기 모두 한도를 `catalog.output_budget`으로 올린다(4096 이상). `_REASONING_MARKERS`에
   `"amazon.ergo"`를 넣고 forced `tool_choice`는 그대로 쓴다. **Converse의 `reasoning_effort`는 건너뛴다**:
   Converse는 추가 필드에 무엇을 넣어도 200이라 HTTP 200이 지원의 증거가 아니다. OpenAI 호환 두 surface의 effort는
   `"none"`을 400으로 거부하는 실제 파라미터라 그대로 프로브한다. Converse `reasoning`은 남긴다(증거는 `reasoningContent`
   블록의 존재). `adaptive_thinking`은 원래 Fable 전용 규칙이라 Ergo에는 돌지 않는다. 채널당 프로브 32셀
   (converse 10, chat_completions 11, responses 11). 패리티 예산(256, 512, 2048) 그대로는 Global 스모크에서 8셀이
   broken이었고 4096으로 올린 뒤에는 Global, US 모두 broken이 없었다.
4. **모델 탐색** — 채널마다 예제 3개(Converse, InvokeModel, Responses), 합계 83 → 89. InvokeModel 예제는 OpenAI Chat Completions
   본문이고, 세 예제 모두 한도 4096과 그 이유를 주석으로 적는다. 기존 모델의 예제 텍스트는 바꾸지 않는다(`code_sha` 유지).
5. **단가** — agreement offer가 없어 Nova처럼 AWS Price List가 출처다. 채널마다 usagetype이 달라 출처 키가 둘이다
   (`ergo-1.0:global`은 `APN2-…-global-standard`, `ergo-1.0:us`는 `USE1-…-standard`). seed는 위 표의 값, 확인일 2026-12-02.
   캐시 쓰기는 30분 하나다(표시 전용). 단가 채널 61 → 63, `/pricing` 패밀리 18 → 19, 참고 자료 20 → 22.
6. **Amazon 묶음** — `/pricing` 섹션 제목 "Amazon"(`PROVIDER_TITLES`, `PROVIDER_LABELS`), 비용 채널 "Bedrock Amazon"
   (`routers/cost._channel`: `global.amazon.`, `us.amazon.`), 수동 프로브 선택기 "Bedrock Amazon (Global)", "Bedrock Amazon (US)",
   패리티 제공사 카드는 id에 `amazon.`이 있으면 Amazon. 신뢰성 화면의 채널은 다른 Bedrock 모델과 같은 "Bedrock Global", "Bedrock US"다.
7. **`FAMILY_ORDER` 19개** — "Nova 2.0 Lite" 바로 다음에 "Ergo 1.0"(백엔드 `pricing_sources`, 프런트 `sortModels` 바이트 동일).
8. **OptimizePrompt 대상 15 → 17** — `Bedrock Ergo 1.0 (Global)`, `(US)`.
9. **추세 차트 색** — 노랑 계열 한 패밀리. Global 카키 `#c0c080` 실선, US 노랑 `#f8f000` 파선. 같은 패턴의 다른 모델과 최근접
   ΔE 17.2, 17.3, Lab 색조 차이 6.2°, 두 테마 대비 하한을 지킨다. 연두 실선은 최근접 19.8까지 나오지만 같은 색조의 파선 짝이
   Nova 파선과 겹친다.
10. **제외** — `/gpt-on-aws`(GPT 전용 벤치)와 `/claude-features`(Claude API 문서 피처 검증)에는 넣지 않는다.

## Consequences

- 자동 프로브는 사이클당 53행을 쓴다. Ergo 호출은 사이클마다 2회 늘고, 추론 때문에 호출당 5~11초가 걸린다
  (wall-clock 상한 90초 안). 출력 토큰은 추론을 포함하므로 같은 프리셋의 다른 모델보다 많다.
- **Ergo 카드는 경고색과 위험색이 자주 보인다.** TTFT가 추론 시간만큼 길고 TPS가 전체 시간 기준이라 낮게 나온다.
  ADR-029의 절대 임계치를 그대로 적용한 결과이고, 원래 느린 모델이 경고색인 것은 그 ADR의 의도다.
- **추론 카테고리 회차에서 Ergo 카드는 TTFT가 빈다.** reasoning 프리셋은 한도 4096을 추론에 다 써 본문 없이
  `max_tokens`로 끝난다. 성공 행이고 stop reason이 `max_tokens`라 `/analysis`의 stop reason 분포에 Ergo의 `max_tokens`가
  여섯 회차에 한 번꼴로 쌓인다.
- Ergo의 TPS는 다른 모델의 TPS와 정의가 다르다(전체 시간 기준). 효율성 점수와 추세 차트에서 Ergo 값을 다른 모델과
  나란히 볼 때 이 차이를 감안해야 한다.
- 패리티 라이브 런(2026-12-02, 단기 토큰, 수정한 `_execute` 경로): Global 32셀 중 지원 29, 미지원 3(converse `count_tokens`,
  chat_completions `models_api` 404, responses `web_search` 400). US 32셀 중 지원 30, 미지원 2(`count_tokens`, `models_api`).
  `web_search`는 US에서 지원, 서울에서 부른 Global에서는 거부였다. broken은 없다.
- 모델 탐색 예제 6건은 `explorer_runner --smoke`로 첫 시도에 모두 통과했다(건당 약 4.1~4.6초).
- 배포 뒤 첫 PricingSync는 Ergo가 없던 스냅샷과 비교하므로 `/pricing` 변경 목록에 신규 채널 2건이 한 번 나온다. 로그는
  `63 active channels`다.
- 비용 화면의 채널 이름이 "Bedrock Nova"에서 "Bedrock Amazon"으로 바뀐다. 채널은 조회할 때 model_id로 계산하므로 저장 행은
  그대로이고 Nova의 지난 비용도 새 이름 아래에 나온다.
- `/pricing`의 Amazon 표는 첫 열(제공사 직접 가격)이 비어 있고 Ergo 행은 Global CRIS와 US CRIS 두 칸이 찬다.

## 확인이 남은 것

- **운영 키 권한.** 패리티와 모델 탐색의 OpenAI 호환 호출은 운영 `OPENAI_API_KEY`(Bedrock 장기 키)를 쓴다. 이 키로 Ergo를
  호출해 보지는 않았다. 계정의 Bedrock API 키 사용자는 하나이고 정책은 `AmazonBedrockLimitedAccess`와
  `AmazonBedrockMarketplaceAccess`라 모델을 제한하지 않는다(2026-12-02 읽기 전용 확인). 배포 뒤 첫 ParityRun과
  ExplorerVerify 런에서 Ergo의 `chat_completions`, `responses` 셀과 Responses 예제가 통과하는지 본다. 키가 없으면
  패리티는 그 셀을 `executor: …` broken으로, 모델 탐색은 "자격 증명 미주입" skipped로 기록한다.
- **임계치.** Ergo가 대부분의 사이클에서 경고나 위험으로 칠해지면 ADR-029 기준표를 다시 도출할 때 함께 본다. 이번에는 기준을
  바꾸지 않았다.

## Alternatives

- **모든 모델의 프리셋 한도를 4096으로 올린다** — 기존 51채널의 지표(출력 길이, 총 응답 시간, 비용)가 한꺼번에 달라져 시계열이
  끊긴다. 사용자가 "Ergo만 한도 4096"을 골랐다.
- **Ergo도 첫 토큰 이후 시간으로 TPS를 잰다** — 본문이 한 번에 오므로 수천 tok/s가 되어 지표가 뜻을 잃는다.
- **묶음 이름을 "AWS"로 한다** — 다른 Bedrock 모델도 AWS에서 서빙되므로 제공사 이름으로는 "Amazon"이 정확하다. 사용자가
  "Amazon"을 골랐다.
- **Ergo를 OpenAI 호환 키(`openai:global:…`)로 등록한다** — Ergo는 Converse가 기본 경로이고 Bedrock 프로파일 id 체계
  (`global.`, `us.`)를 그대로 쓴다. 기존 Bedrock 경로에 두면 리전 결정, 신뢰성 채널, IAM이 그대로 맞는다.

"""패리티 피처 카탈로그 — 무엇을 어떤 surface에서 프로빙할지 정의 (v2.11.0).

surface (6): converse / invoke_model (Bedrock SigV4), messages (Anthropic CP bearer),
messages_mantle (Bedrock Mantle /anthropic bearer — v2.13.0, 리전 MANTLE_ANTHROPIC_REGION),
chat_completions / responses (OpenAI 호환 bearer — Mantle·1P 공용).

적용 규칙:
- Bedrock Claude → converse + invoke_model + messages_mantle. Nova → converse만.
- Bedrock in-region 온디맨드(bedrock:<region>:<FM id>, v2.32.0) Claude → converse + invoke_model(Mantle 제외, 결정 D1).
- reasoning 피처는 확장 사고 지원 모델에만 적용 (그 외 skipped).
"""

from __future__ import annotations

import re

SURFACES = ["converse", "invoke_model", "messages", "messages_mantle", "chat_completions", "responses"]

FEATURES: list[dict] = [
    {
        "id": "basic",
        "label_ko": "기본 응답",
        "desc_ko": "논스트리밍 단건 요청 — 비어 있지 않은 텍스트 응답을 검증",
        "label_en": "Basic response",
        "desc_en": "Non-streaming single request — verifies a non-empty text response",
    },
    {
        "id": "streaming",
        "label_ko": "스트리밍",
        "desc_ko": "스트림 요청 — 2개 이상의 콘텐츠 델타 이벤트 수신을 검증",
        "label_en": "Streaming",
        "desc_en": "Stream request — verifies 2+ content delta events are received",
    },
    {
        "id": "system_instructions",
        "label_ko": "시스템 지시",
        "desc_ko": "system 필드로 카나리 단어 강제 — 응답에 카나리가 실제 반영되는지 검증",
        "label_en": "System instructions",
        "desc_en": "Forces a canary word via the system field — verifies the canary appears in the response",
    },
    {
        "id": "tool_use",
        "label_ko": "도구 호출",
        "desc_ko": "echo 도구 강제(tool_choice) — 카나리 인자가 도구 호출로 왕복하는지 검증",
        "label_en": "Tool use",
        "desc_en": "Forces the echo tool (tool_choice) — verifies the canary argument round-trips through the tool call",
    },
    {
        "id": "structured_output",
        "label_ko": "구조화 출력",
        "desc_ko": "JSON 출력 강제 — 필수 키를 가진 유효한 JSON인지 검증",
        "label_en": "Structured output",
        "desc_en": "Forces JSON output — verifies valid JSON with the required key",
    },
    {
        "id": "reasoning",
        "label_ko": "확장 추론",
        "desc_ko": "thinking/reasoning 활성 — 추론 토큰 사용 또는 추론 블록 존재를 검증",
        "label_en": "Extended reasoning",
        "desc_en": "Enables thinking/reasoning — verifies reasoning tokens or a reasoning block",
    },
    {
        "id": "caching",
        "label_ko": "프롬프트 캐싱",
        "desc_ko": "동일 프롬프트 반복 — 두 번째 응답의 cached tokens > 0 검증",
        "label_en": "Prompt caching",
        "desc_en": "Repeats the same prompt — verifies cached tokens > 0 on the second response",
    },
    # --- v2.14.0 확장 5종 ---
    {
        "id": "adaptive_thinking",
        "label_ko": "적응형 추론",
        "desc_ko": "thinking type: adaptive — 모델이 추론 예산을 스스로 조절, thinking 블록 존재 검증 (Fable 5.1, 5.2 전용)",
        "label_en": "Adaptive thinking",
        "desc_en": "thinking type: adaptive — the model budgets its own reasoning; verifies a thinking block (Fable 5.1 / 5.2 only)",
    },
    {
        "id": "count_tokens",
        "label_ko": "토큰 카운트",
        "desc_ko": "Count Tokens 엔드포인트 왕복 — input_tokens > 0 검증",
        "label_en": "Count tokens",
        "desc_en": "Count Tokens endpoint round-trip — verifies input_tokens > 0",
    },
    {
        "id": "batches",
        "label_ko": "배치",
        "desc_ko": "Message Batches submit→status 왕복 — 배치 생성·상태 조회 검증 (조회 후 취소)",
        "label_en": "Batches",
        "desc_en": "Message Batches submit → status round-trip — verifies creation and status lookup (cancelled afterwards)",
    },
    {
        "id": "web_search",
        "label_ko": "웹 검색 도구",
        "desc_ko": "서버측 web_search 도구 정의 수락 검증 — 도구 포함 요청이 정상 완료되는지",
        "label_en": "Web search tool",
        "desc_en": "Verifies acceptance of the server-side web_search tool definition — request completes normally",
    },
    {
        "id": "computer_use",
        "label_ko": "컴퓨터 사용 도구",
        "desc_ko": "computer use 도구 정의 수락 검증 (beta 헤더 포함)",
        "label_en": "Computer use tool",
        "desc_en": "Verifies acceptance of the computer use tool definition (with beta header)",
    },
    # --- v2.15.0 확장 7종 (참조 도구 수준) ---
    {
        "id": "reasoning_effort",
        "label_ko": "추론 강도 조절",
        "desc_ko": "effort 파라미터(low/high) 수락 검증 — Claude output_config, GPT reasoning effort",
        "label_en": "Reasoning effort",
        "desc_en": "Verifies acceptance of the effort parameter (low/high) — Claude output_config, GPT reasoning effort",
    },
    {
        "id": "json_schema",
        "label_ko": "JSON 스키마 강제",
        "desc_ko": "JSON 스키마 출력 강제(Claude output_config.format, Converse outputConfig.textFormat) — 프롬프트가 다른 키 이름을 요구해도 응답 키가 스키마와 정확히 같은지 검증",
        "label_en": "JSON schema",
        "desc_en": "Forces JSON schema output (Claude output_config.format, Converse outputConfig.textFormat) — verifies the reply keys equal the schema even when the prompt asks for another key name",
    },
    # --- v2.34.0 ---
    {
        "id": "strict_tool_use",
        "label_ko": "Strict 도구 호출",
        "desc_ko": "strict: true 도구 — 정수 인자에 문자열을 요구해도 도구 입력의 키와 타입이 스키마와 같고 카나리가 왕복하는지 검증 (forced tool_choice를 못 쓰는 모델은 정상 지시)",
        "label_en": "Strict tool use",
        "desc_en": "strict: true tool — verifies the tool input keys and types match the schema even when the prompt asks for a string in an integer argument, and the canary round-trips (plain instruction for models without forced tool_choice)",
    },
    {
        "id": "url_sources",
        "label_ko": "URL 문서 소스",
        "desc_ko": "document source type: url — 원격 PDF를 컨텍스트로 수락하고 응답하는지 검증",
        "label_en": "URL document source",
        "desc_en": "document source type: url — verifies a remote PDF is accepted as context and answered",
    },
    {
        "id": "memory_tool",
        "label_ko": "메모리 도구",
        "desc_ko": "memory 도구 정의 수락 검증 (beta 헤더 포함)",
        "label_en": "Memory tool",
        "desc_en": "Verifies acceptance of the memory tool definition (with beta header)",
    },
    {
        "id": "code_execution",
        "label_ko": "코드 실행 도구",
        "desc_ko": "서버측 code_execution 도구 정의 수락 검증 (beta 헤더 포함)",
        "label_en": "Code execution tool",
        "desc_en": "Verifies acceptance of the server-side code_execution tool definition (with beta header)",
    },
    {
        "id": "files_api",
        "label_ko": "Files API",
        "desc_ko": "파일 목록 엔드포인트 왕복 — Files API 제공 여부 검증",
        "label_en": "Files API",
        "desc_en": "File list endpoint round-trip — verifies the Files API is offered",
    },
    {
        "id": "models_api",
        "label_ko": "Models API",
        "desc_ko": "모델 조회 엔드포인트 왕복 — 해당 모델 id가 조회되는지 검증",
        "label_en": "Models API",
        "desc_en": "Model retrieve endpoint round-trip — verifies the model id is retrievable",
    },
]

FEATURE_IDS = [f["id"] for f in FEATURES]

# 확장 추론 지원 패밀리 (prober._is_reasoning_model과 정합 — 여기서는 카탈로그 자체 규칙으로 유지)
# gpt-6(Astra·Sol·Luna)은 미포함: reasoning 프로브(effort low, "17 x 23은?")에서 reasoning_tokens=0
# (Astra 2026-09-09, Sol/Luna 2026-09-23 실측 — Sol/Luna는 effort high에서만 13~18) → 넣으면 "미지원" 오판.
# "sonnet-5"는 sonnet-5-5(Sonnet 5.5), sonnet-5-6(Sonnet 5.6, v2.49.0)과 in-region 키 bedrock:ap-northeast-2:anthropic.claude-sonnet-5도 포함한다.
# Opus 5.6(v2.49.0)은 Opus 5, Opus 5.5처럼 마커에 걸리지 않는다. reasoning, reasoning_effort 행은 프로브하지 않는다(skipped).
# gpt-6.1-sol, gpt-6.1-terra는 "gpt-5"에 걸리지 않아 제외가 유지된다(effort low reasoning_tokens 0 — 6.1 Sol 2026-09-30,
# 6.1 Terra 2026-10-27 Responses와 Chat Completions 각 3회. 6.1 Terra는 effort 기본값에서 12~21을 보고한다).
# gpt-6.2-astra, gpt-6.2-sol(v2.44.0)도 같다 — 2026-11-17 Global CRIS에서 effort low 각 3회, effort high 각 1회 모두
# reasoning_tokens 0(Responses와 Chat Completions).
# gpt-6.3-astra(v2.47.0)는 재지 못했다 — 2026-12-11 이 계정의 할당량이 0 TPM이라 세 채널 모두 429였다. 같은 규칙("gpt-6" 미포함)을
# 그대로 두고, 할당량이 생기면 같은 프로브 형태로 잰다(ADR-043 남은 일).
# "haiku-5"는 Claude Haiku 5.5(v2.33.0) — Sonnet 5.5처럼 adaptive 전용(thinking.type.enabled 400, 2026-10-07 실측)이라
# Sonnet 5.5와 같은 판정을 받게 넣는다. haiku-4-5는 걸리지 않는다. forced tool_choice는 200이라 아래 마커에는 넣지 않는다.
# "amazon.ergo"는 Amazon Ergo 1.0(v2.46.0) — 항상 추론을 먼저 한다. 2026-12-02 실측: Converse는 reasoningContent 블록,
# Chat Completions와 Responses는 reasoning_tokens 70~155. forced tool_choice는 세 surface 모두 200이라 아래 마커에는 넣지 않는다.
_REASONING_MARKERS = ("fable-5", "opus-4-8", "opus-4-7", "sonnet-5", "haiku-5", "gpt-5", "amazon.ergo")  # "fable-5"는 fable-5-1, fable-5-2도 포함

# forced tool_choice(type "tool"/"any")를 400으로 거부하는 모델 — tool_use 프로브는 auto + 프롬프트
# 지시로 대체한다 (도구 왕복 자체는 검증). Claude Fable 5.1(2026-08-31 출시):
# 'tool_choice: type "tool" and "any" are not supported for this model.' (v2.22.0)
# Claude Opus 5.5(2026-09-22 출시)도 같은 400 — converse_stream 실측 2026-09-23 (v2.27.0).
# Claude Sonnet 5.5(2026-09-30 실측)도 같은 400 — Converse toolChoice tool/any 400, auto 200 (v2.32.0).
# Claude Fable 5.2(2026-11-09 실측)도 같은 400 — Bedrock Converse(Global, US)와 CP 모두, auto 200 (v2.41.0).
# Claude Opus 5.6, Claude Sonnet 5.6(2026-12-21 측정)도 같은 400 — Bedrock Converse(Global, US)는 "The provided request is not
# valid", CP는 'tool_choice: type "tool" and "any" are not supported for this model.', auto는 모두 200 (v2.49.0).
# 서울 in-region Opus 5 / Sonnet 5는 forced tool/any/auto 모두 200(2026-09-30) — forced 유지.
# ⚠️ "opus-5-5"는 opus-5를 포함하지 않지만 반대("opus-5")를 넣으면 Opus 5까지 auto로 바뀐다.
#    Fable도 점 버전마다 넣는다 — "fable-5"를 넣으면 forced를 받는 Fable 5까지 auto로 바뀐다.
#    "sonnet-5"도 절대 넣지 않는다 — Sonnet 5(Global/US/서울 in-region)까지 auto로 바뀐다.
_NO_FORCED_TOOL_CHOICE_MARKERS = ("fable-5-2", "fable-5-1", "opus-5-6", "opus-5-5", "sonnet-5-6", "sonnet-5-5")


def supports_forced_tool_choice(model_id: str) -> bool:
    """tool_choice로 특정 도구를 강제할 수 있는 모델인지."""
    return not any(m in model_id for m in _NO_FORCED_TOOL_CHOICE_MARKERS)


# 추론을 먼저 끝내고 본문을 내는 모델 (v2.46.0, ADR-041) — Amazon Ergo 1.0. 추론 토큰이 출력 한도에 들어가므로 패리티
# 예산(256 / 512 / 2048)으로는 본문이 나오기 전에 한도가 끝난다. 2026-12-02 Global 스모크에서 그 예산으로 8셀이
# broken이었고(Converse system_instructions, json_schema, strict_tool_use, Chat Completions system_instructions,
# strict_tool_use, Responses streaming, system_instructions, strict_tool_use), 4096으로 올리면 Global, US 모두 broken이
# 없었다(경계 10셀 4회 반복 모두 통과). 대시보드 프로브의 prober._output_budget와 같은 규칙이고 tests가 두 값을 고정한다 —
# 이 모듈은 순수 로직이라 prober를 import하지 않는다.
_REASONING_FIRST_MARKERS = ("amazon.ergo",)
REASONING_FIRST_MIN_OUTPUT_TOKENS = 4096


def is_reasoning_first(model_id: str) -> bool:
    return any(m in model_id for m in _REASONING_FIRST_MARKERS)


def output_budget(model_id: str, tokens: int) -> int:
    """프로브가 보낼 출력 한도 — 추론을 먼저 하는 모델은 4096 이상, 그 밖의 모델은 피처 예산 그대로."""
    if is_reasoning_first(model_id):
        return max(tokens, REASONING_FIRST_MIN_OUTPUT_TOKENS)
    return tokens


# Bedrock 추론 프로파일이면서 bedrock-runtime의 OpenAI 호환 경로(/openai/v1)로도 서빙되는 모델 (v2.46.0) — Amazon Ergo 1.0.
# InvokeModel 본문도 OpenAI Chat Completions 형식이다. Global은 서울, US는 us-east-1 bedrock-runtime을 쓴다(runner._execute).
_BEDROCK_OPENAI_COMPAT_MARKERS = ("amazon.ergo",)


def is_bedrock_openai_compat(model_id: str) -> bool:
    return any(m in model_id for m in _BEDROCK_OPENAI_COMPAT_MARKERS)

# 피처별 surface 제한 (v2.14.0) — 미기재 피처는 모든 surface 허용.
# 검사 방법을 구현한 surface만 나열: 그 외 조합은 skipped (프로브 없음 ≠ 미지원).
_FEATURE_SURFACES: dict[str, frozenset[str]] = {
    "adaptive_thinking": frozenset({"converse", "invoke_model", "messages", "messages_mantle"}),
    "count_tokens": frozenset({"converse", "invoke_model", "messages", "messages_mantle"}),
    "batches": frozenset({"messages", "messages_mantle"}),
    "web_search": frozenset({"invoke_model", "messages", "messages_mantle", "responses"}),
    "computer_use": frozenset({"invoke_model", "messages", "messages_mantle"}),
    # v2.15.0
    "reasoning_effort": frozenset({"converse", "invoke_model", "messages", "messages_mantle",
                                   "chat_completions", "responses"}),
    # json_schema, strict_tool_use(v2.34.0)는 제한 없음 — 6 surface 전부. json_schema의 converse는 v2.34.0부터
    # outputConfig.textFormat으로 프로빙한다(그 전에는 converse에 스키마 강제 필드가 없다고 보고 skipped였다).
    "url_sources": frozenset({"invoke_model", "messages", "messages_mantle"}),
    "memory_tool": frozenset({"invoke_model", "messages", "messages_mantle"}),
    "code_execution": frozenset({"invoke_model", "messages", "messages_mantle"}),
    "files_api": frozenset({"messages", "messages_mantle"}),
    "models_api": frozenset({"messages", "messages_mantle", "chat_completions"}),
}


def surfaces_for(model_id: str) -> list[str]:
    """모델 키 스킴(ADR-019/020)에 따라 프로빙할 surface 목록."""
    if model_id.startswith("anthropic:"):
        return ["messages"]
    if model_id.startswith("openai:"):
        return ["chat_completions", "responses"]
    # Bedrock in-region 온디맨드(bedrock:<region>:<FM id>, v2.32.0) — Bedrock runtime surface만.
    # messages_mantle은 us-east-1 Mantle에 같은 FM id를 보내 Global 행과 똑같은 호출이 되므로 제외(서울 측정 아님).
    if model_id.startswith("bedrock:"):
        return ["converse", "invoke_model"] if "anthropic" in model_id else ["converse"]
    # Bedrock inference profile
    if "anthropic" in model_id:
        return ["converse", "invoke_model", "messages_mantle"]
    if is_bedrock_openai_compat(model_id):
        # Amazon Ergo 1.0 (v2.46.0) — Converse와 OpenAI 호환 두 surface. invoke_model 실행기는 Claude 본문 전용이라 뺀다.
        return ["converse", "chat_completions", "responses"]
    return ["converse"]  # Nova 등 — invoke_model 네이티브 프로브 미구현


def mantle_fm_id(model_id: str) -> str:
    """Bedrock Mantle /anthropic용 모델 id — 프로파일 접두사(global./us.)와 Bedrock 버전 접미사 제거.

    실측(2026-07-11): Mantle은 `anthropic.claude-…` id만 인식, 프로파일 id는 not_found.
    실측(2026-10-21): Mantle은 날짜와 버전 접미사 없는 id로 서빙한다 — GET /v1/models가 `anthropic.claude-haiku-4-5`를
    돌려주고 `anthropic.claude-haiku-4-5-20251001-v1:0`은 404라, v2.34.0 전까지 Haiku 4.5 Global, US 두 행의
    messages_mantle 셀이 전부 unsupported였다.
    """
    for prefix in ("global.", "us."):
        if model_id.startswith(prefix):
            model_id = model_id[len(prefix):]
            break
    return _BEDROCK_VERSION_SUFFIX.sub("", model_id)


# Bedrock FM id의 버전 접미사 — `-20251001-v1:0`(Haiku 4.5), `-v1`(Opus 4.6). Claude 5 세대 id에는 없다.
_BEDROCK_VERSION_SUFFIX = re.compile(r"(-\d{8})?-v\d+(:\d+)?$")


def is_reasoning_capable(model_id: str) -> bool:
    return any(m in model_id for m in _REASONING_MARKERS)


def is_applicable(feature_id: str, surface: str, model_id: str) -> bool:
    """(feature, surface, model) 조합에 프로브를 실행할지. False면 skipped."""
    if surface not in surfaces_for(model_id):
        return False
    allowed = _FEATURE_SURFACES.get(feature_id)
    if allowed is not None and surface not in allowed:
        return False
    if feature_id in ("reasoning", "reasoning_effort") and not is_reasoning_capable(model_id):
        return False
    if feature_id == "adaptive_thinking" and "fable-5" not in model_id:
        return False
    # Ergo의 Converse는 additionalModelRequestFields에 무엇을 넣어도 받고 무시한다(2026-12-02: reasoning_effort,
    # reasoning.effort 모두 200, 동작 변화 없음). 200만으로 supported가 되므로 프로브하지 않는다. OpenAI 호환 surface의
    # effort는 "none"을 400으로 거부하는 실제 파라미터라 그대로 프로브한다.
    # Converse `reasoning`은 건너뛰지 않는다. 그 프로브의 `thinking` 필드도 Ergo가 무시하지만, 판정은 200이 아니라 응답의
    # reasoningContent 블록이다. Ergo는 요청과 상관없이 항상 추론하므로 "이 surface가 추론 내용을 돌려준다"는 실제 증거다.
    if feature_id == "reasoning_effort" and surface == "converse" and is_reasoning_first(model_id):
        return False
    return True

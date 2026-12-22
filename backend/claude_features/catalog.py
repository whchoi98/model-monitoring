"""Claude API Features 카탈로그 (v2.23.0) — 무엇을 어느 엔드포인트에서 어떤 모델로 검증하는가.

행(FEATURES) = 39행 = 문서 피처 33 + 코어 4 + Models API 1 + strict_tool_use 분할 1
(1차 출처는 platform.claude.com/docs/en/build-with-claude/overview 의 33개 문서 피처. strict_tool_use는
structured_outputs, extended_thinking은 adaptive_thinking과 문서상 같은 항목이지만 검증 강도가 달라 별도 행으로
분리했고, 코어 4는 messages_basic/streaming/system_prompt/tool_use).
열(SURFACES) = cp(Claude Platform on AWS) / mantle(Bedrock Mantle /anthropic) /
bedrock_messages(bedrock-runtime `/anthropic/v1/messages`) / bedrock_invoke / bedrock_converse.
documented = 문서상 기대치 {ga|beta|no|unknown}. 1차 출처는 overview Availability 컬럼(Bedrock 단일 컬럼),
Converse/InvokeModel 차이·Mantle 특례는 AWS 공식 문서와 platform.claude.com Bedrock 두 페이지로 보정.
출처가 상충하면 notes에 남기고 실측으로 판정한다 (drift 감지가 이 메뉴의 목적).
"""

from __future__ import annotations

import os

SURFACES = ["cp", "mantle", "bedrock_messages", "bedrock_invoke", "bedrock_converse"]

SURFACE_META: dict[str, dict] = {
    "cp": {"label": "Claude Platform on AWS", "short": "CP on AWS", "group": "cp",
           "region_env": "ANTHROPIC_AWS_REGION", "default_region": "us-east-2"},
    "mantle": {"label": "Bedrock Mantle", "short": "Mantle", "group": "mantle",
               "region_env": "MANTLE_ANTHROPIC_REGION", "default_region": "us-east-1"},
    "bedrock_messages": {"label": "Bedrock runtime · Messages API", "short": "Messages API", "group": "bedrock",
                         "region_env": "BEDROCK_FEATURES_REGION", "default_region": "ap-northeast-2"},
    "bedrock_invoke": {"label": "Bedrock runtime · InvokeModel", "short": "InvokeModel", "group": "bedrock",
                       "region_env": "BEDROCK_FEATURES_REGION", "default_region": "ap-northeast-2"},
    "bedrock_converse": {"label": "Bedrock runtime · Converse", "short": "Converse", "group": "bedrock",
                         "region_env": "BEDROCK_FEATURES_REGION", "default_region": "ap-northeast-2"},
}


def region_for(surface: str) -> str:
    meta = SURFACE_META[surface]
    return os.environ.get(meta["region_env"], meta["default_region"])


# 대표 모델 9종 (2026-09-05 4종 + 2026-09-23 Opus 5.5 + 2026-09-30 Sonnet 5.5 + 2026-10-07 Haiku 5.5 + 2026-11-09 Fable 5.2
# − 2026-11-10 Fable 5, 사용자 결정으로 모니터링에서 뺐다 — ADR-037 + 2026-12-21 Opus 5.6, Sonnet 5.6 — ADR-045).
# mantle=None → 측정 불가 (Fable 5.1은 US GovCloud 전용, Fable 5.2, Opus 5.6, Sonnet 5.6, Sonnet 5.5와 Haiku 5.5는 Mantle us-east-1 미서빙 — V3). 사유는 mantle_reason(KO)과
# mantle_reason_en(EN), 프런트가 그대로 표시한다. Haiku는 2026-09-05 대표에서 빠졌지만 Haiku 5.5는 2026-10-07 사용자 결정으로 넣는다.
MODELS: list[dict] = [
    {"key": "fable-5-2", "label": "Claude Fable 5.2", "cp": "claude-fable-5-2", "mantle": None,
     "bedrock": "global.anthropic.claude-fable-5-2",
     "mantle_reason": "측정 불가 — Mantle us-east-1이 anthropic.claude-fable-5-2를 서빙하지 않음 (404 not_found_error, 2026-11-09 실측)",
     "mantle_reason_en": "Not measurable — Mantle us-east-1 does not serve anthropic.claude-fable-5-2 (404 not_found_error, measured 2026-11-09)"},
    {"key": "fable-5-1", "label": "Claude Fable 5.1", "cp": "claude-fable-5-1", "mantle": None,
     "bedrock": "global.anthropic.claude-fable-5-1",
     "mantle_reason": "측정 불가 — Mantle의 Fable 5.1은 US GovCloud(us-gov-west-1) 리전 전용 (상용 리전 미서빙)",
     "mantle_reason_en": "Not measurable — Mantle serves Fable 5.1 only in US GovCloud (us-gov-west-1), not in commercial regions"},
    {"key": "opus-5-6", "label": "Claude Opus 5.6", "cp": "claude-opus-5-6", "mantle": None,
     "bedrock": "global.anthropic.claude-opus-5-6",
     "mantle_reason": "측정 불가 — Mantle us-east-1이 anthropic.claude-opus-5-6을 서빙하지 않음 (404 not_found_error, 2026-12-21 실측. 같은 리전 claude-opus-5-5는 200)",
     "mantle_reason_en": "Not measurable — Mantle us-east-1 does not serve anthropic.claude-opus-5-6 (404 not_found_error, measured 2026-12-21; claude-opus-5-5 returns 200 there)"},
    {"key": "opus-5-5", "label": "Claude Opus 5.5", "cp": "claude-opus-5-5", "mantle": "anthropic.claude-opus-5-5",
     "bedrock": "global.anthropic.claude-opus-5-5"},
    {"key": "opus-5", "label": "Claude Opus 5", "cp": "claude-opus-5", "mantle": "anthropic.claude-opus-5",
     "bedrock": "global.anthropic.claude-opus-5"},
    {"key": "sonnet-5-6", "label": "Claude Sonnet 5.6", "cp": "claude-sonnet-5-6", "mantle": None,
     "bedrock": "global.anthropic.claude-sonnet-5-6",
     "mantle_reason": "측정 불가 — Mantle us-east-1이 anthropic.claude-sonnet-5-6을 서빙하지 않음 (404 not_found_error, 2026-12-21 실측. 같은 리전 claude-sonnet-5는 200)",
     "mantle_reason_en": "Not measurable — Mantle us-east-1 does not serve anthropic.claude-sonnet-5-6 (404 not_found_error, measured 2026-12-21; claude-sonnet-5 returns 200 there)"},
    {"key": "sonnet-5-5", "label": "Claude Sonnet 5.5", "cp": "claude-sonnet-5-5", "mantle": None,
     "bedrock": "global.anthropic.claude-sonnet-5-5",
     "mantle_reason": "측정 불가 — Mantle us-east-1이 anthropic.claude-sonnet-5-5를 서빙하지 않음 (404 not_found_error, 2026-09-30 실측. 같은 리전 claude-sonnet-5는 200)",
     "mantle_reason_en": "Not measurable — Mantle us-east-1 does not serve anthropic.claude-sonnet-5-5 (404 not_found_error, measured 2026-09-30; claude-sonnet-5 returns 200 there)"},
    {"key": "sonnet-5", "label": "Claude Sonnet 5", "cp": "claude-sonnet-5", "mantle": "anthropic.claude-sonnet-5",
     "bedrock": "global.anthropic.claude-sonnet-5"},
    {"key": "haiku-5-5", "label": "Claude Haiku 5.5", "cp": "claude-haiku-5-5", "mantle": None,
     "bedrock": "global.anthropic.claude-haiku-5-5",
     "mantle_reason": "측정 불가 — Mantle us-east-1이 anthropic.claude-haiku-5-5를 서빙하지 않음 (404 not_found_error, 2026-10-07 실측. 같은 리전 claude-sonnet-5는 200)",
     "mantle_reason_en": "Not measurable — Mantle us-east-1 does not serve anthropic.claude-haiku-5-5 (404 not_found_error, measured 2026-10-07; claude-sonnet-5 returns 200 there)"},
]
MODEL_KEYS = [m["key"] for m in MODELS]
_MODEL_BY_KEY = {m["key"]: m for m in MODELS}


def model_id_for(surface: str, model_key: str) -> str | None:
    m = _MODEL_BY_KEY[model_key]
    if surface == "cp":
        return m["cp"]
    if surface == "mantle":
        return m["mantle"]
    return m["bedrock"]  # bedrock_messages / bedrock_invoke / bedrock_converse 는 같은 CRIS 프로파일 id


def model_label(model_key: str) -> str:
    return _MODEL_BY_KEY[model_key]["label"]


GROUPS: list[dict] = [
    {"id": "core", "label_ko": "코어 Messages", "label_en": "Core Messages"},
    {"id": "model", "label_ko": "모델 기능", "label_en": "Model capabilities"},
    {"id": "server_tools", "label_ko": "서버측 도구", "label_en": "Server-side tools"},
    {"id": "client_tools", "label_ko": "클라이언트 도구", "label_en": "Client-side tools"},
    {"id": "tool_infra", "label_ko": "도구 인프라", "label_en": "Tool infrastructure"},
    {"id": "context", "label_ko": "컨텍스트 관리", "label_en": "Context management"},
    {"id": "files_endpoints", "label_ko": "파일 및 엔드포인트", "label_en": "Files & endpoints"},
]

_DOC = "https://platform.claude.com/docs/en/"
ALL = {"cp": "ga", "mantle": "ga", "bedrock_invoke": "ga", "bedrock_converse": "ga"}
ALL_BETA = {"cp": "beta", "mantle": "beta", "bedrock_invoke": "beta", "bedrock_converse": "beta"}
CP_ONLY = {"cp": "ga", "mantle": "no", "bedrock_invoke": "no", "bedrock_converse": "no"}
CP_BETA_ONLY = {"cp": "beta", "mantle": "no", "bedrock_invoke": "no", "bedrock_converse": "no"}
NONE = {"cp": "no", "mantle": "no", "bedrock_invoke": "no", "bedrock_converse": "no"}


def _f(id_: str, group: str, ko: str, en: str, desc_ko: str, desc_en: str, doc: str,
       documented: dict, verification: str, notes: str = "") -> dict:
    doc_map = dict(documented)
    # bedrock_messages(bedrock-runtime /anthropic)의 문서 기대치는 InvokeModel을 상속한다 —
    # 같은 bedrock-runtime 엔드포인트에 같은 Anthropic 본문이므로. 갈라지는 항목만
    # `_BEDROCK_MESSAGES_OVERRIDES`에서 명시(FEATURES 구축 후 적용).
    doc_map.setdefault("bedrock_messages", doc_map["bedrock_invoke"])
    return {"id": id_, "group": group, "label_ko": ko, "label_en": en, "desc_ko": desc_ko, "desc_en": desc_en,
            "doc_url": doc, "documented": doc_map, "verification": verification, "notes": notes}


FEATURES: list[dict] = [
    # --- core ---
    _f("messages_basic", "core", "기본 응답", "Basic response", "논스트리밍 1건 — 비어 있지 않은 텍스트",
       "Non-streaming single request — non-empty text", _DOC + "api/messages", ALL, "evidence"),
    _f("streaming", "core", "스트리밍", "Streaming", "SSE/EventStream — 콘텐츠 델타 2개 이상",
       "SSE/EventStream — 2+ content deltas", _DOC + "build-with-claude/streaming", ALL, "evidence"),
    _f("system_prompt", "core", "시스템 프롬프트", "System prompt", "system 카나리 강제 → 응답 반영",
       "Canary forced via system → appears in reply", _DOC + "build-with-claude/prompt-engineering/system-prompts", ALL, "evidence"),
    _f("tool_use", "core", "도구 호출", "Tool use", "echo 도구 카나리 왕복 (Fable 5.2, Fable 5.1, Opus 5.6, Opus 5.5, Sonnet 5.6, Sonnet 5.5는 auto + 지시)",
       "Echo tool canary round-trip (Fable 5.2, Fable 5.1, Opus 5.6, Opus 5.5, Sonnet 5.6, Sonnet 5.5: auto + instruction)", _DOC + "agents-and-tools/tool-use/overview", ALL, "evidence"),
    # --- model capabilities ---
    _f("context_window_1m", "model", "1M 컨텍스트", "Context window (1M)", "Models API max_input_tokens == 1,000,000 (CP만 검증 경로 있음)",
       "Models API max_input_tokens == 1,000,000 (only CP has a capability endpoint)",
       _DOC + "build-with-claude/context-windows", ALL, "capability", "mantle/bedrock: capability 엔드포인트 없음 → skipped"),
    _f("adaptive_thinking", "model", "적응형 추론", "Adaptive thinking", "thinking type adaptive + display summarized → thinking 블록",
       "thinking type adaptive + display summarized → thinking block", _DOC + "build-with-claude/thinking", ALL, "evidence"),
    _f("batch_processing", "model", "배치 처리", "Batch processing", "배치 1건 생성 → 조회 → 취소",
       "Create 1-request batch → retrieve → cancel", _DOC + "build-with-claude/batch-processing", CP_ONLY, "evidence"),
    _f("citations", "model", "인용", "Citations", "document + citations.enabled → text.citations[]",
       "document + citations.enabled → text.citations[]", _DOC + "build-with-claude/citations", ALL, "evidence"),
    _f("data_residency", "model", "데이터 레지던시 (inference_geo)", "Data residency (inference_geo)",
       "inference_geo us → usage.inference_geo 에코 (Bedrock은 엔드포인트 리전/추론 프로파일이 리전을 결정해 파라미터 비적용 → N/A)",
       "inference_geo us → echoed in usage.inference_geo (on Bedrock the endpoint/inference profile sets the region, so the parameter is N/A)",
       _DOC + "manage-claude/data-residency", CP_ONLY, "evidence",
       "공식 문서: Amazon Bedrock은 엔드포인트 URL 또는 추론 프로파일이 추론 리전을 결정하므로 inference_geo 비적용(not applicable). "
       "데이터 레지던시 자체는 리전 선택으로 충족되며 미지원이 아님 → Bedrock/Mantle 셀은 not_applicable"),
    _f("effort", "model", "Effort", "Effort", "output_config.effort low 수락 + 잘못된 값 400(파라미터 검증 증명)",
       "output_config.effort low accepted + invalid value → 400 (proves validation)", _DOC + "build-with-claude/effort", ALL, "negative"),
    _f("fallback_credit", "model", "Fallback 크레딧", "Fallback credit",
       "beta fallback-credit 수락, refusal 없이는 토큰 미발급 (beta 이름: CP 2026-07-01, Bedrock과 Mantle 2026-06-01)",
       "beta fallback-credit accepted, no token without a refusal (beta name: 2026-07-01 on CP, 2026-06-01 on Bedrock and Mantle)",
       _DOC + "build-with-claude/fallback-credit", ALL_BETA, "acceptance"),
    _f("pdf_support", "model", "PDF 입력", "PDF support", "base64 1페이지 PDF의 카나리 단어 질의",
       "Ask for the canary word inside a base64 1-page PDF", _DOC + "build-with-claude/pdf-support", ALL, "evidence"),
    _f("search_results", "model", "검색 결과 블록", "Search results", "search_result 블록 + citations → search_result_location",
       "search_result block + citations → search_result_location", _DOC + "build-with-claude/search-results", ALL, "evidence",
       "AWS Converse 문서는 구모델(Opus 4.1 등)만 나열 — 대표 모델에서 unsupported 가능"),
    _f("server_side_fallback", "model", "서버측 Fallback", "Server-side fallback",
       "fallbacks default + beta 수락만 검증 (fallback은 원 모델이 refusal을 낼 때만 발동해 짧은 프로브로는 응답 신호를 강제할 수 없음)",
       "fallbacks default + beta accepted — acceptance only (a fallback fires only on a refusal by the primary model, so a short probe cannot force a response signal)",
       _DOC + "build-with-claude/refusals-and-fallback",
       {"cp": "unknown", "mantle": "no", "bedrock_invoke": "no", "bedrock_converse": "no"}, "acceptance",
       "overview는 Claude API only, fallback-credit 페이지는 P-AWS 인식 시사 → 실측"),
    _f("structured_outputs", "model", "구조화 출력", "Structured outputs", "output_config.format json_schema → 스키마 유효 JSON",
       "output_config.format json_schema → schema-valid JSON", _DOC + "build-with-claude/structured-outputs",
       ALL, "evidence",
       "AWS 문서 'Structured outputs for Anthropic Claude models'(2026-10-19)가 bedrock-runtime(Converse, InvokeModel, "
       "Anthropic Messages API)과 bedrock-mantle 지원을 명시하고, Anthropic 'Claude in Amazon Bedrock' 페이지도 지원 기능에 "
       "넣었다 — 2026-10-20 기대치 갱신(이전: Bedrock 3열과 Mantle 미지원, 2026-09-05 실측 'Extra inputs are not permitted'). "
       "서울 in-region 온디맨드 FM은 지금도 거부한다(패리티 런에서 측정, 대표 모델 셀 아님)"),
    _f("strict_tool_use", "model", "Strict 도구", "Strict tool use", "strict:true 도구 → 입력 키 집합이 스키마와 일치",
       "strict:true tool → input keys exactly match schema", _DOC + "build-with-claude/structured-outputs",
       ALL, "evidence",
       "AWS 문서가 Claude의 두 메커니즘(JSON 스키마 출력, strict 도구)을 bedrock-runtime과 bedrock-mantle 공통으로 설명한다 — "
       "2026-10-20 기대치 갱신(이전: Bedrock 3열 미지원, Mantle 미확정)"),
    _f("extended_thinking", "model", "확장 추론(budget)", "Extended thinking (budget_tokens)",
       "대표 모델은 전부 adaptive-only(Fable 5.2, Opus 5.6, Opus 5.5, Sonnet 5.6, Sonnet 5.5, Haiku 5.5 포함) → 문서상 400이 정상; 정확한 거부 문구면 not_applicable",
       "All representative models are adaptive-only (incl. Fable 5.2, Opus 5.6, Opus 5.5, Sonnet 5.6, Sonnet 5.5, Haiku 5.5) → documented 400; exact rejection → not_applicable",
       _DOC + "build-with-claude/thinking", ALL, "negative"),
    # --- server-side tools ---
    _f("advisor_tool", "server_tools", "Advisor 도구", "Advisor tool", "advisor_20260301 → server_tool_use + advisor result",
       "advisor_20260301 → server_tool_use + advisor result", _DOC + "agents-and-tools/tool-use/advisor-tool", CP_BETA_ONLY, "evidence"),
    _f("code_execution", "server_tools", "코드 실행", "Code execution", "code_execution_20260521 → stdout에 22173",
       "code_execution_20260521 → stdout contains 22173", _DOC + "agents-and-tools/tool-use/code-execution-tool", CP_ONLY, "evidence"),
    _f("web_fetch", "server_tools", "웹 페치", "Web fetch", "web_fetch_20260209 → web_fetch_result",
       "web_fetch_20260209 → web_fetch_result", _DOC + "agents-and-tools/tool-use/web-fetch-tool", CP_ONLY, "evidence"),
    _f("web_search", "server_tools", "웹 검색", "Web search", "web_search_20260209 max_uses 1 → web_search_tool_result",
       "web_search_20260209 max_uses 1 → web_search_tool_result", _DOC + "agents-and-tools/tool-use/web-search-tool", CP_ONLY, "evidence"),
    # --- client-side tools ---
    _f("bash_tool", "client_tools", "Bash 도구", "Bash tool", "bash_20250124 → tool_use{bash}",
       "bash_20250124 → tool_use{bash}", _DOC + "agents-and-tools/tool-use/bash-tool", ALL, "evidence"),
    _f("browser_use", "client_tools", "브라우저 사용", "Browser use", "browser_toolset_20260801 → tool_use{toolset browser}",
       "browser_toolset_20260801 → tool_use{toolset browser}", _DOC + "agents-and-tools/tool-use/browser-use-tool", NONE, "evidence",
       "실측 2026-09-05: CP on AWS, Bedrock InvokeModel, bedrock-runtime Messages API에서 toolset 수락 + tool_use 방출 (문서상 미제공 → undocumented)"),
    _f("computer_use", "client_tools", "컴퓨터 사용", "Computer use", "toolset 20260801 시도 → 400이면 computer_20251124 + beta",
       "Try toolset 20260801 → on 400 fall back to computer_20251124 + beta", _DOC + "agents-and-tools/tool-use/computer-use-tool", ALL_BETA, "evidence",
       "실측 2026-09-23(Opus 5.5): CP on AWS, Mantle, bedrock-runtime Messages API, InvokeModel 모두 computer_toolset_20260801을 "
       "수락하고 tool_use 방출. Opus 5.5, Sonnet 5.5는 toolset 전용 모델이라 legacy computer_20251124는 400 거부"
       "(CP 실측 — Sonnet 5.5는 2026-09-30)"),
    _f("memory_tool", "client_tools", "메모리 도구", "Memory tool", "memory_20250818 → tool_use{memory view}",
       "memory_20250818 → tool_use{memory view}", _DOC + "agents-and-tools/tool-use/memory-tool", ALL, "evidence"),
    _f("text_editor", "client_tools", "텍스트 에디터", "Text editor", "text_editor_20250728 → tool_use{str_replace_based_edit_tool}",
       "text_editor_20250728 → tool_use{str_replace_based_edit_tool}", _DOC + "agents-and-tools/tool-use/text-editor-tool", ALL, "evidence"),
    # --- tool infrastructure ---
    _f("agent_skills", "tool_infra", "Agent Skills", "Agent Skills", "container.skills[pdf] + code_execution → container.id",
       "container.skills[pdf] + code_execution → container.id", _DOC + "agents-and-tools/agent-skills/overview", CP_BETA_ONLY, "evidence"),
    _f("fine_grained_tool_streaming", "tool_infra", "세분화 도구 스트리밍", "Fine-grained tool streaming",
       "eager_input_streaming + stream → input_json_delta 2개 이상", "eager_input_streaming + stream → 2+ input_json_delta",
       _DOC + "agents-and-tools/tool-use/fine-grained-tool-streaming", ALL, "evidence"),
    _f("mcp_connector", "tool_infra", "MCP 커넥터", "MCP connector", "mcp_servers + mcp_toolset → mcp_tool_use (공개 MCP 서버)",
       "mcp_servers + mcp_toolset → mcp_tool_use (public MCP server)", _DOC + "agents-and-tools/mcp-connector", CP_BETA_ONLY, "evidence",
       "서버 도달 실패는 inconclusive"),
    _f("programmatic_tool_calling", "tool_infra", "프로그래매틱 도구 호출", "Programmatic tool calling",
       "code_execution_20260120 + allowed_callers → tool_use.caller", "code_execution_20260120 + allowed_callers → tool_use.caller",
       _DOC + "agents-and-tools/tool-use/programmatic-tool-calling", CP_ONLY, "evidence"),
    _f("tool_search", "tool_infra", "도구 검색", "Tool search", "tool_search_tool_regex + defer_loading → tool_search_tool_result",
       "tool_search_tool_regex + defer_loading → tool_search_tool_result", _DOC + "agents-and-tools/tool-use/tool-search-tool",
       {"cp": "ga", "mantle": "ga", "bedrock_invoke": "ga", "bedrock_converse": "no"}, "evidence",
       "AWS: InvokeModel only — bedrock_messages는 문서에 없지만 실측 동작(기대치 unknown 유지, 2026-09-05)"),
    # --- context management ---
    _f("compaction", "context", "컴팩션", "Compaction",
       "beta compact-2026-01-12 + edits[compact_20260112] 수락만 검증 (컴팩션은 입력 토큰이 trigger 임계치를 넘을 때만 발동해 짧은 프로브로는 응답 신호를 강제할 수 없음, CP는 Models API capability를 보조 확인)",
       "beta compact-2026-01-12 + edits[compact_20260112] accepted — acceptance only (compaction fires only once input tokens pass the trigger threshold, unreachable by a short probe; CP adds a Models API capability check)",
       _DOC + "build-with-claude/compaction",
       {"cp": "beta", "mantle": "beta", "bedrock_invoke": "beta", "bedrock_converse": "no"}, "acceptance", "AWS: Converse 미지원"),
    _f("context_editing", "context", "컨텍스트 편집", "Context editing", "clear_tool_uses_20250919 → context_management.applied_edits",
       "clear_tool_uses_20250919 → context_management.applied_edits", _DOC + "build-with-claude/context-editing",
       {"cp": "beta", "mantle": "beta", "bedrock_invoke": "beta", "bedrock_converse": "unknown"}, "evidence"),
    _f("automatic_prompt_caching", "context", "자동 프롬프트 캐싱", "Automatic prompt caching",
       "최상위 cache_control + 안정 프리픽스 2회 → cache_creation/cache_read", "Top-level cache_control, 2 calls → cache_creation/cache_read",
       _DOC + "build-with-claude/prompt-caching#automatic-caching", ALL, "evidence"),
    _f("prompt_caching_5m", "context", "프롬프트 캐싱 5분", "Prompt caching (5m)", "블록 cache_control 2회 → cache_read > 0",
       "Block cache_control, 2 calls → cache_read > 0", _DOC + "build-with-claude/prompt-caching", ALL, "evidence"),
    _f("prompt_caching_1h", "context", "프롬프트 캐싱 1시간", "Prompt caching (1h)", "ttl 1h → ephemeral_1h_input_tokens 또는 2차 read",
       "ttl 1h → ephemeral_1h_input_tokens or read on 2nd call", _DOC + "build-with-claude/prompt-caching#1-hour-cache-duration", ALL, "evidence"),
    _f("token_counting", "context", "토큰 카운트", "Token counting", "count_tokens → input_tokens > 0",
       "count_tokens → input_tokens > 0", _DOC + "build-with-claude/token-counting",
       {"cp": "ga", "mantle": "ga", "bedrock_invoke": "no", "bedrock_converse": "no"}, "evidence",
       "AWS CountTokens 문서: CRIS 전용(global.*) 모델 미지원 — Mantle /anthropic count_tokens가 유일 경로 (실측 2026-09-05 일치). bedrock-runtime Messages API는 count_tokens 라우트 자체가 없음(coral UnknownOperationException)"),
    # --- files & endpoints ---
    _f("files_api", "files_endpoints", "Files API", "Files API", "업로드 → 조회 → 삭제",
       "Upload → get → delete", _DOC + "build-with-claude/files", CP_BETA_ONLY, "evidence"),
    _f("models_api", "files_endpoints", "Models API", "Models API", "GET /v1/models/{id} → id 일치 + capabilities",
       "GET /v1/models/{id} → id match + capabilities", _DOC + "api/models/list", CP_ONLY, "evidence"),
]
FEATURE_IDS = [f["id"] for f in FEATURES]
_FEATURE_BY_ID = {f["id"]: f for f in FEATURES}

#: bedrock_messages가 InvokeModel 기대치와 갈라지는 지점 (AWS 문서 + 실측 2026-09-05).
#: - token_counting: `/v1/messages/count_tokens` → coral UnknownOperationException (라우트 없음)
#: - tool_search: AWS 문서는 InvokeModel만 명시 → 이 경로는 기대치 미정(unknown), 실측으로 판정
#: structured_outputs, strict_tool_use는 2026-10-20에 빠졌다 — AWS 문서가 bedrock-runtime Anthropic Messages API를
#: 지원 경로로 명시해 InvokeModel 기대치(ga)를 그대로 상속한다.
_BEDROCK_MESSAGES_OVERRIDES: dict[str, str] = {
    "token_counting": "no",
    "tool_search": "unknown",
}
for _fid, _expected in _BEDROCK_MESSAGES_OVERRIDES.items():
    _FEATURE_BY_ID[_fid]["documented"]["bedrock_messages"] = _expected

# Converse가 표현할 수 없는 피처 → not_applicable (변환 오류로 판정을 오염시키지 않기 위해 호출하지 않음)
_CONVERSE_NOT_EXPRESSIBLE = frozenset({
    "bash_tool", "browser_use", "computer_use", "memory_tool", "text_editor",
    "fine_grained_tool_streaming", "automatic_prompt_caching", "context_editing",
    "tool_search", "compaction", "mcp_connector", "programmatic_tool_calling", "agent_skills",
    "advisor_tool", "code_execution", "web_fetch", "web_search",
})
# 공식 문서가 "비적용(not applicable)"으로 명시한 조합 → not_applicable (미지원과 구분해 오해를 막는다).
# data_residency: Amazon Bedrock(Mantle 포함)은 엔드포인트 URL/추론 프로파일이 추론 리전을 결정하므로 inference_geo 파라미터가 없다
# (platform.claude.com/docs/en/manage-claude/data-residency "Model availability" Note). 데이터 레지던시 자체는 리전 선택으로 충족.
_DATA_RESIDENCY_NA = ("Bedrock은 엔드포인트 리전/추론 프로파일이 추론 리전을 결정하므로 inference_geo 파라미터 비적용(공식 문서 명시), "
                      "데이터 레지던시 자체는 리전 선택으로 충족")
_NOT_APPLICABLE_BY_DOC: dict[tuple[str, str], str] = {
    ("data_residency", s): _DATA_RESIDENCY_NA for s in ("mantle", "bedrock_messages", "bedrock_invoke", "bedrock_converse")
}
# 검증 경로가 없는 조합 → skipped
_SKIPPED = frozenset({("context_window_1m", "mantle"), ("context_window_1m", "bedrock_messages"),
                      ("context_window_1m", "bedrock_invoke"), ("context_window_1m", "bedrock_converse")})


def documented_for(feature_id: str, surface: str) -> str:
    return _FEATURE_BY_ID[feature_id]["documented"][surface]


def is_applicable(feature_id: str, surface: str, model_key: str) -> tuple[bool, str | None]:
    """(실행 여부, 미실행 사유 상태). 사유는 'not_applicable' | 'skipped'."""
    if model_id_for(surface, model_key) is None:
        return False, "not_applicable"
    if surface == "bedrock_converse" and feature_id in _CONVERSE_NOT_EXPRESSIBLE:
        return False, "not_applicable"
    if (feature_id, surface) in _NOT_APPLICABLE_BY_DOC:
        return False, "not_applicable"
    if (feature_id, surface) in _SKIPPED:
        return False, "skipped"
    return True, None


def na_reason(feature_id: str, surface: str, model_key: str) -> str:
    if model_id_for(surface, model_key) is None:
        return _MODEL_BY_KEY[model_key].get("mantle_reason", "모델 미제공")
    if surface == "bedrock_converse" and feature_id in _CONVERSE_NOT_EXPRESSIBLE:
        return "Converse API에는 이 피처를 표현하는 필드가 없음"
    if (feature_id, surface) in _NOT_APPLICABLE_BY_DOC:
        return _NOT_APPLICABLE_BY_DOC[(feature_id, surface)]
    if (feature_id, surface) in _SKIPPED:
        return "capability 엔드포인트 없음 — 실전송 검증은 비용상 비활성"
    return ""

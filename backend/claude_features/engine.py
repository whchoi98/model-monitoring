"""Claude API Features 판정 순수 로직 (v2.23.0) — 외부 의존 없음, 단위 테스트 대상.

observed ∈ supported | unsupported | broken | inconclusive | skipped | not_applicable
verdict  ∈ match | drift | undocumented | none   (문서 기대치 vs 실측)
"""

from __future__ import annotations

from typing import Any

from parity.engine import classify_error as _parity_classify

STATUSES = ("supported", "unsupported", "broken", "inconclusive", "skipped", "not_applicable")

# parity._UNSUPPORTED_MARKERS 위에 본 기능에서 추가로 확인된 "깨끗한 거부" 시그니처
_EXTRA_UNSUPPORTED = (
    "unknown field",
    "not supported for this model",
    "does not support tool types",
    "for the `anthropic-beta` header",
    "unexpected value(s)",
    "is not available on this platform",
    "not available on",
    # 모델 단위 미제공 — Mantle Fable 5는 Covered Model 데이터 보존 옵트인이 없으면
    # "data retention mode 'default' is not available for this model"로 거부한다 (전체 스윕 실측)
    "is not available for this model",
    "no route",
    "http 404",
    "http 405",
    "not found",
)


def classify(error_message: str | None) -> str:
    if not error_message:
        return "broken"
    if _parity_classify(error_message) == "unsupported":
        return "unsupported"
    msg = error_message.lower()
    return "unsupported" if any(m in msg for m in _EXTRA_UNSUPPORTED) else "broken"


#: 완료가 안전 거부·콘텐츠 필터로 차단됐음을 알리는 stop_reason (Anthropic `refusal` / Bedrock `content_filtered`·`guardrail_intervened`)
BLOCKED_STOP_REASONS = frozenset({"refusal", "content_filtered", "guardrail_intervened"})


def blocked_stop_reason(*stop_reasons: str | None) -> str | None:
    """안전 거부·콘텐츠 필터로 차단된 첫 stop_reason (없으면 None).

    usage 기반 증거(캐시 읽기 등)는 완료가 실제로 생성돼야 측정된다. 차단된 응답을
    broken으로 기록하면 피처가 깨진 것처럼 보이고(오탐), supported로 기록하면 증거 없이
    통과한다 → inconclusive(측정 불가)로 분류해야 한다.
    """
    for sr in stop_reasons:
        if sr in BLOCKED_STOP_REASONS:
            return sr
    return None


def verdict(documented: str, observed: str) -> str:
    if documented == "unknown" or observed in ("inconclusive", "skipped", "not_applicable"):
        return "none"
    if documented in ("ga", "beta"):
        if observed == "supported":
            return "match"
        return "drift"  # unsupported | broken
    # documented == "no"
    if observed == "unsupported":
        return "match"
    if observed == "supported":
        return "undocumented"
    return "none"


def aggregate_cell(statuses: list[str]) -> dict[str, Any]:
    counts = {s: 0 for s in STATUSES}
    for s in statuses:
        if s in counts:
            counts[s] += 1
    probed = counts["supported"] + counts["unsupported"] + counts["broken"] + counts["inconclusive"]
    if not statuses:
        status = "empty"
    elif probed == 0:
        status = "not_applicable" if counts["not_applicable"] else "skipped"
    elif counts["broken"]:
        status = "broken"
    elif counts["supported"] == probed:
        status = "supported"
    elif counts["unsupported"] == probed:
        status = "unsupported"
    elif counts["inconclusive"] == probed:
        status = "inconclusive"
    else:
        status = "partial"
    return {"status": status, "counts": counts, "probed": probed}


def diff_runs(prev: dict[tuple, str], cur: dict[tuple, str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for key in sorted(cur):
        before, after = prev.get(key), cur[key]
        if before == after:
            continue
        feature, surface, model_key = key
        out.append({"feature": feature, "surface": surface, "model_key": model_key, "before": before, "after": after})
    return out


def change_kind(before_predecided: bool, after_predecided: bool, before_missing: bool = False) -> str:
    """런 간 변경 1건의 원인 태그 — "catalog"(카탈로그 규칙 변경) | "measured"(실측 변경).

    러너는 카탈로그 사전판정 행(`is_applicable` → not_applicable/skipped)을 latency_ms도 error_message도
    없이 저장하고(`runner.py` `run_features`의 `decided` 행), 프로브 행은 route-gate unsupported까지
    `run_probe`가 항상 latency를 채운다. latency가 없는 프로브 행은 transport 초기화 실패
    (`ProbeOutcome("broken", error="transport init: …")`)나 executor 예외뿐이고 이들은 항상 error를 남기므로,
    사전판정 판별식은 `latency_ms IS NULL AND error_message IS NULL`이다(호출자가 이 판정을 넘겨준다).
    before/after 어느 한쪽이 사전판정이면 카탈로그 변경, 둘 다 프로브 결과면 실측 변경.
    직전 런에 없던 셀(before_missing)은 카탈로그에 행/모델/surface가 추가됐다는 뜻이므로 항상 카탈로그 변경이다.
    (run #2→#3의 data_residency 15건은 documented도 catalog_version도 그대로였고 latency만 1180ms→null이었다 —
    documented 비교나 catalog_version 비교로는 잡히지 않는다. 반대로 자격 만료로 surface 전체가 broken이 된 런은
    latency가 비어도 error가 남으므로 실측 변경으로 태깅된다.)
    """
    if before_missing:
        return "catalog"
    return "catalog" if (before_predecided or after_predecided) else "measured"


def annotate_change_kinds(changes: list[dict[str, Any]], prev_predecided: set[tuple], cur_predecided: set[tuple]) -> list[dict[str, Any]]:
    """diff_runs 결과에 kind를 덧붙인다 — 키는 (feature, surface, model_key). diff_runs 자체는 그대로 둔다.

    `prev_predecided`/`cur_predecided`는 각 런의 사전판정 셀 키 집합
    (= `latency_ms IS NULL AND error_message IS NULL`인 행 — `change_kind` 참조).
    """
    out: list[dict[str, Any]] = []
    for c in changes:
        key = (c["feature"], c["surface"], c["model_key"])
        out.append({**c, "kind": change_kind(key in prev_predecided, key in cur_predecided, before_missing=c["before"] is None)})
    return out


def has_thinking_evidence(blocks: list[dict] | None) -> bool:
    """adaptive thinking 증거: thinking 블록이 있고 요약 텍스트나 서명 중 하나가 실제로 채워졌는가.

    Bedrock의 Fable 5.1은 요약 텍스트를 비워 보내고 signature만 채운다(추론은 실제로 수행) →
    블록 존재만 보는 검사는 빈 블록도 통과시키고, 텍스트만 보는 검사는 false-broken을 만든다.
    """
    b = find_block(blocks, "thinking")
    if b is None:
        return False
    return bool((b.get("thinking") or "").strip() or (b.get("signature") or "").strip())


def citation_is_search_result(citation: Any) -> bool:
    """인용 1건이 search_result 출처를 가리키는가 (Anthropic·Converse 양쪽 표기).

    Anthropic: ``{"type": "search_result_location", …}``
    Converse:  ``{"location": {"searchResultLocation": {"searchResultIndex": 0, …}}}`` — type 필드가 없다.
    """
    if not isinstance(citation, dict):
        return False
    if citation.get("type") == "search_result_location":
        return True
    loc = citation.get("location")
    return isinstance(loc, dict) and "searchResultLocation" in loc


#: effort 전용 허용값 — 이 중 `xhigh`는 다른 파라미터에 등장하지 않아 열거 자체가 지목 증거가 된다.
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


def effort_rejection_names_param(error_message: str | None, bad_value: str) -> bool:
    """effort 부정 제어의 400이 effort 파라미터를 지목했는가 (파싱·검증됐다는 증거).

    CP/Mantle은 필드 경로를 돌려준다: `output_config.effort: Input should be 'low', …`.
    Bedrock(InvokeModel·Converse)은 경로를 지우고 허용 variant만 남긴다:
    ``unknown variant `ultra`, expected one of `low`, `medium`, `high`, `xhigh`, `max` …``
    → 잘못된 값 + effort 전용 값 열거도 동등한 지목 증거로 인정한다. 아무 400이나 통과시키지는 않는다.
    """
    msg = (error_message or "").lower()
    if not msg:
        return False
    if "effort" in msg:
        return True
    return bad_value.lower() in msg and "xhigh" in msg


#: Bedrock Converse가 모델 쪽 검증 오류의 사유를 지우고 돌려주는 문구. Claude Opus 5.6, Sonnet 5.6에서 2026-12-21에 측정했다
#: (temperature, forced tool_choice, 잘못된 effort 값, thinking.type.enabled 모두 같은 문구. InvokeModel, bedrock-runtime
#: Messages API, CP는 같은 요청에 파라미터 이름을 돌려준다).
GENERIC_MODEL_REJECTION = "the provided request is not valid"


def is_generic_model_rejection(error_message: str | None) -> bool:
    """400이 사유 없는 일반 문구인가. 어느 파라미터가 거부됐는지 문구로는 알 수 없다.

    거부 문구로 판정하는 프로브(effort 부정 제어, extended_thinking의 adaptive-only 거부)는 이 문구를 받으면
    broken이나 unsupported가 아니라 inconclusive로 적는다. 요청은 거부됐지만 그 사유가 기대한 사유인지 확인할 수 없기 때문이다.
    """
    return GENERIC_MODEL_REJECTION in (error_message or "").lower()


def find_block(blocks: list[dict] | None, type_: str) -> dict | None:
    for b in blocks or []:
        if isinstance(b, dict) and b.get("type") == type_:
            return b
    return None


def has_block(blocks: list[dict] | None, type_: str) -> bool:
    return find_block(blocks, type_) is not None


def usage_int(usage: dict | None, *keys: str) -> int:
    if not usage:
        return 0
    for k in keys:
        v = usage.get(k)
        if isinstance(v, (int, float)):
            return int(v)
    return 0


def text_of(blocks: list[dict] | None) -> str:
    return "".join(b.get("text", "") for b in blocks or [] if isinstance(b, dict) and b.get("type") == "text")

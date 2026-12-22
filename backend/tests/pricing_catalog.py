"""pricing 테스트 공용 데이터 — 활성 61채널: 운영 /api/models(2026-09-26) 55채널 (v2.30.0) + v2.32.0 Claude Sonnet 5.5
(Global, CP), GPT 6.1 Sol (Global, US, us-east-1), 서울 in-region Claude Opus 5, Sonnet 5 + v2.33.0 Claude Haiku 5.5
(Global, US, CP), Claude Sonnet 5.5 US + v2.38.0 GPT 6.1 Terra (Global, US, us-east-1), OpenAI Mantle 인리전 us-east-1 일원화
(us-east-2, us-west-2 채널 8개 제외, GPT 6 Astra 인리전 us-west-2 → us-east-1) − v2.39.0 Claude Opus 4.7, Opus 4.6, Sonnet 4.6,
Haiku 4.5(Global, US, CP)와 GPT 5.4(us-east-1) 12채널 + v2.41.0 Claude Fable 5.2(Global, US, CP) − v2.42.0 Claude Fable 5(Global, US, CP) − v2.43.0 Claude Opus 4.8(Global, US, CP),
GPT 5.6 Sol, Terra, Luna(Global, us-east-1)와 GPT 5.5(us-east-1) 10채널 + v2.44.0 GPT 6.2 Astra, GPT 6.2 Sol(Global, US,
us-east-1) 6채널 + v2.45.0 GPT 5.6 Sol, Terra, Luna(Global, us-east-1) 6채널 복귀 + v2.46.0 Amazon Ergo 1.0(Global, US) 2채널
+ v2.47.0 GPT 6.3 Astra(Global, US, us-east-1) 3채널 + v2.48.0 Claude Opus 5.5 서울 in-region 1채널
+ v2.49.0 Claude Opus 5.6, Claude Sonnet 5.6(Global, US, CP) 6채널 = 활성 63채널. 수집 대상 아님."""

_GU = ("global", "us")
_CLAUDE = [  # (FM id, family_key, family, Bedrock 채널) — global/us는 CRIS 프로파일, AWS 리전은 in-region 온디맨드
    ("anthropic.claude-fable-5-2", "claude-fable-5-2", "Claude Fable 5.2", _GU),  # v2.41.0
    ("anthropic.claude-fable-5-1", "claude-fable-5-1", "Claude Fable 5.1", _GU),
    ("anthropic.claude-opus-5-6", "claude-opus-5-6", "Claude Opus 5.6", _GU),  # v2.49.0
    ("anthropic.claude-opus-5-5", "claude-opus-5-5", "Claude Opus 5.5", (*_GU, "ap-northeast-2")),  # 서울 in-region은 v2.48.0
    ("anthropic.claude-opus-5", "claude-opus-5", "Claude Opus 5", (*_GU, "ap-northeast-2")),
    ("anthropic.claude-sonnet-5-6", "claude-sonnet-5-6", "Claude Sonnet 5.6", _GU),  # v2.49.0
    ("anthropic.claude-sonnet-5-5", "claude-sonnet-5-5", "Claude Sonnet 5.5", _GU),  # us.는 2026-10-07부터(v2.33.0)
    ("anthropic.claude-sonnet-5", "claude-sonnet-5", "Claude Sonnet 5", (*_GU, "ap-northeast-2")),
    ("anthropic.claude-haiku-5-5", "claude-haiku-5-5", "Claude Haiku 5.5", _GU),
]
# CP 디스커버리 id
_CP_IDS = {
    "claude-fable-5-2": "claude-fable-5-2",
    "claude-fable-5-1": "claude-fable-5-1",
    "claude-opus-5-6": "claude-opus-5-6", "claude-opus-5-5": "claude-opus-5-5", "claude-opus-5": "claude-opus-5",
    "claude-sonnet-5-6": "claude-sonnet-5-6", "claude-sonnet-5-5": "claude-sonnet-5-5", "claude-sonnet-5": "claude-sonnet-5",
    "claude-haiku-5-5": "claude-haiku-5-5",
}
_OPENAI = [  # (FM id, family_key, family, channels) — prober _OPENAI_MODEL_SPECS와 같은 리전(Mantle 인리전 us-east-1만, v2.38.0)
    ("openai.gpt-6.3-astra", "gpt-6.3-astra", "GPT 6.3 Astra", ("global", "us", "us-east-1")),  # v2.47.0
    ("openai.gpt-6.2-astra", "gpt-6.2-astra", "GPT 6.2 Astra", ("global", "us", "us-east-1")),  # v2.44.0
    ("openai.gpt-6.2-sol", "gpt-6.2-sol", "GPT 6.2 Sol", ("global", "us", "us-east-1")),  # v2.44.0
    ("openai.gpt-6.1-sol", "gpt-6.1-sol", "GPT 6.1 Sol", ("global", "us", "us-east-1")),
    ("openai.gpt-6.1-terra", "gpt-6.1-terra", "GPT 6.1 Terra", ("global", "us", "us-east-1")),
    ("openai.gpt-6-astra", "gpt-6-astra", "GPT 6 Astra", ("global", "us", "us-east-1")),
    ("openai.gpt-6-sol", "gpt-6-sol", "GPT 6 Sol", ("global", "us", "us-east-1")),
    ("openai.gpt-6-luna", "gpt-6-luna", "GPT 6 Luna", ("global", "us", "us-east-1")),
    ("openai.gpt-5.6-sol", "gpt-5.6-sol", "GPT 5.6 Sol", ("global", "us-east-1")),  # v2.45.0 복귀 (v2.43.0~v2.44.x 제외)
    ("openai.gpt-5.6-terra", "gpt-5.6-terra", "GPT 5.6 Terra", ("global", "us-east-1")),
    ("openai.gpt-5.6-luna", "gpt-5.6-luna", "GPT 5.6 Luna", ("global", "us-east-1")),
]


def _openai_id(fm: str, region: str) -> str:
    return f"openai:{region}:{region}.{fm}" if region in ("global", "us") else f"openai:{region}:{fm}"


def _channel(region: str) -> str:
    return region if region in ("global", "us") else f"inregion:{region}"


def _bedrock_id(fm: str, channel: str) -> str:
    return f"{channel}.{fm}" if channel in ("global", "us") else f"bedrock:{channel}:{fm}"


# model_id → (family_key, family, provider, channel, source_kind, source_ref)
EXPECTED_IDENTITY: dict[str, tuple[str, str, str, str, str, str]] = {
    **{_bedrock_id(fm, c): (fk, fam, "anthropic", _channel(c), "offer", fm) for fm, fk, fam, cs in _CLAUDE for c in cs},
    "us.amazon.nova-2-lite-v1:0": ("nova-2-lite", "Nova 2.0 Lite", "amazon", "us", "pricelist", "nova-2-lite"),
    # Amazon Ergo 1.0 (v2.46.0) — Price List, 채널마다 usagetype이 달라 source_ref가 "<family_key>:<채널>"이다
    "global.amazon.ergo-1.0": ("ergo-1.0", "Ergo 1.0", "amazon", "global", "pricelist", "ergo-1.0:global"),
    "us.amazon.ergo-1.0": ("ergo-1.0", "Ergo 1.0", "amazon", "us", "pricelist", "ergo-1.0:us"),
    **{f"anthropic:{_CP_IDS[fk]}": (fk, fam, "anthropic", "cp", "anthropic_doc", fam) for _, fk, fam, _ in _CLAUDE if fk in _CP_IDS},
    **{_openai_id(fm, r): (fk, fam, "openai", _channel(r), "offer", fm) for fm, fk, fam, rs in _OPENAI for r in rs},
}


def _label(identity: tuple) -> str:
    _, family, provider, channel, _, _ = identity
    if channel == "cp":
        return f"Anthropic {family} (US)"
    suffix = {"global": "Global", "us": "US"}.get(channel) or channel.split(":", 1)[1]
    return f"{'OpenAI' if provider == 'openai' else 'Bedrock'} {family} ({suffix})"


ACTIVE_MODELS: dict[str, str] = {mid: _label(i) for mid, i in EXPECTED_IDENTITY.items()}  # prober 라벨 규약

# v2.31.0: active_channels가 OpenAI 패밀리마다 끝에 덧붙이는 표시 전용 "OpenAI 공식 가격" 채널(ACTIVE_MODELS 순서)
OPENAI_LIST_IDS: list[str] = [f"openai-list:{fk}" for _, fk, _, _ in _OPENAI]

# 휴면 1P — 기본 숨김 패턴 "(1P)". v2.43.0부터 1P 스펙이 없어(GPT 5.5, 5.6 세대를 뺐다) 등록되는 1P 채널도 없다.
# v2.45.0에 GPT 5.6을 되살릴 때도 1P 스펙은 되살리지 않았다.
HIDDEN_1P_MODELS: dict[str, str] = {}
# v2.43.0 이전의 휴면 1P 라벨 — 저장 행이 있으면 "(1P)"가 숨긴다(GPT 5.5는 계열 패턴도 숨긴다)
RETIRED_1P_MODELS: dict[str, str] = {
    f"openai:1p:{fk}": f"OpenAI {fam} (1P)"
    for fk, fam in (("gpt-5.6-sol", "GPT 5.6 Sol"), ("gpt-5.6-terra", "GPT 5.6 Terra"),
                    ("gpt-5.6-luna", "GPT 5.6 Luna"), ("gpt-5.5", "GPT 5.5"))
}

# 2026-09-23 CP /v1/models 실측 순서 — 점 버전이 base보다 먼저 온다
CP_MODEL_IDS_20260923 = [
    "claude-opus-5-5", "claude-fable-5-1", "claude-opus-5", "claude-sonnet-5", "claude-fable-5",
    "claude-opus-4-8", "claude-opus-4-7", "claude-sonnet-4-6", "claude-opus-4-6",
    "claude-opus-4-5-20251101", "claude-haiku-4-5-20251001", "claude-sonnet-4-5-20250929",
]
# 2026-09-30 실측 — claude-sonnet-5-5가 claude-sonnet-5보다 먼저(맨 앞) 온다
CP_MODEL_IDS_20260930 = ["claude-sonnet-5-5", *CP_MODEL_IDS_20260923]
# 2026-10-07 실측 — claude-haiku-5-5가 맨 앞에 온다(v2.33.0)
CP_MODEL_IDS_20261007 = ["claude-haiku-5-5", *CP_MODEL_IDS_20260930]
# 2026-11-09 실측 — claude-fable-5-2가 맨 앞에 오고 나머지 순서도 바뀌었다(v2.41.0)
CP_MODEL_IDS_20261109 = [
    "claude-fable-5-2", "claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-1", "claude-opus-5",
    "claude-sonnet-5", "claude-fable-5", "claude-opus-4-8", "claude-opus-4-7", "claude-sonnet-4-6", "claude-opus-4-6",
    "claude-opus-4-5-20251101", "claude-haiku-4-5-20251001", "claude-sonnet-4-5-20250929",
]
# 2026-12-21 실측 — claude-sonnet-5-6, claude-opus-5-6이 맨 앞에 온다(v2.49.0). claude-sonnet-4-5-20250929는 목록에서 빠졌다.
CP_MODEL_IDS_20261221 = [
    "claude-sonnet-5-6", "claude-opus-5-6", "claude-fable-5-2", "claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5",
    "claude-fable-5-1", "claude-opus-5", "claude-sonnet-5", "claude-fable-5", "claude-opus-4-8", "claude-opus-4-7",
    "claude-sonnet-4-6", "claude-opus-4-6", "claude-opus-4-5-20251101", "claude-haiku-4-5-20251001",
]

# v2.39.0(2026-10-27 사용자 결정, ADR-034)에 모니터링에서 뺀 채널 — 카탈로그에 없고, 저장 행은 기본 숨김 패턴이 가린다
RETIRED_V239_MODELS: dict[str, str] = {
    **{f"{ch}.{fm}": f"Bedrock {fam} ({'Global' if ch == 'global' else 'US'})"
       for fm, fam in (("anthropic.claude-opus-4-7", "Claude Opus 4.7"), ("anthropic.claude-opus-4-6-v1", "Claude Opus 4.6"),
                       ("anthropic.claude-sonnet-4-6", "Claude Sonnet 4.6"),
                       ("anthropic.claude-haiku-4-5-20251001-v1:0", "Claude Haiku 4.5"))
       for ch in _GU},
    "anthropic:claude-opus-4-7": "Anthropic Claude Opus 4.7 (US)",
    "anthropic:claude-sonnet-4-6": "Anthropic Claude Sonnet 4.6 (US)",
    "anthropic:claude-haiku-4-5-20251001": "Anthropic Claude Haiku 4.5 (US)",
    "openai:us-east-1:openai.gpt-5.4": "OpenAI GPT 5.4 (us-east-1)",
}

# v2.45.0(2026-11-25 사용자 요청, ADR-040)에 되살린 채널 — v2.43.0에 뺐던 GPT 5.6 Sol, Terra, Luna의 Global CRIS와 Mantle us-east-1
REENABLED_V245_MODELS: dict[str, str] = {
    f"openai:{r}:{'global.' if r == 'global' else ''}openai.{fk}": f"OpenAI {fam} ({'Global' if r == 'global' else r})"
    for fk, fam in (("gpt-5.6-sol", "GPT 5.6 Sol"), ("gpt-5.6-terra", "GPT 5.6 Terra"), ("gpt-5.6-luna", "GPT 5.6 Luna"))
    for r in ("global", "us-east-1")
}

# v2.43.0(2026-11-10 사용자 결정, ADR-038)에 모니터링에서 뺀 채널 중 지금도 빠져 있는 것 — 카탈로그에 없고, 저장 행은 기본 숨김
# 패턴이 가린다. 그때는 GPT 5.6 여섯 채널까지 10채널이었다(REENABLED_V245_MODELS).
RETIRED_V243_MODELS: dict[str, str] = {
    "global.anthropic.claude-opus-4-8": "Bedrock Claude Opus 4.8 (Global)",
    "us.anthropic.claude-opus-4-8": "Bedrock Claude Opus 4.8 (US)",
    "anthropic:claude-opus-4-8": "Anthropic Claude Opus 4.8 (US)",
    "openai:us-east-1:openai.gpt-5.5": "OpenAI GPT 5.5 (us-east-1)",
}

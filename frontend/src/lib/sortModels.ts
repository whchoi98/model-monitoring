// 모델 카드/이력 정렬 공통 유틸.
// 1차: 모델 family 우선순위 (Fable 5.2 > Fable 5.1 > Opus 5.6 > Opus 5.5 > Opus 5 > ... > Haiku 5.5 > Nova > Ergo > GPT 6.x > GPT 5.6)
// ⚠️ includes 매칭이므로 "Claude Fable 5"는 "Claude Fable 5.1", "Claude Fable 5.2" 라벨에도, "Claude Opus 5"는 "Claude Opus 5.6",
// "Claude Opus 5.5" 라벨에도 포함된다 — 더 긴 이름(5.2, 5.1, 5.6, 5.5)이 반드시 앞에 와야 함.
// "Claude Sonnet 5"도 "Claude Sonnet 5.6"(v2.49.0), "Claude Sonnet 5.5"(v2.32.0) 라벨에 포함된다.
// 2차: 채널 순서 (Anthropic > Global[Bedrock·OpenAI 공통] > US[Bedrock US·OpenAI US CRIS] > 리전[Bedrock In-Region (ap-northeast-2), OpenAI Mantle 리전])
// FAMILY 매칭은 substring `includes` 기반이므로 "Bedrock " prefix 유무에 관계없이 동작.
// 모델명 라벨은 backend에서 "Bedrock " 또는 "Anthropic " prefix가 붙은 형태로 응답.
export const FAMILY_ORDER = [
  "Claude Fable 5.2",
  "Claude Fable 5.1",
  "Claude Opus 5.6", // v2.49.0 (2026-12-21, ADR-045) — 새 모델이 같은 계열의 5.5 앞
  "Claude Opus 5.5",
  "Claude Opus 5",
  "Claude Sonnet 5.6", // v2.49.0
  "Claude Sonnet 5.5",
  "Claude Sonnet 5",
  "Claude Haiku 5.5",
  "Nova 2.0 Lite",
  "Ergo 1.0", // v2.46.0 (2026-12-02, ADR-041) — Nova 2.0 Lite와 함께 Amazon 묶음
  "GPT 6.3 Astra", // v2.47.0 (2026-12-11, ADR-043) — 다른 Astra 라벨(6.2, 6)과 서로 포함하지 않는다
  "GPT 6.2 Astra",
  "GPT 6.2 Sol",
  "GPT 6.1 Sol",
  "GPT 6.1 Terra",
  "GPT 6 Astra",
  "GPT 6 Sol",
  "GPT 6 Luna",
  // v2.45.0 (사용자 요청 2026-11-25, ADR-040): GPT 5.6 Sol, Terra, Luna를 예전 자리(GPT 6 세대 뒤)에 되살렸다.
  "GPT 5.6 Sol",
  "GPT 5.6 Terra",
  "GPT 5.6 Luna",
];

// 모니터링 catalogue에서 제외된 모델 (ADR-017). backend silent bug 대비 frontend hard-filter.
// "(1P)": OpenAI 1P direct 채널 — 2026-07-31 사용자 결정으로 비교에서 제외(비노출).
// 백엔드 등록은 env로 꺼졌고(ENABLE_OPENAI_1P), 이 필터는 과거 DB 행의 노출을 막는 이중 방어.
// Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5, GPT 5.4: 2026-10-27 사용자 결정으로 모니터링과 화면 메뉴에서 제외(v2.39.0,
// ADR-034). 백엔드 visibility.py 기본 숨김 패턴과 같은 이중 방어다. 남은 패밀리 이름은 이 문자열을 포함하지 않는다(tests 고정).
const EXCLUDED_FAMILIES = [
  "Opus 4.5", "Sonnet 4.5", "(1P)",
  "Opus 4.7", "Opus 4.6", "Sonnet 4.6", "Haiku 4.5", "GPT 5.4",
  // v2.42.0 (사용자 결정 2026-11-10, ADR-037): Fable 5 — includes 매칭이라 괄호까지 넣는다("Claude Fable 5"만 쓰면 5.1, 5.2 라벨도 걸린다).
  "Claude Fable 5 (",
  // v2.43.0 (사용자 결정 2026-11-10, ADR-038): Claude Opus 4.8, GPT 5.5. 남은 라벨과 겹치지 않는다.
  // 그때 함께 넣은 "GPT 5.6"은 v2.45.0에 그 계열을 되살리며 뺐다(ADR-040) — 1P 라벨은 "(1P)"가 계속 가린다.
  "Opus 4.8", "GPT 5.5",
];

export function isExcludedModel(modelName: string): boolean {
  return EXCLUDED_FAMILIES.some((p) => modelName.includes(p));
}

export function familyRank(name: string): number {
  for (let i = 0; i < FAMILY_ORDER.length; i++) {
    if (name.includes(FAMILY_ORDER[i])) return i;
  }
  return FAMILY_ORDER.length;
}

// 소문자 AWS 리전 서픽스 — Bedrock In-Region "(ap-northeast-2)"(v2.32.0)과 OpenAI Mantle 리전 "(us-east-1)".
// 유사 리전 "(Global)", "(US)"와 "(1P)"는 해당하지 않는다.
const AWS_REGION_SUFFIX = /\([a-z]{2}(?:-[a-z]+)+-\d+\)$/;

export function hasAwsRegionSuffix(name: string): boolean {
  return AWS_REGION_SUFFIX.test(name);
}

export function channelRank(name: string): number {
  if (name.startsWith("Anthropic ")) return 0;
  // "(Global)"은 provider 무관 최우선 채널 — Bedrock Global(Claude)과 OpenAI Global
  // cross-region 프로파일(v2.20.0) 모두 해당. 이 검사가 startsWith("OpenAI ")보다
  // 반드시 앞에 있어야 OpenAI Global이 리전 채널(rank 3)보다 앞선다 — 순서 바꾸지 말 것.
  if (name.includes("(Global)")) return 1;
  // OpenAI US CRIS(v2.25.0, "OpenAI … (US)")는 리전 채널보다 앞선 US 티어 — Bedrock US와 동일 rank.
  // 패밀리가 다르면 rank 비교가 일어나지 않으므로 Bedrock 카드 순서에는 영향이 없다.
  // 이 분기 없이 localeCompare에 맡기면 "(us-west-2)"가 "(US)"보다 먼저 정렬된다(ICU 실측).
  if (name.startsWith("OpenAI ") && name.endsWith("(US)")) return 2;
  if (name.startsWith("OpenAI ")) return 3; // OpenAI 리전 채널 티어 (us-east-1 → us-east-2 → us-west-2)
  // Bedrock In-Region(v2.32.0, "Bedrock Claude Opus 5 (ap-northeast-2)") — 소문자 AWS 리전 서픽스는 US 티어 뒤(rank 3).
  // 이 분기가 없으면 기본값 2(Bedrock US)와 동률이 되어 localeCompare가 "(ap-northeast-2)"를 "(US)"보다 앞에 둔다(ICU 실측).
  if (hasAwsRegionSuffix(name)) return 3;
  return 2; // Bedrock US (default)
}

export function sortResults<T extends { model_name: string }>(results: T[]): T[] {
  return [...results].sort((a, b) => {
    const fa = familyRank(a.model_name);
    const fb = familyRank(b.model_name);
    if (fa !== fb) return fa - fb;
    const ca = channelRank(a.model_name);
    const cb = channelRank(b.model_name);
    if (ca !== cb) return ca - cb;
    return a.model_name.localeCompare(b.model_name);
  });
}

/**
 * family 이름(예: "Claude Sonnet 5.5")이 붙은 묶음을 FAMILY_ORDER 순으로 — 모르는 family는 뒤에 알파벳순.
 * 신뢰성 페이지가 쓴다(backend는 family를 알파벳순으로 보내 "Claude Sonnet 5"가 "Claude Sonnet 5.5"보다 먼저 온다).
 */
export function sortByFamily<T extends { family: string }>(groups: readonly T[]): T[] {
  return [...groups].sort((a, b) => familyRank(a.family) - familyRank(b.family) || a.family.localeCompare(b.family));
}

/** 정렬 후 family 단위로 그룹화 — 각 family가 별도 row를 차지하도록 UI에서 사용. */
export function groupByFamily<T extends { model_name: string }>(results: T[]): T[][] {
  const sorted = sortResults(results);
  const groups: T[][] = [];
  let current: T[] = [];
  let currentRank = -1;
  for (const r of sorted) {
    const rank = familyRank(r.model_name);
    if (rank !== currentRank) {
      if (current.length) groups.push(current);
      current = [r];
      currentRank = rank;
    } else {
      current.push(r);
    }
  }
  if (current.length) groups.push(current);
  return groups;
}

import { describe, expect, it } from "vitest";
import { FAMILY_ORDER, channelRank, familyRank, groupByFamily, hasAwsRegionSuffix, isExcludedModel, sortByFamily, sortResults } from "./sortModels";

// Fable 5.1 (v2.22.0), Fable 5.2 (v2.41.0) — includes 매칭에서 "Claude Fable 5"가 점 버전 라벨에 포함되는 접두 충돌 회귀 방지.
// Fable 5는 v2.42.0(사용자 결정 2026-11-10, ADR-037)에 모니터링에서 뺐다.
describe("sortModels — Fable 5.x family ranking", () => {
  it("ranks Fable 5.2 then Fable 5.1 first, and Fable 5 is out of the order and excluded (v2.42.0)", () => {
    expect(familyRank("Bedrock Claude Fable 5.1 (Global)")).toBe(1); // Fable 5.2 is rank 0 since v2.41.0
    expect(familyRank("Bedrock Claude Fable 5 (Global)")).toBe(FAMILY_ORDER.length);
    expect(FAMILY_ORDER).not.toContain("Claude Fable 5");
    for (const label of ["Bedrock Claude Fable 5 (Global)", "Bedrock Claude Fable 5 (US)", "Anthropic Claude Fable 5 (US)"]) {
      expect(isExcludedModel(label), label).toBe(true);
    }
    // the exclusion carries the parenthesis, so the point releases stay visible
    for (const label of ["Bedrock Claude Fable 5.1 (Global)", "Anthropic Claude Fable 5.1 (US)", "Bedrock Claude Fable 5.2 (US)",
      "Anthropic Claude Fable 5.2 (US)"]) {
      expect(isExcludedModel(label), label).toBe(false);
    }
  });

  it("ranks Fable 5.2 first, above Fable 5.1, and keeps its three channels together (v2.41.0)", () => {
    // includes matching: "Claude Fable 5" is a substring of "Claude Fable 5.2", so the point release must come first
    expect(familyRank("Bedrock Claude Fable 5.2 (Global)")).toBe(0);
    expect(familyRank("Anthropic Claude Fable 5.2 (US)")).toBe(0);
    const rows = [
      { model_name: "Bedrock Claude Fable 5.1 (Global)" },
      { model_name: "Bedrock Claude Fable 5.2 (US)" },
      { model_name: "Bedrock Claude Opus 5.5 (Global)" },
      { model_name: "Anthropic Claude Fable 5.2 (US)" },
      { model_name: "Bedrock Claude Fable 5.2 (Global)" },
    ];
    expect(sortResults(rows).map((r) => r.model_name)).toEqual([
      "Anthropic Claude Fable 5.2 (US)",
      "Bedrock Claude Fable 5.2 (Global)",
      "Bedrock Claude Fable 5.2 (US)",
      "Bedrock Claude Fable 5.1 (Global)",
      "Bedrock Claude Opus 5.5 (Global)",
    ]);
    expect(groupByFamily(rows).map((g) => g.length)).toEqual([3, 1, 1]);
  });

  it("groups the three Fable 5.1 channels together, Anthropic first", () => {
    const rows = [
      { model_name: "Bedrock Claude Opus 5.5 (US)" },
      { model_name: "Bedrock Claude Fable 5.1 (US)" },
      { model_name: "Anthropic Claude Fable 5.1 (US)" },
      { model_name: "Bedrock Claude Fable 5.1 (Global)" },
      { model_name: "Bedrock Claude Opus 5 (Global)" },
    ];
    const sorted = sortResults(rows).map((r) => r.model_name);
    expect(sorted).toEqual([
      "Anthropic Claude Fable 5.1 (US)",
      "Bedrock Claude Fable 5.1 (Global)",
      "Bedrock Claude Fable 5.1 (US)",
      "Bedrock Claude Opus 5.5 (US)",
      "Bedrock Claude Opus 5 (Global)",
    ]);
    const groups = groupByFamily(rows);
    expect(groups.map((g) => g.length)).toEqual([3, 1, 1]);
  });
});

// GPT 6 Astra (v2.25.0) — OpenAI 블록 최상단 family + 채널 순서 Global → US → 리전 고정.
describe("sortModels — GPT 6 Astra", () => {
  it("ranks GPT 6 Astra above every GPT 5.x family", () => {
    expect(familyRank("OpenAI GPT 6 Astra (Global)")).toBeLessThan(
      familyRank("OpenAI GPT 5.6 Sol (Global)"),
    );
    expect(familyRank("OpenAI GPT 6 Astra (US)")).toBe(familyRank("OpenAI GPT 6 Astra (us-west-2)"));
  });

  it("orders channels Global → US → region", () => {
    expect(channelRank("OpenAI GPT 6 Astra (Global)")).toBeLessThan(
      channelRank("OpenAI GPT 6 Astra (US)"),
    );
    expect(channelRank("OpenAI GPT 6 Astra (US)")).toBeLessThan(
      channelRank("OpenAI GPT 6 Astra (us-west-2)"),
    );
  });

  // localeCompare tie-break에 맡기면 "(us-west-2)"가 "(US)"보다 먼저 온다(ICU 실측) — 회귀 방지.
  it("sorts the three channels in Global → US → region order and groups them as one family", () => {
    const rows = [
      { model_name: "OpenAI GPT 6 Astra (us-west-2)" },
      { model_name: "OpenAI GPT 5.6 Luna (us-east-1)" },
      { model_name: "OpenAI GPT 6 Astra (US)" },
      { model_name: "OpenAI GPT 6 Astra (Global)" },
    ];
    expect(sortResults(rows).map((r) => r.model_name)).toEqual([
      "OpenAI GPT 6 Astra (Global)",
      "OpenAI GPT 6 Astra (US)",
      "OpenAI GPT 6 Astra (us-west-2)",
      "OpenAI GPT 5.6 Luna (us-east-1)",
    ]);
    expect(groupByFamily(rows).map((g) => g.length)).toEqual([3, 1]);
  });

  it("keeps Bedrock/Anthropic Claude ordering unchanged", () => {
    const rows = [
      { model_name: "Bedrock Claude Fable 5.1 (US)" },
      { model_name: "Bedrock Claude Fable 5.1 (Global)" },
      { model_name: "Anthropic Claude Fable 5.1 (US)" },
    ];
    expect(sortResults(rows).map((r) => r.model_name)).toEqual([
      "Anthropic Claude Fable 5.1 (US)",
      "Bedrock Claude Fable 5.1 (Global)",
      "Bedrock Claude Fable 5.1 (US)",
    ]);
  });

  it("does not hide GPT 6 Astra behind the excluded-family hard filter", () => {
    for (const n of [
      "OpenAI GPT 6 Astra (Global)",
      "OpenAI GPT 6 Astra (US)",
      "OpenAI GPT 6 Astra (us-west-2)",
    ]) {
      expect(isExcludedModel(n)).toBe(false);
    }
  });
});

// Opus 5.5 (v2.27.0) — includes 매칭에서 "Claude Opus 5"가 "Claude Opus 5.5"에 포함되는 접두 충돌 회귀 방지.
describe("sortModels — Opus 5.5 vs Opus 5 family ranking", () => {
  it("ranks Opus 5.5 between Fable 5.1 and Opus 5, as separate families", () => {
    const r55 = familyRank("Bedrock Claude Opus 5.5 (Global)");
    expect(r55).toBeGreaterThan(familyRank("Bedrock Claude Fable 5.1 (Global)"));
    expect(r55).toBeLessThan(familyRank("Bedrock Claude Opus 5 (Global)"));
    expect(familyRank("Anthropic Claude Opus 5.5 (US)")).toBe(r55);
  });

  it("groups the three Opus 5.5 channels together, Anthropic first", () => {
    const rows = [
      { model_name: "Bedrock Claude Opus 5 (US)" },
      { model_name: "Bedrock Claude Opus 5.5 (US)" },
      { model_name: "Anthropic Claude Opus 5 (US)" },
      { model_name: "Anthropic Claude Opus 5.5 (US)" },
      { model_name: "Bedrock Claude Opus 5.5 (Global)" },
    ];
    expect(sortResults(rows).map((r) => r.model_name)).toEqual([
      "Anthropic Claude Opus 5.5 (US)",
      "Bedrock Claude Opus 5.5 (Global)",
      "Bedrock Claude Opus 5.5 (US)",
      "Anthropic Claude Opus 5 (US)",
      "Bedrock Claude Opus 5 (US)",
    ]);
    expect(groupByFamily(rows).map((g) => g.length)).toEqual([3, 2]);
  });
});

// Opus 5.6, Sonnet 5.6 (v2.49.0) — includes 매칭에서 "Claude Opus 5"가 "Claude Opus 5.6"에, "Claude Sonnet 5"가 "Claude Sonnet 5.6"에
// 포함되는 접두 충돌 회귀 방지. 새 모델이 같은 계열의 5.5 앞이다. 채널은 CP, Global, US 셋이고 서울 in-region은 없다.
describe("sortModels — Opus 5.6 and Sonnet 5.6 family ranking", () => {
  it("ranks each 5.6 model right before its 5.5 model, as a separate family", () => {
    for (const line of ["Opus", "Sonnet"]) {
      const r56 = familyRank(`Bedrock Claude ${line} 5.6 (Global)`);
      expect(familyRank(`Bedrock Claude ${line} 5.5 (Global)`), line).toBe(r56 + 1);
      expect(familyRank(`Bedrock Claude ${line} 5 (Global)`), line).toBe(r56 + 2);
      expect(familyRank(`Bedrock Claude ${line} 5.6 (US)`), line).toBe(r56);
      expect(familyRank(`Anthropic Claude ${line} 5.6 (US)`), line).toBe(r56);
    }
    expect(FAMILY_ORDER.slice(0, 9)).toEqual(["Claude Fable 5.2", "Claude Fable 5.1", "Claude Opus 5.6", "Claude Opus 5.5",
      "Claude Opus 5", "Claude Sonnet 5.6", "Claude Sonnet 5.5", "Claude Sonnet 5", "Claude Haiku 5.5"]);
    // a shorter Claude family name always comes after every longer name that contains it
    const claude = FAMILY_ORDER.filter((family) => family.startsWith("Claude "));
    for (const [index, family] of claude.entries()) {
      expect(claude.slice(index + 1).filter((later) => later.includes(family)), family).toEqual([]);
    }
  });

  it("groups the three channels of each 5.6 model together, Anthropic first", () => {
    const rows = [
      { model_name: "Bedrock Claude Sonnet 5.5 (Global)" },
      { model_name: "Bedrock Claude Sonnet 5.6 (US)" },
      { model_name: "Bedrock Claude Opus 5 (ap-northeast-2)" },
      { model_name: "Bedrock Claude Opus 5.6 (US)" },
      { model_name: "Anthropic Claude Sonnet 5.6 (US)" },
      { model_name: "Bedrock Claude Opus 5.5 (ap-northeast-2)" },
      { model_name: "Bedrock Claude Opus 5.6 (Global)" },
      { model_name: "Bedrock Claude Sonnet 5.6 (Global)" },
      { model_name: "Anthropic Claude Opus 5.6 (US)" },
    ];
    expect(sortResults(rows).map((r) => r.model_name)).toEqual([
      "Anthropic Claude Opus 5.6 (US)",
      "Bedrock Claude Opus 5.6 (Global)",
      "Bedrock Claude Opus 5.6 (US)",
      "Bedrock Claude Opus 5.5 (ap-northeast-2)",
      "Bedrock Claude Opus 5 (ap-northeast-2)",
      "Anthropic Claude Sonnet 5.6 (US)",
      "Bedrock Claude Sonnet 5.6 (Global)",
      "Bedrock Claude Sonnet 5.6 (US)",
      "Bedrock Claude Sonnet 5.5 (Global)",
    ]);
    expect(groupByFamily(rows).map((g) => g.length)).toEqual([3, 1, 1, 3, 1]);
    for (const row of rows) expect(isExcludedModel(row.model_name), row.model_name).toBe(false);
  });
});

// GPT 6 Sol / Luna (v2.27.0) — GPT 6 Astra 다음, GPT 5.x보다 위. 채널은 Global → US → us-east-1.
describe("sortModels — GPT 6 Sol / Luna", () => {
  it("orders GPT 6 families Astra → Sol → Luna, all above GPT 5.6 Sol", () => {
    const astra = familyRank("OpenAI GPT 6 Astra (Global)");
    const sol = familyRank("OpenAI GPT 6 Sol (Global)");
    const luna = familyRank("OpenAI GPT 6 Luna (Global)");
    expect(astra).toBeLessThan(sol);
    expect(sol).toBeLessThan(luna);
    expect(luna).toBeLessThan(familyRank("OpenAI GPT 5.6 Sol (Global)"));
  });

  it("sorts each family's three channels Global → US → us-east-1", () => {
    const rows = [
      { model_name: "OpenAI GPT 6 Luna (us-east-1)" },
      { model_name: "OpenAI GPT 6 Sol (us-east-1)" },
      { model_name: "OpenAI GPT 6 Luna (US)" },
      { model_name: "OpenAI GPT 6 Sol (Global)" },
      { model_name: "OpenAI GPT 6 Sol (US)" },
      { model_name: "OpenAI GPT 6 Luna (Global)" },
    ];
    expect(sortResults(rows).map((r) => r.model_name)).toEqual([
      "OpenAI GPT 6 Sol (Global)",
      "OpenAI GPT 6 Sol (US)",
      "OpenAI GPT 6 Sol (us-east-1)",
      "OpenAI GPT 6 Luna (Global)",
      "OpenAI GPT 6 Luna (US)",
      "OpenAI GPT 6 Luna (us-east-1)",
    ]);
    expect(groupByFamily(rows).map((g) => g.length)).toEqual([3, 3]);
  });
});

// Sonnet 5.5 (v2.32.0) — includes 매칭에서 "Claude Sonnet 5"가 "Claude Sonnet 5.5"에 포함되는 접두 충돌 회귀 방지.
// Sonnet 5.5는 us. 프로파일이 없어 Bedrock Global + CP 2채널이다.
describe("sortModels — Sonnet 5.5 vs Sonnet 5 family ranking", () => {
  it("ranks Sonnet 5.5 between Opus 5 and Sonnet 5, as separate families", () => {
    const r55 = familyRank("Bedrock Claude Sonnet 5.5 (Global)");
    expect(r55).toBeGreaterThan(familyRank("Bedrock Claude Opus 5 (Global)"));  // Opus 4.8 sat in between until v2.42.x
    expect(r55).toBeLessThan(familyRank("Bedrock Claude Sonnet 5 (Global)"));
    expect(familyRank("Anthropic Claude Sonnet 5.5 (US)")).toBe(r55);
  });

  it("groups Sonnet 5.5 apart from the four Sonnet 5 channels, Anthropic first", () => {
    const rows = [
      { model_name: "Bedrock Claude Sonnet 5 (ap-northeast-2)" },
      { model_name: "Bedrock Claude Sonnet 5 (US)" },
      { model_name: "Bedrock Claude Sonnet 5.5 (Global)" },
      { model_name: "Anthropic Claude Sonnet 5 (US)" },
      { model_name: "Bedrock Claude Sonnet 5 (Global)" },
      { model_name: "Anthropic Claude Sonnet 5.5 (US)" },
    ];
    expect(sortResults(rows).map((r) => r.model_name)).toEqual([
      "Anthropic Claude Sonnet 5.5 (US)",
      "Bedrock Claude Sonnet 5.5 (Global)",
      "Anthropic Claude Sonnet 5 (US)",
      "Bedrock Claude Sonnet 5 (Global)",
      "Bedrock Claude Sonnet 5 (US)",
      "Bedrock Claude Sonnet 5 (ap-northeast-2)",
    ]);
    expect(groupByFamily(rows).map((g) => g.length)).toEqual([2, 4]);
  });
});

// 서울 In-Region (v2.32.0) — "Bedrock <family> (ap-northeast-2)"는 US 티어 뒤 리전 티어(rank 3).
describe("sortModels — Bedrock In-Region (ap-northeast-2)", () => {
  it("puts the lowercase AWS region suffix in the region tier, Bedrock US and Nova stay in the US tier", () => {
    expect(channelRank("Bedrock Claude Opus 5 (ap-northeast-2)")).toBe(3);
    expect(channelRank("Bedrock Claude Sonnet 5 (ap-northeast-2)")).toBe(3);
    expect(channelRank("Bedrock Claude Opus 5.5 (ap-northeast-2)")).toBe(3);  // v2.48.0
    expect(channelRank("Bedrock Claude Opus 5 (US)")).toBe(2);
    expect(channelRank("Bedrock Nova 2.0 Lite (US)")).toBe(2);
    expect(channelRank("Bedrock Claude Opus 5 (Global)")).toBe(1);
  });

  // 분기가 없으면 rank 2 동률이 되어 localeCompare가 "(ap-northeast-2)"를 "(US)"보다 앞에 둔다(ICU 실측) — 회귀 방지.
  it("sorts the four Opus 5 channels CP → Global → US → ap-northeast-2", () => {
    const rows = [
      { model_name: "Bedrock Claude Opus 5 (ap-northeast-2)" },
      { model_name: "Bedrock Claude Opus 5 (US)" },
      { model_name: "Bedrock Claude Opus 5 (Global)" },
      { model_name: "Anthropic Claude Opus 5 (US)" },
    ];
    expect(sortResults(rows).map((r) => r.model_name)).toEqual([
      "Anthropic Claude Opus 5 (US)",
      "Bedrock Claude Opus 5 (Global)",
      "Bedrock Claude Opus 5 (US)",
      "Bedrock Claude Opus 5 (ap-northeast-2)",
    ]);
    expect(groupByFamily(rows).map((g) => g.length)).toEqual([4]);
  });

  // v2.48.0 (2026-12-18) — Opus 5.5도 서울 In-Region 채널이 생겼다. "Opus 5"가 "Opus 5.5"의 부분 문자열이라 패밀리가 섞이지 않는지 고정한다.
  it("sorts the four Opus 5.5 channels in front of the Opus 5 Seoul channel, as their own family", () => {
    const rows = [
      { model_name: "Bedrock Claude Opus 5 (ap-northeast-2)" },
      { model_name: "Bedrock Claude Opus 5.5 (ap-northeast-2)" },
      { model_name: "Bedrock Claude Opus 5.5 (US)" },
      { model_name: "Anthropic Claude Opus 5.5 (US)" },
      { model_name: "Bedrock Claude Opus 5.5 (Global)" },
    ];
    expect(sortResults(rows).map((r) => r.model_name)).toEqual([
      "Anthropic Claude Opus 5.5 (US)",
      "Bedrock Claude Opus 5.5 (Global)",
      "Bedrock Claude Opus 5.5 (US)",
      "Bedrock Claude Opus 5.5 (ap-northeast-2)",
      "Bedrock Claude Opus 5 (ap-northeast-2)",
    ]);
    expect(groupByFamily(rows).map((g) => g.length)).toEqual([4, 1]);
    expect(familyRank("Bedrock Claude Opus 5.5 (ap-northeast-2)")).toBe(familyRank("Bedrock Claude Opus 5.5 (Global)"));
    expect(isExcludedModel("Bedrock Claude Opus 5.5 (ap-northeast-2)")).toBe(false);
  });
});

// Amazon Ergo 1.0 (v2.46.0, ADR-041) — Nova 2.0 Lite 바로 다음 family(Amazon 묶음), OpenAI 블록 앞. 채널은 Global → US.
describe("sortModels — Amazon Ergo 1.0", () => {
  it("ranks Ergo 1.0 right after Nova 2.0 Lite and before every GPT family", () => {
    const ergo = familyRank("Bedrock Ergo 1.0 (Global)");
    expect(ergo).toBe(familyRank("Bedrock Nova 2.0 Lite (US)") + 1);
    expect(familyRank("Bedrock Ergo 1.0 (US)")).toBe(ergo);
    expect(ergo).toBeGreaterThan(familyRank("Bedrock Claude Haiku 5.5 (US)"));
    expect(ergo).toBeLessThan(familyRank("OpenAI GPT 6.2 Astra (Global)"));
    expect(channelRank("Bedrock Ergo 1.0 (Global)")).toBe(1);
    expect(channelRank("Bedrock Ergo 1.0 (US)")).toBe(2);
  });

  it("sorts Global before US as one family, after Nova", () => {
    const rows = [
      { model_name: "OpenAI GPT 6.2 Astra (Global)" },
      { model_name: "Bedrock Ergo 1.0 (US)" },
      { model_name: "Bedrock Nova 2.0 Lite (US)" },
      { model_name: "Bedrock Ergo 1.0 (Global)" },
    ];
    expect(sortResults(rows).map((r) => r.model_name)).toEqual([
      "Bedrock Nova 2.0 Lite (US)",
      "Bedrock Ergo 1.0 (Global)",
      "Bedrock Ergo 1.0 (US)",
      "OpenAI GPT 6.2 Astra (Global)",
    ]);
    expect(groupByFamily(rows).map((g) => g.length)).toEqual([1, 2, 1]);
    for (const row of rows) expect(isExcludedModel(row.model_name)).toBe(false);
  });

  it("orders the reliability families Nova 2.0 Lite, Ergo 1.0, then GPT", () => {
    const alphabetical = ["Ergo 1.0", "GPT 6.2 Astra", "Nova 2.0 Lite"].map((family) => ({ family }));
    expect(sortByFamily(alphabetical).map((group) => group.family)).toEqual(["Nova 2.0 Lite", "Ergo 1.0", "GPT 6.2 Astra"]);
  });
});

// GPT 6.3 Astra (v2.47.0, ADR-043) — OpenAI 블록 최상단 family(Amazon 묶음 바로 다음, GPT 6.2 Astra 앞). 채널은 Global → US → us-east-1.
// FAMILY_ORDER는 includes 매칭이다 — "GPT 6.3 Astra" 라벨은 "GPT 6.2 Astra"도 "GPT 6 Astra"도 포함하지 않는다.
describe("sortModels — GPT 6.3 Astra", () => {
  it("ranks GPT 6.3 Astra right after the Amazon families and right before GPT 6.2 Astra", () => {
    const astra = familyRank("OpenAI GPT 6.3 Astra (Global)");
    expect(astra).toBe(familyRank("Bedrock Ergo 1.0 (Global)") + 1);
    expect(familyRank("OpenAI GPT 6.2 Astra (Global)")).toBe(astra + 1);
    expect(familyRank("OpenAI GPT 6.3 Astra (US)")).toBe(astra);
    expect(familyRank("OpenAI GPT 6.3 Astra (us-east-1)")).toBe(astra);
    expect(astra).not.toBe(familyRank("OpenAI GPT 6 Astra (Global)"));
    expect(FAMILY_ORDER.slice(10, 13)).toEqual(["Ergo 1.0", "GPT 6.3 Astra", "GPT 6.2 Astra"]);  // two seats later since v2.49.0
    // no family name contains another GPT family name
    const gpt = FAMILY_ORDER.filter((family) => family.startsWith("GPT "));
    for (const family of gpt) {
      expect(gpt.filter((other) => other !== family && other.includes(family)), family).toEqual([]);
    }
  });

  it("sorts the three channels Global → US → us-east-1 as one family, apart from the other Astra generations", () => {
    const rows = [
      { model_name: "OpenAI GPT 6 Astra (Global)" },
      { model_name: "OpenAI GPT 6.3 Astra (us-east-1)" },
      { model_name: "OpenAI GPT 6.2 Astra (Global)" },
      { model_name: "OpenAI GPT 6.3 Astra (US)" },
      { model_name: "Bedrock Ergo 1.0 (Global)" },
      { model_name: "OpenAI GPT 6.3 Astra (Global)" },
    ];
    expect(sortResults(rows).map((r) => r.model_name)).toEqual([
      "Bedrock Ergo 1.0 (Global)",
      "OpenAI GPT 6.3 Astra (Global)",
      "OpenAI GPT 6.3 Astra (US)",
      "OpenAI GPT 6.3 Astra (us-east-1)",
      "OpenAI GPT 6.2 Astra (Global)",
      "OpenAI GPT 6 Astra (Global)",
    ]);
    expect(groupByFamily(rows).map((g) => g.length)).toEqual([1, 3, 1, 1]);
    for (const row of rows) expect(isExcludedModel(row.model_name)).toBe(false);
  });

  it("orders the reliability families GPT 6.3 Astra before GPT 6.2 Astra", () => {
    const alphabetical = ["GPT 6 Astra", "GPT 6.2 Astra", "GPT 6.3 Astra"].map((family) => ({ family }));
    expect(sortByFamily(alphabetical).map((group) => group.family)).toEqual(["GPT 6.3 Astra", "GPT 6.2 Astra", "GPT 6 Astra"]);
  });
});

// GPT 6.2 Astra, GPT 6.2 Sol (v2.44.0) — GPT 6.3 Astra 다음 두 family(GPT 6.1 Sol 앞, v2.46.x까지 OpenAI 블록 최상단). 채널은
// Global → US → us-east-1. v2.46.0부터 Amazon 묶음이 Nova 2.0 Lite, Ergo 1.0 둘이고 v2.47.0에 GPT 6.3 Astra가 그 사이에 들어와
// GPT 6.2 Astra는 Ergo 1.0에서 두 칸 뒤다(v2.46.x는 바로 다음, v2.45.x까지는 Nova 바로 다음).
// FAMILY_ORDER는 includes 매칭이다 — "GPT 6.2 Astra" 라벨은 "GPT 6 Astra"를, "GPT 6.2 Sol"은 "GPT 6 Sol"을 포함하지 않는다.
describe("sortModels — GPT 6.2 Astra and GPT 6.2 Sol", () => {
  it("ranks GPT 6.2 Astra then GPT 6.2 Sol right after GPT 6.3 Astra and right before GPT 6.1 Sol", () => {
    const astra = familyRank("OpenAI GPT 6.2 Astra (Global)");
    expect(astra).toBe(familyRank("Bedrock Ergo 1.0 (Global)") + 2);
    expect(astra).toBe(familyRank("Bedrock Nova 2.0 Lite (US)") + 3);
    expect(familyRank("OpenAI GPT 6.2 Sol (US)")).toBe(astra + 1);
    expect(familyRank("OpenAI GPT 6.1 Sol (Global)")).toBe(astra + 2);
    expect(astra).not.toBe(familyRank("OpenAI GPT 6 Astra (Global)"));
    expect(familyRank("OpenAI GPT 6.2 Sol (Global)")).not.toBe(familyRank("OpenAI GPT 6 Sol (Global)"));
    expect(FAMILY_ORDER.slice(12, 15)).toEqual(["GPT 6.2 Astra", "GPT 6.2 Sol", "GPT 6.1 Sol"]);  // two seats later since v2.49.0
  });

  it("sorts each family's three channels Global → US → us-east-1, apart from GPT 6 Astra and GPT 6 Sol", () => {
    const rows = [
      { model_name: "OpenAI GPT 6 Sol (Global)" },
      { model_name: "OpenAI GPT 6.2 Sol (us-east-1)" },
      { model_name: "OpenAI GPT 6.2 Astra (US)" },
      { model_name: "OpenAI GPT 6 Astra (Global)" },
      { model_name: "OpenAI GPT 6.2 Sol (Global)" },
      { model_name: "OpenAI GPT 6.2 Astra (us-east-1)" },
      { model_name: "OpenAI GPT 6.2 Sol (US)" },
      { model_name: "OpenAI GPT 6.2 Astra (Global)" },
    ];
    expect(sortResults(rows).map((r) => r.model_name)).toEqual([
      "OpenAI GPT 6.2 Astra (Global)",
      "OpenAI GPT 6.2 Astra (US)",
      "OpenAI GPT 6.2 Astra (us-east-1)",
      "OpenAI GPT 6.2 Sol (Global)",
      "OpenAI GPT 6.2 Sol (US)",
      "OpenAI GPT 6.2 Sol (us-east-1)",
      "OpenAI GPT 6 Astra (Global)",
      "OpenAI GPT 6 Sol (Global)",
    ]);
    expect(groupByFamily(rows).map((g) => g.length)).toEqual([3, 3, 1, 1]);
    for (const row of rows) expect(isExcludedModel(row.model_name)).toBe(false);
  });
});

// GPT 6.1 Sol (v2.32.0) — GPT 6.2 다음 family(GPT 6 Astra 앞, v2.43.x까지 OpenAI 블록 최상단). 채널은 Global → US → us-east-1.
describe("sortModels — GPT 6.1 Sol", () => {
  it("ranks GPT 6.1 Sol after Nova and above GPT 6 Astra, apart from GPT 6 Sol", () => {
    const r61 = familyRank("OpenAI GPT 6.1 Sol (Global)");
    expect(r61).toBeGreaterThan(familyRank("Bedrock Nova 2.0 Lite (US)"));
    expect(r61).toBeLessThan(familyRank("OpenAI GPT 6 Astra (Global)"));
    expect(r61).not.toBe(familyRank("OpenAI GPT 6 Sol (Global)"));
  });

  it("sorts the three channels Global → US → us-east-1 as one family", () => {
    const rows = [
      { model_name: "OpenAI GPT 6 Sol (Global)" },
      { model_name: "OpenAI GPT 6.1 Sol (us-east-1)" },
      { model_name: "OpenAI GPT 6.1 Sol (US)" },
      { model_name: "OpenAI GPT 6.1 Sol (Global)" },
    ];
    expect(sortResults(rows).map((r) => r.model_name)).toEqual([
      "OpenAI GPT 6.1 Sol (Global)",
      "OpenAI GPT 6.1 Sol (US)",
      "OpenAI GPT 6.1 Sol (us-east-1)",
      "OpenAI GPT 6 Sol (Global)",
    ]);
    expect(groupByFamily(rows).map((g) => g.length)).toEqual([3, 1]);
  });

  it("does not hide any of the seven new v2.32.0 channels behind the excluded-family hard filter", () => {
    for (const n of [
      "Bedrock Claude Sonnet 5.5 (Global)",
      "Anthropic Claude Sonnet 5.5 (US)",
      "Bedrock Claude Opus 5 (ap-northeast-2)",
      "Bedrock Claude Sonnet 5 (ap-northeast-2)",
      "OpenAI GPT 6.1 Sol (Global)",
      "OpenAI GPT 6.1 Sol (US)",
      "OpenAI GPT 6.1 Sol (us-east-1)",
    ]) {
      expect(isExcludedModel(n)).toBe(false);
    }
  });
});

// GPT 6.1 Terra (v2.38.0) — GPT 6.1 Sol 바로 다음 family, GPT 6 Astra 앞. 채널은 Global → US → us-east-1.
// 같은 날 Mantle 인리전이 us-east-1 하나가 됐다(지난 데이터의 us-east-2, us-west-2 라벨은 여전히 리전 티어로 정렬된다).
describe("sortModels — GPT 6.1 Terra", () => {
  it("ranks GPT 6.1 Terra right after GPT 6.1 Sol and above GPT 6 Astra, apart from GPT 5.6 Terra", () => {
    const terra = familyRank("OpenAI GPT 6.1 Terra (Global)");
    expect(terra).toBe(familyRank("OpenAI GPT 6.1 Sol (Global)") + 1);
    expect(terra).toBe(familyRank("OpenAI GPT 6 Astra (Global)") - 1);
    expect(terra).not.toBe(familyRank("OpenAI GPT 5.6 Terra (Global)"));
  });

  it("sorts the three channels Global → US → us-east-1 as one family", () => {
    const rows = [
      { model_name: "OpenAI GPT 6.1 Terra (us-east-1)" },
      { model_name: "OpenAI GPT 6 Astra (us-east-1)" },
      { model_name: "OpenAI GPT 6.1 Terra (US)" },
      { model_name: "OpenAI GPT 6.1 Sol (us-east-1)" },
      { model_name: "OpenAI GPT 6.1 Terra (Global)" },
    ];
    expect(sortResults(rows).map((r) => r.model_name)).toEqual([
      "OpenAI GPT 6.1 Sol (us-east-1)",
      "OpenAI GPT 6.1 Terra (Global)",
      "OpenAI GPT 6.1 Terra (US)",
      "OpenAI GPT 6.1 Terra (us-east-1)",
      "OpenAI GPT 6 Astra (us-east-1)",
    ]);
    expect(groupByFamily(rows).map((g) => g.length)).toEqual([1, 3, 1]);
    for (const row of rows) expect(isExcludedModel(row.model_name)).toBe(false);
  });
});

// 신뢰성 페이지(v2.32.0) — backend가 family를 알파벳순으로 보내 "Claude Sonnet 5"가 "Claude Sonnet 5.5"보다 먼저 왔다.
describe("sortByFamily — reliability family order", () => {
  it("orders family groups like the dashboard, 5.5 before 5 and 5.2 before 5.1", () => {
    const alphabetical = [
      "Claude Fable 5.1", "Claude Fable 5.2", "Claude Haiku 5.5", "Claude Opus 5", "Claude Opus 5.5",
      "Claude Sonnet 5", "Claude Sonnet 5.5", "GPT 6 Sol", "GPT 6.1 Sol", "Nova 2.0 Lite",
    ].map((family) => ({ family }));
    expect(sortByFamily(alphabetical).map((group) => group.family)).toEqual([
      "Claude Fable 5.2", "Claude Fable 5.1", "Claude Opus 5.5", "Claude Opus 5",
      "Claude Sonnet 5.5", "Claude Sonnet 5", "Claude Haiku 5.5", "Nova 2.0 Lite", "GPT 6.1 Sol", "GPT 6 Sol",
    ]);
  });

  it("puts unknown families after the known ones, alphabetically, without mutating the input", () => {
    const groups = [{ family: "Zeta 1" }, { family: "GPT 6 Luna" }, { family: "Alpha 2" }, { family: "Claude Opus 5" }];
    expect(sortByFamily(groups).map((group) => group.family)).toEqual(["Claude Opus 5", "GPT 6 Luna", "Alpha 2", "Zeta 1"]);
    expect(groups[0].family).toBe("Zeta 1");
  });
});

describe("hasAwsRegionSuffix", () => {
  it("matches lower-case AWS region suffixes only", () => {
    expect(hasAwsRegionSuffix("Bedrock Claude Opus 5 (ap-northeast-2)")).toBe(true);
    expect(hasAwsRegionSuffix("OpenAI GPT 5.4 (us-west-2)")).toBe(true);
    for (const name of ["Bedrock Claude Opus 5 (Global)", "Bedrock Claude Opus 5 (US)", "OpenAI GPT 5.4 (1P)", "Anthropic Claude Opus 5 (US)"]) {
      expect(hasAwsRegionSuffix(name)).toBe(false);
    }
  });
});

// v2.39.0 (2026-10-27 사용자 결정, ADR-034): Claude Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5와 GPT 5.4는 모니터링과 화면 메뉴에서 뺐다.
describe("isExcludedModel — families left out of monitoring", () => {
  it("hides every stored label of the five families, 1P and the 2026-05-20 exclusions", () => {
    for (const label of [
      "Bedrock Claude Opus 4.7 (Global)", "Bedrock Claude Opus 4.7 (US)", "Anthropic Claude Opus 4.7 (US)",
      "Bedrock Claude Opus 4.6 (Global)", "Bedrock Claude Opus 4.6 (US)",
      "Bedrock Claude Sonnet 4.6 (Global)", "Bedrock Claude Sonnet 4.6 (US)", "Anthropic Claude Sonnet 4.6 (US)",
      "Bedrock Claude Haiku 4.5 (Global)", "Bedrock Claude Haiku 4.5 (US)", "Anthropic Claude Haiku 4.5 (US)",
      "OpenAI GPT 5.4 (us-east-1)", "OpenAI GPT 5.4 (us-east-2)", "OpenAI GPT 5.4 (us-west-2)", "OpenAI GPT 5.4 (1P)",
      "OpenAI GPT 5.5 (1P)", "Bedrock Claude Opus 4.5 (Global)", "Bedrock Claude Sonnet 4.5 (US)",
      // v2.43.0 exclusions that stay: Opus 4.8 and GPT 5.5; the GPT 5.6 1P labels stay hidden through "(1P)"
      "Bedrock Claude Opus 4.8 (Global)", "Anthropic Claude Opus 4.8 (US)", "OpenAI GPT 5.5 (us-east-1)",
      "OpenAI GPT 5.6 Sol (1P)", "OpenAI GPT 5.6 Terra (1P)", "OpenAI GPT 5.6 Luna (1P)",
    ]) {
      expect(isExcludedModel(label), label).toBe(true);
    }
  });

  it("shows the GPT 5.6 labels again (v2.45.0), the regions collection stopped at included", () => {
    for (const label of [
      "OpenAI GPT 5.6 Sol (Global)", "OpenAI GPT 5.6 Sol (us-east-1)", "OpenAI GPT 5.6 Terra (Global)",
      "OpenAI GPT 5.6 Terra (us-east-1)", "OpenAI GPT 5.6 Luna (Global)", "OpenAI GPT 5.6 Luna (us-east-1)",
      "OpenAI GPT 5.6 Sol (us-east-2)", "OpenAI GPT 5.6 Terra (us-west-2)",
    ]) {
      expect(isExcludedModel(label), label).toBe(false);
    }
  });

  it("keeps every family still monitored", () => {
    // v2.47.0: GPT 6.3 Astra joined at the top of the GPT block (19 in v2.46.0, when Amazon Ergo 1.0 joined right after Nova 2.0
    // Lite; 18 in v2.45.0, when GPT 5.6 Sol, Terra and Luna came back at the end; 15 in v2.44.0, when GPT 6.2 Astra and GPT 6.2 Sol
    // joined; 13 in v2.43.0). v2.49.0: Claude Opus 5.6 and Claude Sonnet 5.6 joined, each right before its 5.5 model (20 before)
    expect(FAMILY_ORDER).toHaveLength(22);
    expect(FAMILY_ORDER.slice(9, 11)).toEqual(["Nova 2.0 Lite", "Ergo 1.0"]);
    expect(FAMILY_ORDER.slice(-4)).toEqual(["GPT 6 Luna", "GPT 5.6 Sol", "GPT 5.6 Terra", "GPT 5.6 Luna"]);
    for (const family of FAMILY_ORDER) expect(isExcludedModel(family), family).toBe(false);
    for (const family of ["Claude Opus 4.7", "Claude Opus 4.6", "Claude Sonnet 4.6", "Claude Haiku 4.5", "GPT 5.4", "Claude Fable 5",
      "Claude Opus 4.8", "GPT 5.5"]) {
      expect(FAMILY_ORDER).not.toContain(family);
    }
  });
});

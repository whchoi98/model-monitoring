/** 수동 프로브 모델 선택기 묶음 (v2.46.0, ADR-041) — Amazon 모델(Nova 2.0 Lite, Ergo 1.0)은 "Bedrock Amazon" 묶음이다.
 *
 * v2.45.x까지 묶음 이름이 "Bedrock Nova (US)", "Bedrock Nova (Global)"이라 Ergo가 Nova 아래에 놓였다.
 */
import { describe, expect, test } from "vitest";
import type { ModelInfo } from "@/lib/types";
import { groupModels } from "./ModelSelector";

const model = (id: string, name: string): ModelInfo => ({ id, name });

describe("groupModels", () => {
  test("Nova와 Ergo는 Bedrock Amazon 묶음에 Global, US 순으로 놓인다", () => {
    const groups = groupModels([
      model("us.amazon.nova-2-lite-v1:0", "Bedrock Nova 2.0 Lite (US)"),
      model("us.amazon.ergo-1.0", "Bedrock Ergo 1.0 (US)"),
      model("global.amazon.ergo-1.0", "Bedrock Ergo 1.0 (Global)"),
      model("global.anthropic.claude-opus-5", "Bedrock Claude Opus 5 (Global)"),
    ]);
    expect(groups.map((group) => group.label)).toEqual([
      "Bedrock Anthropic (Global)", "Bedrock Amazon (Global)", "Bedrock Amazon (US)",
    ]);
    expect(groups[1].models.map((m) => m.name)).toEqual(["Bedrock Ergo 1.0 (Global)"]);
    expect(groups[2].models.map((m) => m.name)).toEqual(["Bedrock Nova 2.0 Lite (US)", "Bedrock Ergo 1.0 (US)"]);
    expect(groups.map((group) => group.label).join()).not.toContain("Nova");
  });

  test("다른 묶음은 그대로다 — CP, 서울 In-Region, 그 밖(OpenAI)", () => {
    const groups = groupModels([
      model("openai:global:global.openai.gpt-6.2-sol", "OpenAI GPT 6.2 Sol (Global)"),
      model("bedrock:ap-northeast-2:anthropic.claude-sonnet-5", "Bedrock Claude Sonnet 5 (ap-northeast-2)"),
      model("anthropic:claude-opus-5", "Anthropic Claude Opus 5 (US)"),
    ]);
    expect(groups.map((group) => group.label)).toEqual([
      "Anthropic (CP on AWS)", "Bedrock Anthropic (ap-northeast-2)", "Other",
    ]);
  });
});

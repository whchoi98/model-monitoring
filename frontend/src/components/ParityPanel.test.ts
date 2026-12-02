/** 패리티 제공사 묶음 (v2.46.0, ADR-041) — Amazon 묶음은 Nova 2.0 Lite와 Ergo 1.0이다.
 *
 * v2.45.x까지 "nova"가 들어간 id만 Amazon으로 읽어, Ergo(`global.amazon.ergo-1.0`)는 Anthropic 요약 카드에 섞였다.
 */
import { describe, expect, test } from "vitest";
import { providerOf } from "./ParityPanel";

describe("providerOf", () => {
  test("Nova와 Ergo는 Amazon", () => {
    expect(providerOf("us.amazon.nova-2-lite-v1:0")).toBe("Amazon");
    expect(providerOf("global.amazon.ergo-1.0")).toBe("Amazon");
    expect(providerOf("us.amazon.ergo-1.0")).toBe("Amazon");
  });

  test("in-region 키(bedrock:<region>:<FM id>) 형태의 Amazon 모델도 Amazon", () => {
    // 지금은 이런 채널이 없다. 서울 in-region Claude와 같은 키 형태로 Amazon 채널을 더해도 Anthropic 카드로 가지 않게 고정한다.
    expect(providerOf("bedrock:ap-northeast-2:amazon.ergo-1.0")).toBe("Amazon");
    expect(providerOf("bedrock:us-east-1:amazon.nova-2-lite-v1:0")).toBe("Amazon");
  });

  test("Claude는 Anthropic, GPT는 OpenAI 그대로", () => {
    expect(providerOf("global.anthropic.claude-opus-5")).toBe("Anthropic");
    expect(providerOf("bedrock:ap-northeast-2:anthropic.claude-sonnet-5")).toBe("Anthropic");
    expect(providerOf("anthropic:claude-fable-5-2")).toBe("Anthropic");
    expect(providerOf("openai:global:global.openai.gpt-6.2-sol")).toBe("OpenAI");
    expect(providerOf("openai:us-east-1:openai.gpt-5.6-terra")).toBe("OpenAI");
  });
});

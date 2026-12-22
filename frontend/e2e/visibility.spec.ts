import { expect, test } from "@playwright/test";
import { mockApi } from "./fixtures";
import { mkdir } from "node:fs/promises";
import path from "node:path";

// 운영 규모 카탈로그(v2.49.0, 활성 63채널 = Claude 30 + Amazon 3(Nova 2.0 Lite 1, Ergo 1.0 2) + OpenAI 30).
// 서울 In-Region(ap-northeast-2)은 Opus 5.5(v2.48.0, 2026-12-18), Opus 5, Sonnet 5. Haiku 5.5와 Sonnet 5.5 US는 v2.33.0.
// GPT 6.1 Terra와 OpenAI Mantle 인리전 us-east-1 일원화는 v2.38.0. Claude Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5와
// GPT 5.4는 v2.39.0에 모니터링에서 뺐다(ADR-034). Fable 5.2는 v2.41.0에 더했고(ADR-036) Fable 5는 v2.42.0에 뺐다(ADR-037).
// Claude Opus 4.8, GPT 5.6 Sol, Terra, Luna와 GPT 5.5는 v2.43.0에 뺐다(ADR-038). GPT 6.2 Astra와 GPT 6.2 Sol은 v2.44.0에 더했다(ADR-039).
// GPT 5.6 Sol, Terra, Luna(Global, us-east-1)는 v2.45.0에 되살렸다(ADR-040). Amazon Ergo 1.0(Global, US)은 v2.46.0에 더했다(ADR-041).
// GPT 6.3 Astra(Global, US, us-east-1)는 v2.47.0에 더했다(ADR-043). Claude Opus 5.5 서울 In-Region은 v2.48.0에 더했다(ADR-044).
// Claude Opus 5.6과 Claude Sonnet 5.6(Global, US, Claude Platform on AWS)은 v2.49.0에 더했다(ADR-045). 두 모델은 서울 In-Region 채널이 없다.
const claudeFamilies = ["Fable 5.2", "Fable 5.1", "Opus 5.6", "Opus 5.5", "Opus 5", "Sonnet 5.6", "Sonnet 5.5", "Sonnet 5", "Haiku 5.5"];
const modelNames = [
  ...claudeFamilies.flatMap((family) => [
    `Bedrock Claude ${family} (Global)`,
    `Bedrock Claude ${family} (US)`,
    ...(family === "Opus 5.5" || family === "Opus 5" || family === "Sonnet 5" ? [`Bedrock Claude ${family} (ap-northeast-2)`] : []),
    `Anthropic Claude ${family} (US)`,
  ]),
  "Bedrock Nova 2.0 Lite (US)",
  "Bedrock Ergo 1.0 (Global)",
  "Bedrock Ergo 1.0 (US)",
  ...([
    ["6.3 Astra", ["Global", "US", "us-east-1"]],
    ["6.2 Astra", ["Global", "US", "us-east-1"]],
    ["6.2 Sol", ["Global", "US", "us-east-1"]],
    ["6.1 Sol", ["Global", "US", "us-east-1"]],
    ["6.1 Terra", ["Global", "US", "us-east-1"]],
    ["6 Astra", ["Global", "US", "us-east-1"]],
    ["6 Sol", ["Global", "US", "us-east-1"]],
    ["6 Luna", ["Global", "US", "us-east-1"]],
    ["5.6 Sol", ["Global", "us-east-1"]],
    ["5.6 Terra", ["Global", "us-east-1"]],
    ["5.6 Luna", ["Global", "us-east-1"]],
  ] as const).flatMap(([family, regions]) => regions.map((region) => `OpenAI GPT ${family} (${region})`)),
];

for (const [width, lang, theme] of [[1440, "ko", "dark"], [1440, "en", "light"], [390, "ko", "dark"], [390, "en", "light"]] as const) {
  test(`63-channel dashboard is usable at ${width}px in ${lang}/${theme}`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: width < 768 ? 844 : 1100 });
    await page.addInitScript(({ lang, theme }) => {
      localStorage.setItem("lang", lang);
      localStorage.setItem("theme", theme);
    }, { lang, theme });
    const fixture = await mockApi(page);
    const models = modelNames.map((name, index) => ({ id: `fixture-channel-${index}`, name }));
    const latest = models.slice(0, -1).map((model, index) => ({
      ...fixture.latest[0], model_id: model.id, model_name: model.name,
      status: index === 2 ? "error" : index === 9 ? "overloaded" : "success",
      timestamp: new Date(Date.now() - (index === 12 ? 45 : 2) * 60_000).toISOString(),
      ttft_ms: index === 2 || index === 9 ? null : 120 + index * 35,
      tps: 35 + index * 1.6,
      error_message: index === 2 ? "ServiceUnavailable: the model could not serve this request." : index === 9 ? "Vendor overloaded" : null,
    }));
    const trend = Array.from({ length: 6 }, (_, sample) => latest.map((row) => ({
      ...row, timestamp: new Date(Date.now() - (2 + 5 * sample) * 60_000).toISOString(),
      ttft_ms: row.ttft_ms == null ? null : row.ttft_ms + sample * 12,
    }))).flat();
    await page.route("**/api/models", (route) => route.fulfill({ json: models }));
    await page.route("**/api/auto-probe/latest*", (route) => route.fulfill({ json: latest }));
    await page.route("**/api/auto-probe/trend*", (route) => route.fulfill({ json: trend }));
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto("/");
    const region = page.getByRole("region", { name: lang === "ko" ? "모델별 최신 상태" : "Latest Model Status" });
    expect(modelNames).toHaveLength(63);
    await expect(region.getByRole("article")).toHaveCount(63);
    await expect(page.locator(".recharts-wrapper")).toHaveCount(3);
    if (width < 768) {
      const attention = await page.getByRole("button", { name: lang === "ko" ? "확인 필요 4" : "Needs attention 4", exact: true }).boundingBox();
      expect(attention).not.toBeNull();
      expect(attention!.y + attention!.height).toBeLessThanOrEqual(844);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await expect(page.locator("html")).toHaveAttribute("lang", lang);
    await page.evaluate(() => document.fonts.ready);
    const directory = path.resolve(process.cwd(), "../screenshots");
    await mkdir(directory, { recursive: true });
    await page.screenshot({ path: path.join(directory, `monitoring-${width}-${lang}-${theme}-${testInfo.project.name}.png`) });
    expect(errors).toEqual([]);
  });
}

test("Korean composition Enter does not send an unfinished chat message", async ({ page }) => {
  await mockApi(page);
  await page.addInitScript(() => {
    localStorage.setItem("auth_token", "fixture-token");
    localStorage.setItem("lang", "en");
  });
  await page.route("**/api/auth/me", (route) => route.fulfill({ json: { id: 1, username: "fixture-user" } }));
  let sent = 0;
  await page.route("**/api/chat/stream", (route) => {
    sent += 1;
    return route.fulfill({ contentType: "text/event-stream", body: 'event: final\ndata: {"ok":true}\n\n' });
  });
  await page.goto("/chat");
  const input = page.getByRole("textbox", { name: "Message", exact: true });
  await input.fill("모델 상태");
  await input.dispatchEvent("keydown", { key: "Enter", code: "Enter", isComposing: true, bubbles: true });
  await expect(input).toHaveValue("모델 상태");
  expect(sent).toBe(0);
  await input.press("Enter");
  await expect.poll(() => sent).toBe(1);
});

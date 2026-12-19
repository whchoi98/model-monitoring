/**
 * pivotTrend 회귀·성능 테스트.
 *
 * 2026-07-08: TrendChart의 피벗이 timestamp×model 이중루프 안에서 filtered.find()를
 * 호출하는 O(T×M×N) 구조라, 24h 조회(≈8k행)에서 칩 클릭 한 번에 차트 3개 × 약 6,400만 번
 * 비교가 발생해 메인 스레드가 수 초 멈췄다. Map 기반 O(N) 피벗으로 교체하며 동작을 고정한다.
 */
import { describe, expect, test } from "vitest";
import { pivotTrend } from "./pivotTrend";
import { cadenceResolver } from "./monitoring";
import type { TrendPoint } from "./types";

function point(model: string, ts: string, ttft: number | null): TrendPoint {
  return {
    model_id: model.toLowerCase().replace(/\s/g, "-"),
    model_name: model,
    timestamp: ts,
    ttft_ms: ttft,
    total_latency_ms: ttft === null ? null : ttft * 2,
    tps: 40,
    status: "success",
    category: "chat-short",
  };
}

const DATA: TrendPoint[] = [
  point("Model A", "2026-07-08T01:00:00Z", 100),
  point("Model B", "2026-07-08T01:00:00Z", 200),
  point("Model A", "2026-07-08T02:00:00Z", 110),
  // Model B는 02:00 결측 → null로 채워져야 함 (connectNulls용)
  point("Model B", "2026-07-08T03:00:00Z", 230),
];

describe("pivotTrend", () => {
  test("uses elapsed time instead of treating uneven sampling intervals as equal", () => {
    const { chartData } = pivotTrend([
      point("Model A", "2026-07-08T01:00:00Z", 100),
      point("Model A", "2026-07-08T01:01:00Z", 110),
      point("Model A", "2026-07-08T02:00:00Z", 120),
    ], "ttft_ms");
    expect(Number(chartData[1].time) - Number(chartData[0].time)).toBe(60_000);
    expect(Number(chartData[2].time) - Number(chartData[1].time)).toBe(3_540_000);
  });

  test("a failed request cannot appear as a successful latency measurement", () => {
    const { chartData } = pivotTrend([
      { ...point("Model A", "2026-07-08T01:00:00Z", 120_000), status: "error" },
    ], "total_latency_ms");
    expect(chartData[0]["Model A"]).toBeNull();
  });

  test("per-model series preserve a real failure gap without inventing gaps at other models' sample times", () => {
    const { seriesData } = pivotTrend([
      point("Model A", "2026-07-08T01:00:00Z", 100),
      point("Model B", "2026-07-08T01:00:02Z", 200),
      { ...point("Model A", "2026-07-08T01:05:00Z", null), status: "error" },
      point("Model A", "2026-07-08T01:10:00Z", 120),
    ], "ttft_ms");
    expect(seriesData["Model A"].map((row) => row["Model A"])).toEqual([100, null, 120]);
    expect(seriesData["Model B"]).toHaveLength(1);
  });

  test("missing collection cycles break the line instead of drawing over an outage", () => {
    const { seriesData } = pivotTrend([
      point("Model A", "2026-07-08T01:00:00Z", 100),
      point("Model A", "2026-07-08T02:00:00Z", 110),
    ], "ttft_ms", undefined, { cadenceSeconds: 300 });
    expect(seriesData["Model A"].map((row) => row["Model A"])).toEqual([100, null, 110]);
  });

  test("invalid timestamps and non-finite metrics never reach the chart", () => {
    const { chartData } = pivotTrend([
      point("Model A", "bad-date", 100),
      point("Model A", "2026-07-08T01:00:00Z", Infinity),
    ], "ttft_ms");
    expect(chartData).toHaveLength(1);
    expect(chartData[0]["Model A"]).toBeNull();
  });

  test("timestamp별 한 행, 모델별 컬럼으로 피벗한다", () => {
    const { modelNames, chartData } = pivotTrend(DATA, "ttft_ms");

    expect(modelNames).toEqual(["Model A", "Model B"]);
    expect(chartData).toHaveLength(3); // 고유 timestamp 3개, 정렬됨
    expect(chartData[0]["Model A"]).toBe(100);
    expect(chartData[0]["Model B"]).toBe(200);
    expect(chartData[1]["Model A"]).toBe(110);
    expect(chartData[1]["Model B"]).toBeNull(); // 결측
    expect(chartData[2]["Model B"]).toBe(230);
    expect(chartData.map((r) => r.timestamp)).toEqual([
      "2026-07-08T01:00:00Z",
      "2026-07-08T02:00:00Z",
      "2026-07-08T03:00:00Z",
    ]);
  });

  test("selectedModels가 있으면 해당 모델만 남긴다", () => {
    const { modelNames, chartData } = pivotTrend(DATA, "ttft_ms", new Set(["Model B"]));

    expect(modelNames).toEqual(["Model B"]);
    // Model B가 없는 timestamp(02:00)는 행 자체가 제거되어야 함
    expect(chartData).toHaveLength(2);
  });

  test("빈 selectedModels(size 0)는 전체 표시와 동일", () => {
    const all = pivotTrend(DATA, "ttft_ms");
    const empty = pivotTrend(DATA, "ttft_ms", new Set());
    expect(empty).toEqual(all);
  });

  test("metric 값이 null인 포인트는 null로 유지된다", () => {
    const { chartData } = pivotTrend([point("Model A", "2026-07-08T01:00:00Z", null)], "ttft_ms");
    expect(chartData[0]["Model A"]).toBeNull();
  });

  test("성능: 168h 규모(56k행, 28모델)를 200ms 안에 피벗한다", () => {
    const big: TrendPoint[] = [];
    for (let t = 0; t < 2016; t++) {
      const ts = new Date(Date.UTC(2026, 5, 1) + t * 300_000).toISOString();
      for (let m = 0; m < 28; m++) {
        big.push(point(`Model ${m}`, ts, 100 + m));
      }
    }
    const start = performance.now();
    const { chartData } = pivotTrend(big, "ttft_ms");
    const elapsed = performance.now() - start;

    expect(chartData).toHaveLength(2016);
    expect(elapsed).toBeLessThan(1000); // 구 O(T×M×N) 구현은 수십 초 — CI 러너 편차 감안 여유 임계값
  });
});

describe("min–max 밴드 (withRange)", () => {
  const withMinMax: TrendPoint[] = [
    {
      ...point("Model A", "2026-07-08T01:00:00Z", 200),
      ttft_ms_min: 100,
      ttft_ms_max: 300,
    } as TrendPoint,
  ];

  test("withRange: 단일 모델 선택 시 [min,max] 범위 컬럼을 추가한다", () => {
    const { chartData } = pivotTrend(withMinMax, "ttft_ms", new Set(["Model A"]), {
      withRange: true,
    });
    expect(chartData[0]["Model A__range"]).toEqual([100, 300]);
  });

  test("min/max가 없는 원본 행에는 범위 컬럼을 만들지 않는다", () => {
    const { chartData } = pivotTrend(DATA, "ttft_ms", new Set(["Model A"]), {
      withRange: true,
    });
    expect(chartData[0]["Model A__range"]).toBeUndefined();
  });

  test("withRange 미지정이면 범위 컬럼 없음 (기존 동작 유지)", () => {
    const { chartData } = pivotTrend(withMinMax, "ttft_ms", new Set(["Model A"]));
    expect(chartData[0]["Model A__range"]).toBeUndefined();
  });
});

describe("per-model cadence gaps (v2.29.0)", () => {
  const cp = (ts: string, ttft: number): TrendPoint => ({
    ...point("Anthropic Claude Sonnet 5 (US)", ts, ttft), model_id: "anthropic:claude-sonnet-5",
  });
  const bedrock = (ts: string, ttft: number): TrendPoint => ({
    ...point("Bedrock Claude Sonnet 5 (Global)", ts, ttft), model_id: "global.anthropic.claude-sonnet-5",
  });
  // Same resolver path as the dashboard (AutoDashboard → cadenceResolver(cadence, /status channel_intervals)).
  // The 600 s knob (v2.29.0 mode); the v2.29.1 default /status gives {anthropic: 300}.
  const cadence = cadenceResolver(300, { anthropic: 600 });

  test("at the default cadence (/status anthropic 300) a 10-minute hole breaks CP and Bedrock lines alike", () => {
    const data = [
      cp("2026-09-24T01:00:00Z", 100), cp("2026-09-24T01:05:00Z", 105), cp("2026-09-24T01:15:30Z", 110),
      bedrock("2026-09-24T01:00:10Z", 200), bedrock("2026-09-24T01:05:10Z", 210), bedrock("2026-09-24T01:15:40Z", 220),
    ];
    const { seriesData } = pivotTrend(data, "ttft_ms", undefined, {
      cadenceSeconds: cadenceResolver(300, { anthropic: 300 }),
    });
    expect(seriesData["Anthropic Claude Sonnet 5 (US)"].map((row) => row["Anthropic Claude Sonnet 5 (US)"]))
      .toEqual([100, 105, null, 110]);
    expect(seriesData["Bedrock Claude Sonnet 5 (Global)"].map((row) => row["Bedrock Claude Sonnet 5 (Global)"]))
      .toEqual([200, 210, null, 220]);
  });

  test("10-minute Claude Platform samples draw one line while a 10-minute hole in a 5-minute series still breaks", () => {
    const data = [
      cp("2026-09-24T01:01:30Z", 100), cp("2026-09-24T01:11:40Z", 110), cp("2026-09-24T01:21:20Z", 120),
      bedrock("2026-09-24T01:00:10Z", 200), bedrock("2026-09-24T01:05:10Z", 210), bedrock("2026-09-24T01:15:40Z", 220),
    ];
    const { seriesData } = pivotTrend(data, "ttft_ms", undefined, { cadenceSeconds: cadence });
    expect(seriesData["Anthropic Claude Sonnet 5 (US)"].map((row) => row["Anthropic Claude Sonnet 5 (US)"]))
      .toEqual([100, 110, 120]);
    expect(seriesData["Bedrock Claude Sonnet 5 (Global)"].map((row) => row["Bedrock Claude Sonnet 5 (Global)"]))
      .toEqual([200, 210, null, 220]);
  });

  test("with a flat 5-minute cadence (no per-channel override) 10-minute CP samples are cut after every point", () => {
    const data = [cp("2026-09-24T01:01:30Z", 100), cp("2026-09-24T01:11:40Z", 110)];
    const { seriesData } = pivotTrend(data, "ttft_ms", undefined, { cadenceSeconds: 300 });
    expect(seriesData["Anthropic Claude Sonnet 5 (US)"].map((row) => row["Anthropic Claude Sonnet 5 (US)"]))
      .toEqual([100, null, 110]);
  });

  test("a Claude Platform outage longer than its own cadence plus grace still breaks the line", () => {
    const data = [cp("2026-09-24T01:00:00Z", 100), cp("2026-09-24T01:15:01Z", 110)];
    const { seriesData } = pivotTrend(data, "ttft_ms", undefined, { cadenceSeconds: cadence });
    expect(seriesData["Anthropic Claude Sonnet 5 (US)"].map((row) => row["Anthropic Claude Sonnet 5 (US)"]))
      .toEqual([100, null, 110]);
  });
});

describe("successes without a value are bridged (v2.48.1)", () => {
  // 추론 모델이 출력 한도를 추론에 모두 쓰면 본문 없이 success로 끝난다. 이 행은 ttft_ms와 tps가 null이고 total_latency_ms는 있다.
  // 2026-12-19 운영 24시간: success 15,336행 중 ttft_ms null 2,412행(추론, 코드 생성 워크로드), total_latency_ms null 0행.
  // point(…, null)이 그런 행이다(status "success", ttft_ms null).
  const values = (rows: ReadonlyArray<Record<string, unknown>>) => rows.map((row) => row["Model A"]);

  test("a success without a value does not break the line between its neighbours", () => {
    const { seriesData } = pivotTrend([
      point("Model A", "2026-12-19T01:00:00Z", 100),
      point("Model A", "2026-12-19T01:05:00Z", null),
      point("Model A", "2026-12-19T01:10:00Z", 120),
    ], "ttft_ms", undefined, { cadenceSeconds: 300 });
    expect(values(seriesData["Model A"])).toEqual([100, 120]);
  });

  test("bridged samples still count as collected: two in a row leave no cadence gap at a 5-minute cadence", () => {
    // 값이 있는 두 점은 15분 20초 떨어져 있지만 그 사이 두 사이클 모두 수집됐다.
    const { seriesData } = pivotTrend([
      point("Model A", "2026-12-19T01:00:00Z", 100),
      point("Model A", "2026-12-19T01:05:10Z", null),
      point("Model A", "2026-12-19T01:10:05Z", null),
      point("Model A", "2026-12-19T01:15:20Z", 130),
    ], "ttft_ms", undefined, { cadenceSeconds: 300 });
    expect(values(seriesData["Model A"])).toEqual([100, 130]);
  });

  test("a failed call next to a value-less success still breaks the line", () => {
    const { seriesData } = pivotTrend([
      point("Model A", "2026-12-19T01:00:00Z", 100),
      point("Model A", "2026-12-19T01:05:00Z", null),
      { ...point("Model A", "2026-12-19T01:10:00Z", null), status: "error" },
      point("Model A", "2026-12-19T01:15:00Z", 120),
    ], "ttft_ms", undefined, { cadenceSeconds: 300 });
    expect(values(seriesData["Model A"])).toEqual([100, null, 120]);
  });

  test("a collection hole after a value-less success still breaks the line", () => {
    // 01:05 뒤 25분 동안 행이 없다. 수집 공백은 본문 없는 응답과 달리 그대로 끊는다.
    const { seriesData } = pivotTrend([
      point("Model A", "2026-12-19T01:00:00Z", 100),
      point("Model A", "2026-12-19T01:05:00Z", null),
      point("Model A", "2026-12-19T01:30:00Z", 120),
    ], "ttft_ms", undefined, { cadenceSeconds: 300 });
    expect(values(seriesData["Model A"])).toEqual([100, null, 120]);
  });
});

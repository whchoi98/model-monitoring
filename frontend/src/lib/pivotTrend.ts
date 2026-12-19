import type { TrendPoint } from "./types";
import { parseTimestamp } from "./format";

export type TrendMetric = "ttft_ms" | "total_latency_ms" | "tps";

export interface PivotedTrend {
  modelNames: string[];
  chartData: TrendRow[];
  /** Only a model's own samples belong to its line. Failures and collection holes stay null (the line breaks);
   *  a success without a value for this metric is left out, so the line joins its neighbours (v2.48.1). */
  seriesData: Record<string, TrendRow[]>;
}

export interface TrendRow {
  timestamp: string;
  time: number;
  [key: string]: string | number | number[] | null;
}

export interface PivotOptions {
  /** true면 집계 행의 [min,max]를 `<모델명>__range` 컬럼으로 추가 (Recharts range Area용). */
  withRange?: boolean;
  /** Expected spacing of one series; a longer silence breaks its line. A function gets the series' model_id
   *  (v2.29.0: per-channel cadence from /status — Claude Platform on AWS every 10 minutes when that knob is
   *  raised, every 5 like other channels by default since v2.29.1). */
  cadenceSeconds?: number | ((modelId: string) => number);
}

/** Isolated successes need dots even when dense charts omit ordinary markers. */
export function isolatedSampleTimes(
  points: ReadonlyArray<Record<string, unknown>>,
  valueKey: string,
  timeKey = "time",
): Set<number> {
  const measured = (point: Record<string, unknown> | undefined) => typeof point?.[valueKey] === "number" && Number.isFinite(point[valueKey]);
  return new Set(points.filter((point, index) =>
    measured(point) && !measured(points[index - 1]) && !measured(points[index + 1]) && typeof point[timeKey] === "number",
  ).map((point) => point[timeKey] as number));
}

/**
 * TrendPoint 배열을 Recharts LineChart용 wide 포맷으로 피벗한다.
 * { timestamp, time, [modelName]: metricValue, ... } 행 하나가 한 시점.
 *
 * 단일 패스 Map 집계 O(N) — TrendChart가 매 렌더마다 호출하므로
 * timestamp×model 중첩 탐색(O(T×M×N)) 구현으로 되돌리면 안 된다 (pivotTrend.test.ts).
 */
export function pivotTrend(
  data: TrendPoint[],
  metric: TrendMetric,
  selectedModels?: Set<string>,
  options?: PivotOptions,
): PivotedTrend {
  const hasSelection = !!selectedModels && selectedModels.size > 0;

  const modelSet = new Set<string>();
  const rows = new Map<number, TrendRow>();
  const series = new Map<string, Map<number, TrendRow>>();
  const seriesModelId = new Map<string, string>();
  // 성공했지만 이 지표의 값이 없는 표본의 시각 (v2.48.1). 추론 모델이 출력 한도를 추론에 모두 쓰면 본문 없이
  // success로 끝나 ttft_ms와 tps가 null이다(total_latency_ms는 있다). 측정 규칙은 그대로 두고(ADR-036) 선에서만 뺀다.
  const valueless = new Map<string, Set<number>>();

  for (const d of data) {
    if (hasSelection && !selectedModels!.has(d.model_name)) continue;
    const time = parseTimestamp(d.timestamp);
    if (time === null) continue;
    modelSet.add(d.model_name);
    let row = rows.get(time);
    if (!row) {
      row = { timestamp: d.timestamp, time };
      rows.set(time, row);
    }
    const succeeded = d.status === "success";
    const value = succeeded && d[metric] != null && Number.isFinite(d[metric]) ? d[metric] : null;
    row[d.model_name] = value;
    if (!series.has(d.model_name)) {
      series.set(d.model_name, new Map());
      seriesModelId.set(d.model_name, d.model_id);
      valueless.set(d.model_name, new Set());
    }
    series.get(d.model_name)!.set(time, row);
    // 같은 시각의 행이 겹치면 row 값처럼 마지막 행을 따른다.
    if (succeeded && value === null) valueless.get(d.model_name)!.add(time);
    else valueless.get(d.model_name)!.delete(time);
    if (options?.withRange && d.status === "success") {
      const lo = d[`${metric}_min` as keyof TrendPoint] as number | null | undefined;
      const hi = d[`${metric}_max` as keyof TrendPoint] as number | null | undefined;
      if (lo != null && hi != null && Number.isFinite(lo) && Number.isFinite(hi) && lo <= hi) {
        row[`${d.model_name}__range`] = [lo, hi];
      }
    }
  }

  const modelNames = Array.from(modelSet);
  const chartData = Array.from(rows.values()).sort((a, b) => a.time - b.time);
  // 결측 모델 컬럼을 null로 채움 (Line dataKey가 undefined면 tooltip/connectNulls 동작 차이 방지).
  for (const row of chartData) {
    for (const name of modelNames) {
      if (!(name in row)) row[name] = null;
    }
  }

  const seriesData: Record<string, TrendRow[]> = Object.create(null);
  for (const name of modelNames) {
    const points = Array.from(series.get(name)!.values()).sort((a, b) => a.time - b.time);
    const option = options?.cadenceSeconds;
    const cadence = typeof option === "function" ? option(seriesModelId.get(name) ?? name) : option;
    const bridged = valueless.get(name)!;
    const withGaps: TrendRow[] = [];
    // 직전 표본의 시각. 선에서 뺀 표본도 수집된 표본이므로 수집 공백은 이 시각부터 센다.
    let lastSample: number | undefined;
    for (const point of points) {
      if (cadence && lastSample !== undefined && point.time - lastSample > (cadence + Math.min(cadence, 300)) * 1000) {
        const time = lastSample + cadence * 1000;
        withGaps.push({ time, timestamp: new Date(time).toISOString(), [name]: null });
      }
      lastSample = point.time;
      if (!bridged.has(point.time)) withGaps.push(point);
    }
    seriesData[name] = withGaps;
  }
  return { modelNames, chartData, seriesData };
}

"use client";

import { Fragment, memo, useMemo } from "react";
import { TrendPoint } from "@/lib/types";
import { isolatedSampleTimes, pivotTrend } from "@/lib/pivotTrend";
import { useChartTheme } from "@/lib/chartTheme";
import { useTheme } from "@/lib/theme";
import { useLang, useT } from "@/lib/i18n-context";
import { formatDateTime } from "@/lib/format";
import { channelRank, hasAwsRegionSuffix } from "@/lib/sortModels";
import { DataEmpty } from "./DataState";
import {
  Area,
  ComposedChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from "recharts";

interface Props {
  data: TrendPoint[];
  metric: "ttft_ms" | "total_latency_ms" | "tps";
  title: string;
  /** 선택된 모델 set (빈 set이면 전체 표시). 다중 비교 지원. */
  selectedModels?: Set<string>;
  /** 범례 클릭으로 모델 라인을 토글 (v2.7.1). */
  onToggleModel?: (modelName: string) => void;
  /** Number, or per-model_id cadence (v2.29.0) — keep the function reference stable (useMemo). */
  cadenceSeconds?: number | ((modelId: string) => number);
}

// Backend는 "Bedrock <family> (channel)" 또는 "Anthropic <family> (US)" prefix가 붙은 model_name으로 응답.
// 매칭 안 되면 family substring 기반 fallback.
// 색은 선 패턴(lineDash)과 함께 읽힌다 — 같은 패턴끼리 가까운 색이 되지 않게 고른다(TrendChart.test.ts가 새 채널의 색 차이를 고정).
// v2.39.0: 모니터링에서 뺀 Claude Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5와 GPT 5.4의 색을 지웠다 — 지난 행은 백엔드가 숨긴다.
// v2.42.0에 Claude Fable 5, v2.43.0에 Claude Opus 4.8, GPT 5.6 Sol, Terra, Luna, GPT 5.5의 색을 같은 이유로 지웠다
// (GPT 5.x의 수집을 멈춘 us-east-2, us-west-2, 1P 라벨 색도 함께). v2.45.0에 GPT 5.6 세 패밀리를 되살리며 활성 여섯 채널의 색을 새로 골랐다.
export const MODEL_COLORS: Record<string, string> = {
  // Claude Fable 5.2 (v2.41.0) — 청록 계열(Global 짙은 청록 실선, US 옅은 청록 파선, CP 밝은 청록 점선).
  // 실선 자리가 가장 붐벼 밝은 청록은 Fable 5(v2.42.0에 제외), 5.1과 ΔE 15 안쪽이라 Global만 짙게 둔다(다크 테마는 getColor가 밝힌다).
  // 세 채널을 한 색조(Lab 10° 안)로 묶으면 실선이나 점선 하나가 그때의 Fable 5, 5.1과 겹쳐서 색조는 HSL 188~196°로만 맞췄다.
  "Bedrock Claude Fable 5.2 (Global)": "#245860",
  "Bedrock Claude Fable 5.2 (US)": "#aed3e0",
  "Bedrock Claude Fable 5.1 (Global)": "#7dd3fc",
  "Bedrock Claude Fable 5.1 (US)": "#0ea5e9",
  // Claude Opus 5.6 (v2.49.0, 2026-12-21) — Global 호박색 실선, US 옅은 살구색 파선, CP 짙은 주황 점선(같은 패턴 최근접 ΔE 16.2, 17.0,
  // 18.3, Lab 색조 45~73°). 실선 자리는 19개가 차 있어 15 이상이 나오는 구간이 호박색, 연보라, 짙은 회갈색뿐이었고 Opus의 빨강과
  // 장미색 구간에는 없었다. 파선은 따뜻한 색 구간에 옅은 단계만 남아 있었다. CP 주황은 패턴이 다른 Haiku 5.5 US(주황 파선)와 7.7,
  // Global 호박색은 Haiku 5.5 CP(금색 점선)와 12.0이다. 색만으로는 가깝고 선 패턴으로 구분한다.
  "Bedrock Claude Opus 5.6 (Global)": "#f8a000",
  "Bedrock Claude Opus 5.6 (US)": "#f8e0d8",
  "Bedrock Claude Opus 5.5 (Global)": "#ff8fab",
  "Bedrock Claude Opus 5.5 (US)": "#e5383b",
  // Claude Opus 5.5 서울 In-Region (v2.48.0, 2026-12-18) — 일점쇄선. Opus 5.5 Global 분홍과 같은 색조의 짙은 장미색(Lab 색조 3.4°, Global 5.3°).
  // 같은 패턴 최근접 ΔE 18.7(Opus 5 서울, 라이트 테마), 같은 패밀리의 Global, US, CP와는 14.1 이상이다. 빨강 구간 후보는 같은 패턴과는
  // 17.6까지 나왔지만 이 패밀리의 US 파선, CP 점선과 4~9라 쓰지 않았다. 패턴이 다른 GPT 6.2 Astra Global(진분홍 실선)과는 7.3이라
  // 색만으로는 가깝고 선 패턴으로 구분한다.
  "Bedrock Claude Opus 5.5 (ap-northeast-2)": "#ff3385",
  "Bedrock Claude Opus 5 (Global)": "#f43f5e",
  "Bedrock Claude Opus 5 (US)": "#be123c",
  "Bedrock Claude Opus 5 (ap-northeast-2)": "#fda4af",
  // Claude Sonnet 5.6 (v2.49.0, 2026-12-21) — Global 연보라 실선, US 자홍 파선, CP 자주색 점선(같은 패턴 최근접 ΔE 16.0, 18.6, 16.1,
  // Lab 색조 -68~-32°). 세 채널 모두 CP Sonnet 5.5 자홍(#e098d0)과 15 이상 떨어진다(15.7, 15.4, 17.2). 한 색조(10° 안)로 묶은 조합은
  // 패밀리 안 거리 12를 넘지 못해 보라에서 자홍까지로 넓혔다. US 자홍은 패턴이 다른 GPT 6.1 Terra Global(보라 실선)과 5.4,
  // Global 연보라는 Sonnet 5 서울(일점쇄선)과 7.4다. 색만으로는 가깝고 선 패턴으로 구분한다.
  "Bedrock Claude Sonnet 5.6 (Global)": "#c8c8f8",
  "Bedrock Claude Sonnet 5.6 (US)": "#f808f8",
  // Claude Sonnet 5.5 (v2.32.0) — Bedrock Global + CP, US는 2026-10-07에 us. 프로파일이 생겨 v2.33.0에 더했다.
  // US 파선은 보라, 남색이 Sonnet 5 US 파선과 ΔE 15 안쪽이거나 다크 카드 대비 4.5:1 아래라 계열 밖 올리브(같은 패턴 최근접 ΔE 18.7).
  "Bedrock Claude Sonnet 5.5 (Global)": "#818cf8",
  "Bedrock Claude Sonnet 5.5 (US)": "#504800",
  "Bedrock Claude Sonnet 5 (Global)": "#6366f1",
  "Bedrock Claude Sonnet 5 (US)": "#4f46e5",
  "Bedrock Claude Sonnet 5 (ap-northeast-2)": "#a5b4fc",
  // Claude Haiku 5.5 (v2.33.0) — 따뜻한 계열 한 패밀리(Global 적갈색 실선, US 주황 파선, CP 금색 점선). 청록과 보라는 v2.38.x까지 Haiku 4.5가 썼다.
  "Bedrock Claude Haiku 5.5 (Global)": "#aa5533",
  "Bedrock Claude Haiku 5.5 (US)": "#cc6600",
  "Bedrock Nova 2.0 Lite (US)": "#84cc16",
  // Amazon Ergo 1.0 (v2.46.0) — Global CRIS 실선, US CRIS 파선. 노랑 계열 한 패밀리(Global 카키, US 노랑 — 같은 패턴 최근접 ΔE 17.2,
  // 17.3, Lab 색조 차이 6.2°). 연두 실선은 최근접 19.8까지 나오지만 같은 색조의 파선 짝이 Nova 파선(#84cc16)과 겹친다.
  "Bedrock Ergo 1.0 (Global)": "#c0c080",
  "Bedrock Ergo 1.0 (US)": "#f8f000",
  "Anthropic Claude Fable 5.2 (US)": "#47def5",
  "Anthropic Claude Fable 5.1 (US)": "#0369a1",
  "Anthropic Claude Opus 5.6 (US)": "#c05000",  // v2.49.0 — 패밀리의 기본 선택 선(위 Opus 5.6 주석)
  "Anthropic Claude Opus 5.5 (US)": "#a4161a",
  "Anthropic Claude Opus 5 (US)": "#881337",
  // CP Sonnet 5.5는 CP Sonnet 5(#4338ca)와 같은 점선이라 Sonnet 계열에서 떨어진 밝은 자홍 (v2.32.0).
  // 짙은 보라(#3b0764)는 다크 카드에서 3.05:1로 묻혔다 — 이 색은 다크 8.7:1, 라이트(보정 #8b5e81) 5.1:1.
  "Anthropic Claude Sonnet 5.5 (US)": "#e098d0",
  "Anthropic Claude Sonnet 5.6 (US)": "#901898",  // v2.49.0 — 다크 카드 대비 4.6:1(보정 #b15db7), 라이트 7.3:1
  "Anthropic Claude Sonnet 5 (US)": "#4338ca",
  "Anthropic Claude Haiku 5.5 (US)": "#ddbb11",
  // GPT 6.3 Astra (v2.47.0) — Global CRIS / US CRIS / us-east-1 인리전 3채널. 연두 계열 한 패밀리(Global 선명한 연두 실선, US 옅은
  // 연두 파선, us-east-1 짙은 이끼색 일점쇄선 — 같은 패턴 최근접 ΔE 19.6, 15.4, 15.6, Lab 색조 차이 7.2°). 실선 자리는 연두, 회갈색,
  // 연보라 구간만 15 이상이 나왔고 그중 연두가 가장 멀다. 패턴이 다른 GPT 5.6 Terra us-east-1(라임 일점쇄선)과는 ΔE 7.0,
  // Nova US(라임 파선)와는 11.3이다 — 색만으로는 가깝고 선 패턴으로 구분한다.
  "OpenAI GPT 6.3 Astra (Global)": "#9dff00",
  "OpenAI GPT 6.3 Astra (US)": "#ddf1c6",
  "OpenAI GPT 6.3 Astra (us-east-1)": "#4d7000",
  // GPT 6.2 Astra (v2.44.0) — Global CRIS / US CRIS / us-east-1 인리전 3채널. 분홍 계열 한 패밀리(Global 진분홍 실선, US 옅은 분홍
  // 파선, us-east-1 자두색 일점쇄선 — 같은 패턴 최근접 ΔE 16.6, 17.1, 17.2). Opus의 장미색, CP Sonnet 5.5 자홍과 15 이상 떨어진다.
  "OpenAI GPT 6.2 Astra (Global)": "#ff1fa5",
  "OpenAI GPT 6.2 Astra (US)": "#f4a6c6",
  "OpenAI GPT 6.2 Astra (us-east-1)": "#6a394e",
  // GPT 6.2 Sol (v2.44.0) — 같은 3채널. 주황 계열(Global 주황 실선, US 갈색 파선, us-east-1 살구색 일점쇄선 — 최근접 ΔE 17.0,
  // 17.5, 16.2). 살구색은 Lab 색조가 주황과 13.7° 벌어진다: 같은 색조의 옅은 단계는 거의 회색(채도 8)이라 쓰지 않았다.
  "OpenAI GPT 6.2 Sol (Global)": "#ff5500",
  "OpenAI GPT 6.2 Sol (US)": "#7d4b36",
  "OpenAI GPT 6.2 Sol (us-east-1)": "#f5c09a",
  // GPT 6.1 Sol (v2.32.0) — Global CRIS / US CRIS / us-east-1 인리전 3채널. 금색 계열(청록은 v2.38.x까지 Haiku 4.5 Global과 겹쳤다).
  // 라이트 테마가 밝은 US를 어둡게 보정해 밝기 순서는 테마마다 다르지만, 두 테마 모두 세 채널 쌍이 CIEDE2000 16 이상 떨어진다.
  "OpenAI GPT 6.1 Sol (Global)": "#aa8f09",
  "OpenAI GPT 6.1 Sol (US)": "#d7be7d",
  "OpenAI GPT 6.1 Sol (us-east-1)": "#4b3c00",
  // GPT 6.1 Terra (v2.38.0) — Global CRIS / US CRIS / us-east-1 인리전 3채널. 보라 계열 한 패밀리(같은 패턴 최근접 ΔE 19.3 —
  // 초록, 청록, 금색은 다른 GPT가 쓴다).
  "OpenAI GPT 6.1 Terra (Global)": "#d633ff",
  "OpenAI GPT 6.1 Terra (US)": "#5f4266",
  "OpenAI GPT 6.1 Terra (us-east-1)": "#9b3eb2",
  // GPT 6 Astra (v2.25.0) — Global CRIS / US CRIS / 인리전 3채널. 인리전은 v2.38.0부터 us-east-1(그 전에는 us-west-2).
  // us-east-1 일점쇄선은 다른 OpenAI 인리전 초록과 겹쳐(초록 안에서는 최근접 ΔE 13.7이 한계) 청록 옆 세룰리안(최근접 ΔE 22.7).
  "OpenAI GPT 6 Astra (Global)": "#099268",
  "OpenAI GPT 6 Astra (US)": "#2e8b57",
  "OpenAI GPT 6 Astra (us-east-1)": "#1898c0",
  // ↓ v2.37.x까지의 Mantle us-east-2, us-west-2 채널(v2.38.0에서 수집 중단) — 지난 데이터가 추세 창에 남는 동안 같은 색으로 그린다.
  "OpenAI GPT 6 Astra (us-west-2)": "#2f855a",
  // GPT 6 Sol / Luna (v2.27.0) — Global CRIS / US CRIS / us-east-1 인리전 3채널씩.
  "OpenAI GPT 6 Sol (Global)": "#20c997",
  "OpenAI GPT 6 Sol (US)": "#12b886",
  "OpenAI GPT 6 Sol (us-east-1)": "#0ca678",
  "OpenAI GPT 6 Luna (Global)": "#96f2d7",
  "OpenAI GPT 6 Luna (US)": "#63e6be",
  "OpenAI GPT 6 Luna (us-east-1)": "#38d9a9",
  // GPT 5.6 Sol, Terra, Luna (v2.45.0 복귀) — Global 실선과 us-east-1 일점쇄선. v2.42.x의 초록 계열(#00fa9a, #5eead4 등)은 그 뒤
  // 자리를 잡은 GPT 6 Astra, Sol, Luna와 같은 패턴에서 ΔE 4~5였고 Sol us-east-1(#22c55e)은 라이트 카드 대비가 2.2:1이라 쓰지 않는다.
  // Sol 남보라와 파랑, Terra 짙은 올리브와 라임, Luna 모래색과 주홍 — 같은 패턴 최근접 ΔE 18.5, 두 테마 대비 하한을 지킨다.
  // 수집을 멈춘 us-east-2, us-west-2 라벨(v2.37.x까지)은 추세 최대 범위(7일) 밖이라 색을 두지 않는다(패밀리 fallback 색). 1P도 없다.
  "OpenAI GPT 5.6 Sol (Global)": "#594077",
  "OpenAI GPT 5.6 Sol (us-east-1)": "#0038e0",
  "OpenAI GPT 5.6 Terra (Global)": "#3c5214",
  "OpenAI GPT 5.6 Terra (us-east-1)": "#d0f500",
  "OpenAI GPT 5.6 Luna (Global)": "#dbc6bd",
  "OpenAI GPT 5.6 Luna (us-east-1)": "#ff3b0a",
};

// ⚠️ includes 매칭 — "Fable 5"는 "Fable 5.1", "Fable 5.2"에, "Opus 5"는 "Opus 5.6", "Opus 5.5"에, "Sonnet 5"는 "Sonnet 5.6",
// "Sonnet 5.5"에도 포함되므로 긴 이름이 먼저 와야 함.
const FAMILY_FALLBACK: [string, string][] = [
  ["Fable 5.2", "#245860"],
  ["Fable 5.1", "#0ea5e9"],
  ["Opus 5.6", "#f8a000"],
  ["Opus 5.5", "#e5383b"],
  ["Opus 5", "#f43f5e"],
  ["Sonnet 5.6", "#c8c8f8"],
  ["Sonnet 5.5", "#818cf8"],
  ["Sonnet 5", "#4f46e5"],
  ["Haiku 5.5", "#aa5533"],
  ["Nova", "#84cc16"],
  ["Ergo 1.0", "#c0c080"],
  ["GPT 6.3 Astra", "#9dff00"],
  ["GPT 6.2 Astra", "#ff1fa5"],
  ["GPT 6.2 Sol", "#ff5500"],
  ["GPT 6.1 Sol", "#d9b40f"],
  ["GPT 6.1 Terra", "#d633ff"],
  ["GPT 6 Astra", "#2e8b57"],
  ["GPT 6 Sol", "#12b886"],
  ["GPT 6 Luna", "#63e6be"],
  ["GPT 5.6 Sol", "#594077"],
  ["GPT 5.6 Terra", "#3c5214"],
  ["GPT 5.6 Luna", "#dbc6bd"],
];

export function getColor(modelName: string, theme: "dark" | "light"): string {
  const base = MODEL_COLORS[modelName] ?? FAMILY_FALLBACK.find(([family]) => modelName.includes(family))?.[1] ?? "#9ca3af";
  const rgb = [1, 3, 5].map((index) => parseInt(base.slice(index, index + 2), 16));
  const brightness = rgb[0] * 0.299 + rgb[1] * 0.587 + rgb[2] * 0.114;
  // Keep pale lines visible on white cards and dark channel colors visible on dark cards.
  const adjusted = theme === "light" && brightness > 150 ? rgb.map((value) => Math.round(value * 0.62))
    : theme === "dark" && brightness < 110 ? rgb.map((value) => Math.round(value + (255 - value) * 0.3)) : rgb;
  return `#${adjusted.map((value) => value.toString(16).padStart(2, "0")).join("")}`;
}

// 선 패턴 = 채널 티어. 범례 스와치도 같은 패턴으로 그린다.
//   - Anthropic CP: "2 3" (점선)
//   - Global: 실선
//   - US (Bedrock US, OpenAI US CRIS): "6 3" (파선)
//   - 소문자 AWS 리전 서픽스 (Bedrock In-Region "(ap-northeast-2)", OpenAI Mantle "(us-east-1)"): "1 2 6 2" (일점쇄선, v2.32.0)
// 리전 티어가 실선이던 때는 서울 In-Region 선이 다른 family의 Global 실선과 색으로만 구분됐다.
export function lineDash(modelName: string): string | undefined {
  const rank = channelRank(modelName);
  if (rank === 0) return "2 3";
  if (hasAwsRegionSuffix(modelName)) return "1 2 6 2";
  if (rank === 2) return "6 3";
  return undefined;
}

function formatUnit(value: number, metric: string): string {
  if (metric === "tps") return `${value.toFixed(1)} tok/s`;
  if (metric === "total_latency_ms") return `${(value / 1000).toFixed(1)}s`;
  return `${value.toFixed(0)} ms`;
}

function TrendChart({ data, metric, title, selectedModels, onToggleModel, cadenceSeconds }: Props) {
  const ct = useChartTheme();
  const theme = useTheme();
  const t = useT();
  const { lang } = useLang();
  const hasSelection = selectedModels && selectedModels.size > 0;
  // min–max 밴드: 단일 모델 선택 + 집계 구간(hours>24)일 때만 — 다중 모델 밴드는 시각적 혼잡.
  const showBand = selectedModels?.size === 1;

  // 피벗은 O(N) 단일 패스 (lib/pivotTrend). 칩 토글·자동새로고침마다 재실행되므로 useMemo 필수.
  const { modelNames, chartData, seriesData } = useMemo(
    () => pivotTrend(data, metric, selectedModels, { withRange: showBand, cadenceSeconds }),
    [data, metric, selectedModels, showBand, cadenceSeconds],
  );
  const hasRange =
    showBand && chartData.some((row) => row[`${modelNames[0]}__range`] !== undefined);

  // 포인트가 많으면 dot SVG 노드(포인트당 1개)가 렌더링을 지배 — 700개 초과 시 라인만 그린다.
  const totalPoints = Object.values(seriesData).reduce((sum, points) => sum + points.length, 0);
  const showDots = totalPoints <= 700;
  const measuredPoints = modelNames.reduce((sum, name) => sum + seriesData[name].filter((row) => typeof row[name] === "number").length, 0);
  const spansDays = chartData.length > 1 && new Date(chartData[0].time).toDateString() !== new Date(chartData[chartData.length - 1].time).toDateString();
  const timeFormatter = new Intl.DateTimeFormat(lang === "ko" ? "ko-KR" : "en-US", {
    ...(spansDays ? { month: "numeric", day: "numeric" } as const : {}),
    hour: "2-digit", minute: "2-digit", hour12: false,
  });

  if (data.length === 0) return null;

  if (chartData.length === 0) {
    return (
      <div className="ui-panel">
        <h3 className="text-sm font-semibold text-gray-200 mb-2">{title}</h3>
        <DataEmpty title={t.monitoring.noTrend} description={t.monitoring.noTrendHint} />
      </div>
    );
  }

  return (
    <figure aria-label={title} className="ui-panel min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
        <h3 className="text-sm font-semibold text-gray-200">{title}</h3>
        <span className="text-xs tabular-nums text-gray-500">
          {hasSelection ? `${t.monitoring.selection(selectedModels!.size)} · ` : ""}
          {metric === "tps" ? "tok/s" : metric === "total_latency_ms" ? "s" : "ms"}
        </span>
      </div>
      {measuredPoints === 0 ? <DataEmpty title={t.monitoring.noMetric} description={t.monitoring.noMetricHint} /> : (
      <ResponsiveContainer width="100%" height={280}>
        <ComposedChart accessibilityLayer data={chartData} margin={{ top: 10, right: 8, bottom: 5, left: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke={ct.grid} />
          <XAxis
            dataKey="time"
            type="number"
            scale="time"
            domain={chartData.length === 1 ? [chartData[0].time - 30_000, chartData[0].time + 30_000] : ["dataMin", "dataMax"]}
            allowDuplicatedCategory={false}
            tickFormatter={(value: number) => timeFormatter.format(value)}
            minTickGap={24}
            tickCount={5}
            tick={{ fill: ct.tick, fontSize: 11 }}
            stroke={ct.axisLine}
          />
          <YAxis
            width={52}
            tick={{ fill: ct.tick, fontSize: 11 }}
            stroke={ct.axisLine}
            tickFormatter={(v) => {
              if (metric === "tps") return v.toFixed(0);
              if (metric === "total_latency_ms") return `${(v / 1000).toFixed(1)}s`;
              return `${v.toFixed(0)}`;
            }}
          />
          <Tooltip
            contentStyle={ct.tooltipStyle}
            labelStyle={ct.tooltipLabel}
            labelFormatter={(value) => formatDateTime(Number(value), lang)}
            formatter={(value: number, name: string) => [
              formatUnit(value, metric),
              name,
            ]}
          />
          {/* min–max 밴드 — 시간 평균에 숨는 스파이크 노출 (범례에는 미표시) */}
          {hasRange && (
            <Area
              data={seriesData[modelNames[0]]}
              dataKey={`${modelNames[0]}__range`}
              stroke="none"
              fill={getColor(modelNames[0], theme)}
              fillOpacity={0.15}
              legendType="none"
              tooltipType="none"
              connectNulls={false}
              isAnimationActive={false}
            />
          )}
          {modelNames.map((name) => {
            const isolated = isolatedSampleTimes(seriesData[name], name);
            const stroke = getColor(name, theme);
            return (
            <Line
              key={name}
              data={seriesData[name]}
              type="monotone"
              dataKey={name}
              stroke={stroke}
              strokeDasharray={lineDash(name)}
              strokeWidth={2}
              dot={showDots ? { r: 3 } : ({ key, cx, cy, payload }: { key?: string; cx?: number; cy?: number; payload?: { time: number } }) =>
                payload && isolated.has(payload.time) && Number.isFinite(cx) && Number.isFinite(cy)
                  ? <circle key={key} cx={cx} cy={cy} r={3} fill={stroke} />
                  : <Fragment key={key} />}
              activeDot={{ r: 5 }}
              connectNulls={false}
              isAnimationActive={false}
            />
            );
          })}
        </ComposedChart>
      </ResponsiveContainer>
      )}
      <div className="mt-3 flex max-h-32 flex-wrap gap-x-3 gap-y-1 overflow-auto border-t border-gray-800 pt-3">
        {modelNames.map((name) => (
          <button type="button" key={name} onClick={() => onToggleModel?.(name)}
            aria-pressed={selectedModels?.has(name) ?? false} disabled={!onToggleModel}
            className="inline-flex min-h-8 max-w-full items-center gap-2 rounded-md px-1 text-left text-xs text-gray-400 hover:bg-gray-800 hover:text-gray-200">
            <svg aria-hidden="true" width="24" height="4" viewBox="0 0 24 4" className="shrink-0">
              <line x1="0" y1="2" x2="24" y2="2" stroke={getColor(name, theme)} strokeWidth="2" strokeDasharray={lineDash(name)} />
            </svg>
            <span className="break-words">{name}</span>
          </button>
        ))}
      </div>
      <figcaption className="mt-2 text-xs leading-relaxed text-gray-500">
        {hasRange ? t.monitoring.aggregationHint : measuredPoints === 1 ? t.monitoring.singlePoint : t.monitoring.noMetricHint}
      </figcaption>
    </figure>
  );
}

// data/selectedModels 참조가 같으면 재렌더 스킵 (부모의 무관한 state 변경 차단).
export default memo(TrendChart);

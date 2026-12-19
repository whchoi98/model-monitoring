"use client";

import PageHeading from "./PageHeading";
import { useT as usePageCopy } from "@/lib/i18n-context";

// GPT on AWS (v2.18.0) — Bedrock Mantle 3P의 GPT 6 Astra / 6 Sol / 6 Luna / 6.1 Sol / 6.1 Terra / 6.2 Astra / 6.2 Sol / 6.3 Astra /
// 5.6 Terra 26채널 = Mantle 인리전 us-east-1 9 + CRIS 17 (v2.47.0에 GPT 6.3 Astra의 Global·US CRIS·us-east-1을 더했다 — 사용자 요청
// 2026-12-11, ADR-043. v2.45.0은 23채널 = Mantle 8 + CRIS 15: GPT 5.6 Terra의 Global CRIS와 us-east-1을 되살렸다 — 사용자 요청 2026-11-25,
// ADR-040. v2.44.0은 21채널 = Mantle 7 + CRIS 14: GPT 6.2 Astra와 GPT 6.2 Sol의 Global·US CRIS·us-east-1을 더했다 — 사용자 요청
// 2026-11-17, ADR-039. v2.43.0은 15채널 = Mantle 5 + CRIS 10: GPT 5.6 Terra(Global, us-east-1)와 GPT 5.5(us-east-1)를 뺐다 — 사용자 결정
// 2026-11-10, ADR-038. 그 전 18채널 = Mantle 7 + CRIS 11: 5.6 Terra Global CRIS v2.20.1 + Astra Global·US CRIS v2.25.1
// + Sol/Luna Global·US CRIS·us-east-1 v2.28.0 + 6.1 Sol Global·US CRIS·us-east-1 v2.32.0
// + 6.1 Terra Global·US CRIS·us-east-1 v2.38.0. Mantle 인리전은 v2.38.0부터 us-east-1 하나 — v2.37.x까지는
// 미국 3리전, Astra는 us-west-2. GPT 5.4는 v2.39.0에 모니터링에서 뺐다 — 사용자 결정 2026-10-27, ADR-034)을
// 15분마다 채널당 10회 정밀 측정(TTFB/TTFT/GAP)한 결과의 스코어 카드 + 시계열.
// 방법론은 docs/benchmarks (ttft_bench) 계보: TTFB=첫 스트림 이벤트, GAP≈thinking.

import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer,
} from "recharts";
import {
  fetchGptBenchLatest, fetchGptBenchTrend,
  GptBenchCard, GptBenchLatest, GptBenchTrend,
} from "@/lib/api";
import { useLang, useT } from "@/lib/i18n-context";
import { useChartTheme } from "@/lib/chartTheme";
import { formatAge, formatDateTime, parseTimestamp } from "@/lib/format";
import { isolatedSampleTimes } from "@/lib/pivotTrend";
import { useAsyncResource } from "@/hooks/useAsyncResource";
import { useAutoRefresh } from "@/hooks/useAutoRefresh";
import { DataEmpty, DataError, DataLoading } from "@/components/DataState";
import RefreshControls from "@/components/RefreshControls";

// 15-minute collection cadence plus 15 minutes of grace.
const STALE_AFTER_MS = 30 * 60_000;

const RANGE_OPTIONS = [
  { hours: 3, labelKo: "3시간", labelEn: "3h" },
  { hours: 6, labelKo: "6시간", labelEn: "6h" },
  { hours: 12, labelKo: "12시간", labelEn: "12h" },
  { hours: 24, labelKo: "24시간", labelEn: "24h" },
  { hours: 72, labelKo: "3일", labelEn: "3d" },
  { hours: 168, labelKo: "7일", labelEn: "7d" },
];

// 이중 인코딩으로 26개 라인 구분(v2.47.0, v2.45.0은 23개, v2.44.0은 21개, v2.43.0은 15개): 색 = 리전, 선 패턴 = 모델 family — (리전, family) 쌍이 모두 고유.
// (초기 버전의 초록 8단계는 구분 불가 피드백 → 리전 색 × family 패턴으로 교체)
const REGION_COLORS: Record<string, string> = {
  "us-east-1": "#3b82f6", // blue — v2.38.0부터 모든 family의 유일한 Mantle 인리전
  "us-east-2": "#f59e0b", // amber — v2.37.x까지 수집한 지난 사이클(7일 추세에만 남는다)
  "us-west-2": "#10b981", // emerald — 같다(Astra는 v2.37.x까지 us-west-2)
  "Global": "#a855f7",    // violet — Global CRIS (Seoul 라우팅, Astra v2.25.1, Sol/Luna v2.28.0, 6.1 Sol v2.32.0, 6.1 Terra v2.38.0)
  "US": "#db2777",        // pink-600 — US CRIS (us-east-1 라우팅, Astra v2.25.1, Sol/Luna v2.28.0, 6.1 Sol v2.32.0)
};

// family별 선 패턴 9종 — 모두 달라야 한다(GptOnAwsPanel.test.ts가 고정). v2.43.0에 GPT 5.6 Terra(실선)와 GPT 5.5(파선)를 뺐고,
// v2.44.0의 GPT 6.2 Astra는 비어 있던 실선을, GPT 6.2 Sol은 v2.39.0에 GPT 5.4와 함께 빠진 점선을 쓴다. v2.45.0에 돌아온 GPT 5.6
// Terra는 실선이 6.2 Astra 차지라 GPT 5.5가 쓰던 파선("7 4")을 쓴다. v2.47.0의 GPT 6.3 Astra는 기존 패턴을 그대로 두고 아홉 번째
// 패턴(짧은 파선 둘 묶음, 주기 20px)을 쓴다 — 고른 간격의 파선("7 4")과 달리 두 개씩 묶여 보인다. 범례 스와치(선 38px)에
// 한 주기 이상 보이도록 가장 긴 주기(6.1 Terra 36px)를 기준으로 맞췄다.
export const FAMILY_DASH: Record<string, string | undefined> = {
  "GPT 6.3 Astra": "4 3 4 9",     // 짧은 파선 둘 묶음 (v2.47.0)
  "GPT 6.2 Astra": undefined,     // 실선 (v2.44.0)
  "GPT 6.2 Sol": "2 4",           // 점선 (v2.44.0)
  "GPT 6.1 Sol": "16 4 4 4",      // 긴 파선 + 짧은 파선 (GPT 6 Sol "16 4" 계열, 주기 28px)
  "GPT 6.1 Terra": "16 4 4 4 4 4", // 긴 파선 + 짧은 파선 둘 (6.1 Sol 계열, 주기 36px, v2.38.0)
  "GPT 6 Astra": "10 3 2 3",      // 일점쇄선
  "GPT 6 Sol": "16 4",            // 긴 파선
  "GPT 6 Luna": "10 3 2 3 2 3",   // 이점쇄선
  "GPT 5.6 Terra": "7 4",         // 파선 (v2.45.0 복귀 — v2.42.x까지는 실선)
};

// 카드 열 배치 — 세대별 그룹(GPT 6.x, GPT 5.x), 그룹 안에서는 family 열. GPT 5.x 세대는 v2.43.0에 뺐다가 v2.45.0에 GPT 5.6 Terra
// 한 열로 되살렸다(GPT 5.5는 빠진 그대로). 어느 목록에도 없는 family의 카드는 "기타" 열로 보낸다(조용히 사라지지 않게).
export const FAMILY_GROUPS = [
  { key: "gpt-6", en: "GPT 6.x generation", ko: "GPT 6.x 세대",
    families: ["GPT 6.3 Astra", "GPT 6.2 Astra", "GPT 6.2 Sol", "GPT 6.1 Sol", "GPT 6.1 Terra", "GPT 6 Astra", "GPT 6 Sol", "GPT 6 Luna"] },
  { key: "gpt-5", en: "GPT 5.x generation", ko: "GPT 5.x 세대",
    families: ["GPT 5.6 Terra"] },
] as const;

/** 카드를 세대 그룹 → family 열로 나누고, 알 수 없는 family는 other로 모은다 (입력 순서 유지). */
export function groupCardsByFamily<T extends { family: string }>(channels: readonly T[]): {
  groups: { key: string; en: string; ko: string; columns: { family: string; cards: T[] }[] }[];
  other: T[];
} {
  const known = new Set<string>(FAMILY_GROUPS.flatMap((group) => group.families));
  return {
    groups: FAMILY_GROUPS.map((group) => ({
      key: group.key, en: group.en, ko: group.ko,
      columns: group.families.map((family) => ({
        family, cards: channels.filter((channel) => channel.family === family),
      })),
    })),
    other: channels.filter((channel) => !known.has(channel.family)),
  };
}

/** model_name 서픽스 → 리전 키. pseudo-region "(US)"(v2.25.1)는 "(us-west-2)"와 구분된다. */
export function regionOf(name: string): string {
  const m = name.match(/\((us-[a-z]+-\d|Global|US)\)/);
  return m ? m[1] : "";
}

/**
 * model_name → family 키. "GPT "에 고정한 정규식이라 "GPT 5.6 Sol"이 "6 Sol"로 오인되지 않고,
 * 뒤는 " (" 또는 끝이어야 해서 "GPT 6.15" 같은 접두 일치도 막는다. 모르는 family는 ""
 * (예전처럼 GPT 5.4로 접지 않는다 — 선 패턴은 undefined, 즉 실선). v2.39.0에 뺀 GPT 5.4와 v2.43.0에 뺀 GPT 5.5도 ""
 * — 그 행은 백엔드가 숨긴다. GPT 5.6은 v2.45.0에 되살렸다(벤치 대상은 5.6 Terra뿐이고 Sol, Luna는 이름만 읽는다).
 */
const FAMILY_RE = /\bGPT (6\.3 Astra|6\.2 (?:Astra|Sol)|6\.1 (?:Sol|Terra)|6 (?:Astra|Sol|Luna)|5\.6 (?:Sol|Terra|Luna))(?= \(|$)/;

export function familyOf(name: string): string {
  const m = name.match(FAMILY_RE);
  return m ? `GPT ${m[1]}` : "";
}

function color(name: string): string {
  return REGION_COLORS[regionOf(name)] || "#9ca3af";
}

function dash(name: string): string | undefined {
  return FAMILY_DASH[familyOf(name)];
}

function ttfbColor(ms: number | null): string {
  if (ms === null) return "text-gray-500";
  if (ms < 1200) return "text-emerald-400";
  if (ms < 2500) return "text-amber-400";
  return "text-rose-400";
}

function ttftColor(ms: number | null): string {
  if (ms === null) return "text-gray-500";
  if (ms < 2500) return "text-emerald-400";
  if (ms < 5000) return "text-amber-400";
  return "text-rose-400";
}

function fmtMs(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "—";
  return v >= 10000 ? `${(v / 1000).toFixed(1)}s` : `${Math.round(v)}ms`;
}

type ChartRow = { ts: number; [name: string]: number | null };

/**
 * 스크롤 범례에서 보이는 영역 아래로 밀려난 항목 수 — 항목의 세로 중심이 보이는 영역 하단보다 아래면 숨은 것으로 센다.
 * top은 스크롤 컨테이너 콘텐츠 기준 오프셋, 한 행에 여러 항목이 있으면 각각 센다.
 */
export function legendItemsBelowFold(
  items: readonly { top: number; height: number }[], scrollTop: number, clientHeight: number,
): number {
  const bottom = scrollTop + clientHeight;
  return items.filter((item) => item.top + item.height / 2 > bottom).length;
}

/**
 * 범례 목록의 숨은 항목 수를 스크롤, 크기 변경, 항목 변경 때마다 다시 센다.
 * callback ref라 목록이 나중에(빈 상태 → 데이터) 마운트돼도 관찰을 시작한다.
 */
function useLegendBelowFold(key: string) {
  const [list, setList] = useState<HTMLUListElement | null>(null);
  const [below, setBelow] = useState(0);
  useEffect(() => {
    if (!list) {
      setBelow(0);
      return;
    }
    const update = () => {
      // 콘텐츠 기준 top = 화면 좌표 차이 + 현재 스크롤 (offsetTop은 positioned 조상에 따라 기준이 달라 쓰지 않는다)
      const origin = list.getBoundingClientRect().top + list.clientTop - list.scrollTop;
      const items = Array.from(list.children).map((item) => {
        const box = item.getBoundingClientRect();
        return { top: box.top - origin, height: box.height };
      });
      setBelow(legendItemsBelowFold(items, list.scrollTop, list.clientHeight));
    };
    update();
    list.addEventListener("scroll", update, { passive: true });
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(update);
    observer?.observe(list);
    return () => {
      list.removeEventListener("scroll", update);
      observer?.disconnect();
    };
  }, [list, key]);
  return { ref: setList, below };
}

/**
 * backend/gptbench.py run_cycle() assigns one cycle_ts to every channel.
 * Keep that shared timeline, including cycles missing from a selected channel.
 * The trend API's medians include successful calls only; null means unmeasured,
 * while an errors count can coexist with a valid median from a partial success.
 */
export function toChartData(
  trend: GptBenchTrend,
  metric: "median_ttfb_ms" | "median_ttft_ms" | "median_gap_ms",
): { rows: ChartRow[]; names: string[] } {
  const byTs = new Map<number, ChartRow>();
  const names = Array.from(new Set(trend.series.map((series) => series.model_name)));
  for (const s of trend.series) {
    for (const p of s.points) {
      const ts = parseTimestamp(p.cycle_ts);
      if (ts === null) continue;
      const row: ChartRow = byTs.get(ts) ?? { ts };
      if (!byTs.has(ts)) {
        for (const name of names) row[name] = null;
        byTs.set(ts, row);
      }
      const value = p[metric];
      row[s.model_name] = typeof value === "number" && Number.isFinite(value) ? value : null;
    }
  }
  const cycles = Array.from(byTs.values()).sort((a, b) => a.ts - b.ts);
  const rows: ChartRow[] = [];
  for (const cycle of cycles) {
    const previous = rows[rows.length - 1];
    if (previous && cycle.ts - previous.ts > STALE_AFTER_MS) {
      // A separator marks a collector outage; it is not a measured cycle.
      const gap: ChartRow = { ts: previous.ts + (cycle.ts - previous.ts) / 2 };
      for (const name of names) gap[name] = null;
      rows.push(gap);
    }
    rows.push(cycle);
  }
  return { rows, names };
}

/** 차트 범례 — 스크롤 상태(숨은 항목 수)를 이 컴포넌트에만 두어, 휴대폰에서 범례를 스크롤해도
 *  26개 라인의 LineChart 전체가 다시 그려지지 않게 한다. */
function BenchLegend({ names, resetKey }: { names: string[]; resetKey: string }) {
  const { lang } = useLang();
  const L = (en: string, ko: string) => (lang === "en" ? en : ko);
  const legend = useLegendBelowFold(resetKey);
  return (
    <>
      {/* 휴대폰 폭에서는 26개 중 6개 남짓만 보이므로 아래 안내 줄이 숨은 항목 수를 알려 준다(sm 미만만, 데스크톱은 그대로).
          2열 배치는 라벨이 2~3줄로 접혀 보이는 항목 수가 늘지 않아(390px 6개, 320px 4개) 쓰지 않았다.
          xl(1280px)부터는 최대 높이가 192px이다: 26개는 1280px에서 144px에 다 들어가지 않아 아래쪽 항목이 가려졌다(23개는
          들어갔다, v2.47.0 — e2e가 1280px에서 가려진 항목이 없는 것을 고정). */}
      <ul ref={legend.ref} aria-label={lang === "en" ? "Chart legend" : "차트 범례"} tabIndex={0}
          className="mt-3 flex max-h-36 flex-wrap gap-x-4 gap-y-2 overflow-y-auto rounded-md p-1 text-xs text-gray-400 xl:max-h-48">
        {names.map((name) => (
          <li key={name} className="flex min-w-0 items-center gap-2">
            <svg aria-hidden="true" width="40" height="8" viewBox="0 0 40 8" className="shrink-0">
              <line x1="1" y1="4" x2="39" y2="4" stroke={color(name)} strokeWidth="2" strokeDasharray={dash(name)} />
            </svg>
            <span className="break-words">{name}</span>
          </li>
        ))}
      </ul>
      {legend.below > 0 && (
        <p aria-hidden="true" data-legend-more className="mt-1 text-xs text-gray-500 sm:hidden">
          ↓ {L(`+${legend.below} more, scroll the legend`, `+${legend.below}개 더 있음, 범례를 스크롤하세요`)}
        </p>
      )}
    </>
  );
}

function BenchChart({
  trend, metric, title, selected,
}: {
  trend: GptBenchTrend;
  metric: "median_ttfb_ms" | "median_ttft_ms" | "median_gap_ms";
  title: string;
  selected: Set<string>;
}) {
  const ct = useChartTheme();
  const { lang } = useLang();
  const t = useT();
  const { rows, names: allNames } = useMemo(() => toChartData(trend, metric), [trend, metric]);
  // Filter lines after building the timeline so a missing channel never bridges a cycle.
  const names = selected.size === 0 ? allNames : allNames.filter((name) => selected.has(name));
  const hasMeasurements = rows.some((row) => names.some((name) => typeof row[name] === "number"));
  const spansDays = rows.length > 1
    && new Date(rows[0].ts).toDateString() !== new Date(rows[rows.length - 1].ts).toDateString();
  const timeFormatter = new Intl.DateTimeFormat(lang === "ko" ? "ko-KR" : "en-US", {
    ...(spansDays ? { month: "short", day: "numeric" } as const : {}),
    hour: "2-digit", minute: "2-digit", hour12: false,
  });
  const showDots = rows.length * names.length <= 700;

  return (
    <section aria-label={title} className="ui-panel min-w-0">
      <h3 className="text-sm font-semibold text-gray-300 mb-3">{title}</h3>
      {rows.length === 0 || names.length === 0 ? (
        <DataEmpty title={t.monitoring.noTrend} description={t.common.noDataHint} />
      ) : !hasMeasurements ? (
        <DataEmpty title={t.monitoring.noMetric} description={t.monitoring.noMetricHint} />
      ) : (
        <>
          <div className="h-[260px] min-w-0">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart accessibilityLayer data={rows} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
                <CartesianGrid stroke={ct.grid} strokeDasharray="3 3" />
                <XAxis dataKey="ts" type="number" scale="time"
                       domain={rows.length === 1 ? [rows[0].ts - 450_000, rows[0].ts + 450_000] : ["dataMin", "dataMax"]}
                       tickFormatter={(ts: number) => timeFormatter.format(ts)}
                       tick={{ fontSize: 11, fill: ct.tick }} tickCount={4}
                       stroke={ct.axisLine} minTickGap={28} height={44} />
                <YAxis tick={{ fontSize: 11, fill: ct.tick }} stroke={ct.axisLine}
                       tickFormatter={(v: number) => (v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${v}ms`)} width={52} />
                <Tooltip contentStyle={ct.tooltipStyle} labelStyle={ct.tooltipLabel}
                         labelFormatter={(ts) => formatDateTime(Number(ts), lang)}
                         formatter={(value, name) => [fmtMs(typeof value === "number" ? value : null), name]} />
                {names.map((name) => {
                  const isolated = isolatedSampleTimes(rows, name, "ts");
                  const stroke = color(name);
                  return (
                    <Line key={name} type="linear" dataKey={name} stroke={stroke}
                          strokeWidth={1.8} strokeDasharray={dash(name)} connectNulls={false}
                          isAnimationActive={false} activeDot={{ r: 4 }}
                          dot={({ key, cx, cy, payload }: {
                            key?: string; cx?: number; cy?: number; payload?: ChartRow;
                          }) =>
                            payload && typeof payload[name] === "number" && (showDots || isolated.has(payload.ts))
                              && Number.isFinite(cx) && Number.isFinite(cy)
                              ? <circle key={key} className="recharts-line-dot" cx={cx} cy={cy} r={2.5} fill={stroke} />
                              : <Fragment key={key} />} />
                  );
                })}
              </LineChart>
            </ResponsiveContainer>
          </div>
          <BenchLegend names={names} resetKey={`${rows.length}|${names.join("|")}`} />
        </>
      )}
    </section>
  );
}

export default function GptOnAwsPanel() {
  const pageCopy = usePageCopy().workspace;
  const { lang } = useLang();
  const t = useT();
  const L = (en: string, ko: string) => (lang === "en" ? en : ko);
  const [hours, setHours] = useState(24);
  const latestResource = useAsyncResource<GptBenchLatest>("gptbench-latest", fetchGptBenchLatest);
  const trendResource = useAsyncResource<GptBenchTrend>(`gptbench-trend:${hours}`, (signal) => fetchGptBenchTrend(hours, signal));
  const { data: latest, refresh: refreshLatest } = latestResource;
  const { data: trend, refresh: refreshTrend } = trendResource;
  const refresh = useCallback(async () => {
    await Promise.all([refreshLatest(), refreshTrend()]);
  }, [refreshLatest, refreshTrend]);
  const autoRefresh = useAutoRefresh(refresh, 60_000);
  const [now, setNow] = useState(() => Date.now());

  // Collection age keeps advancing even when automatic network refresh is paused.
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);
  const cycleTime = parseTimestamp(latest?.cycle_ts);
  const stale = cycleTime !== null && now - cycleTime > STALE_AFTER_MS;
  // 대시보드 카드 필터와 동일 규칙: 빈 Set = 전체. 카드 클릭으로 토글.
  const [selectedChannels, setSelectedChannels] = useState<Set<string>>(new Set());
  const toggleChannel = (name: string) => {
    setSelectedChannels((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  };
  const clearChannels = () => setSelectedChannels(new Set());
  const { groups, other } = useMemo(() => groupCardsByFamily(latest?.channels ?? []), [latest]);

  const renderCard = (c: GptBenchCard) => (
    <button key={c.model_id} type="button"
         onClick={() => toggleChannel(c.model_name)}
         aria-label={c.model_name}
         aria-pressed={selectedChannels.size === 0 || selectedChannels.has(c.model_name)}
         className={`block w-full min-w-0 text-left rounded-xl border p-4 space-y-2 transition-colors bg-gray-900/50 focus-visible:border-blue-500 ${
           selectedChannels.has(c.model_name)
             ? "border-blue-500 ring-1 ring-blue-500/50"
             : "border-gray-800 hover:border-gray-600"
         }`}>
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="w-2.5 h-2.5 rounded-full flex-shrink-0"
                style={{ backgroundColor: color(c.model_name) }} />
          <span className="text-sm font-semibold text-gray-200 truncate">
            {c.family}
          </span>
        </div>
        <span className="text-xs font-mono text-gray-500">{c.region}</span>
      </div>
      <div className="grid grid-cols-3 gap-1 text-center">
        <div>
          <div className={`text-lg font-bold tabular-nums ${ttfbColor(c.median_ttfb_ms)}`}>
            {fmtMs(c.median_ttfb_ms)}
          </div>
          <div className="text-xs text-gray-500">TTFB</div>
        </div>
        <div>
          <div className={`text-lg font-bold tabular-nums ${ttftColor(c.median_ttft_ms)}`}>
            {fmtMs(c.median_ttft_ms)}
          </div>
          <div className="text-xs text-gray-500">TTFT</div>
        </div>
        <div>
          <div className="text-lg font-bold tabular-nums text-gray-300">
            {fmtMs(c.median_gap_ms)}
          </div>
          <div className="text-xs text-gray-500">GAP</div>
        </div>
      </div>
      <div className="flex items-center justify-between text-xs text-gray-500 pt-1 border-t border-gray-800/60">
        <span>
          {L("ok", "성공")} {c.success}/{c.runs}
          {c.success < c.runs && <span className="text-rose-400"> ⚠</span>}
        </span>
        <span>p95 {fmtMs(c.p95_ttft_ms)}</span>
        <span>
          {L("cache", "캐시")}{" "}
          {c.cache_hit_rate !== null ? `${Math.round(c.cache_hit_rate * 100)}%` : "—"}
        </span>
      </div>
      {c.last_error && (
        <div className="text-xs text-rose-400 break-words">
          {c.last_error}
        </div>
      )}
    </button>
  );

  return (
    <div className="page-stack">
      <PageHeading eyebrow={pageCopy.exploreWorkspace} title={<>GPT on AWS</>} description={<>

          <p>{L("Compare response speed across GPT models, regions and API channels under the same workload.", "같은 워크로드에서 GPT 모델·리전·호출 채널별 응답 속도를 비교하세요.")}</p>
          <details className="methodology-details">
            <summary>{L("Measurement method and metrics", "측정 방법과 지표")}</summary>
            <div className="ui-panel-muted mt-3"><p className="text-sm text-gray-500 mt-1">
            {L(
              "Precision latency measurements for GPT 6.3 Astra, 6.2 Astra, 6.2 Sol, 6.1 Sol, 6.1 Terra, 6 Astra, 6 Sol, 6 Luna and 5.6 Terra across 26 Bedrock Mantle (us-east-1) and cross-region channels. Each 15-minute cycle makes 10 sequential calls per channel with a fixed ~55.8k-token cached prompt. TTFB = first stream event, GAP ≈ server-side thinking.",
              "Bedrock Mantle(us-east-1) 및 교차 리전 26개 채널의 GPT 6.3 Astra, 6.2 Astra, 6.2 Sol, 6.1 Sol, 6.1 Terra, 6 Astra, 6 Sol, 6 Luna, 5.6 Terra 정밀 레이턴시 측정입니다. 15분마다 채널당 10회 순차 호출하며, 약 55.8k 토큰의 고정 캐시 프롬프트를 사용합니다. TTFB = 첫 스트림 이벤트, GAP ≈ 서버측 thinking 시간.",
            )}
          </p></div>
          </details>
        </>}
        >
        <div className="ui-toolbar justify-between"><RefreshControls refreshing={latestResource.refreshing || trendResource.refreshing}
                         onRefresh={() => { autoRefresh.reset(); void refresh(); }}
                         updatedAt={latestResource.updatedAt} enabled={autoRefresh.enabled}
                         onEnabledChange={autoRefresh.setEnabled} countdown={autoRefresh.countdown} /></div>
      </PageHeading>

      <section aria-label={L("Benchmark cards", "벤치마크 카드")} className="space-y-4">
        <DataError error={latestResource.error} resource={L("benchmark cards", "벤치마크 카드")}
                   onRetry={refreshLatest} hasData={!!latest?.channels.length} />
        {latestResource.loading && <DataLoading label={L("Loading benchmark cards…", "벤치마크 카드를 불러오는 중…")} />}

        {!latestResource.error && latest && latest.channels.length === 0 && (
          <DataEmpty title={L("No benchmark data yet.", "아직 벤치마크 데이터가 없습니다.")}
                     description={L("Results appear after the first collection cycle. Collection runs every 15 minutes.",
                                    "첫 수집 사이클이 완료되면 결과가 표시됩니다. 수집은 15분마다 실행됩니다.")} />
        )}

      {/* 스코어 카드 */}
      {latest && latest.channels.length > 0 && (
        <>
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div className="flex flex-wrap items-center gap-2 text-xs text-gray-500">
              <span>{L("Collection cycle started", "수집 사이클 시작")}:</span>
              <time className="tabular-nums text-gray-400" dateTime={cycleTime === null ? undefined : new Date(cycleTime).toISOString()}>
                {formatDateTime(cycleTime, lang)}
              </time>
              {cycleTime !== null && <span>({formatAge(cycleTime, lang, now)})</span>}
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="text-gray-500">
                {L("Click cards to filter charts", "카드를 클릭하면 그래프 채널이 선택됩니다")}
              </span>
              <button
                type="button"
                onClick={clearChannels}
                aria-pressed={selectedChannels.size === 0}
                className={selectedChannels.size === 0 ? "ui-button-primary" : "ui-button"}
              >
                {L("All", "전체")}
              </button>
              {selectedChannels.size > 0 && (
                <span className="text-gray-500">{selectedChannels.size}/{latest.channels.length}</span>
              )}
            </div>
          </div>
          {stale && (
            <div role="status" className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4">
              <p className="text-sm font-medium text-amber-300">{L("Collection delayed", "수집 지연")}</p>
              <p className="mt-1 text-xs leading-relaxed text-gray-400">
                {L("The latest collection cycle started over 30 minutes ago. Cycles normally run every 15 minutes; refreshing checks for stored results.",
                   "최신 수집 사이클이 시작된 지 30분이 넘었습니다. 수집은 보통 15분마다 실행되며, 새로고침은 저장된 결과를 다시 확인합니다.")}
              </p>
            </div>
          )}
          {/* 세대별 그룹(GPT 6.x, 그 아래 GPT 5.x — v2.45.0에 5.6 Terra 한 열로 복귀) 안에서 family별 열 배치 — 폰은 세로 스택,
              md 2열, lg 3열
              (열이 4개인 그룹은 lg 2×2, xl 4열 — lg 4열은 카드 폭이 너무 좁다. 열이 5개인 그룹(GPT 6.x, v2.38.0)은
              lg 3열 두 줄, 1800px부터 5열 — 본문이 최대 폭 1680px에 닿아야 카드가 약 300px이 된다(1600px 5열은 약 266px라
              지표 숫자가 붙는다). xl 4열이면 마지막 열만 둘째 줄에 남는다). 열이 6개 이상인 그룹(GPT 6.x 8열, v2.47.0 — v2.44.0~v2.46.x는 7열)은
              lg 3열, 1480px부터 4열 — v2.47.0의 8열은 4 + 4 두 줄이 되어 첫 줄이 GPT 6.3 Astra, 6.2 Astra, 6.2 Sol, 6.1 Sol, 둘째 줄이
              6.1 Terra와 GPT 6 세대다(v2.44.0~v2.46.x의 7열은 4 + 3이었다. 더 넓은 화면에서도 4열 그대로다).
              1480px에서 카드가 약 306px이고, 1400px 4열은 286px라 지표 숫자가 붙는다.
              알 수 없는 family의 카드는 마지막 "기타" 열로 모은다. */}
          <div className="space-y-6">
            {groups.map((group) => (
              <div key={group.key} role="group" aria-labelledby={`gptbench-group-${group.key}`} className="space-y-3">
                <h2 id={`gptbench-group-${group.key}`} className="text-base font-semibold text-gray-300 px-1 section-title">
                  {L(group.en, group.ko)}
                </h2>
                <div className={group.columns.length > 5
                  ? "grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 min-[1480px]:grid-cols-4 gap-4"
                  : group.columns.length > 4
                  ? "grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 min-[1800px]:grid-cols-5 gap-4"
                  : group.columns.length > 3
                  ? "grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4"
                  : "grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4"}>
                  {group.columns.map((column) => (
                    <div key={column.family} className="min-w-0 space-y-3">
                      <h3 className="text-xs font-semibold uppercase tracking-wider text-gray-500 px-1">
                        {column.family}
                      </h3>
                      {column.cards.length === 0 ? (
                        <p className="px-1 text-xs text-gray-500">
                          {L("No results in this cycle.", "이번 사이클 결과가 없습니다.")}
                        </p>
                      ) : column.cards.map(renderCard)}
                    </div>
                  ))}
                </div>
              </div>
            ))}
            {other.length > 0 && (
              <div role="group" aria-labelledby="gptbench-group-other" className="space-y-3">
                <h2 id="gptbench-group-other" className="text-base font-semibold text-gray-300 px-1 section-title">
                  {L("Other", "기타")}
                </h2>
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                  <div className="min-w-0 space-y-3">{other.map(renderCard)}</div>
                </div>
              </div>
            )}
          </div>

        </>
      )}
      </section>

      <section aria-label={L("Benchmark trends", "벤치마크 추세")} className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-base font-semibold text-gray-200 section-title">{L("Benchmark trends", "벤치마크 추세")}</h2>
          <div role="group" aria-label={L("Time range", "조회 기간")} className="flex flex-wrap items-center gap-1">
            <span className="mr-2 text-xs text-gray-400">{L("Range", "기간")}</span>
            {RANGE_OPTIONS.map((range) => (
              <button key={range.hours} type="button" onClick={() => setHours(range.hours)}
                      aria-pressed={hours === range.hours}
                      className={hours === range.hours ? "ui-button-primary" : "ui-button"}>
                {lang === "en" ? range.labelEn : range.labelKo}
              </button>
            ))}
          </div>
        </div>
        <p className="text-xs text-gray-500">{t.monitoring.trendHint}</p>
        <DataError error={trendResource.error} resource={L("benchmark trends", "벤치마크 추세")}
                   onRetry={refreshTrend} hasData={!!trend?.series.some((series) => series.points.length > 0)} />
        {trendResource.loading && <DataLoading label={L("Loading benchmark trends…", "벤치마크 추세를 불러오는 중…")} />}
        {!trendResource.error && trend && !trend.series.some((series) => series.points.length > 0) && (
          <DataEmpty title={t.monitoring.noTrend} description={t.monitoring.noTrendHint} />
        )}
        {trend && trend.series.some((series) => series.points.length > 0) && (
          <div className="grid grid-cols-1 gap-4">
            <BenchChart trend={trend} metric="median_ttfb_ms" selected={selectedChannels}
                        title={L("TTFB trend (median per cycle)", "TTFB 추이 (사이클 median)")} />
            <BenchChart trend={trend} metric="median_ttft_ms" selected={selectedChannels}
                        title={L("TTFT trend (median per cycle)", "TTFT 추이 (사이클 median)")} />
            <BenchChart trend={trend} metric="median_gap_ms" selected={selectedChannels}
                        title={L("GAP (thinking) trend", "GAP(thinking) 추이")} />
          </div>
        )}
      </section>
    </div>
  );
}

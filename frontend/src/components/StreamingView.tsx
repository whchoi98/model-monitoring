"use client";

import { useEffect, useRef } from "react";

interface StreamingViewProps {
  tokens: Map<string, string>;
  ttfts: Map<string, number>;
  isRunning: boolean;
}

const MODEL_COLORS: Record<string, string> = {
  "Claude Fable 5.2": "bg-cyan-700",
  "Claude Fable 5.2 (Global)": "bg-cyan-600",
  "Claude Fable 5.1": "bg-sky-700",
  "Claude Fable 5.1 (Global)": "bg-sky-600",
  // Claude Opus 5.6, Claude Sonnet 5.6 (v2.49.0) — 대시보드 추세 차트와 같은 계열(Opus 5.6 호박색, Sonnet 5.6 자홍, 배지 텍스트는 흰색)
  "Claude Opus 5.6": "bg-amber-800",
  "Claude Opus 5.6 (Global)": "bg-amber-700",
  "Claude Opus 5.5": "bg-red-800",
  "Claude Opus 5.5 (Global)": "bg-red-700",
  "Claude Opus 5.5 (ap-northeast-2)": "bg-red-900",  // 서울 In-Region (v2.48.0) — Opus 5 서울(bg-rose-900)처럼 패밀리의 가장 짙은 단계
  "Claude Opus 5": "bg-rose-800",
  "Claude Opus 5 (Global)": "bg-rose-700",
  "Claude Opus 5 (ap-northeast-2)": "bg-rose-900",
  "Claude Sonnet 5.6": "bg-fuchsia-700",
  "Claude Sonnet 5.6 (Global)": "bg-fuchsia-600",
  "Claude Sonnet 5.5": "bg-violet-700",
  "Claude Sonnet 5.5 (Global)": "bg-violet-600",
  "Claude Sonnet 5": "bg-indigo-600",
  "Claude Sonnet 5 (Global)": "bg-indigo-500",
  "Claude Sonnet 5 (ap-northeast-2)": "bg-indigo-800",
  "Claude Haiku 5.5": "bg-orange-700",
  "Claude Haiku 5.5 (Global)": "bg-orange-600",
  "Nova 2.0 Lite": "bg-amber-600",
  // Amazon Ergo 1.0 (v2.46.0) — Global CRIS, US CRIS. 대시보드 추세 차트와 같은 노랑 계열(배지 텍스트는 흰색이라 짙은 단계).
  "Ergo 1.0": "bg-yellow-800",
  "Ergo 1.0 (Global)": "bg-yellow-700",
  // GPT 6 Astra (v2.25.0) — Global CRIS / US CRIS / 인리전 (배지 텍스트는 흰색). 인리전은 v2.38.0부터 us-east-1(그 전 us-west-2).
  "GPT 6 Astra (Global)": "bg-lime-900",
  "GPT 6 Astra (US)": "bg-emerald-900",
  "GPT 6 Astra (us-east-1)": "bg-green-900",
  // GPT 6 Sol / Luna (v2.27.0) — Global CRIS / US CRIS / us-east-1 인리전 (배지 텍스트는 흰색).
  "GPT 6 Sol (Global)": "bg-teal-900",
  "GPT 6 Sol (US)": "bg-cyan-900",
  "GPT 6 Sol (us-east-1)": "bg-cyan-800",
  "GPT 6 Luna (Global)": "bg-sky-900",
  "GPT 6 Luna (US)": "bg-sky-800",
  "GPT 6 Luna (us-east-1)": "bg-blue-900",
  // GPT 6.3 Astra (v2.47.0) — 초록 계열(대시보드 추세 차트의 연두와 같은 쪽, 배지 텍스트는 흰색). lime 700~900은 GPT 6 Astra
  // Global과 GPT 5.6 Terra가 쓰고 lime-600은 흰 글자 대비가 3:1 남짓이라 green 단계와 lime-950을 쓴다.
  "GPT 6.3 Astra (Global)": "bg-green-700",
  "GPT 6.3 Astra (US)": "bg-green-800",
  "GPT 6.3 Astra (us-east-1)": "bg-lime-950",
  // GPT 6.2 Astra / GPT 6.2 Sol (v2.44.0) — 분홍, 주황 계열(대시보드 추세 차트와 같은 계열, 배지 텍스트는 흰색)
  "GPT 6.2 Astra (Global)": "bg-pink-600",
  "GPT 6.2 Astra (US)": "bg-pink-800",
  "GPT 6.2 Astra (us-east-1)": "bg-pink-950",
  "GPT 6.2 Sol (Global)": "bg-orange-700",
  "GPT 6.2 Sol (US)": "bg-orange-900",
  "GPT 6.2 Sol (us-east-1)": "bg-orange-950",
  // GPT 6.1 Sol (v2.32.0)
  "GPT 6.1 Sol (Global)": "bg-cyan-700",
  "GPT 6.1 Sol (US)": "bg-cyan-950",
  "GPT 6.1 Sol (us-east-1)": "bg-teal-950",
  // GPT 6.1 Terra (v2.38.0) — 보라 계열(대시보드 추세 차트와 같은 계열)
  "GPT 6.1 Terra (Global)": "bg-fuchsia-800",
  "GPT 6.1 Terra (US)": "bg-purple-950",
  "GPT 6.1 Terra (us-east-1)": "bg-purple-800",
  // GPT 5.6 Sol / Terra / Luna (v2.45.0 복귀) — Global CRIS와 us-east-1 인리전. 대시보드 추세 차트와 같은 계열(Sol 남보라와 파랑,
  // Terra 올리브와 라임, Luna 모래색과 주홍)이다. v2.42.x의 밝은 색(lime-400, emerald-300, green-400)은 흰 배지 글자와 대비가 낮았다.
  "GPT 5.6 Sol (Global)": "bg-indigo-900",
  "GPT 5.6 Sol (us-east-1)": "bg-blue-700",
  "GPT 5.6 Terra (Global)": "bg-lime-800",
  "GPT 5.6 Terra (us-east-1)": "bg-lime-700",
  "GPT 5.6 Luna (Global)": "bg-stone-600",
  "GPT 5.6 Luna (us-east-1)": "bg-red-600",
};

function getModelColor(name: string): string {
  return MODEL_COLORS[name] || "bg-gray-600";
}

export function extractModelName(key: string, tokens: Map<string, string>): string {
  // The key is model_id:iteration. We need to figure out the model name.
  // We'll derive it from the key patterns
  const modelId = key.split(":").slice(0, -1).join(":");
  // Claude 채널 표기: global.* → " (Global)", bedrock:<region>:<fm id>(In-Region, v2.32.0) → " (<region>)", us.*와 CP는 서픽스 없음(기존).
  const claudeSuffix = modelId.startsWith("global") ? " (Global)"
    : modelId.startsWith("bedrock:") ? ` (${modelId.split(":")[1]})` : "";

  // Fable 5(fable-5)는 v2.42.0에 모니터링에서 뺐다 — 점 버전만 남는다.
  if (modelId.includes("fable-5-2")) {
    return `Claude Fable 5.2${claudeSuffix}`;
  }
  if (modelId.includes("fable-5-1")) {
    return `Claude Fable 5.1${claudeSuffix}`;
  }
  // "opus-5"는 "opus-5-6", "opus-5-5"에도 포함 — 점 버전 분기가 먼저 와야 함(5.6은 v2.49.0).
  if (modelId.includes("opus-5-6")) return `Claude Opus 5.6${claudeSuffix}`;
  if (modelId.includes("opus-5-5")) {
    return `Claude Opus 5.5${claudeSuffix}`;
  }
  if (modelId.includes("opus-5")) {
    return `Claude Opus 5${claudeSuffix}`;
  }
  // "sonnet-5"는 "sonnet-5-6", "sonnet-5-5"에도 포함 — 점 버전 분기가 먼저 와야 함(5.6은 v2.49.0).
  if (modelId.includes("sonnet-5-6")) return `Claude Sonnet 5.6${claudeSuffix}`;
  if (modelId.includes("sonnet-5-5")) return `Claude Sonnet 5.5${claudeSuffix}`;
  if (modelId.includes("sonnet-5")) {
    return `Claude Sonnet 5${claudeSuffix}`;
  }
  if (modelId.includes("haiku-5-5")) return `Claude Haiku 5.5${claudeSuffix}`;
  if (modelId.includes("nova")) return "Nova 2.0 Lite";
  // Amazon Ergo 1.0 (v2.46.0) — Claude와 같은 표기: global.* → " (Global)", us.*는 서픽스 없음.
  if (modelId.includes("amazon.ergo")) return `Ergo 1.0${claudeSuffix}`;
  if (modelId.startsWith("openai:")) {
    // openai:<region>:<actual_id> — region 직접 파싱.
    // pseudo-region "1p" → "1P", "global"(Bedrock global CRIS) → "Global" 표기.
    const rawRegion = modelId.split(":")[1] || "";
    // pseudo-region "us"(Bedrock US CRIS, v2.25.0)는 "US" 대문자 — prober가 DB에 기록하는
    // model_name("OpenAI GPT 6 Astra (US)")과 표기를 맞춘다.
    const region = rawRegion === "1p" ? "1P"
      : rawRegion === "global" ? "Global"
      : rawRegion === "us" ? "US"
      : rawRegion;
    const fam = modelId.includes("gpt-6.3-astra") ? "GPT 6.3 Astra"
      : modelId.includes("gpt-6.2-astra") ? "GPT 6.2 Astra"
      : modelId.includes("gpt-6.2-sol") ? "GPT 6.2 Sol"
      : modelId.includes("gpt-6.1-sol") ? "GPT 6.1 Sol"
      : modelId.includes("gpt-6.1-terra") ? "GPT 6.1 Terra"
      : modelId.includes("gpt-6-astra") ? "GPT 6 Astra"
      : modelId.includes("gpt-6-sol") ? "GPT 6 Sol"
      : modelId.includes("gpt-6-luna") ? "GPT 6 Luna"
      // GPT 5.6 Sol, Terra, Luna는 v2.43.0에 뺐다가 v2.45.0에 되살렸다(ADR-038, ADR-040). GPT 5.5는 빠진 그대로다.
      : modelId.includes("gpt-5.6-sol") ? "GPT 5.6 Sol"
      : modelId.includes("gpt-5.6-terra") ? "GPT 5.6 Terra"
      : modelId.includes("gpt-5.6-luna") ? "GPT 5.6 Luna" : "GPT";
    return `${fam} (${region})`;
  }
  return modelId;
}

function StreamCard({
  streamKey,
  text,
  ttft,
  isRunning,
  tokens,
}: {
  streamKey: string;
  text: string;
  ttft: number | undefined;
  isRunning: boolean;
  tokens: Map<string, string>;
}) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const modelName = extractModelName(streamKey, tokens);
  const iteration = streamKey.split(":").pop();
  const colorClass = getModelColor(modelName);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [text]);

  return (
    <div className="ui-panel overflow-hidden">
      <div className="flex items-center justify-between px-3 py-2 border-b border-gray-800 bg-gray-900/80">
        <div className="flex items-center gap-2">
          <span className={`${colorClass} text-white text-xs font-semibold px-2 py-0.5 rounded-full`}>
            {modelName}
          </span>
          <span className="text-xs text-gray-500">#{iteration}</span>
        </div>
        {ttft !== undefined && (
          <span className="text-xs font-mono tabular-nums text-emerald-400">
            TTFT: {ttft.toFixed(0)}ms
          </span>
        )}
      </div>
      <div
        ref={scrollRef}
        className="p-3 h-32 overflow-y-auto font-mono text-sm text-gray-300 leading-relaxed whitespace-pre-wrap break-words"
      >
        <span>{text}</span>
        {isRunning && text.length > 0 && (
          <span className="cursor-blink" />
        )}
        {isRunning && text.length === 0 && (
          <span className="text-gray-600 italic">Waiting for first token...</span>
        )}
      </div>
    </div>
  );
}

export default function StreamingView({
  tokens,
  ttfts,
  isRunning,
}: StreamingViewProps) {
  const entries = Array.from(tokens.entries());

  if (entries.length === 0 && !isRunning) return null;

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <h2 className="text-lg font-semibold text-gray-200">Streaming Output</h2>
        {isRunning && (
          <span className="flex items-center gap-1.5">
            <span className="w-2 h-2 bg-emerald-500 rounded-full animate-pulse" />
            <span className="text-xs text-emerald-400">Live</span>
          </span>
        )}
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        {entries.map(([key, text]) => (
          <StreamCard
            key={key}
            streamKey={key}
            text={text}
            ttft={ttfts.get(key)}
            isRunning={isRunning}
            tokens={tokens}
          />
        ))}
      </div>
    </div>
  );
}

import {
  ModelInfo,
  ProbeResult,
  ModelStats,
  PromptSet,
  ProbeConfig,
  AutoProbeStatus,
  TrendPoint,
  AdminUser,
  AuthUser,
  ChatStreamEvents,
  Insight,
  AutoProbeAnomalies,
  ExplorerLatest,
  PricingResponse,
} from "./types";
import { ApiError, fetchJson } from "./http";
import type {
  FeatureCell, FeatureChange, FeatureDef, FeatureGroupDef, FeatureRunInfo, ModelDef, SurfaceDef,
} from "./claudeFeatures";

const BASE = "";

// --- Auth token management ---

let _token: string | null = null;

export function getToken(): string | null {
  if (_token) return _token;
  if (typeof window !== "undefined") {
    try { _token = localStorage.getItem("auth_token"); } catch { /* Session-only auth when storage is blocked. */ }
  }
  return _token;
}

export function setToken(token: string | null) {
  _token = token;
  if (typeof window !== "undefined") {
    try {
      if (token) localStorage.setItem("auth_token", token);
      else localStorage.removeItem("auth_token");
    } catch { /* Keep the in-memory session usable. */ }
    // 다른 컴포넌트가 자체 useEffect로 mount 시 1회만 auth check 하는 패턴이라
    // 상단 헤더 로그인 후에도 InsightsPanel / FloatingChat가 옛 unauth state를 유지.
    // 전역 이벤트로 모든 listener가 재확인하도록 broadcast.
    window.dispatchEvent(new Event("auth-changed"));
  }
}

function authHeaders(): Record<string, string> {
  const t = getToken();
  return t ? { Authorization: `Bearer ${t}` } : {};
}

async function authenticatedJson<T>(url: string, init: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  try {
    return await fetchJson<T>(url, { ...init, headers });
  } catch (error) {
    // An obsolete request must not sign out a newer login.
    if (error instanceof ApiError && error.status === 401 && token && getToken() === token) setToken(null);
    throw error;
  }
}

/** Keep streaming/action requests' auth recovery consistent without imposing a short read timeout. */
async function authenticatedFetch(url: string, init: RequestInit): Promise<Response> {
  const token = getToken();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(url, { ...init, headers });
  if (response.status === 401 && token && getToken() === token) setToken(null);
  return response;
}

// --- Auth API ---

export async function login(username: string, password: string): Promise<{ access_token: string; username: string }> {
  return fetchJson(`${BASE}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
}

export async function register(username: string, password: string): Promise<AuthUser> {
  return fetchJson(`${BASE}/api/auth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
}

// --- Admin API (the administrator account only) ---

export async function fetchAdminUsers(signal?: AbortSignal): Promise<AdminUser[]> {
  return (await authenticatedJson<{ users: AdminUser[] }>(`${BASE}/api/admin/users`, { signal })).users;
}

export async function approveUser(username: string): Promise<void> {
  await authenticatedJson(`${BASE}/api/admin/users/${encodeURIComponent(username)}/approve`, { method: "POST" });
}

export async function deleteUser(username: string): Promise<void> {
  await authenticatedJson(`${BASE}/api/admin/users/${encodeURIComponent(username)}`, { method: "DELETE" });
}

export async function fetchMe(signal?: AbortSignal): Promise<AuthUser> {
  return fetchJson(`${BASE}/api/auth/me`, { headers: authHeaders(), signal });
}

export async function fetchModels(signal?: AbortSignal): Promise<ModelInfo[]> {
  return fetchJson(`${BASE}/api/models`, { signal });
}

export async function fetchResults(params?: {
  model_id?: string;
  run_id?: number;
  limit?: number;
  offset?: number;
}): Promise<ProbeResult[]> {
  const searchParams = new URLSearchParams();
  if (params?.model_id) searchParams.set("model_id", params.model_id);
  if (params?.run_id) searchParams.set("run_id", String(params.run_id));
  if (params?.limit) searchParams.set("limit", String(params.limit));
  if (params?.offset) searchParams.set("offset", String(params.offset));

  const qs = searchParams.toString();
  const res = await fetch(`${BASE}/api/results${qs ? `?${qs}` : ""}`);
  if (!res.ok) throw new Error(`Failed to fetch results: ${res.statusText}`);
  return res.json();
}

export async function fetchStats(
  startTime?: string,
  endTime?: string,
  category?: string | null,
  signal?: AbortSignal,
  { activeOnly = false }: { activeOnly?: boolean } = {},
): Promise<ModelStats[]> {
  const searchParams = new URLSearchParams();
  if (startTime) searchParams.set("start_time", startTime);
  if (endTime) searchParams.set("end_time", endTime);
  if (category) searchParams.set("category", category);
  // Only the channels of the current catalog (/api/models), the dashboard's list.
  if (activeOnly) searchParams.set("active_only", "true");

  const qs = searchParams.toString();
  const data = await fetchJson<{ models?: ModelStats[] }>(`${BASE}/api/results/stats${qs ? `?${qs}` : ""}`, { signal });
  return data.models ?? [];
}

export async function fetchLatestResults(): Promise<ProbeResult[]> {
  const res = await fetch(`${BASE}/api/results/latest`);
  if (!res.ok)
    throw new Error(`Failed to fetch latest results: ${res.statusText}`);
  return res.json();
}

export async function fetchPromptSets(signal?: AbortSignal): Promise<PromptSet[]> {
  return fetchJson(`${BASE}/api/prompts`, { signal });
}

export async function createPromptSet(data: {
  name: string;
  prompts: string[];
  temperature: number;
  max_tokens: number;
}): Promise<PromptSet> {
  return authenticatedJson(`${BASE}/api/prompts`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify(data),
  });
}

export async function deletePromptSet(id: number): Promise<void> {
  const res = await authenticatedFetch(`${BASE}/api/prompts/${id}`, {
    method: "DELETE",
    headers: authHeaders(),
  });
  if (!res.ok)
    throw new Error(`Failed to delete prompt set: ${res.statusText}`);
}

// Bedrock Simple Prompt Optimization.
export async function optimizePrompt(data: {
  prompt: string;
  target_model_id: string;
}): Promise<{
  analyze_message: string | null;
  optimized_prompt: string;
  target_model_id: string;
  request_id: string | null;
}> {
  const res = await authenticatedFetch(`${BASE}/api/prompts/optimize`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify(data),
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`Failed to optimize prompt (${res.status}): ${text || res.statusText}`);
  }
  return res.json();
}

// --- Auto-probe API ---

export async function fetchAutoStatus(signal?: AbortSignal): Promise<AutoProbeStatus> {
  return fetchJson(`${BASE}/api/auto-probe/status`, { signal });
}

export async function fetchAutoLatest(
  category?: string | null,
  signal?: AbortSignal,
): Promise<ProbeResult[]> {
  const qs = category ? `?category=${encodeURIComponent(category)}` : "";
  return fetchJson(`${BASE}/api/auto-probe/latest${qs}`, { signal });
}

export async function fetchAutoTrend(
  hours: number = 24,
  category?: string | null,
  signal?: AbortSignal,
): Promise<TrendPoint[]> {
  const sp = new URLSearchParams({ hours: String(hours) });
  if (category) sp.set("category", category);
  return fetchJson(`${BASE}/api/auto-probe/trend?${sp.toString()}`, { signal });
}

export async function triggerAutoProbe(): Promise<{ message: string; triggered: boolean }> {
  return authenticatedJson(`${BASE}/api/auto-probe/trigger`, { method: "POST" });
}

export async function fetchWorkloadCategories(signal?: AbortSignal): Promise<{ id: string; label_ko: string; label_en: string }[]> {
  return fetchJson(`${BASE}/api/auto-probe/categories`, { signal });
}

export async function fetchAutoAnomalies(hours = 12, category?: string | null, signal?: AbortSignal): Promise<AutoProbeAnomalies> {
  const params = new URLSearchParams({ hours: String(hours) });
  if (category) params.set("category", category);
  return fetchJson(`${BASE}/api/auto-probe/anomalies?${params}`, { signal });
}

export interface SSECallbacks {
  onToken?: (data: {
    model_id: string;
    model_name: string;
    iteration: number;
    token: string;
  }) => void;
  onTTFT?: (data: {
    model_id: string;
    model_name: string;
    iteration: number;
    ttft_ms: number;
  }) => void;
  onResult?: (data: ProbeResult) => void;
  onComplete?: (data: { run_id: number; total: number }) => void;
  onError?: (error: Error) => void;
}

export function runProbe(
  config: ProbeConfig,
  callbacks: SSECallbacks
): AbortController {
  const controller = new AbortController();

  (async () => {
    try {
      const res = await authenticatedFetch(`${BASE}/api/probes/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify(config),
        signal: controller.signal,
      });

      if (!res.ok) {
        throw new Error(`Probe request failed: ${res.statusText}`);
      }

      const reader = res.body?.getReader();
      if (!reader) {
        throw new Error("No response body reader available");
      }

      const decoder = new TextDecoder();
      let buffer = "";
      let completed = false;

      while (!completed) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });

        const parts = buffer.split(/\r?\n\r?\n/);
        buffer = parts.pop() || "";

        for (const part of parts) {
          if (!part.trim()) continue;

          let eventType = "message";
          let eventData = "";

          const lines = part.split("\n");
          for (const line of lines) {
            if (line.startsWith("event:")) {
              eventType = line.slice(6).trim();
            } else if (line.startsWith("data:")) {
              eventData = line.slice(5).trim();
            }
          }

          if (!eventData) continue;

          let parsed;
          try { parsed = JSON.parse(eventData); }
          catch { continue; }
          switch (eventType) {
              case "token":
                callbacks.onToken?.(parsed);
                break;
              case "ttft":
                callbacks.onTTFT?.(parsed);
                break;
              case "result":
                callbacks.onResult?.(parsed);
                break;
              case "complete":
                completed = true;
                callbacks.onComplete?.(parsed);
                break;
              case "error":
                completed = true;
                callbacks.onError?.(new Error(parsed.message ?? parsed.error ?? "Probe failed"));
                break;
            }
          if (completed) break;
        }
      }
      if (!completed && !controller.signal.aborted) {
        const error = new Error("The probe connection ended before completion. Partial results are preserved.");
        error.name = "StreamInterruptedError";
        throw error;
      }
      await reader.cancel().catch(() => {});
    } catch (err: unknown) {
      if (err instanceof Error && err.name === "AbortError") return;
      callbacks.onError?.(err instanceof Error ? err : new Error(String(err)));
    }
  })();

  return controller;
}

// --- Chat (v2) ---

/** /api/chat/stream SSE — backend의 'delta', 'tool_call', 'final' 이벤트를 콜백으로 라우팅. */
export function chatStream(
  body: { message: string; session_id?: string | null },
  callbacks: ChatStreamEvents,
): AbortController {
  const controller = new AbortController();
  (async () => {
    let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;
    try {
      const headers: Record<string, string> = {
        "Content-Type": "application/json", Accept: "text/event-stream",
      };
      const token = getToken();
      if (token) headers.Authorization = `Bearer ${token}`;
      const res = await authenticatedFetch(`${BASE}/api/chat/stream`, {
        method: "POST", headers, credentials: "same-origin",
        body: JSON.stringify(body), signal: controller.signal,
      });
      if (!res.ok) {
        const error = await res.json().catch(() => null);
        throw new ApiError(res.status, typeof error?.detail === "string" ? error.detail : `Chat unavailable (HTTP ${res.status})`);
      }
      if (!res.body) throw new Error("The chat response was empty.");
      reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let completed = false;
      while (!completed && !controller.signal.aborted) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, "\n");
        let boundary: number;
        while ((boundary = buffer.indexOf("\n\n")) !== -1) {
          const block = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          let event = "";
          const data: string[] = [];
          for (const line of block.split("\n")) {
            if (line.startsWith("event:")) event = line.slice(6).trim();
            if (line.startsWith("data:")) data.push(line.slice(5).trim());
          }
          if (!data.length) continue;
          let parsed;
          try { parsed = JSON.parse(data.join("\n")); } catch { continue; }
          if (event === "delta") callbacks.onDelta?.(parsed.text ?? "");
          else if (event === "tool_call") callbacks.onToolCall?.(parsed);
          else if (event === "usage") callbacks.onUsage?.(parsed);
          else if (event === "warning") callbacks.onWarning?.(parsed.message ?? "");
          else if (event === "followups" && Array.isArray(parsed.suggestions)) callbacks.onFollowups?.(parsed.suggestions.map(String));
          else if (event === "final") { completed = true; callbacks.onFinal?.(parsed); }
          else if (event === "error") { completed = true; callbacks.onError?.(new Error(parsed.message ?? parsed.error ?? "Chat unavailable")); }
          if (completed) break;
        }
      }
      if (!completed && !controller.signal.aborted) {
        const error = new Error("The connection ended before the answer was complete. Please try again.");
        error.name = "StreamInterruptedError";
        throw error;
      }
    } catch (error: unknown) {
      if (!controller.signal.aborted) callbacks.onError?.(error instanceof Error ? error : new Error(String(error)));
    } finally {
      await reader?.cancel().catch(() => {});
    }
  })();
  return controller;
}


// --- Insights (v2) ---

export async function fetchLatestInsight(signal?: AbortSignal): Promise<Insight | null> {
  return fetchJson(`${BASE}/api/insights/latest`, { signal, cache: "no-store" });
}

export async function fetchInsights(limit: number = 10): Promise<Insight[]> {
  const res = await fetch(`${BASE}/api/insights?limit=${limit}`);
  if (!res.ok) throw new Error(`fetchInsights failed: ${res.statusText}`);
  return res.json();
}

export async function regenerateInsight(
  window: string = "6h",
): Promise<{ triggered: boolean; message: string }> {
  const res = await authenticatedFetch(`${BASE}/api/insights/regenerate`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    body: JSON.stringify({ window }),
  });
  if (!res.ok) throw new Error(`regenerateInsight failed: ${res.statusText}`);
  return res.json();
}

// --- Compare Lab (v2 Phase 1) ---

export interface CompareEvents {
  onStart?: (data: { total_tasks: number; model_ids: string[] }) => void;
  onTtft?: (data: { model_id: string; model_name: string; ttft_ms: number }) => void;
  onToken?: (data: { model_id: string; model_name: string; token: string }) => void;
  onResult?: (data: CompareResult) => void;
  onModelError?: (data: { model_id: string; model_name: string; error: string; total_latency_ms: number }) => void;
  onComplete?: (data: { total: number }) => void;
  onError?: (err: Error) => void;
}

export interface CompareResult {
  model_id: string;
  model_name: string;
  status: "success" | "error";
  ttft_ms: number | null;
  total_latency_ms: number;
  server_latency_ms: number | null;
  tps: number | null;
  input_tokens: number;
  output_tokens: number;
  output_text: string;
}

/** /api/compare/run SSE - N개 모델 동시 invoke. */
export function compareStream(
  body: { prompt: string; model_ids: string[]; max_tokens?: number; temperature?: number },
  callbacks: CompareEvents,
): AbortController {
  const controller = new AbortController();
  (async () => {
    try {
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      };
      const token = getToken();
      if (token) headers["Authorization"] = `Bearer ${token}`;

      const res = await authenticatedFetch(`${BASE}/api/compare/run`, {
        method: "POST",
        headers,
        body: JSON.stringify(body),
        signal: controller.signal,
      });
      if (!res.ok || !res.body) {
        const text = await res.text().catch(() => "");
        throw new Error(`compare stream failed: ${res.status} ${text}`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let sep = buffer.indexOf("\n\n");
        while (sep !== -1) {
          const block = buffer.slice(0, sep);
          buffer = buffer.slice(sep + 2);
          sep = buffer.indexOf("\n\n");

          let eventType = "message";
          let dataLine = "";
          for (const line of block.split("\n")) {
            if (line.startsWith("event:")) eventType = line.slice(6).trim();
            else if (line.startsWith("data:")) dataLine = line.slice(5).trim();
          }
          if (!dataLine) continue;

          try {
            const parsed = JSON.parse(dataLine);
            switch (eventType) {
              case "start": callbacks.onStart?.(parsed); break;
              case "ttft": callbacks.onTtft?.(parsed); break;
              case "token": callbacks.onToken?.(parsed); break;
              case "result": callbacks.onResult?.(parsed); break;
              case "error":
                if (parsed.model_id) callbacks.onModelError?.(parsed);
                else callbacks.onError?.(new Error(parsed.error ?? "unknown"));
                break;
              case "complete": callbacks.onComplete?.(parsed); break;
            }
          } catch {
            // parse 실패는 건너뜀
          }
        }
      }
    } catch (err) {
      if ((err as Error).name === "AbortError") return;
      callbacks.onError?.(err as Error);
    }
  })();
  return controller;
}

// SSE 인사이트 재생성 - 토큰 단위 스트리밍.
export function streamRegenerateInsight(
  body: { window?: string; lang?: string },
  callbacks: {
    onDelta?: (text: string) => void;
    onFinal?: (payload: { ok: boolean; id?: number; error?: string }) => void;
    onError?: (err: Error) => void;
  },
): AbortController {
  const controller = new AbortController();
  (async () => {
    try {
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
        ...authHeaders(),
      };
      const res = await authenticatedFetch(`${BASE}/api/insights/stream-regenerate`, {
        method: "POST",
        headers,
        body: JSON.stringify(body),
        signal: controller.signal,
      });
      if (!res.ok || !res.body) {
        const t = await res.text().catch(() => "");
        throw new Error(`insight stream failed: ${res.status} ${t}`);
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let sep = buffer.indexOf("\n\n");
        while (sep !== -1) {
          const block = buffer.slice(0, sep);
          buffer = buffer.slice(sep + 2);
          sep = buffer.indexOf("\n\n");
          let eventType = "message";
          let dataLine = "";
          for (const line of block.split("\n")) {
            if (line.startsWith("event:")) eventType = line.slice(6).trim();
            else if (line.startsWith("data:")) dataLine = line.slice(5).trim();
          }
          if (!dataLine) continue;
          try {
            const parsed = JSON.parse(dataLine);
            if (eventType === "delta") callbacks.onDelta?.(parsed.text ?? "");
            else if (eventType === "final") callbacks.onFinal?.(parsed);
            else if (eventType === "error") callbacks.onError?.(new Error(parsed.message ?? "unknown"));
          } catch {
            // parse 실패는 건너뜀
          }
        }
      }
    } catch (err) {
      if ((err as Error).name === "AbortError") return;
      callbacks.onError?.(err as Error);
    }
  })();
  return controller;
}

// --- Cost Dashboard (Phase 2) ---

export interface ModelCostRow {
  model_id: string;
  model_name: string;
  channel: string;
  samples: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number | null;
  avg_cost_per_call_usd: number | null;
}

export interface CostSummary {
  window: string;
  since: string;
  total_cost_usd: number;
  total_input_tokens: number;
  total_output_tokens: number;
  rows: ModelCostRow[];
}

export interface ChannelRow {
  channel: string;
  samples: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
}

export interface ChannelCompare {
  window: string;
  since: string;
  channels: ChannelRow[];
}

export interface CostTrendPoint {
  bucket: string;
  model_name: string;
  cost_usd: number;
}

export interface CostTrend {
  window: string;
  since: string;
  bucket_minutes: number;
  points: CostTrendPoint[];
}

export async function fetchCostSummary(window: string = "24h", signal?: AbortSignal): Promise<CostSummary> {
  return fetchJson(`${BASE}/api/cost/summary?window=${encodeURIComponent(window)}`, { signal });
}

export async function fetchChannelCompare(window: string = "24h", signal?: AbortSignal): Promise<ChannelCompare> {
  return fetchJson(`${BASE}/api/cost/channel-compare?window=${encodeURIComponent(window)}`, { signal });
}

export async function fetchCostTrend(window: string = "24h"): Promise<CostTrend> {
  const res = await fetch(`${BASE}/api/cost/trend?window=${encodeURIComponent(window)}`);
  if (!res.ok) throw new Error(`fetchCostTrend failed: ${res.statusText}`);
  return res.json();
}

// --- Multi-channel Reliability (Phase 4) ---

export interface ReliabilityChannelRow {
  channel: string;
  samples: number;
  success: number;
  error: number;
  overloaded: number;
  success_rate: number | null;
  avg_ttft_ms: number | null;
  p95_ttft_ms: number | null;
  avg_latency_ms: number | null;
  p95_latency_ms: number | null;
  avg_tps: number | null;
  error_buckets: Record<string, number>;
}

export interface ReliabilityFamily {
  family: string;
  channels: ReliabilityChannelRow[];
}

export interface MultiChannelReliability {
  window: string;
  since: string;
  families: ReliabilityFamily[];
}

export async function fetchMultiChannelReliability(window: string = "24h", signal?: AbortSignal): Promise<MultiChannelReliability> {
  return fetchJson(`${BASE}/api/reliability/multi-channel?window=${encodeURIComponent(window)}`, { signal });
}

// --- Token Efficiency Score (Phase 5) ---

export interface ModelEfficiency {
  model_id: string;
  model_name: string;
  samples: number;
  success_rate: number | null;
  avg_output_tokens: number | null;
  avg_input_tokens: number | null;
  avg_cost_usd: number | null;
  avg_total_latency_ms: number | null;
  avg_tps: number | null;
  score: number | null;
  components: {
    cost: number | null;
    output_tokens: number | null;
    latency: number | null;
    tps: number | null;
    success_rate: number | null;
  };
}

export interface EfficiencyResponse {
  window: string;
  since: string;
  category: string | null;
  models: ModelEfficiency[];
}

export async function fetchEfficiency(window: string = "24h", category?: string | null, signal?: AbortSignal): Promise<EfficiencyResponse> {
  const sp = new URLSearchParams({ window });
  if (category) sp.set("category", category);
  return fetchJson(`${BASE}/api/efficiency/score?${sp.toString()}`, { signal });
}

// --- Output Analysis: Stop Reasons + Output Length ---

export interface StopReasonRow {
  model_id: string;
  model_name: string;
  total: number;
  counts: Record<string, number>;
  percentages: Record<string, number>;
}

export interface StopReasonResponse {
  window: string;
  category: string | null;
  rows: StopReasonRow[];
}

export async function fetchStopReasons(window: string = "7d", category?: string | null, signal?: AbortSignal): Promise<StopReasonResponse> {
  const sp = new URLSearchParams({ window });
  if (category) sp.set("category", category);
  return fetchJson(`${BASE}/api/analysis/stop-reasons?${sp.toString()}`, { signal });
}

export interface OutputLengthRow {
  model_id: string;
  model_name: string;
  n: number;
  mean: number;
  median: number;
  p50: number;
  p95: number;
  std: number;
  min: number;
  max: number;
  histogram: { bin: string; count: number }[];
}

export interface OutputLengthResponse {
  window: string;
  category: string | null;
  rows: OutputLengthRow[];
}

export async function fetchOutputLength(window: string = "7d", category?: string | null, signal?: AbortSignal): Promise<OutputLengthResponse> {
  const sp = new URLSearchParams({ window });
  if (category) sp.set("category", category);
  return fetchJson(`${BASE}/api/analysis/output-length?${sp.toString()}`, { signal });
}

// ── GPT on AWS 벤치 (v2.18.0) ────────────────────────────────────────────

export interface GptBenchCard {
  model_id: string;
  model_name: string;
  family: string;
  region: string;
  runs: number;
  success: number;
  median_ttfb_ms: number | null;
  median_ttft_ms: number | null;
  median_gap_ms: number | null;
  p95_ttft_ms: number | null;
  cache_hit_rate: number | null;
  median_reasoning_tokens: number | null;
  last_error: string | null;
}

export interface GptBenchLatest {
  cycle_ts: string | null;
  channels: GptBenchCard[];
}

export interface GptBenchTrendPoint {
  cycle_ts: string;
  median_ttfb_ms: number | null;
  median_ttft_ms: number | null;
  median_gap_ms: number | null;
  errors: number;
}

export interface GptBenchTrendSeries {
  model_id: string;
  model_name: string;
  points: GptBenchTrendPoint[];
}

export interface GptBenchTrend {
  hours: number;
  series: GptBenchTrendSeries[];
}

export async function fetchGptBenchLatest(signal?: AbortSignal): Promise<GptBenchLatest> {
  return fetchJson(`${BASE}/api/gptbench/latest`, { signal });
}

export async function fetchGptBenchTrend(hours: number = 24, signal?: AbortSignal): Promise<GptBenchTrend> {
  return fetchJson(`${BASE}/api/gptbench/trend?hours=${hours}`, { signal });
}

// ── Claude API Features 검증 (v2.23.0) ──────────────────────────────────

export interface FeaturesCatalog { groups: FeatureGroupDef[]; surfaces: SurfaceDef[]; models: ModelDef[]; features: FeatureDef[] }
export interface FeaturesLatest {
  run: FeatureRunInfo | null; previous_run_id: number | null; changes: FeatureChange[];
  drift: FeatureCell[]; results: FeatureCell[]; running?: boolean;
}
export interface FeaturesEvidence extends FeatureCell {
  evidence: Record<string, unknown> | null; error_message: string | null;
  doc_url: string | null; verification: string | null; notes: string | null;
}

export async function fetchFeaturesCatalog(signal?: AbortSignal): Promise<FeaturesCatalog> {
  return fetchJson(`${BASE}/api/features/catalog`, { signal });
}

export async function fetchFeaturesLatest(signal?: AbortSignal): Promise<FeaturesLatest> {
  return fetchJson(`${BASE}/api/features/latest`, { signal });
}

export async function fetchFeaturesEvidence(q: { run_id: number; feature: string; surface: string; model_key: string }, signal?: AbortSignal): Promise<FeaturesEvidence> {
  const sp = new URLSearchParams({ run_id: String(q.run_id), feature: q.feature, surface: q.surface, model_key: q.model_key });
  return fetchJson(`${BASE}/api/features/evidence?${sp}`, { signal });
}

export async function triggerFeaturesRun(): Promise<{ triggered: boolean; message: string }> {
  return authenticatedJson(`${BASE}/api/features/trigger`, { method: "POST" });
}

// ── Model Explorer verification (v2.40.0) ───────────────────────────────

/** Code examples of every visible model with the latest daily verification result (backend single source). */
export async function fetchExplorerLatest(signal?: AbortSignal): Promise<ExplorerLatest> {
  return fetchJson(`${BASE}/api/explorer/latest`, { signal });
}

export async function triggerExplorerRun(): Promise<{ triggered: boolean; message: string }> {
  return authenticatedJson(`${BASE}/api/explorer/trigger`, { method: "POST" });
}

// ── Unit prices (v2.30.0) ───────────────────────────────────────────────

/** Public price table, backend single source (official sources refreshed every 12 hours). */
export async function fetchPricing(signal?: AbortSignal): Promise<PricingResponse> {
  return fetchJson(`${BASE}/api/pricing`, { signal });
}

/** Same-origin download link; the backend sets Content-Disposition with the dated file name. */
export function pricingExportUrl(format: "csv" | "md" | "json", lang: "ko" | "en"): string {
  const sp = new URLSearchParams({ format, lang });
  return `${BASE}/api/pricing/export?${sp.toString()}`;
}

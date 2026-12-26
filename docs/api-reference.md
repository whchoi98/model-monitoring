# API Reference — Bedrock LLM Monitor

Base URL: `http://localhost:8000` (dev) | `https://d36s7ml54xwemr.cloudfront.net` (prod, CloudFront → internal ALB)

## Health (Public)

### GET /api/health
Liveness check (`backend/main.py`). Always returns `{"status": "ok"}`; it does not touch the database or Bedrock.

---

## Visitor Counts (Public, v2.35.0)

`GET /api/presence` returns aggregate browser counts and prepares a signed HttpOnly
cookie at `/api/presence`. Reading does not increment the total. Responses use
`Cache-Control: no-store`.

`POST /api/presence` accepts an empty JSON object, the cookie, an Origin listed in
`PRESENCE_ALLOWED_ORIGINS`, and `x-llm-monitor-client: 1`. JWT is not required.
Only the first valid heartbeat for a browser increments the persistent total.
Retries, reloads and concurrent tabs remain idempotent.

```json
{
  "active_visitors": 1,
  "total_visitors": 10001,
  "initial_total": 10000,
  "window_seconds": 90,
  "as_of": "2026-10-21T08:00:00+00:00",
  "counting_since": "2026-10-21T07:59:00+00:00"
}
```

The example includes an opening balance of 10,000 and one new browser.
Activity expires after 90 seconds; the lifetime marker and total remain in
PostgreSQL. Before the first heartbeat, `counting_since` is `null`.
The client sends heartbeats every 30 seconds while visible and online, and uses
Web Locks to serialize cookie bootstrap across tabs. A storage failure returns
503 with `Retry-After: 5`; invalid origin/client headers return 403, an invalid
cookie 401, and client-supplied count fields 422.

접속자는 최근 90초 동안 활동한 브라우저 기준이다. 총 접속수에는 사용자 요청
초기값 10,000이 포함되며 새로고침과 여러 탭을 중복 집계하지 않는다.
집계 실패 시 숫자를 0으로 바꾸지 않는다. IP나 브라우저 지문은 저장하지 않는다.

## Authentication

### POST /api/auth/login
Login and receive JWT token. Only approved accounts can login.

**Request:**
```json
{ "username": "string", "password": "string" }
```

**Response (200):**
```json
{ "access_token": "string", "token_type": "bearer", "username": "string" }
```

**Attempt limits (v2.50.0, ADR-046).** Five failed attempts in 15 minutes per client address and username, and 20 per address.
Past either limit the response is HTTP 429 with `Retry-After` (seconds) and a Korean `detail`, before the password is checked. A
successful login is not counted and clears that username's failures from the address; an attempt that ends in a server error is not
counted either. There is no limit per username alone, so
nobody can lock another account out. Counters live in the backend process.

### POST /api/auth/register
Register a new account (starts in pending approval state).

**Request:**
```json
{ "username": "email address (EmailStr enforced, v2.1.0)", "password": "string (8-100 chars, 4 until v2.49.0)" }
```

**Response (201):**
```json
{ "id": 1, "username": "string", "approved": 0 }
```

Five requests per hour per client address and 30 new accounts per hour in total, then HTTP 429 with `Retry-After` (v2.50.0). The approval email
links to `PUBLIC_BASE_URL`, or to the first origin of `PRESENCE_ALLOWED_ORIGINS`; with neither set no email is sent. An
administrator can approve the account on `/admin` either way.

### GET /api/auth/approve?token=TOKEN
One-click approval link (sent to admin via email). Returns HTML response.

### GET /api/auth/me
**Auth required.** Returns current user info.

---

## Auto Probe (Public Reads, Authenticated Trigger)

### GET /api/auto-probe/status
Returns observed activity from database run reservations. This is not a live
query of the EventBridge Scheduler configuration. All returned timestamps
include a UTC offset.

**Response:**
```json
{
  "is_running": true,
  "current_cycle_running": false,
  "cycle_state": "completed",
  "last_run_id": 42,
  "last_run_status": "completed",
  "last_run_time": "2026-09-22T12:00:00Z",
  "last_completed_run_id": 42,
  "last_completed_time": "2026-09-22T12:02:00Z",
  "next_run_time": "2026-09-22T12:05:00Z",
  "interval_seconds": 300,
  "expected_model_count": 63,
  "category_count": 6,
  "category_interval_seconds": 1800,
  "channel_intervals": { "anthropic": 300 },
  "channel_category_intervals": { "anthropic": 1800 },
  "overdue_after_seconds": 600,
  "running_timeout_seconds": 900
}
```

`cycle_state` is `never_run`, `running`, `completed`, `failed`, or `overdue`.
`is_running` is true only for observed `running` / recent `completed` states;
it does not assert that the schedule is enabled. A reservation older than
15 minutes no longer counts as active. `last_completed_time` is the latest
visible result timestamp in the last completed run.

`channel_intervals` / `channel_category_intervals` (v2.29.0) give the collection
cadence per channel. Keys are the `model_id` prefix before the first `:` —
`anthropic` is Claude Platform on AWS (`anthropic:<id>`, labels
`Anthropic Claude … (US)`), whose cadence is `ANTHROPIC_CP_PROBE_INTERVAL_S`.
Since v2.29.1 the default is 300 s, so CP is probed every 5-minute cycle with the
cycle's workload like every other channel and the values equal the base fields
(`{"anthropic": 300}` / `{"anthropic": 1800}`, as above; the dashboard hides a
channel note whose value equals the base cadence). With
`ANTHROPIC_CP_PROBE_INTERVAL_S=600` (the v2.29.0 behavior) CP is probed every
other cycle with its own workload rotation and the fields read
`{"anthropic": 600}` / `{"anthropic": 3600}`. A model whose prefix is absent
uses the base fields — for example the OpenAI (`openai`) and the Bedrock
in-region (`bedrock:<region>:<fm-id>` keys, prefix `bedrock`, v2.32.0) channels
have no entry and use the base cadence. The value is the backend process's
configuration (same default as the AutoProber task); it is not read back from
the Scheduler.

### GET /api/auto-probe/latest?category=code-gen
Returns each model's latest visible result from completed automatic runs
(v2.29.0: per model, not the rows of one run). The window is anchored at the
start of the most recent completed automatic run and sized by the model's own
cadence: 3 collection intervals without a category, and 2 workload rotations
with a category. At the default cadence that is 15 min and 60 min for every
channel, including Claude Platform on AWS (v2.29.1); with
`ANTHROPIC_CP_PROBE_INTERVAL_S=600` the CP windows widen to 30 min and 120 min. Rows of running
or failed runs are not published. The response keeps the `ProbeResultResponse`
array shape, sorted by `model_name`; rows can carry different `run_id` and
`category` values, so use `timestamp` for freshness. A catalog model absent
from the result is unmeasured, not a successful channel.

### GET /api/auto-probe/trend?hours=24
Returns automatic-run samples by result timestamp. `hours` is a positive number
up to 168; fractional windows are accepted. `category` is optional. Windows
over 24 hours use hourly averages and min–max values from successful calls;
failed-only buckets retain null metrics. The hourly buckets are aggregated in SQL since v2.50.0 (ADR-046); without the filter
their `category` is the alphabetically first workload in the bucket.

### GET /api/auto-probe/categories
Workload preset list from `auto_prober.WORKLOAD_PRESETS`, in rotation order — the valid values of the `category` filter above.

**Response:**
```json
[
  { "id": "chat-short", "label_ko": "짧은 대화", "label_en": "Short chat" },
  { "id": "reasoning", "label_ko": "추론", "label_en": "Reasoning" },
  { "id": "code-gen", "label_ko": "코드 생성", "label_en": "Code generation" },
  { "id": "summarize", "label_ko": "요약", "label_en": "Summarization" },
  { "id": "structured", "label_ko": "JSON 추출", "label_en": "JSON extraction" },
  { "id": "translate", "label_ko": "번역", "label_en": "Translation" }
]
```

### POST /api/auto-probe/trigger
**JWT required.** Reserves one automatic probe cycle before starting a
background worker. Manual triggers and scheduled cycles use the same
PostgreSQL transaction lock and active-reservation check.

- `202`: `{"triggered": true, "run_id": 43, "message": "..."}`
- `401`: missing/invalid credentials; no work is started.
- `409`: `{"detail":{"code":"cycle_running","run_id":43,"message":"..."}}`
- `503`: the reservation or worker could not be started.

An accepted automatic trigger is part of the automatic monitoring dataset.
It is separate from the user-configured SSE endpoint `/api/probes/run`.

### GET /api/auto-probe/anomalies?hours=12&category=code-gen
Probe-failure summary for the last N hours (1-168, default 12) — v2.12.0. Returns
`total_probes`, `total_failures`, and per-model `models` (failures, total, last_error,
last_at), sorted by failure count. Only automatic runs are included, including
available observations from a failed/ongoing run. The optional workload filter
matches the dashboard scope. Zero probes means no observations, not 100% success.

---

## Manual Probe (run = Auth Required)

### POST /api/probes/run
**Auth required.** SSE streaming probe execution.

**Request:**
```json
{
  "model_ids": ["us.anthropic.claude-opus-5"],
  "prompt": "Hello",
  "temperature": 0.1,
  "max_tokens": 256,
  "concurrency": 1,
  "repeat_count": 1
}
```

| Field | Default | Limits |
|-------|---------|--------|
| `model_ids` | (required) | every id must be in `GET /api/models`; unknown ids or an empty list → `400` |
| `prompt` | (required) | string |
| `temperature` | `0.1` | 0.0–1.0 |
| `max_tokens` | `256` | 1–4096 |
| `concurrency` | `1` | 1–20 |
| `repeat_count` | `1` | 1–50 |

Out-of-range values → `422`. Defaults and limits come from `ProbeRunRequest` in `backend/schemas.py`.
For Amazon Ergo 1.0 the prober raises the output limit it sends to at least 4096 tokens, because the model always reasons
before it answers and the reasoning tokens count against the limit, and it computes TPS as output tokens divided by total
response time. Auto probes and Comparison Lab go through the same prober path (v2.46.0, ADR-041).

**Response:** Server-Sent Events stream (`start` with `run_id` / `ttft` / `token` / `result` / `error` / `complete`).
The run and its results are stored as a manual run (`is_auto = 0`).

### GET /api/probes/{run_id}
One stored probe run with all its results (`ProbeRunResponse`: `id`, `created_at`, `prompt`, `temperature`, `max_tokens`,
`concurrency`, `repeat_count`, `status`, `is_auto`, `results[]`). No auth. `404` if the run does not exist.

---

## Models (Public)

### GET /api/models
Returns available model list.

**Response:**
```json
[
  { "id": "us.anthropic.claude-fable-5-2", "name": "Bedrock Claude Fable 5.2 (US)" },
  { "id": "us.anthropic.claude-fable-5-1", "name": "Bedrock Claude Fable 5.1 (US)" },
  { "id": "us.anthropic.claude-opus-5-6", "name": "Bedrock Claude Opus 5.6 (US)" },
  { "id": "us.anthropic.claude-opus-5-5", "name": "Bedrock Claude Opus 5.5 (US)" }
]
```

---

## Results (Public)

### GET /api/results?model_id=X&run_id=N&start_time=…&end_time=…&limit=100&offset=0
Query stored probe results (manual and automatic), newest first. All filters are optional: `model_id`, `run_id`,
`start_time` / `end_time` (ISO 8601, inclusive bounds on the result `timestamp`), `limit` (default 100, 1–1000), `offset`
(default 0). `run_id` must be 1 or more; 0 and negatives are HTTP 422 (v2.32.1). Rows whose label matches `HIDDEN_MODEL_PATTERNS` are excluded — by default `(1P)` (the dormant 1P channels) and, since v2.39.0, `Claude Opus 4.7`, `Claude Opus 4.6`, `Claude Sonnet 4.6`, `Claude Haiku 4.5` and `GPT 5.4` (the families left out of monitoring, ADR-034; their stored rows stay in the database), and, since v2.42.0, `Claude Fable 5 (` (ADR-037 — the parenthesis is part of the pattern: matching is a substring, and `Claude Fable 5` alone would also hide the Fable 5.1 and 5.2 labels), and, since v2.43.0, `Claude Opus 4.8` and `GPT 5.5` (ADR-038; neither matches a remaining label). v2.43.0 to v2.44.x also hid `GPT 5.6`; v2.45.0 took that pattern out when it brought GPT 5.6 Sol, Terra and Luna back (ADR-040), so their stored rows are returned again (their 1P labels stay hidden by `(1P)`). The same patterns apply to every read endpoint below (reliability, efficiency, cost, analysis, auto-probe, insights, chat tools, pricing, the GPT on AWS bench and the parity matrix). Setting the env replaces the whole default.

### GET /api/results/latest
Latest result of each model with a result in the last 24 hours (the whole retention period until v2.49.0).

### GET /api/results/stats
Statistics: avg, p50, p95, p99 per model, successful probes only. Optional `start_time`, `end_time`, `run_id`, `category`.
Without `start_time` and `run_id` the window is the last 24 hours. Without `run_id`, a `start_time` older than 31 days is
read as now − 31 days (the History dialog offers up to 30 days; the extra day absorbs browser clock skew) and the response
`start_time` is that clamped value. So without `run_id`, an `end_time` older than now − 31 days yields an empty result
(`"models": []`, HTTP 200) even when `start_time` is older still: the clamped range ends before it starts. Pass `run_id` to
read an older run; with `run_id` neither bound is clamped. `run_id` must be 1 or more (0 and negatives are HTTP 422, v2.32.1 —
`run_id=0` used to skip both the 24-hour default and the floor and read every retained row). `active_only=true` keeps only the
channels of the current catalog (`/api/models`, the dashboard's list), so channels whose collection stopped drop out even while
their rows are inside the window; the History dialog sends it (2026-10-29). Without it every visible channel with rows is
returned.

---

## Prompt Sets (Auth Required for write)

### GET /api/prompts
List all prompt sets.

### POST /api/prompts
**Auth required.** Create a prompt set.

### DELETE /api/prompts/{id}
**Auth required.** Delete a prompt set.

### POST /api/prompts/optimize
**Auth required.** Bedrock Prompt Optimization (`bedrock-agent-runtime` `OptimizePrompt`, region `BEDROCK_OPTIMIZE_REGION`,
default `us-east-1`). Synchronous: the event stream is collected and returned as JSON.

**Request:**
```json
{ "prompt": "string (1-20000 chars)", "target_model_id": "global.anthropic.claude-opus-5" }
```

A `global.` / `us.` / `eu.` / `apac.` inference-profile prefix on `target_model_id` is stripped before the call (the API takes
foundation-model ids).

**Response (200):**
```json
{ "analyze_message": "string | null", "optimized_prompt": "string", "target_model_id": "as sent", "request_id": "string | null" }
```

`502` carries the Bedrock error code and message; `500` if no optimized prompt came back.

---

## Insights (regenerate = Auth Required)

### GET /api/insights/latest · GET /api/insights
Public latest saved AI insight (bilingual Markdown) / list of recent insights. Haiku 5.5 generates the scheduled and manual summaries with extended thinking disabled and a shared 16,384-token output limit (`INSIGHTS_MAX_TOKENS`). Chat and follow-ups keep their existing inference settings. Reading, refreshing saved results and opening the full analysis require no login.

### POST /api/insights/regenerate
**Auth required.** Non-streaming regenerate. Body `{"window": "6h"}` (default `6h`). Starts `insights_runner.run_once(window)`
in a backend thread and returns at once: `{"triggered": true, "message": "..."}`, or `{"triggered": false, ...}` while another
regeneration is running. Poll `GET /api/insights/latest` for the result.

`window` is `<n>h` or `<n>d`, longer than 0 and at most 24 hours (`24h` or `1d`; the Insights panel sends `6h`). Anything
else is HTTP 422 before any work, and no thread starts. The Korean `detail` names the cause: `window는 최대 24h까지 …` for
`25h` or `2d`, `window는 0보다 길어야 합니다 …` for `0h`, `window 값을 읽을 수 없습니다 …` for `45m` or `abc`. The statistics read only the five columns `compute_stats` uses (`model_name`, `status`, `ttft_ms`,
`total_latency_ms`, `tps`) of the window's automatic runs, in batches (2026-09-30). The scheduled Insights task
(`python -m insights_runner --window 6h`) is not capped.

The thread runs the same `run_once` as the scheduled task (v2.32.2): the statistics session is closed before any Bedrock
call, the Korean and English summaries are generated at the same time with `converse_stream` on a dedicated client
(connect 10 s, read 60 s between chunks, botocore standard retries with 2 attempts in total) and a 180 s wall-clock cap per
call, and the Insight is saved from a new session in one short transaction. A stream that breaks after it opened is called
once more; a wall-clock expiry is not. If the Korean summary fails nothing is saved; if the English one fails the Korean
summary is saved with `summary_md_en` null, as before. The thread has no task budget (the scheduled task stops at 240 s,
see `docs/runbooks/troubleshooting.md`), so one regeneration takes at most about 6 minutes, and the lock above holds until it
ends.

### POST /api/insights/stream-regenerate
**Auth required.** SSE stream — regenerate the insight summary. Body `{"window": "6h", "lang": "ko"}` with the same `window`
rule as `/regenerate`: an out-of-range or unreadable window is HTTP 422 before the stream starts. The statistics read the
same five columns of every visible row in the window, in batches.

No database transaction stays open while the model streams (v2.32.2): the request session that authenticated the user is
closed before the stream starts, the stream's own session rolls back right after the statistics read, and the Insight is
saved in a new short transaction after the last chunk. The Bedrock call itself is unchanged (`converse_stream` on the
default client, 60 s read timeout between chunks, no wall-clock cap).

---

## Chat (Public)

### POST /api/chat/stream
SSE stream — Claude Haiku 5.5 chatbot with 4 Bedrock tools and Haiku 5.5 follow-up questions. These requests omit `temperature`.

Body: `{"message": "Which model is fastest?", "session_id": null}`. Messages are 1–4,000 characters. Omit `session_id` to start a conversation; pass the returned ID to continue. Session IDs are 1–100 ASCII letters, digits, hyphens or underscores and start with a letter or digit. Every `final` event includes `ok` and `session_id`, including successful completion. A model failure finishes with `ok: false`; the client keeps partial text and lets the user retry.

Login is optional. A valid JWT selects a hashed member actor. Without a valid login, the server prepares the signed `llm_monitor_chat` cookie (`HttpOnly`, `SameSite=Lax`, `/api/chat`, 30-day lifetime, `Secure` outside local HTTP development) and derives a separate guest actor. Guest and member histories are never merged, and knowing another conversation's `session_id` does not grant access to its history. The browser sends the cookie automatically; the response is `Cache-Control: no-store, no-transform`. AgentCore events retain the existing 30-day expiration.

Browser requests with an `Origin` must match `CHAT_ALLOWED_ORIGINS` (comma-separated), falling back to `PRESENCE_ALLOWED_ORIGINS`, then `PUBLIC_BASE_URL`. Local development accepts localhost origins. API clients without an Origin can call the public endpoint directly. Guest admission is limited per backend process to 6 questions per browser and 30 total questions in a rolling minute; HTTP 429 includes `Retry-After: 60`. This is burst protection, not a distributed account quota.

Manual probes, prompt writes, verification triggers and insight regeneration still require JWT.

---

## Comparison Lab (Auth Required)

### POST /api/compare/run
**Auth required.** SSE stream — invoke one prompt across N models in parallel
(`start` / `ttft` / `token` / `result` / `error` / `complete` events). No DB persistence.

---

## Analytics (Public)

### GET /api/cost/summary · /api/cost/channel-compare · /api/cost/trend
30-day cost projection, per-channel comparison, cost trend. Since v2.30.0 (ADR-030) every successful probe row is priced at the
unit price in effect at its `timestamp`: `backend/price_history.py` joins `probe_results` to `price_history` on an exact
`model_id` match and the row's time range (`effective_from` up to the next price's `effective_from`, rows in status `seed` or
`verified`), and computes `row_cost = (input_tokens × input_per_mtok + output_tokens × output_per_mtok) / 1,000,000`. Summary and
channel-compare sum those row costs; a model without a price row has a null cost (shown as "-") while its tokens still count in
the totals, and channel-compare keeps adding a null as 0. Trend buckets use the same per-row costs and are summed in SQL since v2.50.0. Before v2.30.0 costs were
computed at query time from `backend/pricing.py` (removed), so a price change re-priced every past row (ADR-025 rule, now
superseded). The time before the first PricingSync run is priced with the seed (`pricing_seed.py`, effective from
1970-01-01): price changes made before v2.30.0 are not reconstructed, and the 11 channels whose code price was wrong (Bedrock
Claude US, Nova 2.0 Lite) are corrected for all history. Response shapes are unchanged. The cache and long-context prices added
in v2.31.0 are display-only and never enter `row_cost`, and the `openai-list:<family_key>` channels have no probe rows. The
channel-compare `channel` is `Anthropic (CP on AWS)`, `Bedrock Global`, `Bedrock US`, `Bedrock Amazon`, `Bedrock <aws-region>`
(`bedrock:<region>:<fm-id>` keys, `Bedrock ap-northeast-2` since v2.32.0; a malformed key is `Other`) or `OpenAI`.
`Bedrock Amazon` holds the Amazon models, Nova 2.0 Lite and Ergo 1.0 (`us.amazon.*` and `global.amazon.*` ids). It was
`Bedrock Nova` until v2.45.x (v2.46.0, ADR-041). The channel is derived from `model_id` at query time, so stored rows are
unchanged and Nova's past cost shows under the new name.

`window` is an integer with `m`, `h` or `d` (a value without a unit reads as 24 hours). Summary, channel-compare and trend
accept at most `30d`, the longest the Cost page offers. A longer window, one of 0 or less (`0h`, `-5d`) or an unreadable one
is HTTP 422 with a Korean `detail` before any query; before v2.32.1 every `window=` endpoint accepted any window (0 and negative windows returned empty 200s, unreadable or out-of-range ones 500s)
(`3650d` scanned the whole retained table), a negative one returned empty totals and an overflowing one was a 500. The same
rules hold for every `window=` below, each with its own cap.

**Streamed reads (v2.32.1).** `/api/reliability/multi-channel`, `/api/efficiency/score` and `/api/results/stats`
read their rows in batches through a server-side cursor, where the database `statement_timeout` (`DB_STATEMENT_TIMEOUT_MS`,
30 s) applies to each FETCH only. `streamed_read.stream_rows_or_503` bounds the whole read by the same limit: past it the
cursor is closed and the response is HTTP 503 with a Korean `detail` ("DB 조회가 30초 안에 끝나지 않아 중단했습니다. 잠시 후 다시 시도해
주세요."). The check runs between rows, so the worst case is the limit plus one FETCH.

### GET /api/reliability/multi-channel
Success rate + error buckets grouped by family/channel. Channels come in the order `Anthropic (CP on AWS)`, `Bedrock Global`,
`Bedrock US`, `Bedrock <aws-region>` (a Bedrock label whose parenthesis is an AWS region code, e.g. `Bedrock ap-northeast-2` for
the Seoul in-region channels, v2.32.0; any other non-Global Bedrock label stays in `Bedrock US`), `OpenAI <region>` (`Global`,
`US`, Mantle regions), other. `window` (default `24h`) accepts at most `7d`, the longest the page offers; a longer,
non-positive or unreadable window is HTTP 422.

### GET /api/efficiency/score
0-100 weighted Token Efficiency Score per workload category. The cost component averages the per-row cost of successful rows
that have a price (the unit price in effect at each probe's time, v2.30.0). `window` (default `24h`) accepts at most `7d`; a
longer, non-positive or unreadable window is HTTP 422.

### GET /api/analysis/stop-reasons · /api/analysis/output-length
Stop-reason distribution + output-length histograms, successful probes only. `window` (default `7d`) accepts at most `30d`,
the longest the page offers; a longer, non-positive or unreadable window is HTTP 422 (`{"detail": "window는 최대 30d까지 …"}`),
and the response `window` echoes the request string. Both count in SQL (`GROUP BY` per model and raw value) since the 2026-09-30 OOM.

---

## Unit Prices (Public) — v2.30.0, ADR-030 (cache, long-context and OpenAI official prices v2.31.0)

Data source for `/pricing` (Unit Prices / 비용 단가), Model Explorer card prices and Comparison Lab costs. Prices are USD per
1M tokens, Standard tier. Every cell has the input and output price and, since v2.31.0, the prompt-caching prices (cache read,
cache write, Claude 1-hour cache write) and, on GPT rows and since v2.33.0 on Claude Haiku 5.5 rows, the long-context prices; batch, flex and priority (fast) prices are not
included. Costs use input and output only: the cache and long-context prices and the OpenAI official price are display-only.
The PricingSync task (`python -m pricing_sync_runner --once`, every 12 hours) refreshes them from four official sources: the
Bedrock agreement-offer rate card (`ListFoundationModelAgreementOffers`, Bedrock Claude 21 + OpenAI 30 channels, 20 FMs since v2.49.0 added the Claude Opus 5.6 offer `offer-c24yh67zxp4hm` and the Claude Sonnet 5.6 offer `offer-fzx3gfvft66rs` for their Global and US channels, ADR-045; Claude 17 and 18 FMs in v2.48.0, which added the Seoul in-region channel of Claude Opus 5.5 to an offer that was already read, ADR-044 — Claude 16 in v2.47.0, which added the GPT-6.3 Astra offer, ADR-043, OpenAI 27 and 17 FMs in v2.45.0 to v2.46.x, OpenAI 21 and 14 FMs in v2.44.0, OpenAI 15 and 12 FMs in v2.43.0, Claude 18, OpenAI 22 and 17 FMs in v2.42.0, Claude 20 and 18 FMs in v2.41.0, Claude 18 and 17 FMs in v2.39.0, Claude 26, OpenAI 23 and 22 FMs in v2.38.0, OpenAI 28 and 21 FMs in v2.33.0; the two Seoul
in-region Claude channels of v2.32.0 read the `APN2_*_standard` dimensions, and the Claude Opus 5.5 one of v2.48.0 reads the `*_standard` dimensions of a rate card that has no region prefix since 2026-12-18), the AWS Price
List API (`GetProducts`, Nova 2.0 Lite and, since v2.46.0, Ergo 1.0 Global and US, which has no agreement offer, ADR-041), Anthropic's `https://platform.claude.com/docs/en/about-claude/pricing.md` (Claude
Platform on AWS 9 channels since v2.49.0, 7 in v2.43.0 to v2.48.x, 9 in v2.41.0, 8 in v2.39.0) and OpenAI's `https://developers.openai.com/api/docs/pricing.md` (the OpenAI official price of the 11
active OpenAI families since v2.47.0 — 10 in v2.45.0 to v2.46.x, 7 in v2.44.0, 5 in v2.43.0, 9 before — stored as the display-only channels `openai-list:<family_key>`, v2.31.0). A change of more than 50% on
any price field (the boundary itself is applied) is stored as `pending_review` and waits for admin approval (see Admin below); a
field that was empty and is observed for the first time fills the current row in place (run result `enriched`, no new history
row). Observed prices are compared and stored at 6 decimals (a positive value that rounds to 0 counts as a parse failure; a
cache or long-context price may be exactly 0, as the Nova cache write is), and a parser error of any type only skips that
source's channels (`skipped:parse_failed`) without failing the run. A long-context input or output below its short-context price
is a source error (v2.32.0, the GPT-6.1 Sol offer lists long output 2.2 / 2 against output 11 / 10): the sync drops the four
long-context fields of that observation with a WARNING log line, not a run error, so a stored long value stays and a missing one
stays missing (`pricing_sync._plausible_long`). Long-context fields are kept only for OpenAI channels and the Claude families
priced by prompt length (`pricing_sources.CLAUDE_LONG_CONTEXT_FAMILIES`, Claude Haiku 5.5 since v2.33.0); `pricing_sync._long_context_gate`
drops them for every other channel on the offers, doc and Price List paths. The Anthropic doc parser reads Haiku 5.5's two rows,
"(for prompts up to 100,000 tokens)" as the standard price and "(for prompts over 100,000 tokens)" as the long-context price of
the same model (an over row without its up-to row is ignored, v2.33.0). Dormant 1P channels and labels matching
`HIDDEN_MODEL_PATTERNS` are excluded.

### GET /api/pricing
Current price table. The backend keeps a 60 s in-process cache per task (no `lang` in the key — the body carries both languages).

**Response (abridged):**
```json
{
  "currency": "USD",
  "unit": "per_1m_tokens",
  "generated_at": "2026-09-27T16:00:00Z",
  "last_sync": {"id": 14, "started_at": "2026-09-27T15:00:00Z", "finished_at": "2026-09-27T15:00:33Z", "status": "completed"},
  "pending_review": 0,
  "families": [
    {
      "family_key": "claude-opus-5-5", "family": "Claude Opus 5.5", "provider": "anthropic",
      "tiers": {
        "cp":          {"input": 4,   "output": 20, "cache_read": 0.2,  "cache_write": 5,   "cache_write_1h": 8,   "long": null, "model_ids": ["anthropic:claude-opus-5-5"], "source_ids": ["anthropic-pricing"], "footnotes": [1], "verification": "verified", "observed_at": "2026-09-27T15:00:00Z", "pending": null},
        "openai_list": null,
        "global":      {"input": 4,   "output": 20, "cache_read": 0.2,  "cache_write": 5,   "cache_write_1h": 8,   "long": null, "model_ids": ["global.anthropic.claude-opus-5-5"], "source_ids": ["offer:offer-7sp77cpl4rveu"], "footnotes": [2], "verification": "verified", "observed_at": "2026-09-27T15:00:00Z", "pending": null},
        "us":          {"input": 4.4, "output": 22, "cache_read": 0.22, "cache_write": 5.5, "cache_write_1h": 8.8, "long": null, "model_ids": ["us.anthropic.claude-opus-5-5"], "source_ids": ["offer:offer-7sp77cpl4rveu"], "footnotes": [2], "verification": "verified", "observed_at": "2026-09-27T15:00:00Z", "pending": null},
        "in_region": []
      },
      "notes": []
    },
    {
      "family_key": "gpt-6-astra", "family": "GPT 6 Astra", "provider": "openai",
      "tiers": {
        "cp": null,
        "openai_list": {"input": 10, "output": 50, "cache_read": 1,   "cache_write": 12.5,  "cache_write_1h": null, "long": {"input": 20, "output": 75,   "cache_read": 2,   "cache_write": 25},   "model_ids": ["openai-list:gpt-6-astra"], "source_ids": ["openai-pricing"], "footnotes": [3], "verification": "verified", "observed_at": "2026-09-27T15:00:00Z", "pending": null},
        "global":      {"input": 10, "output": 50, "cache_read": 1,   "cache_write": 12.5,  "cache_write_1h": null, "long": {"input": 20, "output": 75,   "cache_read": 2,   "cache_write": 25},   "model_ids": ["openai:global:global.openai.gpt-6-astra"], "source_ids": ["offer:offer-7epta7rbw5aws"], "footnotes": [4], "verification": "verified", "observed_at": "2026-09-27T15:00:00Z", "pending": null},
        "us":          {"input": 11, "output": 55, "cache_read": 1.1, "cache_write": 13.75, "cache_write_1h": null, "long": {"input": 22, "output": 82.5, "cache_read": 2.2, "cache_write": 27.5}, "model_ids": ["openai:us:us.openai.gpt-6-astra"], "source_ids": ["offer:offer-7epta7rbw5aws"], "footnotes": [4], "verification": "verified", "observed_at": "2026-09-27T15:00:00Z", "pending": null},
        "in_region": [
          {"regions": ["us-east-1"], "input": 11, "output": 55, "cache_read": 1.1, "cache_write": 13.75, "cache_write_1h": null, "long": {"input": 22, "output": 82.5, "cache_read": 2.2, "cache_write": 27.5}, "model_ids": ["openai:us-east-1:openai.gpt-6-astra"], "source_ids": ["offer:offer-7epta7rbw5aws"], "footnotes": [4], "verification": "verified", "observed_at": "2026-09-27T15:00:00Z", "pending": null}
        ]
      },
      "notes": []
    }
  ],
  "models": {
    "us.anthropic.claude-opus-5-5": {"input": 4.4, "output": 22, "verification": "verified"},
    "openai:global:global.openai.gpt-6-astra": {"input": 10, "output": 50, "verification": "verified"}
  },
  "references": [
    {"n": 1, "id": "anthropic-pricing", "kind": "anthropic_doc", "title_en": "Anthropic API pricing (Claude Platform on AWS uses standard pricing)", "title_ko": "Anthropic API 요금 (Claude Platform on AWS는 표준 요금)", "url": "https://platform.claude.com/docs/en/about-claude/pricing#model-pricing", "as_of": "2026-09-27"},
    {"n": 2, "id": "offer:offer-7sp77cpl4rveu", "kind": "agreement_offer", "title_en": "Amazon Bedrock agreement offer rate card, offer-7sp77cpl4rveu (Claude Opus 5.5)", "title_ko": "Amazon Bedrock 약정 오퍼 요금표, offer-7sp77cpl4rveu (Claude Opus 5.5)", "url": "https://docs.aws.amazon.com/bedrock/latest/APIReference/API_ListFoundationModelAgreementOffers.html", "as_of": "2026-09-27"},
    {"n": 3, "id": "openai-pricing", "kind": "openai_doc", "title_en": "OpenAI API pricing (Standard)", "title_ko": "OpenAI API 요금 (Standard)", "url": "https://developers.openai.com/api/docs/pricing", "as_of": "2026-09-27"},
    {"n": 4, "id": "offer:offer-7epta7rbw5aws", "kind": "agreement_offer", "title_en": "Amazon Bedrock agreement offer rate card, offer-7epta7rbw5aws (GPT 6 Astra)", "title_ko": "Amazon Bedrock 약정 오퍼 요금표, offer-7epta7rbw5aws (GPT 6 Astra)", "url": "https://docs.aws.amazon.com/bedrock/latest/APIReference/API_ListFoundationModelAgreementOffers.html", "as_of": "2026-09-27"}
  ],
  "disclaimer": {"en": "This price list is compiled automatically from public sources for reference only and is not an official AWS statement. Always confirm final prices on the official pricing pages.", "ko": "이 가격표는 공개 자료를 자동으로 수집해 정리한 참고용 정보이며, AWS의 공식 입장이 아닙니다. 최종 가격은 반드시 공식 사이트에서 확인하세요."}
}
```

- `families` come in display order: provider Anthropic Claude → OpenAI → Amazon (`pricing_sources.PROVIDER_ORDER`, v2.31.0;
  v2.30.0 put Amazon Nova second; the `amazon` provider holds Nova 2.0 Lite and, since v2.46.0, Ergo 1.0, and its table is titled
  Amazon instead of Amazon Nova, ADR-041), then the family order of `frontend/src/lib/sortModels.ts` `FAMILY_ORDER`, mirrored and pinned
  by `pricing_sources.FAMILY_ORDER`. Clients render that order and the footnote numbers as sent; they never re-sort or renumber.
- `tiers` always has five keys in this order: `cp`, `openai_list`, `global`, `us` (an object or `null`) and `in_region` (always an
  array whose elements add `regions` and group the regions whose nine price values, verification and pending values are all
  equal, sorted by region name). `cp` is set only for Claude families and `openai_list` only for OpenAI families (v2.31.0).
  Since v2.32.0 the first Claude `in_region` elements exist: Claude Opus 5 and Claude Sonnet 5 have `regions: ["ap-northeast-2"]`
  (the Seoul in-region channels `bedrock:ap-northeast-2:anthropic.claude-*`, priced from the offer's `APN2_*_standard` dimensions).
  Since v2.48.0 Claude Opus 5.5 has one too (`bedrock:ap-northeast-2:anthropic.claude-opus-5-5`, ADR-044): input 4.4, output 22, cache read 0.22,
  5-minute cache write 5.5 and 1-hour cache write 8.8 USD per 1M tokens, the prices of its `us` tier, read from the `*_standard` dimensions of offer
  `offer-7sp77cpl4rveu`, whose rate card has no region prefix since 2026-12-18. v2.48.0 was deployed on 2026-12-19; the example above, dated 2026-09-27,
  shows the family with an empty `in_region`.
  Claude Opus 5.6 and Claude Sonnet 5.6 (v2.49.0, ADR-045) have the `cp`, `global` and `us` tiers and an empty `in_region`. Input and output
  prices in USD per 1M tokens: Opus 5.6 `global` 4 and 20, `us` 4.4 and 22, `cp` 4 and 20; Sonnet 5.6 `global` 2 and 10, `us` 2.2 and 11, `cp` 2 and 10.
  These are the prices of the 5.5 models, read on 2026-12-21 from offers `offer-c24yh67zxp4hm` (Opus 5.6) and `offer-fzx3gfvft66rs` (Sonnet 5.6).
  v2.49.0 was deployed on 2026-12-22, and production returns the two families.
  Ergo 1.0 (provider `amazon`, `family_key` `ergo-1.0`, v2.46.0) has the `global` and `us` tiers, read from the AWS Price List:
  Global 1 / 3 with cache read 0.03 and 30-minute cache write 1.25, US 1.1 / 3.3 with cache read 0.033 and 30-minute cache
  write 1.375 (USD per 1M tokens). Its `cp` and `openai_list` are `null` and `in_region` is empty.
- Every cell (single tier or `in_region` element) has `input`, `output`, `cache_read`, `cache_write`, `cache_write_1h` and `long`.
  `cache_read` is the cache hit (cached input) price; `cache_write` is the Claude 5-minute cache write, the OpenAI "cache writes"
  price, the Nova cache write or the Ergo 30-minute cache write (v2.46.0); `cache_write_1h` is the Claude 1-hour cache write. Each is `null` when the source has no such
  price. `long` is `{input, output, cache_read, cache_write}` (the last two may be `null`) with the long-context prices, which
  apply to GPT requests above OpenAI's short-context limit and, since v2.33.0, to Claude Haiku 5.5
  prompts over 100K tokens (5x the standard price: Global and CP 0.5 / 2.5, US 0.55 / 2.75), when both long input and output are
  known, else `null` (always `null` for the other Claude families, Nova and Ergo). Cache and long-context prices are display-only.
- Prices are JSON numbers with at most 6 decimals and no trailing zeros (`4`, `4.4`, `0.11`, `0.0825`). A cache or long-context
  price can be `0` (the Nova cache write); input and output are always above 0.
- `verification` per cell: `verified` (observed by the latest finished run, whatever its status), `stale` (last observed
  earlier — `observed_at` tells when), `seed_only` (never observed by an official source yet). `pending` is the latest
  `pending_review` row of that `model_id` (`{id, input, output, cache_read, cache_write, cache_write_1h, long, observed_at}`) or
  `null`.
- `pending_review` counts every active channel (distinct `model_id`s) that has any `pending_review` row, whichever run left it;
  the admin list below shows every pending row. It is not the same number as `price_sync_runs.pending`, which counts only the
  channels that one run classified as pending (a new `pending_review` row or a re-observed held value, `no_baseline` included),
  so the run's number can be lower.
- `last_sync` is the latest finished run (any status) or `null` before the first run.
- `models` maps each active probe `model_id` to its current input and output price (used by Model Explorer and Comparison Lab).
  The display-only `openai_list` channels (`openai-list:<family_key>`) are not in it.
- `notes` holds price notes. The GPT-5.6 Sol promotional price note (`kind` `promo`, `min_until` 2026-11-30,
  `prior_price` for `openai_list`, `global` and `in_region`) cites the OpenAI pricing page, which has stated since 2026-11-17 that
  the promotional pricing is available until November 30, 2026. The sync reads only that page's price table, so the note text is
  dated ("As of 2026-11-25, the OpenAI pricing page states …"). The note dates from v2.31.0 (`min_until` 2026-11-21 then, the
  page said "at least through November 21, 2026", text dated 2026-09-27), left with its family in v2.43.0 and came back with it
  in v2.45.0 (ADR-040). Every note carries `source` (`openai_doc` or `manual_note`) and `source_id`, the reference
  its footnote points to (`openai-pricing` here, `note:<family_key>` for a manual note), numbered right after that family's
  cells when the source is official (a `manual_note` reference is numbered right after the cited sources). A promo note
  disappears once a sync observes its `prior_price` on one of those tiers. Since v2.33.0 `kind` is `promo` or `doc_conflict`:
  a `doc_conflict` note carries `expected` (per tier, the cache values the source's page text gives, e.g.
  `{"cp": {"cache_read": 0.1}}`) instead of `min_until` and `prior_price`, and disappears once a sync observes every expected
  value on one of those tiers. The first one is Claude Sonnet 5.5 on Claude Platform on AWS (`source` `anthropic_doc`, `source_id`
  `anthropic-pricing`): the Anthropic pricing page text and the 2026-10-07 announcement cut the cache read to $0.10, but the page's
  pricing table, which the sync reads, still shows $0.20, so the table value is shown with the note (user decision). The screen
  shows it as a "문서 불일치" / "Source mismatch" badge on that cell.
- `references[]` lists only what a cell footnote or a family note cites (v2.31.1). v2.31.0 also appended nine fixed official
  pages (Amazon Bedrock pricing and eight OpenAI model cards) that nothing cited; they are gone, so production went from 30
  references to 21 (18 agreement offers, 1 Price List usage type, the Anthropic doc and the OpenAI doc), to 23 in v2.32.0
  (20 agreement offers: Claude Sonnet 5.5 and GPT-6.1 Sol; the Seoul in-region channels reuse the Opus 5 and Sonnet 5 offers),
  to 24 in v2.33.0 (21 agreement offers: Claude Haiku 5.5 `offer-u3aih6zr7uw5u`; Sonnet 5.5 US reuses the Sonnet 5.5 offer), and to 25
  in v2.38.0 (22 agreement offers: GPT-6.1 Terra `offer-34pzbdgg26ley`), then to 20 in v2.39.0 (17 agreement offers: the Claude Opus 4.7,
  Opus 4.6, Sonnet 4.6, Haiku 4.5 and GPT 5.4 offers are no longer cited, ADR-034), to 21 in v2.41.0 (18 agreement offers: Claude
  Fable 5.2 `offer-agsprgw6z3dg6`, ADR-036), back to 20 in v2.42.0 (17 agreement offers: the Claude Fable 5 offer `offer-vk3fuman5qwzy` is no longer cited, ADR-037), and to 15 in v2.43.0 (12 agreement offers: the Claude Opus 4.8, GPT 5.5 and GPT 5.6 Sol, Terra, Luna offers are no longer cited, and with the GPT-5.6 Sol promotion note gone the OpenAI doc is cited by the five OpenAI official price cells only, ADR-038), and to 17 in v2.44.0 (14 agreement offers: GPT-6.2 Astra `offer-i5wczxyjg7weu` and GPT-6.2 Sol `offer-7vsvjk6xmsl7c`; the OpenAI doc is cited by seven OpenAI official price cells, ADR-039), and to 20 in v2.45.0 (17 agreement offers: GPT 5.6 Sol `offer-gnqokrqqvdbgw`, GPT 5.6 Terra `offer-3dvyrx3okd4lq` and GPT 5.6 Luna `offer-bklbyf2ewuawu` are cited again; the OpenAI doc is cited by ten OpenAI official price cells and the GPT-5.6 Sol promotion note, ADR-040), and to 22 in v2.46.0 (17 agreement offers and 3 Price List usage types: Ergo 1.0 adds `pricelist:APN2-amazon.ergo-1.0-mantle-input-tokens-global-standard` and `pricelist:USE1-amazon.ergo-1.0-mantle-input-tokens-standard`, ADR-041). The v2.47.0 catalog has 23 (18 agreement offers: GPT-6.3 Astra `offer-o2oyxix362ndg`, whose OpenAI official price cell is the eleventh to cite the OpenAI doc, ADR-043), and v2.48.0 keeps 23: the Seoul in-region cell of Claude Opus 5.5 cites `offer-7sp77cpl4rveu`, which its Global and US cells already cite (ADR-044). The v2.49.0 catalog has 25 (20 agreement offers: Claude Opus 5.6 `offer-c24yh67zxp4hm` and Claude Sonnet 5.6 `offer-fzx3gfvft66rs`, ADR-045); v2.49.0 was deployed on 2026-12-22 without the GPT-6.3 Astra env, so production lists 24 (checked that day): no active cell cites the GPT-6.3 Astra offer. Since v2.38.0 every OpenAI `in_region` tier has the
  single region `["us-east-1"]` (Mantle in-region consolidated, ADR-033). The reference numbers are
  exactly the numbers used in cell `footnotes` plus the note references, 1..N without gaps. Fields: `n` (1-based, in order of first
  citation, then the notes whose `source` is `manual_note`), `id` (`offer:<offerId>`, `pricelist:<usagetype>`,
  `anthropic-pricing`, `openai-pricing`, `note:<family_key>`), `kind` (`agreement_offer`, `price_list`, `anthropic_doc`,
  `openai_doc`, `manual_note`; `official_page` appears only as the fallback for a cited `source_id` of unknown format, which is
  listed with the id as its title and `url: null` so the footnote still resolves), bilingual titles (`openai-pricing` is "OpenAI
  API pricing (Standard)" / "OpenAI API 요금 (Standard)"; a `manual_note` title names the family, e.g. "<family> promotion
  (manual note, <basis>)"), `url`, `as_of` (UTC date of the latest observation of that source; before any sync observes it, the
  source's seed check date from `pricing_seed.SEED_SOURCE_DATES` (2026-09-30 for the v2.32.0 Claude Sonnet 5.5 and GPT-6.1 Sol
  offers, 2026-10-07 for the v2.33.0 Claude Haiku 5.5 offer, 2026-10-27 for the v2.38.0 GPT-6.1 Terra offer, 2026-11-09 for the v2.41.0 Claude Fable 5.2 offer, 2026-11-17 for the v2.44.0 GPT-6.2 Astra and GPT-6.2 Sol offers, 2026-11-25 for the three GPT 5.6 offers read again for v2.45.0, 2026-12-02 for the two v2.46.0 Ergo 1.0 Price List usage types, 2026-12-11 for the v2.47.0 GPT-6.3 Astra offer, 2026-12-18 for the Claude Opus 5.5 offer read again for v2.48.0, 2026-12-21 for the v2.49.0 Claude Opus 5.6 and Claude Sonnet 5.6 offers), else the default seed date 2026-09-27; `null` for `manual_note`, which also has `url: null`). The official pricing pages are links, not references: the screen's top
  box and the Markdown export header carry them.
- Active channels are the backend's `AVAILABLE_MODELS` plus Claude Platform on AWS model ids observed in `price_history` in the
  last 30 days (so the table stays full when CP discovery failed at startup), minus hidden labels, plus one display-only
  `openai-list:<family_key>` channel per active OpenAI family (8 in v2.31.0, 9 since v2.32.0 with `openai-list:gpt-6.1-sol`, 10 since
  v2.38.0 with `openai-list:gpt-6.1-terra`, 9 since v2.39.0 without `openai-list:gpt-5.4`, 5 since v2.43.0 without `openai-list:gpt-5.6-*` and `openai-list:gpt-5.5`, 7 since v2.44.0 with `openai-list:gpt-6.2-astra` and `openai-list:gpt-6.2-sol`, 10 since v2.45.0 with `openai-list:gpt-5.6-sol`, `openai-list:gpt-5.6-terra` and `openai-list:gpt-5.6-luna` again, 11 since v2.47.0 with `openai-list:gpt-6.3-astra`): 63 + 11 = 74 since v2.49.0 (57 + 11 = 68 in v2.48.0, 56 + 11 = 67 in v2.47.0, 53 + 10 = 63 in v2.46.0, 51 + 10 = 61 in v2.45.0, 45 + 7 = 52 in v2.44.0, 39 + 5 = 44 in v2.43.0, 49 + 9 = 58 in v2.42.0,
  52 + 9 = 61 in v2.41.0, 49 + 9 = 58 in v2.39.0, 61 + 10 = 71 in v2.38.0, 66 + 9 = 75 in v2.33.0, 62 + 9 = 71 in v2.32.0). `families` has 22 entries and `models` 63 since v2.49.0 (20 and 57 in v2.48.0, 20 and 56 in v2.47.0, 19 and 53 in v2.46.0; production, which runs v2.49.0 without the GPT 6.3 Astra env, returns 21 and 60 since 2026-12-22, 18 and 51 in v2.45.0, 15 and 45 in v2.44.0, 13 and 39 in v2.43.0, 18 and 49 in v2.42.0, 19 and 52 in v2.41.0, 18 and 49 in v2.39.0).
- **`changes` (v2.40.0, ADR-035)** — what changed in the table since the previous price sync. Every finished sync run stores what
  this endpoint showed at its end (`price_sync_runs.summary.snapshot`: per active channel the nine shown prices, the pending-review
  fields that differ from them, and the run's channel result). `changes` compares the latest `completed` or `partial` run that has a
  snapshot with the `completed`/`partial` run before it (`failed` runs are skipped):
  `{"available": true, "run_id": 141, "finished_at": "…Z", "previous_run_id": 140, "previous_finished_at": "…Z", "items": [...]}`.
  Each item is `{model_id, family_key, family, provider, tier, region, kind, field, before, after}`: `kind` `channel` (a channel only
  one run has — `before: null, after: "present"` new, the reverse removed; no field items for it), `price` (a shown value changed —
  sync, admin approval, or a first-time value with `before: null`), `pending` (a pending-review value started, `null` → value, or
  ended, value → `null`) or `check` (`"ok"` ↔ `"skipped:<reason>"`, the run's source check). Items are in table order (provider,
  family, tier `cp`, `openai_list`, `global`, `us`, `in_region`, kind, field). Before two runs with a snapshot exist (right after the
  v2.40.0 deploy): `{"available": false, "run_id": <latest snapshot run or null>}`. Cached with the rest of the body (60 s).

### GET /api/pricing/export?format=csv|md|json&lang=ko|en
Download the same table as a file: `Content-Disposition: attachment; filename="llm-monitor-unit-prices-YYYY-MM-DD.<csv|md|json>"`.
`lang` defaults to `ko`. `json` is the `/api/pricing` body without `changes` (v2.40.0: the exports keep their v2.39.0 content). `md` starts with the disclaimer as a quote, then the unit, generation
time and last official price sync lines (`Last official price sync: <finished_at> (<status>)`, KO `마지막 공식 단가 동기화`, with the
screen's status words "completed", "partial, some sources failed", "failed", "running", KO "완료", "일부 출처 실패", "실패",
"진행 중"; an unknown status as is), the pending review count when it is above 0, and one line that links the official pricing
pages without footnotes (v2.31.1, `pricing_sources.OFFICIAL_LINKS`, the same three links as the screen's top box, pinned by
pytest against `frontend/src/components/PricingPanel.tsx`): `- Official pricing pages: [Amazon Bedrock
pricing](https://aws.amazon.com/bedrock/pricing/), [Anthropic pricing](https://platform.claude.com/docs/en/about-claude/pricing),
[OpenAI pricing](https://developers.openai.com/api/docs/pricing)`, KO `- 공식 요금 페이지: [Amazon Bedrock 요금](…), [Anthropic
요금](…), [OpenAI 요금](…)`. Then one table per provider with that provider's own columns: Anthropic Claude
`model | Claude Platform on AWS | AWS Bedrock - Global CRIS | AWS Bedrock - US CRIS | AWS Bedrock - In Region` (the In Region column
carries the Seoul Opus 5 and Sonnet 5 cells since v2.32.0 and the Seoul Opus 5.5 cell since v2.48.0), OpenAI `model | OpenAI official price | AWS Bedrock - Global CRIS |
AWS Bedrock - US CRIS | AWS Bedrock - In Region` (KO "OpenAI 공식 가격"), Amazon (Amazon Nova until v2.45.x) `model | AWS Bedrock - Global CRIS |
AWS Bedrock - US CRIS | AWS Bedrock - In Region` (no blank column). A cell is the price pair, regions and badges with `[^n]`
footnotes (a pending value lists only what changes, as the screen badge does: the pair when input or output changes, then the
changed cache prices and the long-context line, e.g. `4 / 20 (Pending review cache read 0.3)`; when the first changed cache price is
not the cache read it names the cache: `(Pending review cache 1h write 17.6)`, `cache write 11, 1h write 17.6`,
KO `캐시 1시간 쓰기 17.6`), then `<br>` and the cache line (`cache read 0.2, write 5, 1h write 8`; KO `캐시 읽기 0.2, 쓰기 5, 1시간 쓰기 8`; only
the fields that are set) and, on GPT rows and Claude Haiku 5.5 rows (v2.33.0), `<br>` and the long-context line (`long context 20 / 75, cache read 2, write 25`; KO
`긴 컨텍스트 20 / 75, 캐시 읽기 2, 쓰기 25`); `in_region` elements are joined by `<br><br>`. Then come the notes (9 fixed notes,
then one item per family note ending with its footnote), the references as footnote definitions and the disclaimer again. The
third fixed note (v2.31.1) reads "GPT prices on AWS Bedrock - US CRIS and In Region are the same: AWS adds 10% to the OpenAI
official price on both, and Global CRIS equals the OpenAI official price." (KO "GPT의 AWS Bedrock - US CRIS와 In Region 단가는
같다. AWS가 두 채널 모두 OpenAI 공식 가격에 10%를 더하고, Global CRIS는 OpenAI 공식 가격과 같다."); v2.31.0's notes item that
cited the official pages ("Confirm final prices on the official pricing pages[^n]…") is gone. The fifth fixed note (v2.33.0) reads
"Long-context prices apply to GPT requests above OpenAI's short-context limit and to Claude Haiku 5.5
prompts over 100K tokens." (KO "긴 컨텍스트 요금은 GPT에서는 OpenAI가 정한 짧은 컨텍스트 한도를 넘는 요청에,
Claude Haiku 5.5에서는 100K 토큰을 넘는 프롬프트에 적용된다." — v2.43.0 dropped the example "(272K for GPT 5.5)", because OpenAI's pricing page states no short-context limit for the GPT 6.x rows), and the unit line says the third line is long context on GPT and
Claude Haiku 5.5 rows. `csv` is UTF-8 with a BOM, a first line that holds `# <disclaimer>` as one quoted
field (`"# <disclaimer>"`, so the commas in the text never split it into columns), the header
`provider,family,channel,regions,model_ids,input_usd_per_1m,output_usd_per_1m,cache_read_usd_per_1m,cache_write_usd_per_1m,cache_write_1h_usd_per_1m,long_input_usd_per_1m,long_output_usd_per_1m,long_cache_read_usd_per_1m,long_cache_write_usd_per_1m,verification,observed_at,footnotes,source_ids`,
one row per tier element in the order `cp`, `openai_list`, `global`, `us`, `in_region` (`channel` is that key; list columns are
space-separated; a price the source does not have is an empty field), a blank line, then
`reference_n,reference_id,kind,title,url,as_of` and the references. CSV and JSON carry no official pricing links; they follow
the payload.

---

## Parity Run (Public read, trigger = Auth Required) — v2.11.0

### GET /api/parity/catalog
Feature catalog (20 features with bilingual labels/descriptions — label_ko/desc_ko + label_en/desc_en, v2.16.2) + 6 API surfaces
(converse, invoke_model, messages, messages_mantle — Bedrock Mantle `/anthropic`
in `MANTLE_ANTHROPIC_REGION`, chat_completions, responses). The in-code fallback is still `ap-northeast-1` when the env
is absent, but CDK injects `us-east-1` explicitly for the backend and every scheduler task (2026-09-05 decision —
`ap-northeast-1` serves only Opus 4.8 on `/anthropic`), so the deployed `messages_mantle` surface and the Claude API
Features Mantle column both probe `us-east-1`.
Amazon Ergo 1.0 (v2.46.0, ADR-041) runs on three surfaces, `converse`, `chat_completions` and `responses`: 32 probed cells per
channel (10 + 11 + 11). The two OpenAI-compatible surfaces go to `bedrock-runtime.<region>.amazonaws.com/openai/v1` in the
region that calls the profile (ap-northeast-2 for Global, us-east-1 for US) with the `OPENAI_API_KEY` bearer.

### GET /api/parity/latest
Latest completed run: `run` (id, started/finished, totals, running flag) + slim `results`
(model_id, model_name, surface, feature, status, latency_ms) + `previous_run_id` and
`changes` (cells whose status differs from the previous completed run; new cells have
`before: null`) — v2.12.0. `Cache-Control: s-maxage=60`. Since v2.39.0 the cells of the latest run whose label matches
`HIDDEN_MODEL_PATTERNS` are left out of `results` and `changes` (a family left out of monitoring disappears before the next
12-hour run); cells only in the previous run were never reported as changes.

### GET /api/parity/evidence?run_id=&model_id=&surface=&feature=
Full evidence for one matrix cell: evidence JSON (response snippet, tool call, usage, reason),
latency, error_message. 404 if the cell does not exist.

### POST /api/parity/trigger (Auth Required)
Start a manual parity run in a backend background thread (약 5-10분 — the duration the router itself reports in
`routers/parity.py`; the old "~3 min" was stale). Rejects if already running.
The 12-hour scheduled run uses a separate Fargate task instead (`python -m parity_runner --once`).

---

## Claude API Features (Public read, trigger = Auth Required) — v2.23.0, `changes[].kind` + failed-cell evidence v2.24.0

### GET /api/features/catalog
Feature catalog: `groups` (7 feature groups with `label_ko`/`label_en`), `surfaces` (5 — `cp`, `mantle`, `bedrock_messages`,
`bedrock_invoke`, `bedrock_converse`; each `{id, label, short, group, region}`, the Mantle region is `MANTLE_ANTHROPIC_REGION`),
`models` (9 representative models `fable-5-2`, `fable-5-1`, `opus-5-6`, `opus-5-5`, `opus-5`, `sonnet-5-6`, `sonnet-5-5`, `sonnet-5`, `haiku-5-5` — Opus 5.5 since
v2.28.0, Sonnet 5.5 since v2.32.0, Haiku 5.5 since v2.33.0, Fable 5.2 since v2.41.0, `fable-5` removed in v2.42.0, Opus 5.6 and Sonnet 5.6 since v2.49.0, ADR-045; this order is also the UI order of model chips and per-cell model lists — with per-surface native ids;
`mantle: null` plus `mantle_reason` (KO) and, since v2.32.0, `mantle_reason_en` (EN, shown as is by the frontend) when Mantle does
not serve the model: Fable 5.1 is US GovCloud only, and Mantle us-east-1 returns 404 for `anthropic.claude-sonnet-5-5`, since v2.33.0 `anthropic.claude-haiku-5-5`, since v2.41.0 `anthropic.claude-fable-5-2` and since v2.49.0 `anthropic.claude-opus-5-6` and `anthropic.claude-sonnet-5-6`, both measured on 2026-12-21) and `features` (39 rows = 33 documented "Build with Claude" features + 4 core
Messages checks + Models API + the strict_tool_use split; each with `label_ko/label_en`, `desc_ko/desc_en`, `doc_url`, per-surface
`documented` ∈ ga|beta|no|unknown, `verification` ∈ evidence|acceptance|negative|capability, `notes`). Since v2.24.0 the UI takes every
feature label and surface short name from this payload (`labelMaps`) — it is the single source for banners, modal titles and the drawer.

### GET /api/features/latest
Latest completed run: `run` (id, started_at, finished_at, `totals` — the 6 status counts plus `drift`; since v2.28.0 the status
counts sum to 1,755 cells = 1,308 probed + 447 pre-decided since v2.49.0 (1,365 = 1,042 + 323 in v2.42.0 to v2.48.x, 1,560 = 1,212 + 348 in v2.41.0, 1,365 = 1,079 + 286 in v2.33.0 to v2.40.0, 1,170 = 946 + 224 in v2.32.0 to v2.32.2, 975 = 813 + 162 in
v2.28.0 to v2.31.2), catalog_version `2026-12-21` since v2.49.0 (`2026-11-10` in v2.42.0 to v2.48.x, `2026-11-09` in v2.41.0, `2026-10-20` in v2.34.0 to v2.40.0), running flag),
`previous_run_id`, `changes`, `drift`, `results`. `results[]` = one row per (feature, surface, model_key): `model_label`, `model_id`,
`status` ∈ supported|unsupported|broken|inconclusive|skipped|not_applicable, `documented`, `verdict` ∈ match|drift|undocumented|none,
`latency_ms` (null for runner pre-decided rows and for probes that failed before a measurement). `drift[]` = the results whose verdict is
`drift`. `changes[]` = cells whose status differs from the previous completed run:
`{feature, surface, model_key, model_label, before, after, kind}` — `before: null` for cells absent in the previous run;
**`kind` (v2.24.0)** is `"catalog"` when the cell did not exist before or when either side is a runner pre-decided row
(`latency_ms IS NULL AND error_message IS NULL` — a catalog rule such as `_NOT_APPLICABLE_BY_DOC`), else `"measured"`. A row with a NULL
`latency_ms` but an `error_message` is a failed probe (transport-init or executor failure), not a pre-decided row, so it counts as
`"measured"`. The first run after a representative-model addition (v2.28.0: `opus-5-5`, v2.32.0: `sonnet-5-5`, v2.33.0: `haiku-5-5`, v2.41.0: `fable-5-2`, v2.49.0: `opus-5-6` and `sonnet-5-6`) therefore lists every new cell
(195 each) as a `catalog` change. `Cache-Control: s-maxage=60`.
**Generic Converse rejection (v2.49.0, ADR-045)**: Bedrock Converse answers every model-side validation failure of Opus 5.6 and Sonnet 5.6 with
`The model returned the following errors: The provided request is not valid`, which does not name the parameter. The `effort` and
`extended_thinking` cells of these two models on `bedrock_converse` (4 cells) are therefore `inconclusive` on every run, as a run of 2026-12-21 showed.
**Retired models (v2.42.0)**: `results`, `drift` and `changes` leave out the cells of a model that is no longer in the catalog (`catalog.MODEL_KEYS`),
so a run from before a representative model left (Fable 5, ADR-037) shows only the current models; when any cell was left out, `run.totals` is
recounted from the returned cells (the 6 status counts plus `drift`), otherwise the stored totals are returned unchanged. A model removal
lists no `changes`: the diff only walks the cells of the latest run.
With no completed run: `{"run": null, "previous_run_id": null, "changes": [], "drift": [], "results": [], "running": false}`.

### GET /api/features/evidence?run_id=&feature=&surface=&model_key=
Full evidence for one cell: the result row fields plus `evidence` JSON, `error_message`, and the catalog `doc_url`, `verification`,
`notes`. `evidence.request` is the request snapshot: `model`, the Anthropic/Converse body (strings over 200 chars trimmed, bytes as
`<N bytes>`), `anthropic_beta`, and the v2.24.0 meta keys `api` (e.g. `count_tokens`, `messages (stream)`, `GET /v1/models/{id}`,
`POST /v1/files → GET → DELETE`, or the boto operation `InvokeModel`/`Converse`/`CountTokens` on failed cells) and `note` for multi-call
probes (`same request twice; cache judged on 2nd call usage`, `2 calls: effort=low, then effort=ultra as negative control`, …).
Since v2.24.0 failed cells also carry the last body the transport actually sent (thread-local recorder; previously only `{"model"}`),
`error_message` keeps the boto operation name (`ValidationException (CountTokens): …`) and names the route for empty error bodies
(`HTTP 404: (empty body) GET /v1/files`), and the thinking probes store `usage`. 404 if the cell does not exist.

### POST /api/features/trigger (Auth Required)
Start a manual Claude API Features run in a backend background thread (약 13분 — the duration the router reports in `routers/features.py`, scaled from 약 11분 for the 6 models of
v2.32.0 by the cell count for the 7 models of v2.33.0; it was 약 9분 with 5 models and 약 7분 with 4 models; v2.49.0 runs 9 models and keeps the 약 13분 message). Rejects if already running. The daily scheduled run uses a separate Fargate task instead
(`python -m features_runner --once`).

---

## Model Explorer verification (Public read, trigger = Auth Required) — v2.40.0, ADR-035

### GET /api/explorer/latest
Every visible model's code examples with the latest daily verification result. The examples come from
`backend/model_explorer/examples.py` at request time — the same function the ExplorerVerify run executes, so the page shows the code
that was run (moved byte for byte from the v2.39.0 frontend `codeExamples`). No `lang` parameter: descriptions and code carry `ko` and
`en`. `Cache-Control: public, max-age=0, s-maxage=60`.

```json
{
  "run": {"id": 12, "started_at": "2026-11-05T18:00:01Z", "finished_at": "2026-11-05T18:01:48Z",
          "totals": {"passed": 89, "failed": 1, "skipped": 1}},
  "running": false,
  "previous_run_id": 11,
  "changes": [{"model_id": "global.anthropic.claude-opus-5", "model_name": "Bedrock Claude Opus 5 (Global)",
               "api_id": "invoke_model", "api": "InvokeModel API", "before": "passed", "after": "failed", "kind": "measured"}],
  "models": {
    "global.anthropic.claude-opus-5": {"examples": [
      {"api_id": "converse", "api": "Converse API", "label": "Python (boto3)", "language": "python",
       "description": {"ko": "…", "en": "…"}, "code": {"ko": "…", "en": "…"}, "code_sha": "<sha256 of the EN code>",
       "result": {"status": "passed", "latency_ms": 1180.2, "attempts": 1, "error_message": null,
                  "output_excerpt": "Hello! …", "run_id": 12, "verified_at": "2026-11-05T18:01:48Z", "stale_code": false}}
    ]}
  }
}
```

- `models` = `prober.AVAILABLE_MODELS` without the hidden labels (`visibility`), in catalog order; `api_id` ∈ `converse`,
  `invoke_model`, `messages`, `responses` (Bedrock Claude 3, Nova 1, Ergo 1.0 3 (`converse`, `invoke_model` and `responses`, v2.46.0), Claude Platform on AWS 1, OpenAI 1 — 109 for the 63 active channels in v2.49.0, 95 for 57 in v2.48.0, 92 for 56 in v2.47.0, 89 for 53 in v2.46.0; production, which runs v2.49.0 without the GPT 6.3 Astra env, returns 106 for 60 since 2026-12-22, 83 for 51 in v2.45.0, 77 for 45 in v2.44.0, 71 for 39 in v2.43.0, 85 for 49 in v2.42.0, 92 for 52 in v2.41.0, 85 for 49 in v2.40.0).
- `result` is the same `(model_id, api_id)` cell of the latest **completed** run, `null` before it was verified. `status` ∈ `passed`
  (exit 0 with output), `failed` (no output — "출력 없음", an exception — the first line of `error_message` is the exception line and
  the rest the stderr tail, or "시간 초과 90초"), `skipped` (the reason: "자격 증명 미주입: <env>", "알 수 없는 플레이스홀더",
  "런 시간 상한"). `attempts` 2 = failed once and ran again; the second result decides. `stale_code` = the example changed after this
  result was measured. `output_excerpt` is the first 300 characters of stdout; secret values and the account id of any AWS ARN are masked (`***`) before storage.
- `run` = the latest completed run (null before the first). `running` = a `running` row started less than 30 minutes ago (the scheduled
  run is a separate Fargate task, so the backend reads the DB) or this process's manual run.
- `changes[]` = cells of the latest run that differ from the previous completed run: `kind` `catalog` (the cell was not in the previous
  run), `example` (the code changed — `code_sha` differs — whatever the status), `measured` (same code, different status). Cells only
  the previous run had are ignored; hidden models are left out of `models` and `changes`. Sorted by `(model_id, api_id)`.

### POST /api/explorer/trigger (Auth Required)
Start a manual run in a backend daemon thread: `{"triggered": true, "message": "모델 탐색 검증 런을 시작했습니다 (약 2분 소요)"}`, or
`{"triggered": false, "message": "이미 실행 중입니다"}` while this process runs one or the DB has a `running` row younger than 30 minutes.
The daily run is the ExplorerVerify Fargate task (`python -m explorer_runner --once`, `cron(0 18 * * ? *)` UTC).
The manual run executes two examples at a time (it runs inside the 1 GiB backend task; the scheduled task runs four).

---

## GPT on AWS bench (Public) — v2.18.0, 26 channels since v2.47.0

The GPT 6.3 Astra env of v2.47.0 is not deployed: the three channels returned HTTP 429 on 2026-12-11 and again on 2026-12-18 with an applied quota of 0 TPM, so
production measures the 23 channels of v2.45.0 (`cris=15 mantle-us-east-1=8`, 230 rows per cycle) until the quota exists (ADR-043).

Data source for `/gpt-on-aws`. The GptBench task (`python -m gptbench_runner --once`, every 15 min) measures 26 channels —
Mantle in-region us-east-1 9 + CRIS 17: GPT 6 Astra
(Global, US, us-east-1), GPT 6 Sol and GPT 6 Luna (Global, US, us-east-1), GPT 6.1 Sol (Global, US, us-east-1, v2.32.0), GPT 6.1
Terra (Global, US, us-east-1, v2.38.0), GPT 6.2 Astra and GPT 6.2 Sol (Global, US, us-east-1, v2.44.0, ADR-039), GPT 5.6 Terra (Global and us-east-1, no US CRIS channel — back in v2.45.0, ADR-040; GPT 5.6 Sol and Luna are not bench targets) and GPT 6.3 Astra (Global, US, us-east-1, v2.47.0, ADR-043) — with a fixed ~55.8k-token cached prompt, 1 unstored warm-up + 10 stored sequential calls per
channel. The cycle runs one lane per host at the same time: `cris` (the 17 Global and US CRIS channels on the Bedrock Runtime
OpenAI-compatible hosts, kept as one lane) and one `mantle-<region>` lane per Mantle region (`bedrock-mantle.<region>`), today
only `mantle-us-east-1` (9 since v2.47.0; 8 in v2.45.0 to v2.46.x; 7 in v2.44.0; 5 in v2.43.0; 7 in v2.39.0 to v2.42.x; 8 in v2.38.0, when GPT 5.4 was its first channel). The lane name comes from the channel region, so a new (or restored) Mantle region gets its own lane.
Inside a lane the channels stay sequential in `_BENCH_SPECS` order, so calls to one host never overlap. The task logs
`GPT bench lanes: cris=17 mantle-us-east-1=9` at start (v2.47.0; `cris=15 mantle-us-east-1=8` in v2.45.0 to v2.46.x, `cris=14 mantle-us-east-1=7` in v2.44.0, `cris=10 mantle-us-east-1=5` in v2.43.0, `cris=11 mantle-us-east-1=7` in v2.39.0 to v2.42.x) and `GPT bench lane done: <lane> channels=N elapsed=Ns` per lane; the main
thread saves and commits each finished channel. v2.38.0 (2026-10-27, user decision) moved every Mantle in-region channel to
us-east-1 — v2.32.1 to v2.37.x measured 21 channels in four lanes (`cris` 9, `mantle-us-east-1` 6, `mantle-us-east-2` 3,
`mantle-us-west-2` 3, GPT 6 Astra in us-west-2); in the last 24 hours before the change `cris` took p90 244 s and
`mantle-us-east-1` p90 138 s. v2.32.0 ran two lanes, `cris` 9 and `mantle` 12; v2.32.1 split `mantle` per region after GPT 5.4
(us-east-2) slowed on 2026-09-30 and pushed the single Mantle lane past the deadline (783 s, 802 s), which cut the us-east-1 tail
channels (user decision). v2.39.0 (same day, user decision, ADR-034) dropped GPT 5.4: 180 rows per cycle instead of 190. v2.43.0 (2026-11-10, user decision, ADR-038) dropped GPT 5.5 and GPT 5.6 Terra: 150 rows per cycle. v2.44.0 (2026-11-17, user request, ADR-039) appended GPT 6.2 Astra and GPT 6.2 Sol: 210 rows per cycle. v2.45.0 (2026-11-25, user request, ADR-040) appended GPT 5.6 Terra again, at the end of the list instead of its old front seat: 230 rows per cycle. v2.47.0 (2026-12-11, user request, ADR-043) appended GPT 6.3 Astra's three channels: 260 rows per cycle. Each call has a wall-clock cap
(`GPT_BENCH_CALL_TIMEOUT`, default 90 s — an expired call is stored as an error row `WallClockTimeout: …`), the client never retries
(`max_retries=0`), and a lane skips its own remaining channels after `GPT_BENCH_DEADLINE` (780 s, one deadline shared by all lanes; GPT 6.3 Astra is
last in both lanes since v2.47.0, right after GPT 5.6 Terra — GPT 5.6 Terra in v2.45.0 to v2.46.x, right after GPT 6.2 Sol, GPT 6.2 Sol in v2.44.0, GPT 6.1 Terra in v2.38.0 to v2.43.x, GPT 6.1 Sol before). A lane still running after deadline + call cap + 15 s (885 s) is no longer waited for: every event already queued is
stored, the runs its in-flight channel already finished are stored and that channel is reported as `label (run N+)`, and the
channels it never started are reported as `label` (a lane that raises is handled the same way). The 15 s grace is a best-effort
bound, because the watchdog cannot cut the pre-stream phase (connect, request write, response headers).

### GET /api/gptbench/latest
Latest **complete** cycle: `cycle_ts` + `channels[]` scorecards (`model_id`, `model_name`, `family`, `region`, `runs`, `success`,
`median_ttfb_ms`, `median_ttft_ms`, `median_gap_ms`, `p95_ttft_ms`, `cache_hit_rate`, `median_reasoning_tokens`, `last_error`).
A cycle counts as complete only 14 minutes after it started (deadline 13 min + margin); while the newest cycle is still running the
previous one is returned, so the payload lags the newest cycle by about 15–30 minutes. Sorted by family (GPT 6.3 Astra (v2.47.0, `fam_rank` 0), GPT 6.2 Astra, GPT 6.2 Sol (v2.44.0), GPT 6.1 Sol, GPT 6.1 Terra (v2.38.0), GPT 6 Astra, Sol, Luna, then GPT 5.6 Terra (back in v2.45.0, `fam_rank` 8 since v2.47.0, 7 before);
unknown families last; GPT 5.6 Terra and 5.5 left in v2.43.0 and GPT 5.5 stays out) then region. Rows whose label matches `HIDDEN_MODEL_PATTERNS` are left out here and in
`/trend` (v2.39.0 — the stored GPT 5.4 cycles no longer show, nor GPT 5.5 since v2.43.0; the GPT 5.6 Terra cycles stored up to v2.42.x were hidden in v2.43.0 to v2.44.x and show again since v2.45.0).

### GET /api/gptbench/trend?hours=24
Per-cycle median TTFB/TTFT/GAP and error count per channel (`series[].points[]`), `hours` 1–168 (default 24; 169+ → 422), complete cycles only.
The cap matches the UI's largest range (7 d) and is lowered from 720 in v2.28.0, when a 720 h request at 18 channels loaded every row as an
ORM object (~1 GB RSS, OOM risk on the 1 GiB backend task). Since v2.50.0 PostgreSQL computes the medians (`percentile_cont`) and the backend
reads one row per cycle and channel, with the same response.

---

## Admin (Admin Only — `username == "admin"`)

### GET /api/admin/users · DELETE /api/admin/users/{username} · POST /api/admin/users/{username}/approve
User management, used by the `/admin` page (v2.50.0). Each row of the list has `id`, `username`, `approved` (0 or 1) and
`created_at` (ISO 8601, UTC, or null; added in v2.50.0).

### POST /api/admin/reset-monitoring-data
Purge stored probe data.

### GET /api/admin/pricing/pending — v2.30.0 (extra fields v2.31.0)
Unit prices waiting for review (`status = 'pending_review'`): for each row the current effective price, the new price, the change
ratios, the source and the reason — `changed` (a change above 50% on any price field) or `no_baseline` (a `model_id` with no
seed or verified price; approving it applies the price to all history, `effective_from` 1970-01-01). Response
`{"pending": [{id, model_id, family_key, channel, reason, current: {input, output, …} | null, new: {input, output, …}, change:
{input, output, …} | null, source_id, effective_from, observed_at}]}`, ordered by `id`, pending rows of every `model_id`. Since
v2.31.0 `current` and `new` also carry the optional `cache_read`, `cache_write`, `cache_write_1h`, `long_input`, `long_output`,
`long_cache_read` and `long_cache_write` (`null` when not set), and `change` has a ratio for every field set on both sides
(`input` and `output` are always there when a current price exists; an extra field whose current value is 0 has ratio `0` when
the new value is also 0, else `null`). `channel` can be `openai_list` (`model_id`
`openai-list:<family_key>`).

### POST /api/admin/pricing/pending/{row_id}/approve — v2.30.0
Sets the row to `verified` and keeps its `effective_from` (the start of the run that observed it, or 1970-01-01 for
`no_baseline`), so costs from that time use the new price. When a verified price of the same `model_id` already comes later in
the price lookup order `(effective_from, id)` (a later start, or the same start with a higher `id`), the response lists it in
`warnings`; that later price keeps winning from its own start.

### POST /api/admin/pricing/pending/{row_id}/reject — v2.30.0
Sets the row to `rejected`; the same value is not raised again until the official value changes.

Approve and reject both clear the `/api/pricing` cache of the backend task that served the request; other backend tasks can serve the previous
table for up to 60 s. A table that was being built while the cache was cleared is returned once but not cached (generation
counter). Both return `{ok, id, status, effective_from, warnings}`. `401` without a token, `403` for a non-admin user, `404` for
an unknown `row_id` (`detail` "단가 행 <id>을(를) 찾을 수 없습니다"), `409` when the row is not `pending_review` (`detail`
"단가 행 <id>는 검토 대기 상태가 아닙니다 (현재: <status>)").

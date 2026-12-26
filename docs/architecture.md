# Bedrock LLM Monitor v2 Architecture

<a href="#english"><img src="https://img.shields.io/badge/lang-English-blue.svg" alt="English"></a>
<a href="#korean"><img src="https://img.shields.io/badge/lang-한국어-red.svg" alt="Korean"></a>

---

<a id="english"></a>

# English

## System Overview

Bedrock LLM Monitor v2 measures a 63-channel active catalog (the v2.49.0 code with the GPT 6.3 Astra env; production runs v2.49.0 with 60 channels since 2026-12-22, without that env, see the production status below) across Amazon Bedrock (Global and US cross-region profiles plus Seoul in-region on-demand Claude Opus 5 and Sonnet 5, v2.32.0, and Claude Opus 5.5, v2.48.0, ADR-044; Claude Haiku 5.5 and Sonnet 5.5 US, v2.33.0; Claude Fable 5.2, v2.41.0, ADR-036; Claude Opus 5.6 and Claude Sonnet 5.6 on the Global and US profiles, v2.49.0, ADR-045; Amazon Ergo 1.0 on the Global and US profiles, v2.46.0, ADR-041), Claude Platform on AWS (Anthropic CP; Claude Opus 5.6 and Claude Sonnet 5.6 joined in v2.49.0, ADR-045), and OpenAI GPT on Bedrock (Mantle in-region in us-east-1 — one Mantle region for every model since v2.38.0, ADR-033 — plus Global and US cross-region profiles; Claude Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5 and GPT 5.4 left monitoring in v2.39.0, ADR-034, Claude Fable 5 in v2.42.0, ADR-037, and Claude Opus 4.8, GPT 5.5 and GPT 5.6 Sol, Terra and Luna in v2.43.0, ADR-038; OpenAI GPT 6.2 Astra and GPT 6.2 Sol joined in v2.44.0, ADR-039, GPT 5.6 Sol, Terra and Luna came back in v2.45.0 on Global CRIS and Mantle us-east-1, ADR-040, and OpenAI GPT 6.3 Astra joined in v2.47.0 on Global CRIS, US CRIS and Mantle us-east-1, ADR-043). Amazon Nova 2.0 Lite and Amazon Ergo 1.0 form the Amazon group since v2.46.0: the `/pricing` table is titled Amazon and the cost channel is `Bedrock Amazon` (ADR-041). A scheduled AutoProber task probes every channel every 5 minutes, including the 9 Claude Platform on AWS channels (7 in production; v2.29.1 reverted the v2.29.0 10-minute CP cadence; `ANTHROPIC_CP_PROBE_INTERVAL_S=600` brings it back as an operational lever). Amazon Ergo 1.0 always reasons before it answers, so its probes send an output limit of at least 4096 tokens and its TPS is output tokens divided by total response time (ADR-041). Six more scheduled tasks produce AI insights, a 12-hourly model × API surface × feature parity sweep, a 15-minute GPT TTFB/TTFT bench, a daily Claude API Features evidence sweep, a 12-hourly sync of official unit prices (v2.30.0), and a daily run of the Model Explorer code examples (v2.40.0). A chatbot answers natural-language questions over the stored time series.

**Production status (2026-12-26).** Production runs v2.50.0 (image `v254b680`, deployed on 2026-12-26, ADR-046, deployment record `docs/reviews/2026-12-26-v250-deployment.md`) with 60 channels. v2.47.0 (GPT 6.3 Astra on three channels) is in the production image, but its model id env (`BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID`) is not deployed, so the three channels are not registered. All three channels returned HTTP 429 on 2026-12-11: this account's applied Service Quotas for GPT-6.3 Astra are 0 TPM (`L-490FC1B8` cross-region in us-east-1 for the US channel, `L-1A0A5807` global cross-region in ap-northeast-2 for the Global channel, which is called from Seoul, AWS default 2,000,000 each, both adjustable), and the Mantle us-east-1 channel returned 429 as well, for a cause not found yet. A recheck on 2026-12-18 returned 429 on all three channels again (GPT 6.2 Astra answered 200 on the same three paths); both applied quotas were still 0 and no increase had been requested. The user put GPT 6.3 Astra on hold that day. A third check on 2026-12-21 (21:42 UTC) returned 429 on all three channels again, with both applied quotas still 0 and no increase request. Production stays without these three channels until the quota exists, and no latency, bench request shape or `reasoning_tokens` value has been measured for the model.

v2.48.0 adds the Seoul in-region channel of Claude Opus 5.5 (`bedrock:ap-northeast-2:anthropic.claude-opus-5-5`, ADR-044). AWS announced in-region support for the model in Seoul on 2026-12-18. The same day the Seoul model list showed it as on-demand, and one streaming call returned its first token after 467 ms. This version was deployed on 2026-12-19 (image `v64a9bee`) with a digest-pinned CDK deployment of AppServices and Scheduler from the `cdk/` of v2.46.1, which has no GPT 6.3 Astra env; the template change was the image of nine task definitions. Right after the deployment `/api/models` returned 54 channels (Bedrock 20, Claude Platform on AWS 7, OpenAI 27) with the new key.

v2.49.0 adds Claude Opus 5.6 and Claude Sonnet 5.6 on six channels (ADR-045): the Bedrock Global cross-region profiles `global.anthropic.claude-opus-5-6` and `global.anthropic.claude-sonnet-5-6` called from ap-northeast-2, the Bedrock US cross-region profiles `us.anthropic.claude-opus-5-6` and `us.anthropic.claude-sonnet-5-6` called from us-east-1, and the Claude Platform on AWS channels `anthropic:claude-opus-5-6` and `anthropic:claude-sonnet-5-6`. AWS announced both models on Amazon Bedrock and Claude Platform on AWS on 2026-12-21. The same day the four Bedrock profiles answered a streaming Converse call with 200 (first token after 0.91 to 1.27 s) and both Claude Platform on AWS model ids answered 200. Neither model has a Seoul in-region channel: the model lists of ap-northeast-2 and us-east-1 show both with the inference-profile type only. This version was deployed on 2026-12-22 (image `v882cb10`), and production has 60 channels. It needs no new env, IAM statement, CDK change or DB schema change, so an image deployment registers the six channels. Without the GPT 6.3 Astra env production then has 60 channels (Bedrock 24, Claude Platform on AWS 9, OpenAI 27).

The counts in this document are those of the v2.49.0 code, with the production number next to them where the two differ (ADR-043, ADR-044, ADR-045, [`docs/runbooks/deploy.md`](./runbooks/deploy.md) §5-20, §5-21, §5-23, deployment record `docs/reviews/2026-12-22-v249-deployment.md`).

Traffic enters through CloudFront at `llm-monitor.whchoi.net` (the default `d36s7ml54xwemr.cloudfront.net` name also works), reaches an internal ALB through a VPC Origin, and is routed to two ECS Fargate services: `frontend` (Next.js standalone) and `backend` (FastAPI). All data lands in a single RDS PostgreSQL instance. Viewers connect over HTTPS. The VPC Origin currently reaches the ALB over HTTP port 80 inside the VPC, a temporary setting in `edge-stack.ts` until the origin switches to `HTTPS_ONLY`; the ALB is internal, sits in private subnets, and its security group admits only the VPC CIDR.

Dashboard model cards grade TTFT, total latency, and TPS values against per-workload-category thresholds (normal blue, warning amber, critical rose). The grading is a pure frontend function in `frontend/src/lib/metricGrade.ts` with no backend involvement (v2.28.0, ADR-029).

Unit prices have one source, the backend `price_history` table (v2.30.0, ADR-030). The PricingSync task reads the Standard input and output price of every active channel, plus the prompt-caching prices and the long-context prices of GPT (v2.31.0) and Claude Haiku 5.5 (prompts over 100K tokens, v2.33.0), from four official sources every 12 hours: the Bedrock agreement-offer rate cards (Bedrock Claude and OpenAI), the AWS Price List API (Nova 2.0 Lite and, since v2.46.0, Ergo 1.0), Anthropic's `pricing.md` (Claude Platform on AWS) and OpenAI's `pricing.md` (the OpenAI official price column, stored as display-only channels `openai-list:<family_key>` — 10 since v2.45.0, 7 in v2.44.0, 5 in v2.43.0, 9 before — v2.31.0). A change above 50% on any price field waits for admin approval, and a field seen for the first time fills the current row in place (`enriched`). `/api/cost/*` and `/api/efficiency/score` price each probe row at the input and output price in effect at its timestamp (cache and long-context prices are display-only), and the `/pricing` page, its CSV, Markdown and JSON downloads, Model Explorer and Comparison Lab read `/api/pricing`.

## Full Architecture

![Production architecture with AWS icons: CloudFront, VPC Origin, internal ALB, two ECS Fargate services, seven scheduled Fargate tasks, RDS PostgreSQL and the model endpoints in Seoul, us-east-1 and us-east-2](images/architecture/architecture-en.png)

The drawing above shows the deployed resources by region and subnet (generated by `scripts/readme-art/build.sh`, v2.44.1). The flowchart below shows the same system by layer.

```mermaid
flowchart TB
  user([Browser or iOS PWA])

  subgraph edgeLayer[Edge Layer]
    cf[CloudFront]
    vpco[VPC Origin]
  end

  subgraph presentation[Presentation Layer]
    alb["Internal ALB: HTTP 80, HTTPS 443"]
    fe["frontend service: Next.js 16, port 3000"]
  end

  subgraph apilayer[API Layer]
    be["backend service: FastAPI, 18 routers, port 8000"]
  end

  subgraph ingestion[Scheduled Ingestion Layer]
    sched[EventBridge Scheduler]
    ap["AutoProber task: 5 min"]
    ins["Insights task: 5 min"]
    par["ParityRun task: 12 h"]
    gpt["GptBench task: 15 min"]
    feat["FeaturesVerify task: daily 17:30 UTC"]
    prc["PricingSync task: 12 h"]
    exp["ExplorerVerify task: daily 18:00 UTC"]
  end

  subgraph storage[Storage Layer]
    rds[(RDS PostgreSQL 16)]
    mem[(AgentCore Memory)]
    sec[(Secrets Manager + SSM)]
  end

  subgraph providers[Model Provider Layer]
    br["Bedrock Runtime: Claude, Nova, Ergo, OpenAI CRIS, Seoul in-region"]
    mantle["Bedrock Mantle: OpenAI in-region, /anthropic"]
    cp[Claude Platform on AWS]
    opt["Bedrock Agent Runtime: OptimizePrompt"]
    ses["Amazon SES us-east-1"]
  end

  subgraph pricesrc[Official Price Sources]
    offers["Bedrock agreement offers, us-east-1"]
    plist["AWS Price List API, us-east-1"]
    adoc["Anthropic pricing.md, platform.claude.com"]
    odoc["OpenAI pricing.md, developers.openai.com"]
  end

  subgraph obs[Observability Layer]
    cw["CloudWatch Logs, Alarms, Dashboard"]
    sns[SNS alarm topic]
    rum[RUM pipeline]
  end

  user --> cf --> vpco --> alb
  alb -->|"/*"| fe
  alb -->|"/api/*"| be
  sched --> ap & ins & par & gpt & feat & prc & exp
  ap & par & feat & exp --> providers
  prc --> offers & plist & adoc & odoc
  prc -.->|"CP model list"| cp
  gpt --> br & mantle
  ins --> br
  be --> br
  be --> opt
  be --> ses
  be --> mem
  be & ap & ins & par & gpt & feat & prc & exp --> rds
  sec -.->|"secrets at task start"| be
  be & fe & ap --> cw
  cw --> sns
  user -.->|"page views, web vitals"| rum
```

## Data Flow Summary

Probe data path (the path every dashboard number takes):

```mermaid
flowchart LR
  A([EventBridge Scheduler]) --> B[AutoProber task] --> C["Streaming call to Bedrock, Mantle or CP"] --> D[(probe_results in RDS)] --> E["backend /api/auto-probe/latest"] --> F[frontend dashboard] --> G([Browser])
```

User request path:

```mermaid
flowchart LR
  A([Browser]) --> B[CloudFront] --> C[VPC Origin] --> D[Internal ALB] --> E[backend FastAPI] --> F[(RDS PostgreSQL)]
```

Unit price path (v2.30.0, OpenAI pricing.md since v2.31.0, ADR-030):

```mermaid
flowchart LR
  A([EventBridge Scheduler]) --> B[PricingSync task] --> C["Agreement offers, Price List, Anthropic and OpenAI pricing.md"] --> D[(price_history in RDS)] --> E["backend /api/pricing, /api/cost/*"] --> F["frontend /pricing, /cost"] --> G([Browser])
```

`/api/auto-probe/status` and `/api/auto-probe/latest` read the latest `ProbeRun(is_auto=1)` rows from the database, not in-process state, because the prober runs in a separate Fargate task. `/latest` returns each model's latest row within its own cadence window (3 intervals: 15 minutes for every channel at the default cadence, 30 minutes for CP when `ANTHROPIC_CP_PROBE_INTERVAL_S=600`), and `/status` exposes `channel_intervals` so the dashboard judges freshness per channel.

## Components by Layer

### Edge

| Resource | Role |
|----------|------|
| CloudFront distribution | Single entry point, alias `llm-monitor.whchoi.net` with a CDK-owned ACM `*.whchoi.net` certificate in us-east-1 (override with `-c monitorDomain` and `-c monitorCertArn`), TLS 1.2_2021 |
| Cache behaviors | `/api/auto-probe/*` honors origin `Cache-Control` (`s-maxage=30`, max TTL 60 s) with gzip and Brotli, query strings in the cache key; other `/api/*` and HTML are not cached (`compress` off on `/api/*` to protect SSE) |
| WAFv2 | Not attached: the CLOUDFRONT scope must be created in us-east-1, so `edge-stack.ts` defers it to a separate stack |
| VPC Origin | CloudFront ENIs in private subnets that reach the internal ALB |
| S3 (CloudFront logs) | Access logs, KMS encrypted, 90-day retention |

### Presentation and API

| Resource | Role |
|----------|------|
| Internal ALB | HTTP 80 listener (what the VPC Origin uses today) and HTTPS 443 listener (`TLS13_RES`, certificate from `albCertificateArn`, ADR-005); both send `/api/*` to backend and everything else to frontend |
| S3 (ALB logs) | ALB access logs, 90-day retention |
| ECS cluster `bedrock-monitor` | Container Insights enabled |
| ECR `bedrock-monitor-backend-v2`, `bedrock-monitor-frontend` | `bedrock-monitor-backend-v2` is created outside CDK with IMMUTABLE tags (ADR-018); the CDK-managed `bedrock-monitor-frontend` (and the legacy `bedrock-monitor-backend`) are MUTABLE, so releases rely on unique `v<epoch>` tags plus digest-pinned task definitions (`pinned-image.ts`) |
| frontend Fargate service | Next.js standalone on port 3000, 0.5 vCPU / 1 GB, CPU autoscaling 1 to 3; pages `/`, `/models`, `/parity`, `/cost`, `/pricing`, `/reliability`, `/efficiency`, `/analysis`, `/gpt-on-aws`, `/claude-features`, `/prompts`, `/chat` |
| backend Fargate service | FastAPI on port 8000, 0.5 vCPU / 1 GB, CPU autoscaling 1 to 3, health-check grace 300 s for startup migrations; 18 router modules under `backend/routers/`; `/api/pricing` keeps a 60 s in-process cache per task |

### Storage

| Resource | Role |
|----------|------|
| RDS PostgreSQL 16.8 (t4g.micro) | 20 GB gp3, Single-AZ, 7-day backups, encrypted; raw `probe_results` older than `RETENTION_DAYS` (60) move to `probe_results_hourly`; `price_history` (unit prices per `model_id` with `effective_from`; seven nullable cache and long-context price columns since v2.31.0, added to the existing table by `pricing_seed.ensure_price_columns`) and `price_sync_runs` (one row per PricingSync run) since v2.30.0 |
| Secrets Manager `bedrock-monitor/db` | Generated RDS credentials |
| SSM `/bedrock-monitor/jwt-secret-key` | JWT signing key |
| SSM `/bedrock-monitor/agentcore-memory-id` | AgentCore Memory ID |
| SSM `/bedrock-monitor/{seed-admin-password,anthropic-api-key,anthropic-workspace-id,openai-api-key}` | Pre-created SecureStrings read by AppServices and Scheduler; `openai-1p-api-key` only when `ENABLE_OPENAI_1P=true` |
| SSM `/bedrock-monitor/{ergo-aws-access-key-id,ergo-aws-secret-access-key}` | Pre-created SecureStrings read by AppServices and Scheduler (v2.46.1, ADR-042): the access key of an Ergo-only IAM user in another AWS account. Every Amazon Ergo 1.0 call is signed with it (the OpenAI-compatible path with a short-term bearer derived from it); the other 52 channels use the task role. Both must exist before a CDK deploy |

### AI and Model Providers

| Resource | Role |
|----------|------|
| Bedrock Runtime | Bedrock Claude Fable 5.2 (v2.41.0), Fable 5.1, Opus 5.6 (v2.49.0, ADR-045), Opus 5.5, Opus 5, Sonnet 5.6 (v2.49.0, ADR-045), Sonnet 5.5 (Global v2.32.0, US v2.33.0), Sonnet 5, Haiku 5.5 (v2.33.0) (Global and US profiles), Seoul in-region on-demand Opus 5.5 (v2.48.0, ADR-044, deployed 2026-12-19), Opus 5 and Sonnet 5 (`bedrock:ap-northeast-2:anthropic.claude-*`, the client region and FM id come from the key, v2.32.0, ADR-031) Nova 2.0 Lite US and Amazon Ergo 1.0 Global and US (`global.amazon.ergo-1.0` called from ap-northeast-2, `us.amazon.ergo-1.0` from us-east-1, v2.46.0, ADR-041): 24 channels (Global 10 + US 11 + Seoul in-region 3; v2.49.0 added Opus 5.6 and Sonnet 5.6 Global and US, ADR-045, deployed 2026-12-22; 20 = 8 + 9 + 3 in v2.48.0, which added Opus 5.5 in Seoul, ADR-044, deployed 2026-12-19; 19 = 8 + 9 + 2 in v2.46.0; 17 = 7 + 8 + 2 in v2.45.0; v2.43.0 dropped Opus 4.8 Global and US, ADR-038; v2.39.0 dropped Opus 4.7, Opus 4.6, Sonnet 4.6 and Haiku 4.5, ADR-034; v2.41.0 added Fable 5.2 Global and US, ADR-036; v2.42.0 dropped Fable 5 Global and US, ADR-037). OpenAI Global and US CRIS profiles go through the Bedrock Runtime OpenAI-compatible endpoints in Seoul and us-east-1 |
| Bedrock Mantle | OpenAI GPT 6.3 Astra, GPT 6.2 Astra, GPT 6.2 Sol, GPT 6.1 Sol, GPT 6.1 Terra, GPT 6 Astra, Sol, Luna and GPT 5.6 Sol, Terra, Luna in-region, all in us-east-1 (11 channels since v2.47.0 added GPT 6.3 Astra, ADR-043 — its env is not deployed, so production has 10; 10 channels since v2.45.0 brought GPT 5.6 Sol, Terra and Luna back, ADR-040; 7 in v2.44.0, which added GPT 6.2 Astra and GPT 6.2 Sol, ADR-039; 5 in v2.43.0, which dropped GPT 5.5 and GPT 5.6 Sol, Terra, Luna, ADR-038; 9 since v2.39.0 dropped GPT 5.4; 10 in v2.38.0, 17 across three regions before); `/anthropic` surface for the parity run and Claude API Features in `MANTLE_ANTHROPIC_REGION=us-east-1` (ADR-026) |
| Claude Platform on AWS | 9 Anthropic channels since v2.49.0 added Claude Opus 5.6 and Claude Sonnet 5.6 (ADR-045, deployed 2026-12-22; 7 in v2.43.0 to v2.48.x, 8 in v2.42.0, 9 in v2.41.0, 8 in v2.39.0 and v2.40.0, 11 until v2.38.x) at `aws-external-anthropic.us-east-2.api.aws` with a workspace ID header |
| OpenAI channel total | 30 = Mantle in-region us-east-1 11 + Global CRIS 11 + US CRIS 8 (v2.47.0: GPT 6.3 Astra added on all three, ADR-043 — its env is not deployed, so production has 27; v2.45.0 to v2.46.x: 27 = 10 + 10 + 7, GPT 5.6 Sol, Terra and Luna back with a Global CRIS and a Mantle us-east-1 channel each and no US CRIS channel, ADR-040; v2.44.0: 21 = 7 + 7 + 7, GPT 6.2 Astra and GPT 6.2 Sol added, three channels each, ADR-039; v2.43.0: 15 = 5 + 5 + 5, GPT 5.5 and GPT 5.6 Sol, Terra, Luna left monitoring, ADR-038; v2.39.0 to v2.42.x: 22 = 9 + 8 + 5 after GPT 5.4 left, ADR-034; v2.38.0: 23 — GPT 6.1 Terra added, the 8 Mantle us-east-2 and us-west-2 channels dropped and GPT 6 Astra's in-region channel moved to us-east-1 — user decision 2026-10-27, ADR-033; 28 = 17 + 7 + 4 before); the OpenAI 1P direct path is dormant and hidden since v2.19.1 and has no model spec since v2.43.0 (4 dormant channels in v2.39.0 to v2.42.x; v2.45.0 did not bring the GPT 5.6 1P specs back) |
| Chatbot | Claude Haiku 5.5 (`CHAT_MODEL_ID` in `backend/agent/bedrock.py`) with 4 tools; follow-up questions from Claude Haiku 5.5 (`backend/routers/chat.py`) |
| Insights | Claude Haiku 5.5 (`INSIGHTS_MODEL_ID`) writes KO and EN summaries of the last 6 hours |
| AgentCore Memory `BedrockMonitorChatMemory` | Separate signed-browser and hashed-member chat contexts, 30-day retention; IAM managed policy attached to the backend task role |
| Bedrock Agent Runtime OptimizePrompt | `/api/prompts/optimize` in `BEDROCK_OPTIMIZE_REGION` (default us-east-1) |
| Amazon SES (us-east-1) | Registration approval email to the admin address |
| Official price sources | Bedrock `ListFoundationModelAgreementOffers` (us-east-1, 20 foundation models since v2.49.0 added the Claude Opus 5.6 offer `offer-c24yh67zxp4hm` and the Claude Sonnet 5.6 offer `offer-fzx3gfvft66rs`, 18 since v2.47.0 added the GPT-6.3 Astra offer `offer-o2oyxix362ndg`, 17 since v2.45.0, 14 in v2.44.0), AWS Price List `GetProducts` (us-east-1, Nova 2.0 Lite and, since v2.46.0, Ergo 1.0 Global and US), `https://platform.claude.com/docs/en/about-claude/pricing.md` (Claude Platform on AWS) and `https://developers.openai.com/api/docs/pricing.md` (OpenAI official price, v2.31.0); read only by the PricingSync task (ADR-030) |

### Scheduled Ingestion

| Schedule | Expression | Task command | Output |
|----------|------------|--------------|--------|
| `AutoProberSchedule` | `rate(5 minutes)` | `python -m auto_prober_runner --once` | One `ProbeRun` plus 63 `probe_results` rows per cycle (v2.49.0 with the GPT 6.3 Astra env — production writes 60 since 2026-12-22, because that env is not deployed; 57 in v2.48.0, 56 in v2.47.0, 53 in v2.46.0, 51 in v2.45.0, 45 in v2.44.0, 39 in v2.43.0), all with the cycle's category (default `ANTHROPIC_CP_PROBE_INTERVAL_S=300`, v2.29.1); with `600`, `_plan_cycle` probes CP channels every other cycle with their own category rotation (54 or 63 rows per cycle; 50 or 57 in v2.48.0; 46 or 53 in v2.46.0) |
| `InsightsSchedule` | `rate(5 minutes)` | `python -m insights_runner --window 6h` | `Insight` rows (KO and EN) |
| `ParityRunSchedule` | `rate(12 hours)` | `python -m parity_runner --once` | Model × 6 surfaces × 20 features evidence cells |
| `GptBenchSchedule` | `rate(15 minutes)` | `python -m gptbench_runner --once` | 26 GPT channels (Mantle in-region us-east-1 9 + CRIS 17) in parallel lanes, one per host: `cris` (17 Global and US CRIS channels, Bedrock Runtime OpenAI-compatible host, one lane) and one `mantle-<region>` lane per Mantle region (`bedrock-mantle.<region>`), today only `mantle-us-east-1` 9 (v2.47.0 appended GPT 6.3 Astra's Global, US and us-east-1 channels at the end of the list, ADR-043, log `GPT bench lanes: cris=17 mantle-us-east-1=9`, 260 rows per cycle — the env is not deployed, so production runs the 23 channels of v2.45.0; v2.45.0 had 23 channels, `cris=15 mantle-us-east-1=8`, 230 rows, after it appended GPT 5.6 Terra's Global and us-east-1 channels, ADR-040; v2.44.0 had 21 channels, `cris=14 mantle-us-east-1=7`, 210 rows, after it appended GPT 6.2 Astra and GPT 6.2 Sol, ADR-039; v2.43.0 had 15 channels, `cris=10 mantle-us-east-1=5`, 150 rows, after it dropped GPT 5.5 and GPT 5.6 Terra, ADR-038; v2.39.0 dropped GPT 5.4, its first channel, ADR-034; v2.38.0 had 8 after Mantle in-region was consolidated to us-east-1 and GPT 6.1 Terra added at the end, user decision 2026-10-27; v2.32.1 to v2.37.x ran 21 channels in four lanes, `cris` 9, `mantle-us-east-1` 6, `mantle-us-east-2` 3, `mantle-us-west-2` 3; v2.32.0 had two lanes, `cris` 9 and `mantle` 12, split per region after the 2026-09-30 GPT 5.4 us-east-2 slowdown, user decision). Inside a lane each channel runs sequentially, warm-up 1 + `GPT_BENCH_RUNS` (10) calls, so calls to one host never overlap; per-call watchdog `GPT_BENCH_CALL_TIMEOUT` 90 s; one cycle deadline `GPT_BENCH_DEADLINE` 780 s shared by all lanes (a lane past it skips only its own remaining channels); the main thread commits each finished channel; a lane still running after deadline + call cap + `LANE_JOIN_GRACE_S` 15 s (885 s, best effort) is no longer waited for: queued events are all stored, its in-flight channel keeps its finished runs and is reported as `label (run N+)`, never-started channels as `label` |
| `FeaturesVerifySchedule` | `cron(30 17 * * ? *)` Etc/UTC | `python -m features_runner --once` | 39 rows × 5 surfaces × 9 models (Claude Fable 5.2, Fable 5.1, Opus 5.6, Opus 5.5, Opus 5, Sonnet 5.6, Sonnet 5.5, Sonnet 5, Haiku 5.5 — v2.49.0, ADR-045) = 1,755 cells (1,308 probed + 447 pre-decided; 7 models in v2.42.0 to v2.48.x, 1,365 cells = 1,042 probed + 323 pre-decided), daily at 17:30 UTC (02:30 KST) |
| `PricingSyncSchedule` | `rate(12 hours)` | `python -m pricing_sync_runner --once` | One `price_sync_runs` row (`completed`, `partial` or `failed`) and, per active channel (63 since v2.49.0, 57 in v2.48.0, 56 in v2.47.0, 53 in v2.46.0, 51 in v2.45.0, 45 in v2.44.0, 39 in v2.43.0, 49 in v2.42.0, 52 in v2.41.0, 49 in v2.39.0, plus 11 display-only OpenAI official price channels, 10 in v2.45.0 and v2.46.x, 7 in v2.44.0, 5 in v2.43.0 and 9 until v2.42.x — the runner logs `74 active channels`, `68` in v2.48.0, `67` in v2.47.0, `63` in v2.46.0; production, which runs v2.49.0 without the GPT 6.3 Astra env, logs `70` since 2026-12-22 (60 + 10), `61` in v2.45.0, `52` in v2.44.0; the OpenAI official price channels date from v2.31.0), an unchanged observation, empty cache or long-context fields filled on the current row (`enriched`, v2.31.0), a new `verified` price (every field changed by 50% or less) or a `pending_review` row; run cap 300 s; `pg_try_advisory_lock(917350004)` keeps runs from overlapping — a second run exits at once (exit 1, no run row) (v2.30.0, ADR-030); since v2.40.0 each finished run also stores what `/pricing` shows (`summary.snapshot`), and `/api/pricing` `changes` compares the two latest runs that have one (ADR-035) |
| `ExplorerVerifySchedule` | `cron(0 18 * * ? *)` Etc/UTC | `python -m explorer_runner --once` | Runs every Model Explorer code example (`backend/model_explorer/examples.py`, the same function `/api/explorer/latest` shows) once in a child Python per example: 109 examples for the 63 active channels in v2.49.0 (95 for 57 in v2.48.0, 92 for 56 in v2.47.0, 89 for 53 in v2.46.0; production, which runs v2.49.0 without the GPT 6.3 Astra env, runs 106 for 60 since 2026-12-22, 83 for 51 in v2.45.0, 77 for 45 in v2.44.0, 71 for 39 in v2.43.0, 85 for 49 in v2.42.0, 92 for 52 in v2.41.0, 85 for 49 in v2.40.0), 4 at a time, 90 s per call, one retry of a failure, 1,200 s run cap; one `explorer_runs` row and one `explorer_results` row per example (`passed`, `failed`, `skipped`), daily at 18:00 UTC (03:00 KST), after FeaturesVerify (v2.40.0, ADR-035) |

Every scheduled task uses the backend image with a command override, 0.5 vCPU / 1 GB, and a task definition family `:*` wildcard in the scheduler role's `ecs:RunTask` policy (ADR-011). PricingSync runs with its own task role that allows only `bedrock:ListFoundationModelAgreementOffers` and `pricing:GetProducts`, with no model invocation.

### Network

| Resource | Role |
|----------|------|
| VPC 10.20.0.0/16 (or an existing VPC) | 2 AZs with Public, App, and Data subnets |
| NAT gateway × 1 | Egress for App subnets to endpoints without PrivateLink coverage (Claude Platform on AWS, Mantle, OpenAI CRIS in us-east-1, and for PricingSync the Bedrock control plane and Price List API in us-east-1 plus `platform.claude.com` and `developers.openai.com`) |
| Interface VPC endpoints × 9 | ECR API, ECR Docker, CloudWatch Logs, SSM, SSM Messages, Secrets Manager, KMS, Bedrock Runtime, Bedrock AgentCore |
| Gateway VPC endpoint × 1 | S3 |

### Observability

| Resource | Role |
|----------|------|
| CloudWatch log groups | `/ecs/{backend,frontend,autoprober,insights,parityrun,gptbench,features,explorer,pricingsync}`, 14-day retention |
| CloudWatch alarms × 7 | ALB 5xx ratio, ALB latency, backend and frontend running task count, RDS CPU, storage, connections. In the code only: the Observability stack is not deployed, by user decision (ADR-046) |
| CloudWatch dashboard `BedrockMonitor-v2` | 4 graph widgets plus an alarm status widget |
| SNS topic `bedrock-monitor-alarms` | Alarm fan-out |
| RUM (aws-rum-pipeline) | Page views, dwell time, Web Vitals, JS errors; `NEXT_PUBLIC_RUM_*` injected at frontend build time (ADR-024) |

### Security

| Control | Where |
|---------|-------|
| Transport | Viewer to CloudFront over HTTPS (TLS 1.2_2021); CloudFront to ALB over HTTP 80 through the VPC Origin, private to the VPC, until `edge-stack.ts` switches the origin to `HTTPS_ONLY` |
| WAF | Not attached yet (see Edge) |
| Authentication | JWT bearer (24 h) with bcrypt passwords; register requires an email username and admin approval (`/admin` page, v2.50.0); login and register attempts are limited per client address (ADR-046); `/api/admin/*` is admin only |
| Secrets | Secrets Manager (DB), SSM SecureString (JWT key, Anthropic key and workspace, OpenAI bearer) injected as ECS secrets |
| Private networking | ALB, RDS, and tasks in private subnets; AWS API traffic over interface endpoints |

## CDK Stacks

| Stack | Depends on | Responsibility |
|-------|------------|----------------|
| Network | none | VPC, NAT gateway, VPC endpoints |
| Data | Network | RDS, Secrets Manager, SSM parameters |
| Cluster | Network | ECS cluster, ECR repositories, shared KMS key |
| AgentCore | none | AgentCore Memory and IAM policy |
| AppServices | Network, Data, Cluster, AgentCore | frontend and backend Fargate services, internal ALB, ALB logs |
| Edge | AppServices | CloudFront, alias certificate, cache policies, CloudFront logs |
| Scheduler | Network, Data, Cluster, AgentCore | 7 EventBridge schedules and 7 task definitions |
| Observability | AppServices, Cluster, Data | Alarms, dashboard, SNS topic |

Reusable constructs live in `cdk/lib/constructs/`: `fargate-service.ts` (service, target group, autoscaling, log group) and `pinned-image.ts` (digest-pinned image URIs from `-c backendImage=` and `-c frontendImage=`).

## Key Design Decisions

See ADR-001 through ADR-045 in [`docs/decisions/`](./decisions/) (012, 014, 015, and 016 are unused numbers).

| ADR | Decision |
|-----|----------|
| 001 | CloudFront VPC Origin instead of an internet-facing ALB |
| 002 | RDS t4g.micro Single-AZ (time-series loss is acceptable) |
| 003 | AutoProber split into an EventBridge-driven Fargate task |
| 004 | ALB to ECS over HTTP inside the VPC, isolated by security groups |
| 005 | ACM Private CA certificate injected by ARN |
| 006 | AgentCore Memory only, Runtime deferred |
| 007 | SSE through CloudFront: VIEWER_REQUEST only plus simulated streaming |
| 008 | CDK in TypeScript, preferring L2 constructs for new features such as VPC Origin |
| 009 | FloatingChat dual mode (popup and iframe) |
| 010 | Immutable ECR tags, no `:latest` in production |
| 011 | Scheduler IAM `ecs:RunTask` on task definition family `:*` |
| 013 | Output analysis: stop-reason distribution and output length |
| 017 | Model catalog reduction (13 to 12) |
| 018 | New ECR repository `-v2` to work around the Fargate image cache bug |
| 019 | OpenAI on Bedrock Mantle provider path |
| 020 | OpenAI 1P direct provider path (dormant since v2.19.1) |
| 021 | Parity run engine: execution-evidence probe matrix, HTTP 200 is not enough |
| 022 | Mantle `/anthropic` surface: SigV4-derived bearer and IAM action chain |
| 023 | Parity features expanded to 19: applicability map, honest exclusions, request snapshots |
| 024 | RUM integration with a self-hosted SDK and build-time `NEXT_PUBLIC_*` values |
| 025 | GPT-5.6 Global CRIS channels and per-channel pricing |
| 026 | Claude API Features matrix: documented vs observed drift, Mantle `/anthropic` in us-east-1 |
| 027 | GPT-6 Astra: inference-profile-only OpenAI model, US CRIS pseudo-region `us`, Mantle in-region us-west-2 only |
| 028 | Claude Opus 5.5 and GPT-6 Sol, Luna: CP point-release guard `_is_point_release_of`, Sol and Luna Mantle in-region us-east-1 only, agreement-offer pricing |
| 029 | Dashboard metric grades: per-category absolute thresholds from 48 h p90/p99, TPS graded on the low side only, `lib/metricGrade.ts` as the single source |
| 030 | Official unit prices synced every 12 hours into a per-`model_id` price history, costs at the price in effect at each probe, 50% guard with admin approval (supersedes the ADR-025 retroactive re-pricing rule); v2.31.0 appendix: OpenAI pricing page as a fourth source, display-only cache and long-context prices, fill-in-place `enriched`; v2.31.1 follow-up: references list only cited sources, official pricing links in the Markdown header, GPT US CRIS = In Region note |
| 031 | Seoul in-region Bedrock channels with the `bedrock:<region>:<fm-id>` key (client region and model id from `_bedrock_target`, channel `Bedrock ap-northeast-2`, price channel `inregion:ap-northeast-2`), Claude Sonnet 5.5 (Global + CP) and GPT-6.1 Sol (Global, US, Mantle us-east-1), implausible long-context offer prices dropped at sync (`_plausible_long`), GPT on AWS bench in parallel lanes per host (v2.32.0 two lanes CRIS and Mantle, v2.32.1 one Mantle lane per region) |
| 032 | Claude Haiku 5.5 (Global, US, CP) and Claude Sonnet 5.5 US (v2.33.0), long-context prices for Claude Haiku 5.5 (`CLAUDE_LONG_CONTEXT_FAMILIES`, `_long_context_gate`, doc rows by prompt length), Sonnet 5.5 cache read cut and the `doc_conflict` price note for the Claude Platform on AWS cell, Haiku 5.5 as the seventh Claude API Features model |
| 033 | GPT-6.1 Terra (Global, US, Mantle us-east-1) and every OpenAI Mantle in-region channel in us-east-1 (v2.38.0, user decision 2026-10-27: 8 us-east-2 and us-west-2 channels dropped, GPT 6 Astra moved from us-west-2), GPT on AWS bench in two lanes (`cris` 11, `mantle-us-east-1` 8), the OpenAI pricing page's renamed cache-write columns as a follow-up |
| 034 | Claude Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5 and GPT 5.4 left monitoring and every page (v2.39.0, user decision 2026-10-27): 12 channels out of the catalog, stored rows kept and hidden by the `visibility.py` default patterns (now also on the bench and parity reads) and the frontend `EXCLUDED_FAMILIES`, 49 active channels, bench 18 (`mantle-us-east-1` 7) |
| 035 | `/pricing` changes since the previous price sync (run snapshot `summary.snapshot`, `/api/pricing` `changes`) and the daily ExplorerVerify run of every Model Explorer code example, with the examples generated by the backend (v2.40.0) |
| 036 | Claude Fable 5.2 (Global, US, CP, v2.41.0): 52 active channels, the first Claude API Features representative model (8, 1,560 cells), parity auto `tool_choice` marker `fable-5-2`, cyan trend colours |
| 037 | Claude Fable 5 leaves monitoring (user decision 2026-11-10, v2.42.0): 49 active channels, stored rows hidden with the parenthesised pattern `Claude Fable 5 (` (a bare `Claude Fable 5` would also hide 5.1 and 5.2), 7 Claude API Features models (1,365 cells), `/api/features/latest` drops cells of models no longer in the catalog |
| 038 | Claude Opus 4.8, GPT 5.5 and GPT 5.6 Sol, Terra, Luna leave monitoring (user decision 2026-11-10, v2.43.0): 39 active channels, bench 15 (`cris` 10, `mantle-us-east-1` 5, one GPT 6.x group), stored rows hidden by `Claude Opus 4.8`, `GPT 5.6`, `GPT 5.5`, the CDK model id envs removed, no dormant 1P spec left (GPT 5.6 came back in v2.45.0, ADR-040) |
| 039 | OpenAI GPT 6.2 Astra and GPT 6.2 Sol (Global, US, Mantle us-east-1 each, v2.44.0, user request 2026-11-17): 45 active channels (OpenAI 21), bench 21 (`cris` 14, `mantle-us-east-1` 7, the GPT 6.x group in seven columns, four per row from 1480px), two model id envs on both stacks, offers `offer-i5wczxyjg7weu` and `offer-7vsvjk6xmsl7c`, pink and orange trend colours, no parity marker change |
| 040 | OpenAI GPT 5.6 Sol, Terra and Luna back in monitoring as in v2.42.x (Global CRIS and Mantle us-east-1 each, v2.45.0, user request 2026-11-25): 51 active channels (OpenAI 27), bench 23 with GPT 5.6 Terra at the end of the list (`cris` 15, `mantle-us-east-1` 8, a GPT 5.x group of one column again), the hide pattern `GPT 5.6` removed so stored rows show again, three model id envs back on both stacks, the GPT-5.6 Sol promo note until 2026-11-30, new trend colours; GPT 5.5, Claude Opus 4.8, the dormant 1P specs and a US CRIS channel were not brought back |
| 041 | Amazon Ergo 1.0 on the Bedrock Global and US cross-region profiles and the Amazon group for Nova 2.0 Lite and Ergo 1.0 (v2.46.0, user request 2026-12-02): 53 active channels (Bedrock 19), `FAMILY_ORDER` 19, Ergo probes with an output limit of at least 4096 tokens and TPS as output tokens over total response time, parity on Converse, Chat Completions and Responses (32 probed cells per channel), 89 Model Explorer examples, 63 price channels with the Ergo prices from the AWS Price List, 17 OptimizePrompt targets, `/pricing` table title Amazon and cost channel `Bedrock Amazon`; no new env, IAM or CDK change; not added to `/gpt-on-aws` or `/claude-features` |
| 042 | Amazon Ergo 1.0 called with a dedicated AWS access key (v2.46.1, user request 2026-12-03): two pre-created SSM SecureStrings read by AppServices and Scheduler, every Ergo call signed with that key and the OpenAI-compatible path with a short-term bearer derived from it, no fallback to the default credentials, `disabled` switches it off |
| 043 | OpenAI GPT 6.3 Astra (Global, US, Mantle us-east-1, v2.47.0, user request 2026-12-11): 56 active channels (OpenAI 30), first entry of `_OPENAI_MODEL_SPECS` and of the GPT block in `FAMILY_ORDER` (20 families), bench 26 with GPT 6.3 Astra at the end of the list (`cris` 17, `mantle-us-east-1` 9, the GPT 6.x group in eight columns, 4 + 4 from 1480px), one model id env on both stacks, offer `offer-o2oyxix362ndg` at the GPT 6.2 Astra prices, 92 Model Explorer examples, 67 price channels, yellow-green trend colours, no parity marker change; **env not deployed**: the three channels returned 429 on 2026-12-11, on 2026-12-18 and on 2026-12-21 with an applied quota of 0 TPM, so they are not registered in production until the quota exists (the code is in the v2.48.0 image deployed on 2026-12-19) |
| 044 | Claude Opus 5.5 Seoul in-region channel (`bedrock:ap-northeast-2:anthropic.claude-opus-5-5`, v2.48.0, AWS announcement and user request 2026-12-18): 57 active channels (Bedrock 20 = Global 8 + US 9 + Seoul in-region 3), first entry of the Seoul in-region block, the Standard price of offer `offer-7sp77cpl4rveu`, whose rate card has no region prefix since 2026-12-18 (input 4.4 and output 22 USD per 1M tokens, the price of the US channel), shown in the In Region cell of the Claude Opus 5.5 row on `/pricing`, 95 Model Explorer examples, 68 price channels, parity on Converse and InvokeModel (40 cells, 23 probed), trend colour `#ff3385`; no new env, IAM or CDK resource and no parity rule change; **deployed 2026-12-19** from the `cdk/` of v2.46.1, so production had 54 channels without the GPT 6.3 Astra env |
| 045 | Claude Opus 5.6 and Claude Sonnet 5.6 (Global, US, Claude Platform on AWS, v2.49.0, AWS announcement and user request 2026-12-21): 63 active channels (Bedrock 24 = Global 10 + US 11 + Seoul in-region 3, Claude Platform on AWS 9), each family right before its 5.5 family in `FAMILY_ORDER` (22 families), no Seoul in-region channel, offers `offer-c24yh67zxp4hm` (Opus 5.6) and `offer-fzx3gfvft66rs` (Sonnet 5.6) at the prices of the 5.5 models, 109 Model Explorer examples, 74 price channels, 25 `/pricing` references, 9 Claude API Features models (1,755 cells, Mantle not measurable for both), a parity run of 2,720 cells with both models in `_NO_FORCED_TOOL_CHOICE_MARKERS` (forced `tool_choice` returns 400), 21 OptimizePrompt targets, six trend colours, the generic Converse rejection recorded as `inconclusive` (`engine.is_generic_model_rejection`); no new env, IAM statement, CDK change or DB schema change; **deployed 2026-12-22** from the `cdk/` of v2.46.1, so production has 60 channels without the GPT 6.3 Astra env |

## Operations

- **Deploy**: [`docs/runbooks/deploy.md`](./runbooks/deploy.md)
- **Rollback**: [`docs/runbooks/rollback.md`](./runbooks/rollback.md)
- **Troubleshooting**: [`docs/runbooks/troubleshooting.md`](./runbooks/troubleshooting.md)
- **Verify**: `make verify` runs CDK lint, typecheck, tests, and synth, then ruff, pytest, and frontend tsc and vitest.

---

<a id="korean"></a>

# 한국어

## 시스템 개요

Bedrock LLM Monitor v2는 Amazon Bedrock, Claude Platform on AWS(Anthropic CP), OpenAI GPT on Bedrock(Mantle 인리전 us-east-1 — v2.38.0부터 모든 모델이 Mantle 리전 하나, ADR-033 — 과 Global, US 교차 리전 프로파일)에 걸친 활성 63개 채널을 측정합니다(GPT 6.3 Astra env를 더한 v2.49.0 코드 기준이고 운영은 2026-12-22부터 그 env가 없는 v2.49.0의 60채널이다, 아래 운영 상태 참고, Bedrock은 Global, US 교차 리전 프로파일과 서울 in-region 온디맨드 Claude Opus 5, Sonnet 5, v2.32.0, Claude Opus 5.5, v2.48.0, ADR-044, Claude Haiku 5.5와 Sonnet 5.5 US는 v2.33.0, Claude Fable 5.2는 v2.41.0, ADR-036, Claude Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5와 GPT 5.4는 v2.39.0에, Claude Fable 5는 v2.42.0에, Claude Opus 4.8, GPT 5.5, GPT 5.6 Sol, Terra, Luna는 v2.43.0에 모니터링에서 뺐다, ADR-034, ADR-037, ADR-038, OpenAI GPT 6.2 Astra와 GPT 6.2 Sol은 v2.44.0에 더했다, ADR-039, GPT 5.6 Sol, Terra, Luna는 v2.45.0에 Global CRIS와 Mantle us-east-1로 되살렸다, ADR-040, Amazon Ergo 1.0은 v2.46.0에 Global, US 프로파일로 더했다, ADR-041, OpenAI GPT 6.3 Astra는 v2.47.0에 Global CRIS, US CRIS, Mantle us-east-1로 더했다, ADR-043, Claude Opus 5.6과 Claude Sonnet 5.6은 v2.49.0에 Global, US 프로파일과 Claude Platform on AWS로 더했다, ADR-045). v2.46.0부터 Amazon Nova 2.0 Lite와 Amazon Ergo 1.0은 Amazon 묶음이고, `/pricing` 표 이름은 Amazon, 비용 채널 이름은 `Bedrock Amazon`입니다(ADR-041). 스케줄된 AutoProber 태스크가 Claude Platform on AWS 9채널을 포함한 모든 채널을 5분마다 프로빙합니다(v2.29.1에서 v2.29.0의 CP 10분 주기를 되돌렸고, `ANTHROPIC_CP_PROBE_INTERVAL_S=600`을 운영 레버로 써서 다시 켤 수 있습니다). Amazon Ergo 1.0은 답하기 전에 항상 추론하므로 프로브가 출력 한도를 4096토큰 이상으로 보내고, TPS는 출력 토큰 수를 총 응답시간으로 나눈 값입니다(ADR-041). 나머지 스케줄 태스크 6개가 AI 인사이트, 12시간 주기 모델 × API surface × 피처 패리티 스윕, 15분 주기 GPT TTFB/TTFT 벤치, 일 1회 Claude API Features 실행 증거 스윕, 12시간 주기 공식 단가 동기화(v2.30.0), 일 1회 모델 탐색 코드 예제 실행 검증(v2.40.0)을 만듭니다. 챗봇이 저장된 시계열에 대한 자연어 질문에 답합니다.

**운영 상태 (2026-12-26).** 운영은 v2.50.0(이미지 `v254b680`, 2026-12-26 배포, ADR-046, 배포 기록 `docs/reviews/2026-12-26-v250-deployment.md`)이고 60채널입니다. v2.47.0(GPT 6.3 Astra 3채널)의 코드는 운영 이미지에 들어 있지만 모델 id env(`BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID`)를 배포하지 않아 세 채널은 등록되지 않습니다. 2026-12-11에 세 채널 모두 HTTP 429를 돌려줬습니다. 이 계정에 적용된 GPT-6.3 Astra Service Quotas가 0 TPM이고(US 채널은 us-east-1의 `L-490FC1B8` cross-region, 서울에서 호출하는 Global 채널은 서울의 `L-1A0A5807` global cross-region, AWS 기본값은 각각 2,000,000이며 둘 다 조정 가능한 항목입니다), Mantle us-east-1 채널도 429였는데 그 원인은 아직 찾지 못했습니다. 2026-12-18에 다시 확인했을 때도 세 채널 모두 429였고(같은 세 경로의 GPT 6.2 Astra는 200) 적용된 할당량은 두 곳 모두 0, 증가 요청 이력은 없었습니다. 같은 날 사용자가 GPT 6.3 Astra를 대기시켰습니다. 2026-12-21(21:42 UTC)에 세 번째로 확인했을 때도 세 채널 모두 429였고 적용된 할당량은 두 곳 모두 0, 증가 요청 이력은 없었습니다. 할당량이 생길 때까지 운영에는 이 세 채널이 없고 이 모델의 지연, 벤치 요청 형태, `reasoning_tokens`는 측정하지 못했습니다.

v2.48.0은 Claude Opus 5.5의 서울 in-region 채널(`bedrock:ap-northeast-2:anthropic.claude-opus-5-5`)을 더합니다(ADR-044). AWS가 2026-12-18에 이 모델의 서울 리전 in-region 지원을 발표했습니다. 같은 날 서울 모델 목록에 이 모델이 온디맨드로 표시됐고 스트리밍 호출 1회에서 첫 토큰까지 467ms였습니다. 이 버전은 2026-12-19에 배포했습니다(이미지 `v64a9bee`). GPT 6.3 Astra env가 없는 v2.46.1의 `cdk/`로 AppServices와 Scheduler를 digest 고정 CDK로 배포했고 템플릿 변경은 작업 정의 9개의 이미지 교체였습니다. 배포 직후 `/api/models`가 새 키를 포함한 54채널(Bedrock 20, Claude Platform on AWS 7, OpenAI 27)을 돌려줬습니다.

v2.49.0은 Claude Opus 5.6과 Claude Sonnet 5.6을 여섯 채널로 더합니다(ADR-045). ap-northeast-2에서 호출하는 Bedrock Global cross-region 프로파일 `global.anthropic.claude-opus-5-6`과 `global.anthropic.claude-sonnet-5-6`, us-east-1에서 호출하는 Bedrock US cross-region 프로파일 `us.anthropic.claude-opus-5-6`과 `us.anthropic.claude-sonnet-5-6`, Claude Platform on AWS 채널 `anthropic:claude-opus-5-6`과 `anthropic:claude-sonnet-5-6`입니다. AWS가 2026-12-21에 두 모델을 Amazon Bedrock과 Claude Platform on AWS에서 제공한다고 발표했습니다. 같은 날 Bedrock 프로파일 네 개가 스트리밍 Converse 호출에 200으로 응답했고(첫 토큰까지 0.91초에서 1.27초) Claude Platform on AWS의 두 모델 id도 200으로 응답했습니다. 서울 in-region 채널은 없습니다. ap-northeast-2와 us-east-1의 모델 목록은 두 모델을 추론 프로파일 방식으로만 표시합니다. 이 버전은 2026-12-22에 배포했고(이미지 `v882cb10`) 운영은 60채널입니다. 새 env, IAM 구문, CDK 변경, DB 스키마 변경이 없어 이미지 배포만으로 여섯 채널이 등록됩니다. GPT 6.3 Astra env 없이 배포하면 운영은 60채널(Bedrock 24, Claude Platform on AWS 9, OpenAI 27)이 됩니다.

이 문서의 수치는 v2.49.0 코드 기준이고 운영과 다른 곳에는 운영 수치를 함께 적었습니다(ADR-043, ADR-044, ADR-045, [`docs/runbooks/deploy.md`](./runbooks/deploy.md) §5-20, §5-21, §5-23, 배포 기록 `docs/reviews/2026-12-22-v249-deployment.md`).

트래픽은 `llm-monitor.whchoi.net`(기본 이름 `d36s7ml54xwemr.cloudfront.net`도 동작)의 CloudFront로 들어와 VPC Origin을 거쳐 내부 ALB에 도달하고, ECS Fargate 서비스 2개인 `frontend`(Next.js standalone)와 `backend`(FastAPI)로 라우팅됩니다. 모든 데이터는 RDS PostgreSQL 인스턴스 하나에 저장됩니다. 뷰어 구간은 HTTPS입니다. VPC Origin은 현재 VPC 내부에서 HTTP 포트 80으로 ALB에 연결하며, 이는 origin을 `HTTPS_ONLY`로 바꾸기 전까지의 임시 설정입니다(`edge-stack.ts`). ALB는 internal scheme이고 프라이빗 서브넷에 있으며 보안 그룹은 VPC CIDR만 허용합니다.

대시보드 모델 카드는 TTFT, 총 응답시간, TPS 값을 워크로드 카테고리별 임계치로 등급 표시합니다(양호 파랑, 경고 호박, 위험 장미). 등급 판정은 `frontend/src/lib/metricGrade.ts`의 순수 프런트엔드 함수이며 백엔드는 관여하지 않습니다(v2.28.0, ADR-029).

단가의 출처는 backend `price_history` 테이블 하나입니다(v2.30.0, ADR-030). PricingSync 태스크가 12시간마다 공식 출처 4개에서 활성 채널의 Standard 입력, 출력 단가와 프롬프트 캐싱 단가, GPT(v2.31.0)와 Claude Haiku 5.5(100K 토큰 초과 프롬프트, v2.33.0)의 긴 컨텍스트 단가를 읽습니다. Bedrock agreement offer rate card(Bedrock Claude, OpenAI), AWS Price List API(Nova 2.0 Lite, v2.46.0부터 Ergo 1.0), Anthropic `pricing.md`(Claude Platform on AWS), OpenAI `pricing.md`(OpenAI 공식 가격 열, 표시 전용 채널 `openai-list:<family_key>`로 저장 — v2.45.0부터 10개, v2.44.0은 7개, v2.43.0은 5개, 그 전에는 9개, v2.31.0)입니다. 어느 단가 필드든 50%를 넘게 바뀌면 관리자 승인을 기다리고, 처음 관측한 필드는 현재 행을 그 자리에서 채웁니다(`enriched`). `/api/cost/*`와 `/api/efficiency/score`는 프로브 행마다 그 시각에 유효했던 입력, 출력 단가로 비용을 계산하고(캐시와 긴 컨텍스트 단가는 표시 전용), `/pricing` 페이지와 CSV, Markdown, JSON 다운로드, 모델 탐색, Comparison Lab은 `/api/pricing`을 읽습니다.

## 전체 아키텍처

![AWS 아이콘으로 그린 운영 아키텍처: CloudFront, VPC Origin, 내부 ALB, ECS Fargate 서비스 두 개, 예약 Fargate 태스크 일곱 개, RDS PostgreSQL, 서울과 us-east-1, us-east-2의 모델 엔드포인트](images/architecture/architecture-ko.png)

위 그림은 배포된 리소스를 리전과 서브넷 기준으로 보여 줍니다(`scripts/readme-art/build.sh`로 생성, v2.44.1). 아래 흐름도는 같은 시스템을 계층별로 보여 줍니다.

```mermaid
flowchart TB
  user([Browser or iOS PWA])

  subgraph edgeLayer[Edge Layer]
    cf[CloudFront]
    vpco[VPC Origin]
  end

  subgraph presentation[Presentation Layer]
    alb["Internal ALB: HTTP 80, HTTPS 443"]
    fe["frontend service: Next.js 16, port 3000"]
  end

  subgraph apilayer[API Layer]
    be["backend service: FastAPI, 18 routers, port 8000"]
  end

  subgraph ingestion[Scheduled Ingestion Layer]
    sched[EventBridge Scheduler]
    ap["AutoProber task: 5 min"]
    ins["Insights task: 5 min"]
    par["ParityRun task: 12 h"]
    gpt["GptBench task: 15 min"]
    feat["FeaturesVerify task: daily 17:30 UTC"]
    prc["PricingSync task: 12 h"]
    exp["ExplorerVerify task: daily 18:00 UTC"]
  end

  subgraph storage[Storage Layer]
    rds[(RDS PostgreSQL 16)]
    mem[(AgentCore Memory)]
    sec[(Secrets Manager + SSM)]
  end

  subgraph providers[Model Provider Layer]
    br["Bedrock Runtime: Claude, Nova, Ergo, OpenAI CRIS, Seoul in-region"]
    mantle["Bedrock Mantle: OpenAI in-region, /anthropic"]
    cp[Claude Platform on AWS]
    opt["Bedrock Agent Runtime: OptimizePrompt"]
    ses["Amazon SES us-east-1"]
  end

  subgraph pricesrc[Official Price Sources]
    offers["Bedrock agreement offers, us-east-1"]
    plist["AWS Price List API, us-east-1"]
    adoc["Anthropic pricing.md, platform.claude.com"]
    odoc["OpenAI pricing.md, developers.openai.com"]
  end

  subgraph obs[Observability Layer]
    cw["CloudWatch Logs, Alarms, Dashboard"]
    sns[SNS alarm topic]
    rum[RUM pipeline]
  end

  user --> cf --> vpco --> alb
  alb -->|"/*"| fe
  alb -->|"/api/*"| be
  sched --> ap & ins & par & gpt & feat & prc & exp
  ap & par & feat & exp --> providers
  prc --> offers & plist & adoc & odoc
  prc -.->|"CP model list"| cp
  gpt --> br & mantle
  ins --> br
  be --> br
  be --> opt
  be --> ses
  be --> mem
  be & ap & ins & par & gpt & feat & prc & exp --> rds
  sec -.->|"secrets at task start"| be
  be & fe & ap --> cw
  cw --> sns
  user -.->|"page views, web vitals"| rum
```

## 데이터 흐름 요약

프로브 데이터 경로(대시보드의 모든 수치가 지나는 경로):

```mermaid
flowchart LR
  A([EventBridge Scheduler]) --> B[AutoProber task] --> C["Streaming call to Bedrock, Mantle or CP"] --> D[(probe_results in RDS)] --> E["backend /api/auto-probe/latest"] --> F[frontend dashboard] --> G([Browser])
```

사용자 요청 경로:

```mermaid
flowchart LR
  A([Browser]) --> B[CloudFront] --> C[VPC Origin] --> D[Internal ALB] --> E[backend FastAPI] --> F[(RDS PostgreSQL)]
```

단가 경로(v2.30.0, OpenAI pricing.md는 v2.31.0부터, ADR-030):

```mermaid
flowchart LR
  A([EventBridge Scheduler]) --> B[PricingSync task] --> C["Agreement offers, Price List, Anthropic and OpenAI pricing.md"] --> D[(price_history in RDS)] --> E["backend /api/pricing, /api/cost/*"] --> F["frontend /pricing, /cost"] --> G([Browser])
```

프로버가 별도 Fargate 태스크에서 돌기 때문에 `/api/auto-probe/status`와 `/api/auto-probe/latest`는 프로세스 내부 상태가 아니라 DB의 최신 `ProbeRun(is_auto=1)` 행을 읽습니다. `/latest`는 모델마다 자기 주기 범위 안의 최신 행을 돌려주고(주기 3회: 기본 주기에서는 모든 채널 15분, `ANTHROPIC_CP_PROBE_INTERVAL_S=600`이면 CP는 30분), `/status`는 `channel_intervals`를 내보내 대시보드가 채널별로 신선도를 판정합니다.

## 레이어별 컴포넌트

### Edge

| 리소스 | 역할 |
|--------|------|
| CloudFront distribution | 단일 진입점, alias `llm-monitor.whchoi.net` + CDK가 소유하는 us-east-1 ACM `*.whchoi.net` 인증서(`-c monitorDomain`, `-c monitorCertArn`로 교체), TLS 1.2_2021 |
| Cache behaviors | `/api/auto-probe/*`는 원본 `Cache-Control`(`s-maxage=30`, 최대 TTL 60초)을 따르고 gzip, Brotli 압축, 쿼리스트링을 캐시 키에 포함, 나머지 `/api/*`와 HTML은 캐시하지 않음(SSE 보호를 위해 `/api/*`는 `compress` 끔) |
| WAFv2 | 미연결: CLOUDFRONT scope는 us-east-1에 만들어야 해서 `edge-stack.ts`가 별도 스택으로 미룸 |
| VPC Origin | 프라이빗 서브넷의 CloudFront ENI가 내부 ALB에 연결 |
| S3 (CloudFront logs) | 액세스 로그, KMS 암호화, 90일 보존 |

### Presentation, API

| 리소스 | 역할 |
|--------|------|
| Internal ALB | HTTP 80 리스너(현재 VPC Origin이 사용)와 HTTPS 443 리스너(`TLS13_RES`, `albCertificateArn` 인증서, ADR-005), 둘 다 `/api/*`는 backend, 나머지는 frontend |
| S3 (ALB logs) | ALB 액세스 로그, 90일 보존 |
| ECS cluster `bedrock-monitor` | Container Insights 활성 |
| ECR `bedrock-monitor-backend-v2`, `bedrock-monitor-frontend` | `bedrock-monitor-backend-v2`는 CDK 밖에서 IMMUTABLE 태그로 만든 저장소(ADR-018), CDK가 관리하는 `bedrock-monitor-frontend`(와 옛 `bedrock-monitor-backend`)는 MUTABLE이라 릴리스는 고유 `v<epoch>` 태그와 digest 고정 태스크 정의(`pinned-image.ts`)에 의존 |
| frontend Fargate service | Next.js standalone 포트 3000, 0.5 vCPU / 1 GB, CPU 오토스케일 1~3, 페이지 `/`, `/models`, `/parity`, `/cost`, `/pricing`, `/reliability`, `/efficiency`, `/analysis`, `/gpt-on-aws`, `/claude-features`, `/prompts`, `/chat` |
| backend Fargate service | FastAPI 포트 8000, 0.5 vCPU / 1 GB, CPU 오토스케일 1~3, 기동 마이그레이션용 헬스체크 유예 300초, `backend/routers/` 라우터 모듈 18개, `/api/pricing`은 태스크마다 60초 인메모리 캐시 |

### Storage

| 리소스 | 역할 |
|--------|------|
| RDS PostgreSQL 16.8 (t4g.micro) | 20 GB gp3, Single-AZ, 7일 백업, 암호화, `RETENTION_DAYS`(60)를 넘은 원본 `probe_results`는 `probe_results_hourly`로 이관, v2.30.0부터 `price_history`(`model_id`별 단가와 `effective_from`, v2.31.0부터 캐시와 긴 컨텍스트 단가 nullable 열 7개를 `pricing_seed.ensure_price_columns`가 기존 테이블에 추가)와 `price_sync_runs`(PricingSync 런마다 1행) |
| Secrets Manager `bedrock-monitor/db` | 자동 생성 RDS 자격 증명 |
| SSM `/bedrock-monitor/jwt-secret-key` | JWT 서명 키 |
| SSM `/bedrock-monitor/agentcore-memory-id` | AgentCore Memory ID |
| SSM `/bedrock-monitor/{seed-admin-password,anthropic-api-key,anthropic-workspace-id,openai-api-key}` | AppServices, Scheduler가 읽는 사전 생성 SecureString, `openai-1p-api-key`는 `ENABLE_OPENAI_1P=true`일 때만 |
| SSM `/bedrock-monitor/{ergo-aws-access-key-id,ergo-aws-secret-access-key}` | AppServices, Scheduler가 읽는 사전 생성 SecureString (v2.46.1, ADR-042). 다른 AWS 계정에 만든 Ergo 전용 IAM 사용자의 access key다. Amazon Ergo 1.0 호출은 모두 이 키로 서명하고(OpenAI 호환 경로는 이 키로 만든 단기 bearer) 다른 52채널은 태스크 역할을 쓴다. CDK 배포 전에 둘 다 있어야 한다 |

### AI, 모델 프로바이더

| 리소스 | 역할 |
|--------|------|
| Bedrock Runtime | Bedrock Claude Fable 5.2(v2.41.0), Fable 5.1, Opus 5.6(v2.49.0, ADR-045), Opus 5.5, Opus 5, Sonnet 5.6(v2.49.0, ADR-045), Sonnet 5.5(Global v2.32.0, US v2.33.0), Sonnet 5, Haiku 5.5(v2.33.0)(Global, US 프로파일), 서울 in-region 온디맨드 Opus 5.5(v2.48.0, ADR-044, 2026-12-19 배포), Opus 5, Sonnet 5(`bedrock:ap-northeast-2:anthropic.claude-*`, client 리전과 FM id를 키에서 푼다, v2.32.0, ADR-031), Nova 2.0 Lite US, Amazon Ergo 1.0 Global과 US(ap-northeast-2에서 호출하는 `global.amazon.ergo-1.0`, us-east-1에서 호출하는 `us.amazon.ergo-1.0`, v2.46.0, ADR-041), 24채널(Global 10 + US 11 + 서울 in-region 3, v2.49.0에 Opus 5.6과 Sonnet 5.6의 Global, US를 더했다, ADR-045, 2026-12-22 배포, v2.48.0은 20채널 = 8 + 9 + 3, v2.48.0에 서울 Opus 5.5를 더했다, ADR-044, 2026-12-19 배포, v2.46.0은 19채널 = 8 + 9 + 2, v2.45.0은 17채널 = 7 + 8 + 2, v2.43.0에 Opus 4.8 Global, US를 뺐다, ADR-038, v2.39.0에 Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5를 뺐고 v2.41.0에 Fable 5.2 Global, US를 더했고 v2.42.0에 Fable 5 Global, US를 뺐다, ADR-034, ADR-036, ADR-037). OpenAI Global, US CRIS 프로파일은 서울, us-east-1 Bedrock Runtime OpenAI 호환 엔드포인트로 호출 |
| Bedrock Mantle | OpenAI GPT 6.3 Astra, GPT 6.2 Astra, GPT 6.2 Sol, GPT 6.1 Sol, GPT 6.1 Terra, GPT 6 Astra, Sol, Luna, GPT 5.6 Sol, Terra, Luna 인리전, 모두 us-east-1(11채널, v2.47.0에 GPT 6.3 Astra를 더했다, ADR-043, env를 아직 배포하지 않아 운영은 10채널 — v2.45.0~v2.46.x는 10채널, v2.45.0에 GPT 5.6 Sol, Terra, Luna를 되살렸다, ADR-040 — v2.44.0은 7채널, v2.44.0에 GPT 6.2 Astra와 GPT 6.2 Sol을 더했다, ADR-039 — v2.43.0은 5채널, v2.43.0에 GPT 5.5와 GPT 5.6 Sol, Terra, Luna를 뺐다, ADR-038 — v2.39.0~v2.42.x는 9채널, v2.39.0에 GPT 5.4를 뺐다 — v2.38.0은 10채널, 그 전에는 세 리전 17채널), 패리티 런과 Claude API Features용 `/anthropic` surface는 `MANTLE_ANTHROPIC_REGION=us-east-1` (ADR-026) |
| Claude Platform on AWS | `aws-external-anthropic.us-east-2.api.aws` + workspace ID 헤더로 호출하는 Anthropic 9채널(v2.49.0에 Claude Opus 5.6과 Claude Sonnet 5.6을 더했다, ADR-045, 2026-12-22 배포, v2.43.0~v2.48.x는 7채널, v2.42.0은 8채널, v2.41.0은 9채널, v2.39.0과 v2.40.0은 8채널, v2.38.x까지 11채널) |
| OpenAI 채널 합계 | 30 = Mantle 인리전 us-east-1 11 + Global CRIS 11 + US CRIS 8(v2.47.0: GPT 6.3 Astra 추가, 세 경로에 1채널씩, ADR-043, env를 아직 배포하지 않아 운영은 27. v2.45.0~v2.46.x: 27 = 10 + 10 + 7, GPT 5.6 Sol, Terra, Luna 복귀, 모델마다 Global CRIS와 Mantle us-east-1 2채널이고 US CRIS 채널은 없다, ADR-040. v2.44.0: 21 = 7 + 7 + 7, GPT 6.2 Astra와 GPT 6.2 Sol 추가, 모델마다 3채널, ADR-039. v2.43.0: 15 = 5 + 5 + 5, GPT 5.5와 GPT 5.6 Sol, Terra, Luna 제외, ADR-038. v2.39.0~v2.42.x: 22 = 9 + 8 + 5, GPT 5.4 제외, ADR-034. v2.38.0: 23 — GPT 6.1 Terra 추가, Mantle us-east-2, us-west-2 채널 8개 제외, GPT 6 Astra 인리전은 us-east-1로 이동, 사용자 결정 2026-10-27, ADR-033. 그 전에는 28 = 17 + 7 + 4), OpenAI 1P direct 경로는 v2.19.1부터 휴면, 비노출이고 v2.43.0부터 남은 모델 스펙이 없다(v2.39.0~v2.42.x는 휴면 4채널, v2.45.0에도 GPT 5.6의 1P 스펙은 되살리지 않았다) |
| 챗봇 | Claude Haiku 5.5(`backend/agent/bedrock.py` `CHAT_MODEL_ID`) + 도구 4개, 후속 질문은 Claude Haiku 5.5(`backend/routers/chat.py`) |
| 인사이트 | Claude Haiku 5.5(`INSIGHTS_MODEL_ID`)이 최근 6시간 KO, EN 요약 작성 |
| AgentCore Memory `BedrockMonitorChatMemory` | 서명 쿠키 비회원과 해시된 로그인 사용자의 대화를 분리하고 30일 보존, IAM 관리형 정책을 backend 태스크 역할에 연결 |
| Bedrock Agent Runtime OptimizePrompt | `/api/prompts/optimize`, `BEDROCK_OPTIMIZE_REGION`(기본 us-east-1) |
| Amazon SES (us-east-1) | 가입 승인 메일을 관리자 주소로 발송 |
| 공식 단가 출처 | Bedrock `ListFoundationModelAgreementOffers`(us-east-1, 파운데이션 모델 20개 — v2.49.0에 Claude Opus 5.6 오퍼 `offer-c24yh67zxp4hm`과 Claude Sonnet 5.6 오퍼 `offer-fzx3gfvft66rs` 추가, v2.47.0과 v2.48.0은 18개로 GPT-6.3 Astra 오퍼 `offer-o2oyxix362ndg` 추가, v2.45.0~v2.46.x는 17개, v2.44.0은 14개), AWS Price List `GetProducts`(us-east-1, Nova 2.0 Lite, v2.46.0부터 Ergo 1.0 Global과 US), `https://platform.claude.com/docs/en/about-claude/pricing.md`(Claude Platform on AWS), `https://developers.openai.com/api/docs/pricing.md`(OpenAI 공식 가격, v2.31.0), PricingSync 태스크만 읽음 (ADR-030) |

### 스케줄 수집

| 스케줄 | 표현식 | 태스크 명령 | 산출물 |
|--------|--------|-------------|--------|
| `AutoProberSchedule` | `rate(5 minutes)` | `python -m auto_prober_runner --once` | 사이클마다 `ProbeRun` 1개 + `probe_results` 63행(GPT 6.3 Astra env를 더한 v2.49.0, 그 env를 배포하지 않은 운영은 2026-12-22부터 60행, v2.48.0은 57행, v2.47.0은 56행, v2.46.0은 53행, v2.45.0은 51행, v2.44.0은 45행, v2.43.0은 39행), 모두 사이클 카테고리(기본 `ANTHROPIC_CP_PROBE_INTERVAL_S=300`, v2.29.1). `600`이면 `_plan_cycle`이 CP 채널을 두 사이클에 한 번 자체 카테고리 순환으로 선택(사이클마다 54행 또는 63행, v2.48.0은 50행 또는 57행, v2.46.0은 46행 또는 53행) |
| `InsightsSchedule` | `rate(5 minutes)` | `python -m insights_runner --window 6h` | `Insight` 행(KO, EN) |
| `ParityRunSchedule` | `rate(12 hours)` | `python -m parity_runner --once` | 모델 × surface 6개 × 피처 20개 실행 증거 셀 |
| `GptBenchSchedule` | `rate(15 minutes)` | `python -m gptbench_runner --once` | GPT 26채널(Mantle 인리전 us-east-1 9 + CRIS 17)을 호스트별 갈래로 동시에 돈다. `cris`(Global, US CRIS 17채널, Bedrock Runtime OpenAI 호환 호스트, 한 갈래)와 Mantle 리전마다 한 갈래인 `mantle-<region>`(`bedrock-mantle.<region>`)이고, 지금은 `mantle-us-east-1` 9 하나다(v2.47.0에 GPT 6.3 Astra의 Global, US, us-east-1 채널을 목록 끝에 더했다, ADR-043, 로그 `GPT bench lanes: cris=17 mantle-us-east-1=9`, 사이클당 260행 — env를 아직 배포하지 않아 운영은 v2.45.0의 23채널이다. v2.45.0은 23채널, `cris=15 mantle-us-east-1=8`, 230행 — GPT 5.6 Terra의 Global, us-east-1 채널을 목록 끝에 되살렸다, ADR-040. v2.44.0은 21채널, `cris=14 mantle-us-east-1=7`, 210행 — GPT 6.2 Astra와 GPT 6.2 Sol을 목록 끝에 더했다, ADR-039. v2.43.0은 15채널, `cris=10 mantle-us-east-1=5`, 150행 — GPT 5.5와 GPT 5.6 Terra를 뺐다, ADR-038. v2.39.0에 첫 채널 GPT 5.4를 뺐다, ADR-034. v2.38.0은 Mantle 인리전 us-east-1 일원화와 GPT 6.1 Terra 편입으로 8, 사용자 결정 2026-10-27. v2.32.1~v2.37.x는 21채널 네 갈래 `cris` 9, `mantle-us-east-1` 6, `mantle-us-east-2` 3, `mantle-us-west-2` 3, v2.32.0은 `cris` 9, `mantle` 12 두 갈래였고, 2026-09-30 GPT 5.4 us-east-2 저하 뒤 사용자 결정으로 리전별로 나눴다). 갈래 안에서는 채널을 하나씩 순차로 측정하고(워밍업 1 + `GPT_BENCH_RUNS` 10회, 같은 호스트 호출은 겹치지 않는다), 호출당 watchdog은 `GPT_BENCH_CALL_TIMEOUT` 90초, 사이클 데드라인 `GPT_BENCH_DEADLINE` 780초는 모든 갈래가 공유한다(넘긴 갈래는 자기 남은 채널만 skip). 끝난 채널은 메인 스레드가 커밋하고, 데드라인 + 호출 상한 + `LANE_JOIN_GRACE_S` 15초(885초, 최선의 상한)가 지나도 도는 갈래는 기다리지 않는다. 큐에 도착한 진행은 모두 저장하고, 진행 중 채널은 끝난 회차를 저장해 `라벨 (run N+)`, 시작하지 못한 채널은 `라벨`로 보고한다 |
| `FeaturesVerifySchedule` | `cron(30 17 * * ? *)` Etc/UTC | `python -m features_runner --once` | 39행 × surface 5개 × 모델 9개(Claude Fable 5.2, Fable 5.1, Opus 5.6, Opus 5.5, Opus 5, Sonnet 5.6, Sonnet 5.5, Sonnet 5, Haiku 5.5 — v2.49.0, ADR-045) = 1,755셀(프로브 1,308 + 사전판정 447, v2.42.0~v2.48.x는 모델 7개 1,365셀 = 프로브 1,042 + 사전판정 323), 매일 17:30 UTC(02:30 KST) |
| `PricingSyncSchedule` | `rate(12 hours)` | `python -m pricing_sync_runner --once` | `price_sync_runs` 1행(`completed`, `partial`, `failed`)과 활성 채널(v2.49.0부터 63채널, v2.48.0은 57채널, v2.47.0은 56채널, v2.46.0은 53채널, v2.45.0은 51채널, v2.44.0은 45채널, v2.43.0은 39채널, v2.42.0은 49채널, v2.41.0은 52채널, v2.39.0은 49채널, 표시 전용 OpenAI 공식 가격 11채널, v2.45.0~v2.46.x는 10채널, v2.44.0은 7채널, v2.43.0은 5채널, v2.42.x까지 9채널 — 러너 로그 `74 active channels`, v2.48.0은 `68`, v2.47.0은 `67`, v2.46.0은 `63`이고 GPT 6.3 Astra env 없이 v2.49.0을 실행하는 운영은 2026-12-22부터 `70`(60 + 10)이다, v2.45.0은 `61`, v2.44.0은 `52`, OpenAI 공식 가격 채널은 v2.31.0부터)마다 변경 없음 관측, 현재 행의 빈 캐시나 긴 컨텍스트 필드 채우기(`enriched`, v2.31.0), 새 `verified` 단가(모든 필드 변화 50% 이하), `pending_review` 행 중 하나, 런 상한 300초, `pg_try_advisory_lock(917350004)`로 런이 겹치지 않게 한다 — 겹치면 두 번째 런은 즉시 exit 1로 끝난다(런 행 없음) (v2.30.0, ADR-030). v2.40.0부터 끝난 런마다 `/pricing`이 보여 주는 값을 함께 저장하고(`summary.snapshot`), `/api/pricing` `changes`가 스냅샷이 있는 최근 두 런을 비교한다(ADR-035) |
| `ExplorerVerifySchedule` | `cron(0 18 * * ? *)` Etc/UTC | `python -m explorer_runner --once` | 모델 탐색 코드 예제(`backend/model_explorer/examples.py`, `/api/explorer/latest`가 보여 주는 함수와 같은 함수)를 예제마다 자식 Python에서 한 번씩 실행한다. v2.49.0은 활성 63채널 109건(v2.48.0은 57채널 95건, v2.47.0은 56채널 92건, v2.46.0은 53채널 89건이고 GPT 6.3 Astra env 없이 v2.49.0을 실행하는 운영은 2026-12-22부터 60채널 106건이다, v2.45.0은 51채널 83건, v2.44.0은 45채널 77건, v2.43.0은 39채널 71건, v2.42.0은 49채널 85건, v2.41.0은 52채널 92건, v2.40.0은 49채널 85건), 동시 4(수동 트리거 `POST /api/explorer/trigger`는 백엔드 서비스 태스크 안에서 돌아 2), 호출당 90초, 실패는 1회 재시도, 런 상한 1,200초. `explorer_runs` 1행과 예제마다 `explorer_results` 1행(`passed`, `failed`, `skipped`)을 남긴다. 매일 18:00 UTC(03:00 KST), FeaturesVerify 뒤 (v2.40.0, ADR-035) |

모든 스케줄 태스크는 backend 이미지를 command override로 쓰고 0.5 vCPU / 1 GB이며, 스케줄러 역할의 `ecs:RunTask` 정책은 태스크 정의 family `:*` 와일드카드를 씁니다(ADR-011). PricingSync는 `bedrock:ListFoundationModelAgreementOffers`와 `pricing:GetProducts`만 허용하는 전용 태스크 역할로 돌며 모델 호출 권한이 없습니다.

### Network

| 리소스 | 역할 |
|--------|------|
| VPC 10.20.0.0/16 (또는 기존 VPC) | 2 AZ, Public, App, Data 서브넷 |
| NAT gateway × 1 | PrivateLink가 없는 엔드포인트(Claude Platform on AWS, Mantle, us-east-1 OpenAI CRIS, PricingSync가 쓰는 us-east-1 Bedrock control plane과 Price List API, `platform.claude.com`, `developers.openai.com`)로 가는 App 서브넷 egress |
| Interface VPC endpoints × 9 | ECR API, ECR Docker, CloudWatch Logs, SSM, SSM Messages, Secrets Manager, KMS, Bedrock Runtime, Bedrock AgentCore |
| Gateway VPC endpoint × 1 | S3 |

### Observability

| 리소스 | 역할 |
|--------|------|
| CloudWatch log groups | `/ecs/{backend,frontend,autoprober,insights,parityrun,gptbench,features,explorer,pricingsync}`, 14일 보존 |
| CloudWatch alarms × 7 | ALB 5xx 비율, ALB 지연, backend, frontend 실행 태스크 수, RDS CPU, 스토리지, 연결 수. 코드에만 있다. Observability 스택은 사용자 결정으로 배포하지 않는다(ADR-046) |
| CloudWatch dashboard `BedrockMonitor-v2` | 그래프 위젯 4개 + 알람 상태 위젯 1개 |
| SNS topic `bedrock-monitor-alarms` | 알람 fan-out |
| RUM (aws-rum-pipeline) | 페이지뷰, 체류 시간, Web Vitals, JS 에러, `NEXT_PUBLIC_RUM_*`는 frontend 빌드 타임 주입 (ADR-024) |

### Security

| 통제 | 위치 |
|------|------|
| 전송 구간 | 뷰어에서 CloudFront는 HTTPS(TLS 1.2_2021), CloudFront에서 ALB는 VPC Origin을 거친 VPC 내부 HTTP 80이며 `edge-stack.ts`가 origin을 `HTTPS_ONLY`로 바꿀 때까지 유지 |
| WAF | 아직 미연결 (Edge 참고) |
| 인증 | JWT bearer(24시간) + bcrypt 비밀번호, 가입은 이메일 username과 관리자 승인 필수(`/admin` 화면, v2.50.0), 로그인과 가입 시도는 접속 주소별로 제한(ADR-046), `/api/admin/*`는 관리자 전용 |
| 시크릿 | Secrets Manager(DB), SSM SecureString(JWT 키, Anthropic 키와 workspace, OpenAI bearer)을 ECS secrets로 주입 |
| 프라이빗 네트워킹 | ALB, RDS, 태스크는 프라이빗 서브넷, AWS API 트래픽은 인터페이스 엔드포인트 경유 |

## CDK 스택

| 스택 | 의존 | 책임 |
|------|------|------|
| Network | 없음 | VPC, NAT gateway, VPC 엔드포인트 |
| Data | Network | RDS, Secrets Manager, SSM 파라미터 |
| Cluster | Network | ECS 클러스터, ECR 저장소, 공유 KMS 키 |
| AgentCore | 없음 | AgentCore Memory, IAM 정책 |
| AppServices | Network, Data, Cluster, AgentCore | frontend, backend Fargate 서비스, 내부 ALB, ALB 로그 |
| Edge | AppServices | CloudFront, alias 인증서, 캐시 정책, CloudFront 로그 |
| Scheduler | Network, Data, Cluster, AgentCore | EventBridge 스케줄 7개, 태스크 정의 7개 |
| Observability | AppServices, Cluster, Data | 알람, 대시보드, SNS 토픽 |

재사용 construct는 `cdk/lib/constructs/`에 있습니다. `fargate-service.ts`(서비스, 타깃 그룹, 오토스케일, 로그 그룹)와 `pinned-image.ts`(`-c backendImage=`, `-c frontendImage=`로 받은 digest 고정 이미지 URI)입니다.

## 핵심 설계 결정

[`docs/decisions/`](./decisions/)의 ADR-001~ADR-045를 참조합니다(012, 014, 015, 016은 결번).

| ADR | 결정 |
|-----|------|
| 001 | 인터넷 대면 ALB 대신 CloudFront VPC Origin |
| 002 | RDS t4g.micro Single-AZ (시계열 손실 허용) |
| 003 | AutoProber를 EventBridge 구동 Fargate 태스크로 분리 |
| 004 | VPC 내부 ALB에서 ECS 구간은 HTTP, 보안 그룹으로 격리 |
| 005 | ACM Private CA 인증서를 ARN으로 주입 |
| 006 | AgentCore Memory만 사용, Runtime은 이연 |
| 007 | CloudFront 경유 SSE: VIEWER_REQUEST only + simulated streaming |
| 008 | CDK TypeScript, VPC Origin 같은 신기능은 L2 construct 우선 |
| 009 | FloatingChat 듀얼 모드 (popup, iframe) |
| 010 | ECR 불변 태그, production `:latest` 금지 |
| 011 | Scheduler IAM `ecs:RunTask`를 태스크 정의 family `:*`로 |
| 013 | 출력 분석: stop reason 분포와 출력 길이 |
| 017 | 모델 카탈로그 축소 (13 → 12) |
| 018 | Fargate 이미지 캐시 버그 우회용 신규 ECR 저장소 `-v2` |
| 019 | OpenAI on Bedrock Mantle 프로바이더 경로 |
| 020 | OpenAI 1P direct 프로바이더 경로 (v2.19.1부터 휴면) |
| 021 | 패리티 런 엔진: 실행 증거 프로브 매트릭스, HTTP 200만으로는 불충분 |
| 022 | Mantle `/anthropic` surface: SigV4 파생 bearer와 IAM 액션 체인 |
| 023 | 패리티 피처 19종 확장: 적용 맵, 정직한 제외, 요청 스냅샷 |
| 024 | 자체 호스팅 SDK와 빌드 타임 `NEXT_PUBLIC_*` 값을 쓰는 RUM 통합 |
| 025 | GPT-5.6 Global CRIS 채널과 채널별 가격 |
| 026 | Claude API Features 매트릭스: 문서 대비 실측 드리프트, Mantle `/anthropic`은 us-east-1 |
| 027 | GPT-6 Astra: 추론 프로파일 전용 OpenAI 모델, US CRIS 유사 리전 `us`, Mantle 인리전은 us-west-2만 |
| 028 | Claude Opus 5.5와 GPT-6 Sol, Luna: CP 점 버전 가드 `_is_point_release_of`, Sol, Luna Mantle 인리전은 us-east-1만, agreement offer 단가 |
| 029 | 대시보드 지표 등급: 48시간 p90/p99 기반 카테고리별 절대 임계치, TPS는 낮은 쪽만 판정, `lib/metricGrade.ts` 단일 출처 |
| 030 | 공식 단가 12시간 자동 동기화와 `model_id` 단위 단가 이력, 프로브 시각 기준 단가로 비용 계산, 50% 안전장치와 관리자 승인 (ADR-025의 소급 재계산 규칙 대체), v2.31.0 부록: 네 번째 출처 OpenAI 요금 문서, 표시 전용 캐시와 긴 컨텍스트 단가, 빈 필드 제자리 채움 `enriched`, v2.31.1 후속: 인용된 참고 자료만 표시, Markdown 머리말 공식 요금 링크, GPT US CRIS = In Region 안내 |
| 031 | `bedrock:<region>:<fm-id>` 키의 서울 in-region Bedrock 채널(client 리전과 model id는 `_bedrock_target`, 채널 `Bedrock ap-northeast-2`, 단가 채널 `inregion:ap-northeast-2`), Claude Sonnet 5.5(Global + CP)와 GPT-6.1 Sol(Global, US, Mantle us-east-1), 짧은 컨텍스트보다 낮은 offer 긴 컨텍스트 단가는 동기화에서 버림(`_plausible_long`), GPT on AWS 벤치 호스트별 갈래 병렬(v2.32.0 CRIS, Mantle 두 갈래, v2.32.1 Mantle 리전마다 한 갈래) |
| 032 | Claude Haiku 5.5(Global, US, CP)와 Claude Sonnet 5.5 US(v2.33.0), Claude Haiku 5.5 긴 컨텍스트 단가(`CLAUDE_LONG_CONTEXT_FAMILIES`, `_long_context_gate`, 프롬프트 길이별 문서 행), Sonnet 5.5 캐시 읽기 인하와 Claude Platform on AWS 셀의 `doc_conflict` 단가 메모, Claude API Features 7번째 대표 모델 Haiku 5.5 |
| 033 | GPT-6.1 Terra(Global, US, Mantle us-east-1)와 OpenAI Mantle 인리전 us-east-1 일원화(v2.38.0, 사용자 결정 2026-10-27: us-east-2, us-west-2 채널 8개 제외, GPT 6 Astra는 us-west-2에서 이동), GPT on AWS 벤치 두 갈래(`cris` 11, `mantle-us-east-1` 8), OpenAI 요금 문서의 캐시 쓰기 열 이름 변경은 후속 |
| 034 | Claude Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5와 GPT 5.4를 모니터링과 모든 화면에서 제외(v2.39.0, 사용자 결정 2026-10-27): 카탈로그에서 12채널을 빼고, 저장 행은 지우지 않고 `visibility.py` 기본 숨김 패턴(벤치, 패리티 조회에도 적용)과 프런트 `EXCLUDED_FAMILIES`로 가린다, 활성 49채널, 벤치 18채널(`mantle-us-east-1` 7) |
| 035 | `/pricing` 이전 동기화 대비 변경(런 스냅샷 `summary.snapshot`, `/api/pricing` `changes`)과 모델 탐색 코드 예제 일일 실행 검증 런 ExplorerVerify, 예제는 백엔드가 만든다(v2.40.0) |
| 036 | Claude Fable 5.2(Global, US, CP, v2.41.0): 활성 52채널, Claude API Features 첫 대표 모델(8종, 1,560셀), 패리티 auto `tool_choice` 마커 `fable-5-2`, 청록 추세 색 |
| 037 | Claude Fable 5 모니터링 제외(사용자 결정 2026-11-10, v2.42.0): 활성 49채널, 저장 행은 괄호까지 넣은 `Claude Fable 5 (` 패턴으로 숨김(`Claude Fable 5`만 쓰면 5.1, 5.2까지 숨는다), Claude API Features 대표 7종(1,365셀), `/api/features/latest`가 카탈로그에 없는 모델의 셀을 뺀다 |
| 038 | Claude Opus 4.8, GPT 5.5, GPT 5.6 Sol, Terra, Luna 모니터링 제외(사용자 결정 2026-11-10, v2.43.0): 활성 39채널, 벤치 15채널(`cris` 10, `mantle-us-east-1` 5, GPT 6.x 세대 묶음 하나), 저장 행은 `Claude Opus 4.8`, `GPT 5.6`, `GPT 5.5` 패턴으로 숨김, CDK 모델 id env 삭제, 휴면 1P 스펙 없음(GPT 5.6은 v2.45.0에 되살렸다, ADR-040) |
| 039 | OpenAI GPT 6.2 Astra, GPT 6.2 Sol 편입(모델마다 Global, US, Mantle us-east-1, v2.44.0, 사용자 요청 2026-11-17): 활성 45채널(OpenAI 21), 벤치 21채널(`cris` 14, `mantle-us-east-1` 7, GPT 6.x 세대 묶음 일곱 열, 1480px부터 한 줄 4열), 모델 id env 두 개를 두 스택에 주입, 오퍼 `offer-i5wczxyjg7weu`, `offer-7vsvjk6xmsl7c`, 추세 색 분홍과 주황 계열, 패리티 마커 변경 없음 |
| 040 | OpenAI GPT 5.6 Sol, Terra, Luna 모니터링 복귀(v2.42.x와 같은 구성 — 모델마다 Global CRIS와 Mantle us-east-1, v2.45.0, 사용자 요청 2026-11-25): 활성 51채널(OpenAI 27), 벤치 23채널(GPT 5.6 Terra를 목록 끝에, `cris` 15, `mantle-us-east-1` 8, GPT 5.x 세대 묶음이 한 열로 복귀), 숨김 패턴 `GPT 5.6`을 빼 저장 행이 다시 보임, 모델 id env 세 개를 두 스택에 다시 주입, GPT-5.6 Sol 프로모션 메모(2026-11-30까지), 추세 색은 새로 고름. GPT 5.5, Claude Opus 4.8, 휴면 1P 스펙, US CRIS 채널은 되살리지 않았다 |
| 041 | Amazon Ergo 1.0을 Bedrock Global, US 교차 리전 프로파일로 추가하고 Nova 2.0 Lite와 Ergo 1.0을 Amazon 묶음으로 표시(v2.46.0, 사용자 요청 2026-12-02): 활성 53채널(Bedrock 19), `FAMILY_ORDER` 19개, Ergo 프로브는 출력 한도 4096토큰 이상, TPS는 출력 토큰 수를 총 응답시간으로 나눈 값, 패리티는 Converse, Chat Completions, Responses(채널당 프로브 32셀), 모델 탐색 예제 89건, 단가 채널 63개(Ergo 단가 출처는 AWS Price List), OptimizePrompt 대상 17개, `/pricing` 표 이름 Amazon, 비용 채널 `Bedrock Amazon`. 새 env, IAM, CDK 변경은 없다. `/gpt-on-aws`와 `/claude-features`에는 넣지 않았다 |
| 042 | Amazon Ergo 1.0을 전용 AWS access key로 호출(v2.46.1, 사용자 요청 2026-12-03): AppServices와 Scheduler가 읽는 사전 생성 SSM SecureString 두 개, Ergo 호출은 모두 이 키로 서명하고 OpenAI 호환 경로는 이 키에서 만든 단기 bearer를 쓴다. 기본 자격으로 대체하지 않고 `disabled`로 설정하면 쓰지 않는다 |
| 043 | OpenAI GPT 6.3 Astra 편입(Global, US, Mantle us-east-1, v2.47.0, 사용자 요청 2026-12-11): 활성 56채널(OpenAI 30), `_OPENAI_MODEL_SPECS`와 `FAMILY_ORDER` GPT 묶음의 첫 항목(패밀리 20개), 벤치 26채널(GPT 6.3 Astra를 목록 끝에, `cris` 17, `mantle-us-east-1` 9, GPT 6.x 세대 여덟 열, 1480px부터 4 + 4), 두 스택에 model id env 하나, 오퍼 `offer-o2oyxix362ndg`(GPT 6.2 Astra와 같은 단가), 모델 탐색 예제 92건, 단가 채널 67개, 연두 계열 추세 색, 패리티 마커 변경 없음. **env를 아직 배포하지 않았다**: 2026-12-11, 2026-12-18, 2026-12-21에 세 채널이 429였고 적용된 할당량이 0 TPM이라, 할당량이 생길 때까지 운영에는 이 3채널이 등록되지 않는다(코드는 2026-12-19에 배포한 v2.48.0 이미지에 있다) |
| 044 | Claude Opus 5.5 서울 in-region 채널(`bedrock:ap-northeast-2:anthropic.claude-opus-5-5`, v2.48.0, AWS 발표와 사용자 요청 2026-12-18): 활성 57채널(Bedrock 20 = Global 8 + US 9 + 서울 in-region 3), 서울 in-region 블록의 첫 항목, 오퍼 `offer-7sp77cpl4rveu`의 Standard 단가(2026-12-18부터 리전 접두가 없는 rate card, 입력 4.4, 출력 22 USD per 1M tokens, US 채널과 같은 값)를 `/pricing` Claude Opus 5.5 행의 In Region 칸에 표시, 모델 탐색 예제 95건, 단가 채널 68개, 패리티는 Converse와 InvokeModel(40셀, 프로브 23셀), 추세 색 `#ff3385`, 새 env, IAM, CDK 리소스 없음, 패리티 규칙 변경 없음. **2026-12-19에 배포했다**: v2.46.1의 `cdk/`로 배포해 GPT 6.3 Astra env가 없고 그때 운영은 54채널이었다 |
| 045 | Claude Opus 5.6과 Claude Sonnet 5.6 편입(Global, US, Claude Platform on AWS, v2.49.0, AWS 발표와 사용자 요청 2026-12-21): 활성 63채널(Bedrock 24 = Global 10 + US 11 + 서울 in-region 3, Claude Platform on AWS 9), `FAMILY_ORDER`에서 각각 같은 계열의 5.5 바로 앞(패밀리 22개), 서울 in-region 채널 없음, 오퍼 `offer-c24yh67zxp4hm`(Opus 5.6)과 `offer-fzx3gfvft66rs`(Sonnet 5.6), 두 모델 모두 5.5와 같은 단가, 모델 탐색 예제 109건, 단가 채널 74개, `/pricing` 참고 자료 25개, Claude API Features 대표 9모델(1,755셀, 두 모델 모두 Mantle 측정 불가), 패리티 런 2,720셀(forced `tool_choice`가 400이라 두 모델을 `_NO_FORCED_TOOL_CHOICE_MARKERS`에 더했다), OptimizePrompt 대상 21개, 추세 색 여섯 개, Converse의 일반 거절 문구는 `inconclusive`로 기록(`engine.is_generic_model_rejection`), 새 env, IAM 구문, CDK 변경, DB 스키마 변경 없음. **2026-12-22에 배포했다**: v2.46.1의 `cdk/`로 배포해 GPT 6.3 Astra env가 없고 운영은 60채널이다 |

## 운영

- **배포**: [`docs/runbooks/deploy.md`](./runbooks/deploy.md)
- **롤백**: [`docs/runbooks/rollback.md`](./runbooks/rollback.md)
- **장애 대응**: [`docs/runbooks/troubleshooting.md`](./runbooks/troubleshooting.md)
- **검증**: `make verify`가 CDK lint, typecheck, 테스트, synth 뒤 ruff, pytest, frontend tsc, vitest를 실행합니다.

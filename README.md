# Amazon Bedrock LLM Monitor

![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)
[![Version](https://img.shields.io/badge/version-2.49.0-blue.svg)](CHANGELOG.md)
[![Build](https://img.shields.io/badge/build-CDK%20%7C%20Docker-success)](docs/runbooks/deploy.md)
<a href="#english"><img src="https://img.shields.io/badge/lang-English-blue.svg" alt="English"></a>
<a href="#korean"><img src="https://img.shields.io/badge/lang-한국어-red.svg" alt="Korean"></a>

A real-time observability dashboard for Amazon Bedrock, Anthropic CP on AWS and OpenAI GPT on Bedrock LLM channels — speed, throughput, reliability, cost, and output quality.

Amazon Bedrock, Anthropic CP on AWS, OpenAI GPT on Bedrock LLM 채널의 응답 속도·처리량·신뢰성·비용·출력 품질을 실시간으로 모니터링하는 대시보드입니다.

---

<a id="english"></a>

# English

## Overview

Amazon Bedrock LLM Monitor is a production-grade observability platform that continuously probes 63 LLM channels (24 Bedrock, 9 Anthropic CP on AWS, 30 OpenAI GPT on Bedrock; 54 in production since 2026-12-19, where v2.49.0 and the GPT-6.3 Astra env are not deployed, see the production status below) across Bedrock Global / US inference profiles (including Claude Opus 5.6 and Claude Sonnet 5.6, v2.49.0, Claude Opus 5.5, v2.27.0, Claude Sonnet 5.5 Global, v2.32.0, and US, v2.33.0, Claude Haiku 5.5, v2.33.0, Claude Fable 5.2, v2.41.0, and Amazon Ergo 1.0, v2.46.0, as `global.amazon.ergo-1.0` called from ap-northeast-2 and `us.amazon.ergo-1.0` called from us-east-1), Seoul in-region on-demand Claude Opus 5 and Sonnet 5 (v2.32.0) and Claude Opus 5.5 (v2.48.0), Anthropic CP on AWS, and OpenAI GPT via the Bedrock Mantle in-region endpoint in us-east-1 (Path 4; one Mantle region for every model since v2.38.0) plus Bedrock Global cross-region profiles for GPT-6 Astra, Sol and Luna, GPT-6.1 Sol and GPT-6.1 Terra, GPT-6.2 Astra and GPT-6.2 Sol, and GPT-6.3 Astra and US cross-region profiles for the same eight models (v2.20.0, v2.25.0, v2.27.0, v2.32.0, v2.38.0, v2.44.0, v2.47.0), and for GPT-5.6 Sol, Terra and Luna the Mantle in-region endpoint and the Global cross-region profile (back in v2.45.0, no US profile channel). Claude Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5 and GPT 5.4 left monitoring and every page in v2.39.0, Claude Fable 5 in v2.42.0, and Claude Opus 4.8, GPT 5.5 and GPT 5.6 (Sol, Terra, Luna) in v2.43.0; GPT 5.6 came back in v2.45.0. Amazon Nova 2.0 Lite and Amazon Ergo 1.0 form the Amazon group since v2.46.0, and Ergo 1.0 is on every page except GPT on AWS and Claude API Features (ADR-041). (An OpenAI 1P direct path — Path 5 — exists in code but is dormant/hidden as of v2.19.1, with no model spec left since v2.43.0.) It surfaces latency (TTFT, total, server), throughput (TPS), output token distribution, stop-reason patterns, multi-channel reliability, 30-day cost projections, and official unit prices synced every 12 hours — all behind a Next.js dashboard with eleven monitoring views.

**Production status (2026-12-21).** v2.47.0 adds OpenAI GPT-6.3 Astra on three channels: the Global and US cross-region profiles and Bedrock Mantle in us-east-1. Its code is in the production image, but its model id env (`BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID`) is not deployed, so the three channels are not registered. All three channels returned HTTP 429 on 2026-12-11, because this account's applied Service Quotas for GPT-6.3 Astra are 0 TPM (`L-490FC1B8` cross-region in us-east-1 for the US channel, `L-1A0A5807` global cross-region in ap-northeast-2 for the Global channel, which is called from Seoul); the Mantle us-east-1 channel returned 429 as well, for a cause not found yet. A recheck on 2026-12-18 returned 429 on all three channels again while GPT-6.2 Astra answered 200 on the same three paths; both applied quotas were still 0 and no increase had been requested. GPT-6.3 Astra stays on hold by the user's decision of that day. A third check on 2026-12-21 (21:42 UTC) returned 429 on all three channels again, with both applied quotas still 0 and no increase request.

v2.48.0 adds the Seoul in-region channel of Claude Opus 5.5 (`bedrock:ap-northeast-2:anthropic.claude-opus-5-5`). AWS [announced](https://aws.amazon.com/ko/about-aws/whats-new/2026/12/bedrock-claude-opus-5-5-seoul/) in-region support for the model in Seoul on 2026-12-18. The same day the Seoul model list showed it as on-demand, and one streaming call returned its first token after 467 ms. This version was deployed on 2026-12-19 (image `v64a9bee`), and right after the deployment the catalog endpoint returned 54 channels with the new key.

v2.49.0 adds Claude Opus 5.6 and Claude Sonnet 5.6 on six channels. Each model has a Bedrock Global cross-region profile called from ap-northeast-2 (`global.anthropic.claude-opus-5-6`, `global.anthropic.claude-sonnet-5-6`), a Bedrock US cross-region profile called from us-east-1 (`us.anthropic.claude-opus-5-6`, `us.anthropic.claude-sonnet-5-6`) and a Claude Platform on AWS channel (`anthropic:claude-opus-5-6`, `anthropic:claude-sonnet-5-6`). AWS [announced](https://aws.amazon.com/ko/about-aws/whats-new/2026/12/claude-sonnet-opus-5-6-aws/) both models on Amazon Bedrock and Claude Platform on AWS on 2026-12-21. The same day the four Bedrock profiles answered a streaming Converse call with 200 (first token after 0.91 to 1.27 s) and both Claude Platform on AWS model ids answered 200. Neither model has a Seoul in-region channel: the model lists of ap-northeast-2 and us-east-1 show both with the inference-profile type only. This version is in the code and was not deployed as of 2026-12-21. It needs no new env, IAM statement, CDK change or DB schema change, so an image deployment registers the six channels.

Production runs v2.48.0 with 54 channels (20 Bedrock, 7 Anthropic CP on AWS, 27 OpenAI GPT on Bedrock) until v2.49.0 is deployed and the GPT-6.3 Astra quota exists, and no latency has been measured for GPT-6.3 Astra. A deployment of v2.49.0 without the GPT-6.3 Astra env gives 60 channels (24 Bedrock, 9 Anthropic CP on AWS, 27 OpenAI GPT on Bedrock). The frontend runs v2.48.1 since 2026-12-19 (a display change of the trend charts, deployment record `docs/reviews/2026-12-19-v2481-deployment.md`), and the backend and the scheduled tasks keep the v2.48.0 image. The channel, bench, example and price counts in this README are those of the v2.49.0 code unless a sentence says otherwise ([ADR-043](docs/decisions/ADR-043-gpt-6-3-astra.md), [ADR-044](docs/decisions/ADR-044-claude-opus-5-5-seoul-in-region.md), [ADR-045](docs/decisions/ADR-045-claude-opus-5-6-and-sonnet-5-6.md), `docs/runbooks/deploy.md` §5-20, §5-21, §5-23, deployment record `docs/reviews/2026-12-19-v248-deployment.md`).

The system runs on AWS ECS Fargate (CDK-managed, 8 stacks), with EventBridge Scheduler driving 5-minute round-robin workload probes across six prompt categories and a 12-hourly sync of official unit prices. A built-in chatbot (Claude Haiku 5.5 with four Bedrock tools) lets you query the time-series data conversationally.

![Dashboard overview: channel counts, workload filter, latest model status and AI insights](docs/images/ui/dashboard-en.png)

## Architecture

The infographic and the diagram show the production deployment as of 2026-12-19 (v2.48): 54 channels in 19 model families, with the Seoul in-region channel of Claude Opus 5.5. v2.47.0 (GPT-6.3 Astra, three more channels and a twentieth family) is in the code and its env is not deployed, so it is not in the figures. v2.49.0 (Claude Opus 5.6 and Claude Sonnet 5.6, six more channels and two more families) is in the code and was not deployed as of 2026-12-21, so its six channels are not in the figures either. The scheduled-task table below gives the numbers of the v2.49.0 code with the production numbers under it. [`docs/architecture.md`](docs/architecture.md) has the component tables and the design decisions behind them.

### At a glance

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture/infographic-en-dark.png">
  <img src="docs/images/architecture/infographic-en-light.png" alt="Amazon Bedrock LLM Monitor at a glance: 54 monitored channels across 19 model families, seven scheduled Fargate tasks and their cadence, six workload categories and eleven monitoring pages">
</picture>

The 54 channels of the infographic are 19 model families, each called through up to four paths: Claude Platform on AWS, a Bedrock Global cross-region profile, a Bedrock US cross-region profile and an in-region endpoint (Seoul on-demand for Claude Opus 5.5, Opus 5 and Sonnet 5, Bedrock Mantle in us-east-1 for GPT). GPT-6.3 Astra, the twentieth family with three channels in v2.47.0, is not in the infographic: its env is not deployed. Claude Opus 5.6 and Claude Sonnet 5.6, two families with six channels in v2.49.0, are not in it either: v2.49.0 was not deployed as of 2026-12-21. Vector versions: [light](docs/images/architecture/infographic-en-light.svg), [dark](docs/images/architecture/infographic-en-dark.svg).

### System diagram

![Production architecture: users reach CloudFront, a VPC Origin and an internal ALB in front of two ECS Fargate services; EventBridge Scheduler runs seven Fargate tasks that call Bedrock Runtime, Bedrock Mantle and Claude Platform on AWS and write to RDS PostgreSQL](docs/images/architecture/architecture-en.png)

[Vector version](docs/images/architecture/architecture-en.svg). The diagram leaves out the S3 access-log buckets, the KMS keys and the RUM pipeline.

- **Request path.** A browser or the installed PWA reaches CloudFront over HTTPS. CloudFront goes through a VPC Origin to an internal ALB, which sends `/api/*` to the backend service (FastAPI, port 8000) and everything else to the frontend service (Next.js, port 3000). Both services run on ECS Fargate in private subnets and scale from 1 to 3 tasks on CPU.
- **Collection path.** EventBridge Scheduler starts seven one-shot Fargate tasks from the backend image. Each task calls the model endpoints and writes its rows to RDS PostgreSQL. The backend serves those rows from the database, so the dashboard keeps answering while a task is running or has failed.
- **Model endpoints.** Bedrock Runtime in Seoul is reached through a VPC endpoint. It serves the Claude Global profiles, the Amazon Ergo 1.0 Global profile, the Seoul in-region models (Claude Opus 5 and Sonnet 5, and Claude Opus 5.5 since v2.48.0), the GPT Global profiles and the Claude Haiku 5.5 calls of the chatbot and the insights task. Bedrock Runtime in us-east-1 (Claude, Nova, Ergo and GPT US profiles), Bedrock Mantle in us-east-1 (GPT in-region and the `/anthropic` surface) and Claude Platform on AWS in us-east-2 are reached through the NAT gateway.
- **Prices.** PricingSync reads four official sources every 12 hours: the Bedrock agreement offers and the AWS Price List API in us-east-1, and the Anthropic and OpenAI pricing pages outside AWS.
- **State and secrets.** All monitoring data is in one RDS PostgreSQL 16 instance (t4g.micro, Single-AZ). The API keys and the JWT key are SSM Parameter Store SecureStrings, the database credentials are in Secrets Manager, and chatbot conversations stay in AgentCore Memory for 30 days.

### Scheduled tasks

| Task | Schedule | What it does | Output per run |
|------|----------|--------------|----------------|
| AutoProber | every 5 minutes | One streaming call to each of the 63 channels with the cycle's workload category | 63 `probe_results` rows |
| Insights | every 5 minutes | Claude Haiku 5.5 summarises the last 6 hours | one insight in Korean and English |
| GptBench | every 15 minutes | TTFB and TTFT on the 26 GPT channels, 10 runs each after a warm-up call | 260 bench rows |
| ParityRun | every 12 hours | Probes each model on up to 6 API surfaces and 20 features with execution evidence | one parity run |
| PricingSync | every 12 hours | Reads the 4 official price sources for 74 price channels (63 active channels and 11 OpenAI official prices) | one price sync run; a change above 50% waits for admin approval |
| FeaturesVerify | daily at 17:30 UTC | 39 Claude API feature rows on 5 surfaces for 9 representative models | 1,755 cells |
| ExplorerVerify | daily at 18:00 UTC | Runs every Model Explorer code example | 109 example results |

These are the numbers of the v2.49.0 code with the GPT-6.3 Astra env. Production runs v2.48.0 without that env since 2026-12-19: 54 channels and 54 rows per AutoProber cycle, 23 GPT bench channels and 230 bench rows, 64 price channels (54 active channels and 10 OpenAI official prices) and 92 example results. These numbers were read from production after the deployment (deployment record `docs/reviews/2026-12-19-v248-deployment.md`). A FeaturesVerify run in production covers 7 representative models and 1,365 cells. A deployment of v2.49.0 without the GPT-6.3 Astra env gives 60 channels and 60 rows per AutoProber cycle, 70 price channels (60 active channels and 10 OpenAI official prices), 9 representative models and 1,755 cells, and 106 example results.

### CDK stacks

| Stack | What it owns |
|-------|--------------|
| Network | VPC (or an existing VPC given in the CDK context), NAT gateway, VPC endpoints |
| Data | RDS PostgreSQL, Secrets Manager secret, SSM parameters |
| Cluster | ECS cluster, ECR repositories, shared KMS key |
| AgentCore | AgentCore Memory and its IAM policy |
| AppServices | frontend and backend Fargate services, internal ALB |
| Edge | CloudFront distribution, VPC Origin, cache policies |
| Scheduler | 7 EventBridge schedules and their task definitions |
| Observability | CloudWatch alarms and dashboard, SNS topic |

The infographic and the diagram are generated by [`scripts/readme-art/build.sh`](scripts/readme-art/build.sh). Rerun it when a channel, task or page count changes. It was last rerun on 2026-12-19 for v2.48.0 in production (54 channels). The GPT-6.3 Astra env is not deployed, so that family is not drawn. v2.49.0 was not deployed as of 2026-12-21, so Claude Opus 5.6 and Claude Sonnet 5.6 are not drawn either.

## Features

- **Faster model comparison** — compact rows or detailed cards, family collapse and comparison, named attention channels and a fixed comparison dock. Search, period, workload and selections remain shareable in the URL.
- **Visitor counts** — the footer shows browsers active within 90 seconds and persistent total visits, including an opening balance of 10,000. Refreshes and multiple tabs share one signed visitor identity; counts update every 30 seconds while visible and online.
- **Installable on iPhone/iPad (PWA)** — open the dashboard in Safari, Share → "Add to Home Screen" for a full-screen standalone app (v2.21.0).
- **Real-time auto-probing** — EventBridge Scheduler fires a Fargate task every 5 minutes that round-robins six workload categories (chat-short, reasoning, code-gen, summarize, structured, translate) across all 63 monitored channels (54 in production since 2026-12-19, without the six Claude Opus 5.6 and Claude Sonnet 5.6 channels of v2.49.0, which is not deployed, and without the three GPT-6.3 Astra channels whose env is not deployed). The 9 Claude Platform on AWS channels (7 in production) are probed every cycle with the same category as every other channel (v2.29.1 reverted the v2.29.0 10-minute cadence); setting `ANTHROPIC_CP_PROBE_INTERVAL_S=600` switches them to every other cycle with their own category rotation, an operational lever if the monthly usage cap returns. Amazon Ergo 1.0 always reasons before it answers, so its probes send an output limit of at least 4096 tokens and its TPS is output tokens divided by total response time (v2.46.0, ADR-041).
- **Eleven analytical pages** — Dashboard (latency / TPS trends), Model Explorer (per-model cards with Converse/InvokeModel/Messages/Responses code examples), Parity Run (model × API-surface × feature evidence matrix), Cost (30-day projection + channel comparison, each probe priced at the unit price in effect at its time), Unit Prices (Standard input/output price per model family and channel, prompt-caching and long-context prices (GPT and, since v2.33.0, Claude Haiku 5.5), the OpenAI official price beside the AWS Bedrock channels, numbered source footnotes and CSV / Markdown / JSON download, v2.30.0, v2.31.0), Reliability (success rate per family/channel + error buckets), Efficiency (weighted 0-100 score), Analysis (stop-reason distribution + output-length histograms), Prompts (set CRUD + Bedrock OptimizePrompt), GPT on AWS (26-channel TTFB/TTFT bench over Bedrock Mantle us-east-1 and cross-region profiles — GPT-6 Astra/Sol/Luna, GPT-6.1 Sol and GPT-6.1 Terra, GPT-6.2 Astra and GPT-6.2 Sol, GPT-5.6 Terra again since v2.45.0, and GPT-6.3 Astra in v2.47.0, whose env is not deployed, so production measures 23 channels; 15-min cycles, one lane per host in parallel since v2.32.1: cross-region plus each Mantle region, two lanes since v2.38.0), Claude API Features (documented feature × endpoint × model evidence matrix with doc-drift detection).
- **Unit prices from official sources** — the Unit Prices page (`/pricing`) lists the Standard input and output price per 1M tokens of every active model family in three tables, Anthropic Claude, OpenAI and Amazon (Nova 2.0 Lite and Ergo 1.0 since v2.46.0; the table was titled Amazon Nova before), with the columns Claude Platform on AWS (Claude) or OpenAI official price (GPT), AWS Bedrock - Global CRIS, AWS Bedrock - US CRIS and AWS Bedrock - In Region (Seoul Claude Opus 5 and Sonnet 5 since v2.32.0, Claude Opus 5.5 since v2.48.0). A second line in each cell shows the prompt-caching prices (cache read, cache write and the Claude 1-hour cache write), and a third line on GPT rows and on Claude Haiku 5.5 rows (prompts over 100K tokens, v2.33.0) shows the long-context prices (v2.31.0). Each price carries a numbered footnote to its source, and the page links the reference list and downloads as CSV, Markdown or JSON. A scheduled PricingSync task reads the Bedrock agreement-offer rate cards, the AWS Price List API (Nova 2.0 Lite and Ergo 1.0), Anthropic's pricing page and OpenAI's pricing page every 12 hours; a change above 50% on any price waits for admin approval. Cost and efficiency figures use the input and output price in effect at each probe's time; the cache, long-context and OpenAI official prices are shown for reference. The page and every download state that the list is reference information compiled from public sources, not an official AWS statement (v2.30.0, v2.31.0, ADR-030).
- **Graded model-card metrics** — on the dashboard, each card's TTFT, total latency and TPS value turns blue (normal), amber ▲ (warning) or rose ◆ (critical) against per-workload-category thresholds derived from 48 h of production p90/p99 (TPS is graded only on the low side); a legend expands into the full threshold table, and values carry a `data-grade` attribute and screen-reader descriptions (v2.28.0, ADR-029).
- **12-hourly parity sweep** — a scheduled Fargate task probes every model × API surface × feature cell (6 surfaces × 20 features) with execution evidence (tool-canary round-trip, JSON validity, cached-token counts, stream deltas) — HTTP 200 alone never counts as supported.
- **Daily Claude API Features sweep** — a scheduled Fargate task (daily at 17:30 UTC, 02:30 KST, v2.29.0) runs the 39-row catalog (= 33 documented features + 4 core Messages + Models API 1 + strict_tool_use split 1) against Claude Platform on AWS, Bedrock Mantle `/anthropic`, and Bedrock runtime (Messages API + InvokeModel + Converse) for 9 representative models (Claude Fable 5.2, Fable 5.1, Opus 5.6, Opus 5.5, Opus 5, Sonnet 5.6, Sonnet 5.5, Sonnet 5, Haiku 5.5 — 1,755 cells per run since v2.49.0; 7 models and 1,365 cells in v2.42.0 to v2.48.x, which production runs), surfacing a documentation-drift banner when observed behavior disagrees with the documented availability.
- **Multi-channel comparison** — Same model family invoked through Bedrock Global, Bedrock US, Anthropic CP on AWS (Path 3 External), and OpenAI GPT via Bedrock Mantle (Path 4) in parallel for true apples-to-apples evaluation.
- **Public AI insights** — read and refresh the latest Haiku 5.5 analysis without login. Open the full analysis in a movable floating window, switch to full screen and restore its size.
- **AI chatbot with tools** — Claude Haiku 5.5 chatbot answers natural-language questions over the time-series store using four custom Bedrock tools; dynamic follow-up suggestions generated by Haiku 5.5 per turn. No sign-in is needed; guest and member conversations stay separate.
- **Mobile-responsive UI** — one shared header with a hamburger menu on narrow screens; the same URLs adapt purely by viewport width (v2.16.0).
- **CDK-managed infrastructure** — Eight TypeScript stacks (Network, Data, Cluster, AgentCore, AppServices, Edge, Scheduler, Observability) with reusable L3 constructs, immutable ECR tags, and idempotent lifespan migrations.

## Screenshots

| Dashboard: graded model cards | Dashboard: trend charts |
| --- | --- |
| ![Model cards with TTFT, latency and TPS graded blue, amber and rose](docs/images/ui/dashboard-cards-en.png) | ![TTFT and latency trend lines per channel](docs/images/ui/dashboard-trend-en.png) |
| **GPT on AWS** | **Claude API Features** |
| ![GPT 6.x TTFB, TTFT and GAP scorecards per channel](docs/images/ui/gpt-on-aws-en.png) | ![Per-endpoint health cards and the feature by endpoint evidence matrix](docs/images/ui/claude-features-en.png) |
| **Parity Run** | **Cost** |
| ![Provider health cards and the model by API surface parity matrix](docs/images/ui/parity-en.png) | ![24-hour cost, 30-day projection and channel comparison](docs/images/ui/cost-en.png) |
| **Reliability** | **Unit Prices** |
| ![Per-family success rate and latency across channels](docs/images/ui/reliability-en.png) | ![Unit Prices: per-model input / output, prompt-caching and GPT long-context prices by channel with footnoted official sources](docs/images/ui/pricing-en.png) |

Captured from production on 2026-12-19 (v2.48.0, dark theme, 1440x900) with [`scripts/readme-art/capture.js`](scripts/readme-art/capture.js). The model-card capture uses the Cards view of the dashboard, which opens in the Compact view. The GPT on AWS capture has an empty GPT 6.3 Astra column: the page lists the family and its env is not deployed. Korean UI captures use the `-ko.png` suffix in the same directory.

## Prerequisites

- AWS account with administrator credentials in `ap-northeast-2` (Seoul)
- Node.js >= 20.9 and npm (CDK)
- Python >= 3.11 (backend)
- Docker (image build for backend and frontend)
- PostgreSQL 16 (local development only)
- ACM certificate for the internal ALB listener (issued in the deploy region)
- ACM certificate in `us-east-1` for the CloudFront alternate domain (`monitorDomain` / `monitorCertArn` context)
- An Anthropic API key + workspace ID for the CP on AWS channel
- An Amazon Bedrock long-term API key for the OpenAI GPT channels

## Installation

```bash
# 1. Clone the repository
git clone https://github.com/whchoi98/model-monitoring.git
cd model-monitoring

# 2. Install dependencies and verify the toolchain
python3 -m pip install -r backend/requirements.txt
(cd frontend && npm ci)
make verify

# 3. Pre-create the SSM SecureString secrets (one-time, manual)
#    The backend service loads all five as ECS secrets and the scheduled tasks all but the
#    admin password, so each must exist before the first deploy
#    AWS_REGION pins the AWS CLI and CDK to the deploy region (CDK takes the stack region from it)
export AWS_REGION=ap-northeast-2
aws ssm put-parameter --name /bedrock-monitor/jwt-secret-key --type SecureString \
  --value "$(openssl rand -base64 48)"
aws ssm put-parameter --name /bedrock-monitor/anthropic-api-key --type SecureString \
  --value "<your Anthropic API key>"
aws ssm put-parameter --name /bedrock-monitor/anthropic-workspace-id --type SecureString \
  --value "<your Anthropic workspace ID>"
aws ssm put-parameter --name /bedrock-monitor/openai-api-key --type SecureString \
  --value "<your Amazon Bedrock long-term API key>"
aws ssm put-parameter --name /bedrock-monitor/seed-admin-password --type SecureString \
  --value "<initial admin password>"
# Dedicated AWS access key for Amazon Ergo 1.0 (v2.46.1). Both parameters must exist or no task starts.
# Store "disabled" in both to call Ergo with the task role like every other Bedrock channel.
aws ssm put-parameter --name /bedrock-monitor/ergo-aws-access-key-id --type SecureString --value "disabled"
aws ssm put-parameter --name /bedrock-monitor/ergo-aws-secret-access-key --type SecureString --value "disabled"

# 4. Create the ECR repositories (one-time)
#    cdk/cdk.json pins this deployment's existingVpcId, appSubnetIds, dataSubnetIds and
#    albCertificateArn in its context: replace them for your account, or remove the three
#    VPC keys to let the Network stack create a new VPC
REGION=ap-northeast-2
ACCT=$(aws sts get-caller-identity --query Account --output text)

#    bedrock-monitor-backend-v2 is not managed by CDK (ADR-018)
aws ecr create-repository --repository-name bedrock-monitor-backend-v2 \
  --image-tag-mutability IMMUTABLE --region $REGION

#    bedrock-monitor-frontend is created by the Cluster stack (CDK also deploys its Network dependency)
(cd cdk && npx cdk bootstrap aws://$ACCT/$REGION && npx cdk deploy BedrockMonitor-Cluster)

# 5. Build and push container images to ECR (immutable tag — never use :latest in production)
TAG="v$(date +%s)"

aws ecr get-login-password --region $REGION \
  | docker login --username AWS --password-stdin $ACCT.dkr.ecr.$REGION.amazonaws.com

docker build --no-cache --pull --platform linux/arm64 -t bedrock-monitor-backend:$TAG backend/
docker tag bedrock-monitor-backend:$TAG \
  $ACCT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-backend-v2:$TAG
docker push $ACCT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-backend-v2:$TAG

#    RUM build args are optional: empty values build an image with RUM collection disabled
docker build --no-cache --pull --platform linux/arm64 \
  --build-arg NEXT_PUBLIC_RUM_ENDPOINT="$NEXT_PUBLIC_RUM_ENDPOINT" \
  --build-arg NEXT_PUBLIC_RUM_API_KEY="$NEXT_PUBLIC_RUM_API_KEY" \
  -t bedrock-monitor-frontend:$TAG frontend/
docker tag bedrock-monitor-frontend:$TAG \
  $ACCT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-frontend:$TAG
docker push $ACCT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-frontend:$TAG

#    Pin both images by digest, with the full registry host in the URI
BE_DIGEST=$(aws ecr describe-images --region $REGION --repository-name bedrock-monitor-backend-v2 \
  --image-ids imageTag=$TAG --query 'imageDetails[0].imageDigest' --output text)
FE_DIGEST=$(aws ecr describe-images --region $REGION --repository-name bedrock-monitor-frontend \
  --image-ids imageTag=$TAG --query 'imageDetails[0].imageDigest' --output text)
BACKEND_IMAGE="$ACCT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-backend-v2@$BE_DIGEST"
FRONTEND_IMAGE="$ACCT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-frontend@$FE_DIGEST"

# 6. Deploy the eight CDK stacks with the pinned images
cd cdk
npx cdk deploy --all \
  -c albCertificateArn="arn:aws:acm:ap-northeast-2:ACCOUNT:certificate/UUID" \
  -c monitorDomain="monitor.example.com" \
  -c monitorCertArn="arn:aws:acm:us-east-1:ACCOUNT:certificate/UUID" \
  -c alarmEmail="ops@example.com" \
  -c backendImage="$BACKEND_IMAGE" \
  -c frontendImage="$FRONTEND_IMAGE"
```

Always pass `-c backendImage` and `-c frontendImage`. Without them, the AppServices and Scheduler stacks synthesize the legacy `:latest` image, and deploying that template rolls the services back to an old image. A URI without the registry host resolves to Docker Hub, and the image pull fails. For later releases, build and push a new tag as in step 5, then deploy only the two stacks that run the images (`--exclusively` leaves their dependency stacks untouched):

```bash
cd cdk
npx cdk deploy --exclusively BedrockMonitor-AppServices BedrockMonitor-Scheduler --require-approval never \
  -c albCertificateArn="arn:aws:acm:ap-northeast-2:ACCOUNT:certificate/UUID" \
  -c backendImage="$BACKEND_IMAGE" \
  -c frontendImage="$FRONTEND_IMAGE"
```

See `docs/runbooks/deploy.md` for the full step-by-step procedure including post-deploy verification.

## Usage

```bash
# Verify the dashboard endpoint
curl https://<your-cloudfront-domain>/api/auto-probe/status
# {"is_running":true,"last_run_time":"...","next_run_time":"...","interval_seconds":300}

# Inspect the latest 63-model probe results
curl https://<your-cloudfront-domain>/api/auto-probe/latest

# Filter by workload category
curl "https://<your-cloudfront-domain>/api/auto-probe/latest?category=code-gen"

# Unit prices (official sources, synced every 12 hours) and a CSV download
curl -s https://<your-cloudfront-domain>/api/pricing | jq '{last_sync, pending_review, families: (.families | length)}'
curl -OJ "https://<your-cloudfront-domain>/api/pricing/export?format=csv&lang=en"

# Authenticate and run a manual probe (SSE stream)
TOKEN=$(curl -sX POST https://<your-cloudfront-domain>/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"<your seed password>"}' | jq -r .access_token)

curl -N -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -X POST https://<your-cloudfront-domain>/api/probes/run \
  -d '{"model_ids":["global.anthropic.claude-haiku-5-5"],"prompt":"hello","max_tokens":50}'
```

## iPhone / iPad App (PWA)

The dashboard installs as a full-screen standalone app on iPhone and iPad — no App Store required (v2.21.0).

**Install**: open the dashboard in Safari → Share → "Add to Home Screen". The installed app keeps its own login session separate from Safari, so sign in once inside the app for authenticated features.

**How it is implemented** (all paths under `frontend/`):

| Piece | File | Notes |
|-------|------|-------|
| Web app manifest | `src/app/manifest.ts` | Served by Next.js at `/manifest.webmanifest` (`display: standalone`, dark theme/background colors) |
| App icons | `src/app/icon.png` (512), `src/app/apple-icon.png` (180), `public/icons/*` | Next.js file conventions auto-inject the icon `<link>` tags; `public/icons` carries the manifest set including Android `maskable` variants (art scaled into the 80% safe zone). Regenerated with a Pillow script (1024 px master → LANCZOS downscale) |
| iOS meta tags | `src/app/layout.tsx` | `metadata.appleWebApp` (capable, black-translucent status bar, app title) + a separate `viewport` export with `viewport-fit=cover` |
| Safe areas | `src/app/globals.css` | Applied only under `@media (display-mode: standalone)`: the sticky header gains `env(safe-area-inset-top)` (notch / Dynamic Island) and the body gains side/bottom insets (home indicator). Regular browser tabs are unaffected |
| Caching | `src/proxy.ts` | The `no-store` matcher excludes the PWA static assets (same treatment as `favicon.ico`) with edge caching configured separately |

A service worker is deliberately **not** used: offline caching would show stale metrics on a real-time dashboard, and iOS home-screen install does not require one.

## Configuration

| Variable | Description | Default |
|----------|-------------|---------|
| `JWT_SECRET_KEY` | JWT signing key (32+ characters; placeholders rejected) | (required, from SSM) |
| `SEED_ADMIN_USERNAME` | Initial admin username for first-boot seeding | `admin` |
| `SEED_ADMIN_PASSWORD` | Initial admin password (8+ characters) | (required, from SSM) |
| `PUBLIC_BASE_URL` | Public base URL used in approval-email links. CDK does not inject it, so set it to your CloudFront domain | (hard-coded fallback in `backend/auth.py`) |
| `DATABASE_URL` | PostgreSQL connection string (built from injected env in CDK) | (CDK-injected) |
| `ANTHROPIC_API_KEY` | Anthropic CP on AWS envelope key (AEAAQ…) | (required, from SSM) |
| `ANTHROPIC_WORKSPACE_ID` | Anthropic CP workspace ID header | (required, from SSM) |
| `ANTHROPIC_AWS_REGION` | CP on AWS endpoint region | `us-east-2` |
| `ANTHROPIC_CP_PROBE_INTERVAL_S` | Collection interval in seconds for the Claude Platform on AWS channels (`anthropic:*`), applied in 5-minute cycle steps (`300` or below = every cycle with the cycle's category, `600` = every other cycle with CP's own category rotation). CDK injects it into the AutoProber task only; when changing it, inject the same value into the backend service, which reports it as `channel_intervals` in `/api/auto-probe/status` | `300` |
| `OPENAI_API_KEY` | Amazon Bedrock long-term API key (bearer) for the OpenAI GPT channels. When unset, every OpenAI channel is skipped | (required, from SSM) |
| `ERGO_AWS_ACCESS_KEY_ID` / `ERGO_AWS_SECRET_ACCESS_KEY` | Dedicated AWS access key for Amazon Ergo 1.0 (v2.46.1, ADR-042). When both are set, every Ergo call is signed with this key instead of the default credentials, and Ergo's OpenAI-compatible calls use a short-term Bedrock bearer derived from it. Nothing falls back to the default credentials when a call with the key fails. When unset, blank or `disabled`, Ergo uses the default credentials like every other Bedrock channel | (optional locally; from SSM in production, `disabled` to switch off) |
| `OPENAI_US_EAST_1_BASE_URL` / `OPENAI_US_EAST_2_BASE_URL` / `OPENAI_US_WEST_2_BASE_URL` | Bedrock Mantle OpenAI-compatible endpoint per region (`https://bedrock-mantle.<region>.api.aws/openai/v1`). An unset one skips that region's channels | (CDK-injected) |
| `OPENAI_GLOBAL_BASE_URL` / `OPENAI_US_BASE_URL` | `bedrock-runtime` OpenAI-compatible endpoints for the Global (`global.openai.*`) and US (`us.openai.*`) cross-region profiles, which `bedrock-mantle` does not serve. An unset one skips those channels | `https://bedrock-runtime.ap-northeast-2.amazonaws.com/openai/v1` / `https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1` (CDK-injected) |
| `BEDROCK_OPENAI_*_MODEL_ID` | Mantle in-region model id per GPT family (for example `openai.gpt-6-sol`); the Global and US profile ids are derived with a `global.` / `us.` prefix. An unset one skips that family. v2.47.0 adds `BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID=openai.gpt-6.3-astra` on the backend service and on all seven scheduled tasks (ADR-043); the env is not deployed (the deployment of 2026-12-19 used the `cdk/` of v2.46.1), so the production tasks do not carry it yet | (CDK-injected) |
| `PROBE_WALL_CLOCK_S` | Wall-clock cap in seconds for one probe including retries. An expired probe is saved as a `WallClockTimeout` error row and the cycle still completes | `90` |
| `RETENTION_DAYS` | Days of raw `probe_results` to keep. The AutoProber cycle aggregates older rows into `probe_results_hourly`; `0` or less disables it | `60` |
| `MANTLE_ANTHROPIC_REGION` | Region of the Bedrock Mantle `/anthropic` surface used by Claude API Features and the parity run | `us-east-1` (CDK-injected; when unset, Claude API Features uses `us-east-1` and the parity run `ap-northeast-1`) |
| `NEXT_PUBLIC_RUM_ENDPOINT` / `NEXT_PUBLIC_RUM_API_KEY` | Frontend RUM collection, passed as `docker build --build-arg` at build time. When unset, RUM collection is disabled | (unset) |

## Project Structure

```text
model-monitoring/
├── backend/                      # FastAPI + SQLAlchemy + auto-prober
│   ├── main.py                   # entrypoint, lifespan, DB migration with advisory_lock
│   ├── prober.py                 # 63 active AVAILABLE_MODELS (v2.49.0, Claude Opus 5.6 and Claude Sonnet 5.6 Global, US and Claude Platform on AWS, not deployed; 57 in v2.48.0, Claude Opus 5.5 Seoul in-region, deployed 2026-12-19; 56 in v2.47.0, GPT 6.3 Astra Global, US and us-east-1, env not deployed, so production registers 54; 53 in v2.46.0, Amazon Ergo 1.0 Global and US; 51 in v2.45.0; no dormant 1P spec since v2.43.0), retry, Bedrock + Anthropic CP + OpenAI Mantle/Global/US/1P
│   ├── auto_prober.py            # run_cycle() invoked by EventBridge Fargate task
│   ├── gptbench.py               # GPT on AWS bench cycle (26 channels × 10 runs since v2.47.0, 23 before, one lane per host in parallel: CRIS plus each Mantle region — cris and mantle-us-east-1 since v2.38.0, TTFB/TTFT)
│   ├── pricing_sources.py        # price identity per channel, source maps, disclaimer, reference pages (v2.30.0)
│   ├── pricing_seed.py           # official seed prices for the 63 active channels and 11 OpenAI official price channels (v2.49.0; 57 and 11 in v2.48.0, 56 and 11 in v2.47.0, 53 and 10 before), ensure_price_columns + ensure_seed
│   ├── pricing_parsers.py        # agreement-offer, Price List, Anthropic and OpenAI pricing.md parsers
│   ├── pricing_sync.py           # 12-hourly sync: fetch, compare, 50% guard, record
│   ├── pricing_sync_runner.py    # PricingSync task entry: python -m pricing_sync_runner --once
│   ├── price_history.py          # effective prices, per-row cost subquery, verification state
│   ├── pricing_payload.py        # /api/pricing payload (order, footnotes, references)
│   ├── pricing_export.py         # CSV, Markdown and JSON export
│   ├── agent/                    # chatbot core: Bedrock model ids, 4 tools, AgentCore Memory, streaming
│   ├── parity/                   # parity run engine: catalog (6 surfaces × 20 features), engine, probes, runner
│   ├── claude_features/          # catalog (39 rows × 5 surfaces × 9 models), transports, probes, engine, runner (v2.23.0)
│   ├── routers/                  # 18 router modules (auth, admin, analysis, cost, pricing, gptbench, features, …)
│   └── tests/                    # pytest suite
├── frontend/                     # Next.js 16 standalone + 12 routes (installable PWA)
│   ├── src/app/                  # /, /models, /parity, /gpt-on-aws, /claude-features, /chat, /prompts, /cost, /pricing, /reliability, /efficiency, /analysis + manifest.ts / PWA icons
│   ├── src/components/           # 30+ React components (dashboard, panels, chat)
│   ├── src/lib/                  # api client, i18n, sortModels, pricingTable, version + vitest unit tests
│   └── e2e/                      # Playwright browser regression specs (fixture APIs)
├── cdk/                          # 8 CDK TypeScript stacks
│   ├── lib/stacks/               # Network, Data, Cluster, AgentCore, AppServices, …
│   └── lib/constructs/           # reusable FargateServiceConstruct (L3) + pinned-image.ts (digest-pinned image context)
├── docs/
│   ├── architecture.md           # full system design
│   ├── api-reference.md          # endpoint reference
│   ├── onboarding.md             # onboarding guide: local setup, key concepts, common tasks
│   ├── decisions/                # ADR-001 through ADR-045
│   ├── images/                   # README screenshots (ui/*-en.png, ui/*-ko.png), architecture diagram and infographic (architecture/)
│   └── runbooks/                 # deploy, rollback, troubleshooting
├── scripts/readme-art/           # generators for the README architecture diagram and infographic (build.sh)
├── CHANGELOG.md                  # Keep a Changelog format (bilingual, repo root)
└── Makefile                      # `make verify` runs CDK/backend checks + frontend types and unit tests
```

## Testing

```bash
# Full verification: CDK lint, typecheck, jest and cdk-nag synth + backend ruff (skipped
# when not installed) and pytest + frontend typecheck and vitest
make verify

# Backend tests only
cd backend && pytest -q

# CDK tests only
cd cdk && npm test

# Frontend unit tests (vitest) and typecheck
cd frontend && npm test && npm run typecheck
```

Browser regression checks (fixture APIs, no paid model calls):

```bash
cd frontend
npm ci
npx playwright install --with-deps chromium webkit
npm run test:e2e
```

The dashboard distinguishes healthy, failed, overloaded, stale and unmeasured channels. Search/status/sort and chart selections are preserved in URLs. Public pages share navigation, login, language preferences and recovery controls. See `docs/reviews/2026-09-22-monitoring-ux.md` for the review and verification record.

## API Documentation

The FastAPI backend exposes auto-generated OpenAPI documentation at:

```text
https://<your-cloudfront-domain>/docs    # Swagger UI
https://<your-cloudfront-domain>/openapi.json
```

Key endpoint groups:

| Group | Path prefix | Authentication |
|-------|-------------|----------------|
| Auth | `/api/auth/*` | login/register public, `/me` requires JWT |
| Auto-probe | `/api/auto-probe/*` | public reads; trigger requires JWT |
| Results | `/api/results/*` | public |
| Models | `/api/models` | public |
| Manual probe | `/api/probes/run` | JWT required |
| Comparison Lab | `/api/compare/run` | JWT required |
| Prompts | `/api/prompts/*` | list public; create, delete and optimize require JWT |
| Cost / Reliability / Efficiency / Analysis | `/api/{cost,reliability,efficiency,analysis}/*` | public |
| Unit Prices | `/api/pricing`, `/api/pricing/export` | public; review approval under `/api/admin/pricing/*` is admin only |
| Parity Run | `/api/parity/*` | public reads; trigger requires JWT |
| Claude API Features | `/api/features/*` | public reads; trigger requires JWT |
| GPT on AWS | `/api/gptbench/*` | public |
| Chat | `/api/chat/*` | Public; signed browser sessions or optional verified login |
| Insights | `/api/insights/*` | regenerate requires JWT |
| Admin | `/api/admin/*` | admin role only |
| Health | `/api/health` | public |
| Visitor counts | `/api/presence` | GET public; POST requires an allowed Origin and signed visitor cookie |

See `docs/api-reference.md` for request and response details of each endpoint.

## Contributing

1. **Fork** the repository on GitHub.
2. Create a **branch** from `main`: `git checkout -b feat/your-feature`.
3. **Commit** with Conventional Commits style: `feat(scope): add X` / `fix(scope): handle Y`.
4. **Push** the branch: `git push origin feat/your-feature`.
5. Open a **Pull Request** against `main` with a summary and test evidence (`make verify` output).

Run `make verify` before pushing. CI (`.github/workflows/ci.yml`) does not call `make verify`; on every push to `main` and every pull request it runs three separate jobs: backend (pytest on Python 3.11), frontend (typecheck, vitest, production build, then Playwright e2e against that build) and cdk (`tsc --noEmit` and jest). ruff, the CDK ESLint check and the cdk-nag `cdk synth` run only in `make verify`.

## License

This project is licensed under the MIT License.

## Contact

- Maintainer: **WooHyung Choi** ([@whchoi98](https://github.com/whchoi98))
- Issues: [github.com/whchoi98/model-monitoring/issues](https://github.com/whchoi98/model-monitoring/issues)
- Email: whchoi98@gmail.com

---

<a id="korean"></a>

# 한국어

## 개요

Amazon Bedrock LLM Monitor는 Bedrock Global / US 추론 프로파일(Claude Opus 5.5 포함 v2.27.0, Claude Sonnet 5.5 Global v2.32.0과 US v2.33.0, Claude Haiku 5.5 v2.33.0, Claude Fable 5.2 v2.41.0, Claude Opus 5.6과 Claude Sonnet 5.6 v2.49.0, Amazon Ergo 1.0 v2.46.0, Ergo는 ap-northeast-2에서 호출하는 `global.amazon.ergo-1.0`과 us-east-1에서 호출하는 `us.amazon.ergo-1.0`), 서울 in-region 온디맨드 Claude Opus 5와 Sonnet 5(v2.32.0), Claude Opus 5.5(v2.48.0), Anthropic CP on AWS, OpenAI GPT via Bedrock Mantle us-east-1 인리전 엔드포인트(Path 4, v2.38.0부터 모든 모델이 Mantle 리전 하나)와 GPT-6 Astra, Sol, Luna, GPT-6.1 Sol, GPT-6.1 Terra, GPT-6.2 Astra, GPT-6.2 Sol, GPT-6.3 Astra의 Bedrock Global cross-region 프로파일, 같은 여덟 모델의 US cross-region 프로파일(v2.20.0, v2.25.0, v2.27.0, v2.32.0, v2.38.0, v2.44.0, v2.47.0), GPT-5.6 Sol, Terra, Luna의 Mantle 인리전 엔드포인트와 Global cross-region 프로파일(v2.45.0 복귀, US 프로파일 채널은 없음)에 걸친 63개 LLM 채널(Bedrock 24, Anthropic CP on AWS 9, OpenAI GPT on Bedrock 30, v2.49.0과 GPT-6.3 Astra env를 배포하지 않은 운영은 2026-12-19부터 54개이며 아래 운영 상태 참고)을 지속적으로 프로빙하는 운영 등급 관측 플랫폼입니다. Claude Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5와 GPT 5.4는 v2.39.0에, Claude Fable 5는 v2.42.0에, Claude Opus 4.8, GPT 5.5, GPT 5.6(Sol, Terra, Luna)은 v2.43.0에 모니터링과 모든 화면에서 뺐습니다. 이 가운데 GPT 5.6은 v2.45.0에 되살렸습니다. v2.46.0부터 Amazon Nova 2.0 Lite와 Amazon Ergo 1.0을 Amazon 묶음으로 보여 주고, Ergo 1.0은 GPT on AWS와 Claude API 기능 검증을 뺀 모든 화면에 나옵니다(ADR-041). (OpenAI 1P direct 경로(Path 5)는 코드에 남아 있지만 v2.19.1부터 휴면·비노출 상태이고, v2.43.0부터는 남은 모델 스펙이 없습니다.) 지연(TTFT, 총 응답시간, 서버 처리시간), 처리량(TPS), 출력 토큰 분포, 정지 사유 패턴, 다중 채널 신뢰성, 30일 비용 예측, 12시간마다 갱신되는 공식 단가를 11개 모니터링 화면을 갖춘 Next.js 대시보드에서 제공합니다.

**운영 상태 (2026-12-21).** v2.47.0은 OpenAI GPT-6.3 Astra를 세 채널(Global과 US cross-region 프로파일, us-east-1의 Bedrock Mantle)로 더합니다. 코드는 운영 이미지에 들어 있지만 모델 id env(`BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID`)를 배포하지 않아 세 채널은 등록되지 않습니다. 2026-12-11에 세 채널 모두 HTTP 429를 돌려줬는데, 이 계정에 적용된 GPT-6.3 Astra Service Quotas가 0 TPM이기 때문입니다(US 채널은 us-east-1의 `L-490FC1B8` cross-region, 서울에서 호출하는 Global 채널은 서울의 `L-1A0A5807` global cross-region). Mantle us-east-1 채널도 429였고 그 원인은 아직 찾지 못했습니다. 2026-12-18에 다시 확인했을 때도 세 채널 모두 429였고 같은 세 경로의 GPT-6.2 Astra는 200이었습니다. 적용된 할당량은 두 곳 모두 0이었고 증가 요청 이력은 없었습니다. 같은 날 사용자 결정으로 GPT-6.3 Astra는 대기합니다. 2026-12-21(21:42 UTC)에 세 번째로 확인했을 때도 세 채널 모두 429였고 적용된 할당량은 두 곳 모두 0이었으며 증가 요청 이력은 없었습니다.

v2.48.0은 Claude Opus 5.5의 서울 in-region 채널(`bedrock:ap-northeast-2:anthropic.claude-opus-5-5`)을 더합니다. AWS가 2026-12-18에 이 모델의 서울 리전 in-region 지원을 [발표](https://aws.amazon.com/ko/about-aws/whats-new/2026/12/bedrock-claude-opus-5-5-seoul/)했습니다. 같은 날 서울 모델 목록에 이 모델이 온디맨드로 표시됐고 스트리밍 호출 1회에서 첫 토큰까지 467ms였습니다. 이 버전은 2026-12-19에 배포했고(이미지 `v64a9bee`) 배포 직후 카탈로그 API가 새 키를 포함한 54채널을 돌려줬습니다.

v2.49.0은 Claude Opus 5.6과 Claude Sonnet 5.6을 여섯 채널로 더합니다. 모델마다 ap-northeast-2에서 호출하는 Bedrock Global cross-region 프로파일(`global.anthropic.claude-opus-5-6`, `global.anthropic.claude-sonnet-5-6`), us-east-1에서 호출하는 Bedrock US cross-region 프로파일(`us.anthropic.claude-opus-5-6`, `us.anthropic.claude-sonnet-5-6`), Claude Platform on AWS 채널(`anthropic:claude-opus-5-6`, `anthropic:claude-sonnet-5-6`)이 있습니다. AWS가 2026-12-21에 두 모델을 Amazon Bedrock과 Claude Platform on AWS에서 제공한다고 [발표](https://aws.amazon.com/ko/about-aws/whats-new/2026/12/claude-sonnet-opus-5-6-aws/)했습니다. 같은 날 Bedrock 프로파일 네 개가 스트리밍 Converse 호출에 200으로 응답했고(첫 토큰까지 0.91초에서 1.27초) Claude Platform on AWS의 두 모델 id도 200으로 응답했습니다. 서울 in-region 채널은 없습니다. ap-northeast-2와 us-east-1의 모델 목록은 두 모델을 추론 프로파일 방식으로만 표시합니다. 이 버전은 코드에 반영했고 2026-12-21 기준으로 배포하지 않았습니다. 새 env, IAM 구문, CDK 변경, DB 스키마 변경이 없어 이미지 배포만으로 여섯 채널이 등록됩니다.

v2.49.0을 배포하고 GPT-6.3 Astra 할당량이 생길 때까지 운영은 v2.48.0, 54채널(Bedrock 20, Anthropic CP on AWS 7, OpenAI GPT on Bedrock 27)이고 GPT-6.3 Astra의 지연 측정값은 없습니다. GPT-6.3 Astra env 없이 v2.49.0을 배포하면 60채널(Bedrock 24, Anthropic CP on AWS 9, OpenAI GPT on Bedrock 27)이 됩니다. frontend는 2026-12-19부터 v2.48.1이고(추이 그래프 표시 변경, 배포 기록 `docs/reviews/2026-12-19-v2481-deployment.md`) backend와 예약 태스크는 v2.48.0 이미지 그대로입니다. 이 README의 채널, 벤치, 예제, 단가 수치는 따로 적지 않은 한 v2.49.0 코드 기준입니다([ADR-043](docs/decisions/ADR-043-gpt-6-3-astra.md), [ADR-044](docs/decisions/ADR-044-claude-opus-5-5-seoul-in-region.md), [ADR-045](docs/decisions/ADR-045-claude-opus-5-6-and-sonnet-5-6.md), `docs/runbooks/deploy.md` §5-20, §5-21, §5-23, 배포 기록 `docs/reviews/2026-12-19-v248-deployment.md`).

이 시스템은 AWS ECS Fargate (CDK 8개 스택)에서 동작하며, EventBridge Scheduler가 5분마다 6개 프롬프트 카테고리를 라운드로빈하는 워크로드 프로빙을 실행하고, 12시간마다 공식 단가를 동기화합니다. Claude Haiku 5.5 + 4개 Bedrock 도구로 구성된 챗봇이 시계열 데이터에 대해 자연어 질의를 지원합니다.

![대시보드 개요: 채널 수, 워크로드 필터, 모델별 최신 상태, AI 인사이트](docs/images/ui/dashboard-ko.png)

## 아키텍처

아래 인포그래픽과 구성도는 2026-12-19 운영 배포(v2.48) 기준이고 54채널과 모델 패밀리 19개를 보여 줍니다. Claude Opus 5.5 서울 in-region 채널이 들어 있습니다. v2.47.0(GPT-6.3 Astra, 3채널과 스무 번째 패밀리)은 코드에 있고 env를 배포하지 않아 그림에 없습니다. v2.49.0(Claude Opus 5.6과 Claude Sonnet 5.6, 6채널과 패밀리 두 개)도 코드에 있고 2026-12-21 기준으로 배포하지 않아 그 여섯 채널은 그림에 없습니다. 예약 태스크 표에는 v2.49.0 코드 수치를 적고 운영 수치는 표 아래에 적었습니다. 구성 요소 표와 설계 결정의 배경은 [`docs/architecture.md`](docs/architecture.md)에 있습니다.

### 한눈에 보기

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture/infographic-ko-dark.png">
  <img src="docs/images/architecture/infographic-ko-light.png" alt="Amazon Bedrock LLM Monitor 한눈에 보기: 모델 패밀리 19개의 모니터링 채널 54개, 예약 Fargate 태스크 7개와 주기, 워크로드 6종, 모니터링 화면 11개">
</picture>

인포그래픽의 54채널은 모델 패밀리 19개를 패밀리마다 최대 네 경로로 호출한 것입니다. 경로는 Claude Platform on AWS, Bedrock Global 교차 리전 프로파일, Bedrock US 교차 리전 프로파일, 인리전 엔드포인트(Claude Opus 5.5, Opus 5, Sonnet 5는 서울 온디맨드, GPT는 us-east-1의 Bedrock Mantle)입니다. v2.47.0의 스무 번째 패밀리인 GPT-6.3 Astra(3채널)는 env를 배포하지 않아 인포그래픽에 없습니다. v2.49.0의 Claude Opus 5.6과 Claude Sonnet 5.6(패밀리 두 개, 6채널)도 2026-12-21 기준으로 배포하지 않아 인포그래픽에 없습니다. 벡터 파일: [라이트](docs/images/architecture/infographic-ko-light.svg), [다크](docs/images/architecture/infographic-ko-dark.svg).

### 시스템 구성도

![운영 아키텍처: 사용자는 CloudFront, VPC Origin, 내부 ALB를 거쳐 ECS Fargate 서비스 두 개에 닿고, EventBridge Scheduler가 실행하는 Fargate 태스크 일곱 개가 Bedrock Runtime, Bedrock Mantle, Claude Platform on AWS를 호출해 RDS PostgreSQL에 기록한다](docs/images/architecture/architecture-ko.png)

[벡터 파일](docs/images/architecture/architecture-ko.svg). S3 액세스 로그 버킷, KMS 키, RUM 파이프라인은 그림에서 뺐습니다.

- **요청 경로.** 브라우저나 설치한 PWA가 HTTPS로 CloudFront에 접속합니다. CloudFront는 VPC Origin으로 내부 ALB에 닿고, ALB는 `/api/*`를 backend 서비스(FastAPI, 포트 8000)로, 나머지를 frontend 서비스(Next.js, 포트 3000)로 보냅니다. 두 서비스는 프라이빗 서브넷의 ECS Fargate에서 돌고 CPU 기준으로 태스크 1개에서 3개까지 늘어납니다.
- **수집 경로.** EventBridge Scheduler가 backend 이미지로 일회성 Fargate 태스크 일곱 개를 실행합니다. 태스크마다 모델 엔드포인트를 호출하고 결과 행을 RDS PostgreSQL에 씁니다. backend는 그 행을 DB에서 읽어 응답하므로, 태스크가 도는 중이거나 실패해도 대시보드는 계속 응답합니다.
- **모델 엔드포인트.** 서울의 Bedrock Runtime은 VPC 엔드포인트로 호출합니다. Claude Global 프로파일, Amazon Ergo 1.0 Global 프로파일, 서울 인리전 모델(Claude Opus 5와 Sonnet 5, v2.48.0부터 Claude Opus 5.5), GPT Global 프로파일, 챗봇과 인사이트 태스크의 Claude Haiku 5.5 호출이 여기로 갑니다. us-east-1의 Bedrock Runtime(Claude, Nova, Ergo, GPT US 프로파일), us-east-1의 Bedrock Mantle(GPT 인리전과 `/anthropic` surface), us-east-2의 Claude Platform on AWS는 NAT 게이트웨이를 거쳐 호출합니다.
- **단가.** PricingSync가 12시간마다 공식 출처 네 곳을 읽습니다. us-east-1의 Bedrock 약정 오퍼와 AWS Price List API, AWS 밖의 Anthropic 요금 문서와 OpenAI 요금 문서입니다.
- **상태와 비밀 값.** 모니터링 데이터는 모두 RDS PostgreSQL 16 인스턴스 하나(t4g.micro, 단일 AZ)에 있습니다. API 키와 JWT 키는 SSM Parameter Store SecureString, DB 자격 증명은 Secrets Manager에 두고, 챗봇 대화는 AgentCore Memory에 30일 동안 보관합니다.

### 예약 태스크

| 태스크 | 주기 | 하는 일 | 런마다 남는 것 |
|--------|------|---------|----------------|
| AutoProber | 5분마다 | 63채널에 그 사이클의 워크로드 카테고리로 스트리밍 호출 1회씩 | `probe_results` 63행 |
| Insights | 5분마다 | Claude Haiku 5.5가 최근 6시간을 요약 | 한국어와 영어 인사이트 1건 |
| GptBench | 15분마다 | GPT 26채널의 TTFB와 TTFT 측정, 채널마다 워밍업 1회 뒤 10회 | 벤치 260행 |
| ParityRun | 12시간마다 | 모델마다 API surface 최대 6개, 피처 20개를 실행 증거로 검증 | 패리티 런 1건 |
| PricingSync | 12시간마다 | 단가 채널 74개(활성 63채널과 OpenAI 공식 가격 11개)의 공식 출처 네 곳 조회 | 단가 동기화 런 1건, 50%를 넘는 변경은 관리자 승인 대기 |
| FeaturesVerify | 매일 17:30 UTC | Claude API 피처 39행을 surface 5개, 대표 모델 9개로 검증 | 1,755셀 |
| ExplorerVerify | 매일 18:00 UTC | 모델 탐색 코드 예제를 모두 실행 | 예제 결과 109건 |

위 표는 v2.49.0 코드에 GPT-6.3 Astra env를 더한 기준입니다. 운영은 2026-12-19부터 그 env가 없는 v2.48.0이고 AutoProber 사이클당 54채널 54행, GPT 벤치 23채널 230행, 단가 채널 64개(활성 54채널과 OpenAI 공식 가격 10개), 예제 결과 92건입니다. 이 수치는 배포 뒤 운영에서 확인한 값입니다(배포 기록 `docs/reviews/2026-12-19-v248-deployment.md`). 운영의 FeaturesVerify 런은 대표 모델 7개, 1,365셀입니다. GPT-6.3 Astra env 없이 v2.49.0을 배포하면 AutoProber 사이클당 60채널 60행, 단가 채널 70개(활성 60채널과 OpenAI 공식 가격 10개), 대표 모델 9개 1,755셀, 예제 결과 106건이 됩니다.

### CDK 스택

| 스택 | 담당 리소스 |
|------|-------------|
| Network | VPC(또는 CDK context로 받은 기존 VPC), NAT 게이트웨이, VPC 엔드포인트 |
| Data | RDS PostgreSQL, Secrets Manager 시크릿, SSM 파라미터 |
| Cluster | ECS 클러스터, ECR 리포지토리, 공용 KMS 키 |
| AgentCore | AgentCore Memory와 IAM 정책 |
| AppServices | frontend, backend Fargate 서비스, 내부 ALB |
| Edge | CloudFront 배포, VPC Origin, 캐시 정책 |
| Scheduler | EventBridge 스케줄 7개와 태스크 정의 |
| Observability | CloudWatch 알람과 대시보드, SNS 토픽 |

인포그래픽과 구성도는 [`scripts/readme-art/build.sh`](scripts/readme-art/build.sh)로 만듭니다. 채널, 태스크, 화면 수가 바뀌면 다시 실행합니다. 2026-12-19에 운영의 v2.48.0(54채널) 기준으로 다시 실행했습니다. GPT-6.3 Astra env는 배포하지 않아 그 패밀리는 그림에 없습니다. v2.49.0은 2026-12-21 기준으로 배포하지 않아 Claude Opus 5.6과 Claude Sonnet 5.6도 그림에 없습니다.

## 주요 기능

- **모델 비교 동선** — 간결한 목록과 상세 카드, 계열 접기와 비교, 이름이 보이는 확인 필요 채널, 고정 비교 영역을 제공한다. 검색·기간·워크로드·선택 상태는 URL로 공유할 수 있다.
- **접속 통계** — 하단에 최근 90초 접속자와 총 접속수를 표시한다. 초기값 10,000을 포함해 누적하며 새로고침과 여러 탭의 중복을 막는다. 화면이 보이고 온라인일 때 30초마다 갱신한다.
- **iPhone/iPad 설치형 앱(PWA)** — Safari에서 대시보드를 열고 공유 → "홈 화면에 추가"하면 전체화면 standalone 앱으로 사용 가능 (v2.21.0).
- **실시간 자동 프로빙** — EventBridge Scheduler가 5분마다 Fargate 태스크를 실행하여 6개 워크로드 카테고리(짧은 대화, 추론, 코드 생성, 요약, JSON 추출, 번역)를 라운드로빈으로 63개 모니터링 채널(운영은 2026-12-19부터 54개, 배포하지 않은 v2.49.0의 Claude Opus 5.6과 Claude Sonnet 5.6 6채널, env를 배포하지 않은 GPT-6.3 Astra 3채널 제외)에 호출합니다. Claude Platform on AWS 9채널(운영은 7채널)도 매 사이클 다른 채널과 같은 카테고리로 호출합니다(v2.29.1에서 v2.29.0의 10분 주기를 되돌렸습니다). `ANTHROPIC_CP_PROBE_INTERVAL_S=600`으로 설정하면 이 채널만 두 사이클에 한 번, 카테고리를 따로 순환하며 호출하므로 월간 사용 한도가 다시 걸릴 때 운영 레버로 쓸 수 있습니다. Amazon Ergo 1.0은 답하기 전에 항상 추론하므로 프로브가 출력 한도를 4096토큰 이상으로 보내고, TPS는 출력 토큰 수를 총 응답시간으로 나눈 값입니다(v2.46.0, ADR-041).
- **11개 분석 페이지** — 대시보드(지연/TPS 추이), 모델 탐색(모델별 카드 + Converse/InvokeModel/Messages/Responses 코드 예제), 패리티 런(모델×API surface×피처 증거 매트릭스), 비용(30일 예측 + 채널 비교, 프로브마다 그 시각에 유효했던 단가로 계산), 비용 단가(모델 패밀리와 채널별 Standard 입력/출력 단가, 프롬프트 캐싱과 긴 컨텍스트 단가(GPT, v2.33.0부터 Claude Haiku 5.5), AWS Bedrock 채널 옆 OpenAI 공식 가격, 번호 각주 출처, CSV / Markdown / JSON 다운로드, v2.30.0, v2.31.0), 신뢰성(family/channel별 성공률 + 에러 버킷), 효율성(가중 0~100 점수), 분석(정지 사유 분포 + 출력 길이 히스토그램), 프롬프트(세트 CRUD + Bedrock OptimizePrompt), GPT on AWS(Bedrock Mantle us-east-1과 교차 리전 프로파일 26채널 TTFB/TTFT 벤치 — GPT-6 Astra/Sol/Luna, GPT-6.1 Sol, GPT-6.1 Terra, GPT-6.2 Astra, GPT-6.2 Sol, v2.45.0에 되살린 GPT-5.6 Terra, v2.47.0의 GPT-6.3 Astra(env를 아직 배포하지 않아 운영은 23채널), 15분 주기, v2.32.1부터 호스트별 갈래 병렬: 교차 리전 한 갈래와 Mantle 리전마다 한 갈래, v2.38.0부터 두 갈래), Claude API 기능 검증(문서 피처 × 엔드포인트 × 모델 증거 매트릭스 + 문서 드리프트 감지).
- **공식 출처 기반 단가** — 비용 단가 페이지(`/pricing`)가 활성 모델 패밀리마다 1M 토큰당 Standard 입력, 출력 단가를 Anthropic Claude, OpenAI, Amazon 세 표로 보여 줍니다(Amazon 표에는 v2.46.0부터 Nova 2.0 Lite와 Ergo 1.0이 있고, 그 전에는 표 이름이 Amazon Nova였습니다). 열은 Claude Platform on AWS(Claude) 또는 OpenAI 공식 가격(GPT), AWS Bedrock - Global CRIS, AWS Bedrock - US CRIS, AWS Bedrock - In Region입니다(In Region 열에 서울 Claude Opus 5, Sonnet 5, v2.32.0, Claude Opus 5.5, v2.48.0). 셀 둘째 줄에 프롬프트 캐싱 단가(캐시 읽기, 캐시 쓰기, Claude 1시간 캐시 쓰기)를, GPT 행과 Claude Haiku 5.5 행(100K 토큰 초과 프롬프트, v2.33.0) 셋째 줄에 긴 컨텍스트 단가를 표시합니다(v2.31.0). 단가마다 번호 각주로 출처를 달고, 참고 자료 목록과 CSV, Markdown, JSON 다운로드를 제공합니다. 스케줄된 PricingSync 태스크가 12시간마다 Bedrock agreement offer rate card, AWS Price List API(Nova 2.0 Lite, Ergo 1.0), Anthropic 요금 문서, OpenAI 요금 문서를 읽고, 어느 단가든 50%를 넘게 바뀌면 관리자 승인을 기다립니다. 비용과 효율성 수치는 각 프로브 시각에 유효했던 입력, 출력 단가로 계산하고, 캐시와 긴 컨텍스트 단가, OpenAI 공식 가격은 참고용으로 표시합니다. 화면과 모든 다운로드 파일에 공개 자료를 모은 참고용 정보이며 AWS 공식 입장이 아니라는 안내를 표시합니다 (v2.30.0, v2.31.0, ADR-030).
- **모델 카드 지표 등급** — 대시보드 카드의 TTFT, 총 응답시간, TPS 값을 운영 48시간 p90/p99로 정한 워크로드 카테고리별 기준에 따라 파랑(양호), 호박 ▲(경고), 장미 ◆(위험)으로 표시합니다(TPS는 낮은 쪽만 판정). 범례를 펼치면 전체 기준표가 나오고, 값마다 `data-grade` 속성과 스크린 리더 설명이 붙습니다 (v2.28.0, ADR-029).
- **12시간 주기 패리티 스윕** — 스케줄된 Fargate 태스크가 모델 × API surface × 피처 셀 전체(6 surface × 20 피처)를 실행 증거(도구 카나리 왕복, JSON 유효성, 캐시 토큰 카운트, 스트림 델타)로 검증합니다 — HTTP 200만으로는 지원으로 판정하지 않습니다.
- **일일 Claude API 기능 검증 스윕** — 스케줄된 Fargate 태스크(매일 17:30 UTC, 02:30 KST, v2.29.0)가 39행 카탈로그(= 문서 피처 33 + 코어 4 + Models API 1 + strict_tool_use 분할 1)를 Claude Platform on AWS · Bedrock Mantle `/anthropic` · Bedrock runtime(Messages API + InvokeModel + Converse)에서 대표 모델 9종(Claude Fable 5.2, Fable 5.1, Opus 5.6, Opus 5.5, Opus 5, Sonnet 5.6, Sonnet 5.5, Sonnet 5, Haiku 5.5 — v2.49.0부터 런당 1,755셀, 운영이 실행하는 v2.42.0~v2.48.x는 7종 1,365셀)으로 실행하고, 실측이 문서상 가용성과 어긋나면 문서 드리프트 배너로 표시합니다.
- **다중 채널 비교** — 동일 모델 family를 Bedrock Global, Bedrock US, Anthropic CP on AWS (Path 3 External), OpenAI GPT via Bedrock Mantle (Path 4) 네 채널로 병렬 호출하여 정확한 동일 조건 비교를 제공합니다.
- **공개 AI 인사이트** — 로그인 없이 Haiku 5.5의 최신 분석을 조회·새로고침할 수 있다. 전체 분석은 이동 가능한 플로팅 창으로 열고 전체 화면 전환과 크기 복귀를 지원한다.
- **AI 챗봇 + 도구** — Claude Haiku 5.5 챗봇이 4개의 Bedrock 커스텀 도구를 사용해 시계열 데이터에 대한 자연어 질의에 응답하며, 매 턴마다 Haiku 5.5가 후속 질문을 생성합니다. 로그인 없이 이용할 수 있으며 비회원과 로그인 사용자의 대화를 분리합니다.
- **모바일 반응형 UI** — 공용 헤더 + 좁은 화면 햄버거 메뉴, 같은 URL이 뷰포트 폭만으로 적응 (v2.16.0).
- **CDK 기반 인프라** — TypeScript로 작성된 8개 스택(Network, Data, Cluster, AgentCore, AppServices, Edge, Scheduler, Observability)과 재사용 가능한 L3 construct, 불변 ECR tag, 멱등 lifespan 마이그레이션을 제공합니다.

## 스크린샷

| 대시보드: 지표 등급 모델 카드 | 대시보드: 추이 차트 |
| --- | --- |
| ![TTFT, 총 응답시간, TPS 값을 파랑, 호박, 장미로 등급 표시한 모델 카드](docs/images/ui/dashboard-cards-ko.png) | ![채널별 TTFT, 총 응답시간 추이 선](docs/images/ui/dashboard-trend-ko.png) |
| **GPT on AWS** | **Claude API 기능** |
| ![채널별 GPT 6.x TTFB, TTFT, GAP 스코어 카드](docs/images/ui/gpt-on-aws-ko.png) | ![엔드포인트별 헬스 카드와 피처 × 엔드포인트 증거 매트릭스](docs/images/ui/claude-features-ko.png) |
| **패리티 런** | **비용** |
| ![프로바이더별 헬스 카드와 모델 × API surface 패리티 매트릭스](docs/images/ui/parity-ko.png) | ![24시간 비용, 30일 예측, 채널 비교](docs/images/ui/cost-ko.png) |
| **신뢰성** | **비용 단가** |
| ![family별 채널 성공률과 지연 비교](docs/images/ui/reliability-ko.png) | ![비용 단가: 채널별 모델 입력, 출력, 프롬프트 캐싱, GPT 긴 컨텍스트 단가와 각주로 연결된 공식 출처](docs/images/ui/pricing-ko.png) |

2026-12-19 운영 환경에서 [`scripts/readme-art/capture.js`](scripts/readme-art/capture.js)로 캡처했습니다(v2.48.0, 다크 테마, 1440x900). 모델 카드 화면은 대시보드의 카드 보기로 찍었습니다(대시보드는 간결 보기로 열립니다). GPT on AWS 화면에는 빈 GPT 6.3 Astra 컬럼이 보입니다. 화면은 이 패밀리를 표시하지만 env를 배포하지 않았기 때문입니다. 영문 UI 캡처는 같은 디렉터리의 `-en.png` 파일입니다.

## 사전 요구 사항

- `ap-northeast-2` (서울) 리전 관리자 권한이 있는 AWS 계정
- Node.js 20.9 이상 + npm (CDK 용)
- Python 3.11 이상 (백엔드)
- Docker (backend / frontend 이미지 빌드)
- PostgreSQL 16 (로컬 개발 시에만 필요)
- 배포 리전에서 발급된 ACM 인증서 (내부 ALB 리스너용)
- CloudFront 대체 도메인용 `us-east-1` ACM 인증서 (`monitorDomain` / `monitorCertArn` context)
- CP on AWS 채널을 위한 Anthropic API key + workspace ID
- OpenAI GPT 채널을 위한 Amazon Bedrock 장기 API key

## 설치 방법

```bash
# 1. 저장소 클론
git clone https://github.com/whchoi98/model-monitoring.git
cd model-monitoring

# 2. 의존성 설치 + 툴체인 검증
python3 -m pip install -r backend/requirements.txt
(cd frontend && npm ci)
make verify

# 3. SSM SecureString 시크릿 사전 생성 (최초 1회, 수동)
#    backend 서비스는 5개 모두, 스케줄 태스크는 관리자 비밀번호를 뺀 나머지를 ECS secret으로
#    읽으므로 첫 배포 전에 전부 있어야 함
#    AWS_REGION으로 AWS CLI와 CDK를 배포 리전에 고정 (CDK는 이 값으로 스택 리전을 정함)
export AWS_REGION=ap-northeast-2
aws ssm put-parameter --name /bedrock-monitor/jwt-secret-key --type SecureString \
  --value "$(openssl rand -base64 48)"
aws ssm put-parameter --name /bedrock-monitor/anthropic-api-key --type SecureString \
  --value "<your Anthropic API key>"
aws ssm put-parameter --name /bedrock-monitor/anthropic-workspace-id --type SecureString \
  --value "<your Anthropic workspace ID>"
aws ssm put-parameter --name /bedrock-monitor/openai-api-key --type SecureString \
  --value "<your Amazon Bedrock long-term API key>"
aws ssm put-parameter --name /bedrock-monitor/seed-admin-password --type SecureString \
  --value "<initial admin password>"
# Amazon Ergo 1.0 전용 AWS access key (v2.46.1). 두 파라미터가 없으면 태스크가 뜨지 않음.
# 둘 다 "disabled"로 두면 Ergo도 다른 Bedrock 채널처럼 태스크 역할로 호출
aws ssm put-parameter --name /bedrock-monitor/ergo-aws-access-key-id --type SecureString --value "disabled"
aws ssm put-parameter --name /bedrock-monitor/ergo-aws-secret-access-key --type SecureString --value "disabled"

# 4. ECR 리포지토리 생성 (최초 1회)
#    cdk/cdk.json context에 이 배포의 existingVpcId, appSubnetIds, dataSubnetIds,
#    albCertificateArn이 고정되어 있음: 자기 계정 값으로 바꾸거나, VPC 키 3개를 지우면
#    Network 스택이 새 VPC를 생성
REGION=ap-northeast-2
ACCT=$(aws sts get-caller-identity --query Account --output text)

#    bedrock-monitor-backend-v2는 CDK가 관리하지 않음 (ADR-018)
aws ecr create-repository --repository-name bedrock-monitor-backend-v2 \
  --image-tag-mutability IMMUTABLE --region $REGION

#    bedrock-monitor-frontend는 Cluster 스택이 생성 (의존 스택 Network도 CDK가 함께 배포)
(cd cdk && npx cdk bootstrap aws://$ACCT/$REGION && npx cdk deploy BedrockMonitor-Cluster)

# 5. 컨테이너 이미지 빌드 + ECR push (불변 태그 — production에서 :latest 금지)
TAG="v$(date +%s)"

aws ecr get-login-password --region $REGION \
  | docker login --username AWS --password-stdin $ACCT.dkr.ecr.$REGION.amazonaws.com

docker build --no-cache --pull --platform linux/arm64 -t bedrock-monitor-backend:$TAG backend/
docker tag bedrock-monitor-backend:$TAG \
  $ACCT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-backend-v2:$TAG
docker push $ACCT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-backend-v2:$TAG

#    RUM build arg는 선택: 값이 비어 있으면 RUM 수집이 꺼진 이미지가 빌드됨
docker build --no-cache --pull --platform linux/arm64 \
  --build-arg NEXT_PUBLIC_RUM_ENDPOINT="$NEXT_PUBLIC_RUM_ENDPOINT" \
  --build-arg NEXT_PUBLIC_RUM_API_KEY="$NEXT_PUBLIC_RUM_API_KEY" \
  -t bedrock-monitor-frontend:$TAG frontend/
docker tag bedrock-monitor-frontend:$TAG \
  $ACCT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-frontend:$TAG
docker push $ACCT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-frontend:$TAG

#    두 이미지를 digest로 고정, URI에는 레지스트리 호스트 전체를 포함
BE_DIGEST=$(aws ecr describe-images --region $REGION --repository-name bedrock-monitor-backend-v2 \
  --image-ids imageTag=$TAG --query 'imageDetails[0].imageDigest' --output text)
FE_DIGEST=$(aws ecr describe-images --region $REGION --repository-name bedrock-monitor-frontend \
  --image-ids imageTag=$TAG --query 'imageDetails[0].imageDigest' --output text)
BACKEND_IMAGE="$ACCT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-backend-v2@$BE_DIGEST"
FRONTEND_IMAGE="$ACCT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-frontend@$FE_DIGEST"

# 6. 고정한 이미지로 CDK 8개 스택 배포
cd cdk
npx cdk deploy --all \
  -c albCertificateArn="arn:aws:acm:ap-northeast-2:ACCOUNT:certificate/UUID" \
  -c monitorDomain="monitor.example.com" \
  -c monitorCertArn="arn:aws:acm:us-east-1:ACCOUNT:certificate/UUID" \
  -c alarmEmail="ops@example.com" \
  -c backendImage="$BACKEND_IMAGE" \
  -c frontendImage="$FRONTEND_IMAGE"
```

`-c backendImage`와 `-c frontendImage`는 항상 함께 넘깁니다. 빠지면 AppServices와 Scheduler 스택이 legacy `:latest` 이미지로 synth되고, 그 템플릿을 배포하면 서비스가 옛 이미지로 되돌아갑니다. 레지스트리 호스트가 없는 URI는 Docker Hub로 해석되어 이미지 pull이 실패합니다. 이후 릴리스에서는 5단계처럼 새 태그를 빌드해 push한 뒤, 이미지를 실행하는 두 스택만 배포합니다(`--exclusively`는 의존 스택을 건드리지 않습니다).

```bash
cd cdk
npx cdk deploy --exclusively BedrockMonitor-AppServices BedrockMonitor-Scheduler --require-approval never \
  -c albCertificateArn="arn:aws:acm:ap-northeast-2:ACCOUNT:certificate/UUID" \
  -c backendImage="$BACKEND_IMAGE" \
  -c frontendImage="$FRONTEND_IMAGE"
```

배포 후 검증을 포함한 전체 절차는 `docs/runbooks/deploy.md`를 참고합니다.

## 사용법

```bash
# 대시보드 엔드포인트 동작 확인
curl https://<your-cloudfront-domain>/api/auto-probe/status
# {"is_running":true,"last_run_time":"...","next_run_time":"...","interval_seconds":300}

# 최신 63개 모델 프로빙 결과 조회
curl https://<your-cloudfront-domain>/api/auto-probe/latest

# 워크로드 카테고리별 필터링
curl "https://<your-cloudfront-domain>/api/auto-probe/latest?category=code-gen"

# 단가(공식 출처, 12시간마다 갱신)와 CSV 다운로드
curl -s https://<your-cloudfront-domain>/api/pricing | jq '{last_sync, pending_review, families: (.families | length)}'
curl -OJ "https://<your-cloudfront-domain>/api/pricing/export?format=csv&lang=ko"

# 로그인 후 수동 프로브 실행 (SSE 스트리밍)
TOKEN=$(curl -sX POST https://<your-cloudfront-domain>/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"<your seed password>"}' | jq -r .access_token)

curl -N -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -X POST https://<your-cloudfront-domain>/api/probes/run \
  -d '{"model_ids":["global.anthropic.claude-haiku-5-5"],"prompt":"hello","max_tokens":50}'
```

## iPhone / iPad 앱 (PWA)

대시보드를 iPhone·iPad에서 전체화면 standalone 앱으로 설치해 사용할 수 있습니다 — App Store 불필요 (v2.21.0).

**설치**: Safari에서 대시보드 접속 → 공유 → "홈 화면에 추가". 설치형 앱은 Safari와 로그인 세션이 분리되므로, 인증이 필요한 기능은 앱 안에서 한 번 로그인하면 됩니다.

**구현 방법** (모든 경로는 `frontend/` 기준):

| 구성 요소 | 파일 | 설명 |
|-----------|------|------|
| Web app manifest | `src/app/manifest.ts` | Next.js가 `/manifest.webmanifest`로 서빙 (`display: standalone`, 다크 theme/background 색상) |
| 앱 아이콘 | `src/app/icon.png` (512), `src/app/apple-icon.png` (180), `public/icons/*` | Next.js 파일 컨벤션이 아이콘 `<link>` 태그를 자동 주입. `public/icons`는 Android `maskable` 변형(아트를 80% 안전영역으로 축소) 포함 manifest용 세트. Pillow 스크립트로 재생성 (1024px 원본 → LANCZOS 다운스케일) |
| iOS 메타태그 | `src/app/layout.tsx` | `metadata.appleWebApp`(capable, 반투명 상태바, 앱 타이틀) + 별도 `viewport` export의 `viewport-fit=cover` |
| Safe area | `src/app/globals.css` | `@media (display-mode: standalone)` 한정 적용: sticky 헤더에 `env(safe-area-inset-top)`(노치/Dynamic Island), body에 좌우/하단 인셋(홈 인디케이터). 일반 브라우저 탭은 무영향 |
| 캐싱 | `src/proxy.ts` | `no-store` matcher에서 PWA 정적 자산 제외(`favicon.ico`와 동일 취급) — 엣지 캐시는 별도 정책으로 제어 |

서비스워커는 의도적으로 **미도입**: 실시간 대시보드에서 오프라인 캐시는 낡은 지표를 보여주는 반기능이고, iOS 홈 화면 설치에는 필요하지 않습니다.

## 환경 설정

| 변수명 | 설명 | 기본값 |
|--------|------|--------|
| `JWT_SECRET_KEY` | JWT 서명 키 (32자 이상; placeholder 거부) | (필수, SSM 주입) |
| `SEED_ADMIN_USERNAME` | 최초 부팅 시 시드되는 관리자 username | `admin` |
| `SEED_ADMIN_PASSWORD` | 초기 관리자 비밀번호 (8자 이상) | (필수, SSM 주입) |
| `PUBLIC_BASE_URL` | 승인 이메일 링크 기준 URL. CDK가 주입하지 않으므로 자기 CloudFront 도메인으로 설정합니다 | (`backend/auth.py`에 하드코딩된 fallback) |
| `DATABASE_URL` | PostgreSQL 접속 문자열 (CDK에서 환경변수로 조립) | (CDK 주입) |
| `ANTHROPIC_API_KEY` | Anthropic CP on AWS envelope key (AEAAQ…) | (필수, SSM 주입) |
| `ANTHROPIC_WORKSPACE_ID` | Anthropic CP workspace ID 헤더 | (필수, SSM 주입) |
| `ANTHROPIC_AWS_REGION` | CP on AWS endpoint 리전 | `us-east-2` |
| `ANTHROPIC_CP_PROBE_INTERVAL_S` | Claude Platform on AWS 채널(`anthropic:*`) 수집 주기(초). 5분 사이클 단위로 적용합니다(`300` 이하는 매 사이클에 사이클 카테고리로, `600`은 두 사이클에 한 번 CP 자체 카테고리 순환으로 호출). CDK는 AutoProber 태스크에만 주입하므로, 값을 바꿀 때는 `/api/auto-probe/status`의 `channel_intervals`로 이 값을 표시하는 backend 서비스에도 같은 값을 주입합니다 | `300` |
| `OPENAI_API_KEY` | OpenAI GPT 채널용 Amazon Bedrock 장기 API key (bearer). 미설정 시 OpenAI 채널 전체를 건너뜁니다 | (필수, SSM 주입) |
| `ERGO_AWS_ACCESS_KEY_ID` / `ERGO_AWS_SECRET_ACCESS_KEY` | Amazon Ergo 1.0 전용 AWS access key (v2.46.1, ADR-042). 둘 다 있으면 Ergo 호출은 모두 기본 자격 대신 이 키로 서명하고, Ergo의 OpenAI 호환 호출은 이 키로 만든 단기 Bedrock bearer를 씁니다. 이 키로 호출이 실패해도 기본 자격으로 되돌아가지 않습니다. 미설정이거나 값이 공백, `disabled`면 Ergo도 다른 Bedrock 채널처럼 기본 자격을 씁니다 | (로컬은 선택, 운영은 SSM 주입, 끄려면 `disabled`) |
| `OPENAI_US_EAST_1_BASE_URL` / `OPENAI_US_EAST_2_BASE_URL` / `OPENAI_US_WEST_2_BASE_URL` | 리전별 Bedrock Mantle OpenAI 호환 엔드포인트(`https://bedrock-mantle.<region>.api.aws/openai/v1`). 빠진 리전의 채널은 건너뜁니다 | (CDK 주입) |
| `OPENAI_GLOBAL_BASE_URL` / `OPENAI_US_BASE_URL` | `bedrock-mantle`이 서빙하지 않는 Global(`global.openai.*`), US(`us.openai.*`) cross-region 프로파일용 `bedrock-runtime` OpenAI 호환 엔드포인트. 빠지면 해당 채널을 건너뜁니다 | `https://bedrock-runtime.ap-northeast-2.amazonaws.com/openai/v1` / `https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1` (CDK 주입) |
| `BEDROCK_OPENAI_*_MODEL_ID` | GPT family별 Mantle 인리전 model id(예: `openai.gpt-6-sol`). Global, US 프로파일 id는 `global.` / `us.` 접두로 파생합니다. 빠진 family는 건너뜁니다. v2.47.0은 backend 서비스와 예약 태스크 일곱 개 모두에 `BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID=openai.gpt-6.3-astra`를 더합니다(ADR-043). 이 env는 아직 배포하지 않아(2026-12-19 배포는 v2.46.1의 `cdk/`를 썼습니다) 운영 태스크에는 이 값이 없습니다 | (CDK 주입) |
| `PROBE_WALL_CLOCK_S` | 프로브 1회(재시도 포함) wall-clock 상한(초). 만료된 프로브는 `WallClockTimeout` 오류 행으로 저장되고 사이클은 그대로 완료됩니다 | `90` |
| `RETENTION_DAYS` | 원본 `probe_results` 보존 일수. AutoProber 사이클이 초과분을 `probe_results_hourly`로 집계 이관하며, `0` 이하이면 비활성입니다 | `60` |
| `MANTLE_ANTHROPIC_REGION` | Claude API 기능 검증과 패리티 런이 쓰는 Bedrock Mantle `/anthropic` surface 리전 | `us-east-1` (CDK 주입; 미설정 시 Claude API 기능 검증은 `us-east-1`, 패리티 런은 `ap-northeast-1`) |
| `NEXT_PUBLIC_RUM_ENDPOINT` / `NEXT_PUBLIC_RUM_API_KEY` | 프론트엔드 RUM 수집. 빌드 시 `docker build --build-arg`로 전달합니다. 미설정 시 RUM 수집이 꺼집니다 | (미설정) |

## 프로젝트 구조

```text
model-monitoring/
├── backend/                      # FastAPI + SQLAlchemy + auto-prober
│   ├── main.py                   # 엔트리포인트, lifespan, advisory_lock 기반 DB 마이그레이션
│   ├── prober.py                 # 활성 63개 AVAILABLE_MODELS(v2.49.0, Claude Opus 5.6과 Claude Sonnet 5.6의 Global, US, Claude Platform on AWS 추가, 배포 전, v2.48.0은 57개로 Claude Opus 5.5 서울 in-region 추가, 2026-12-19 배포, v2.47.0은 56개로 GPT 6.3 Astra Global, US, us-east-1 추가, env 미배포라 운영 등록은 54개, v2.46.0은 53개로 Amazon Ergo 1.0 Global과 US 추가, v2.45.0은 51개, v2.43.0부터 휴면 1P 스펙 없음), retry, Bedrock + Anthropic CP + OpenAI Mantle/Global/US/1P
│   ├── auto_prober.py            # EventBridge Fargate task가 호출하는 run_cycle()
│   ├── gptbench.py               # GPT on AWS 벤치 사이클 (v2.47.0부터 26채널 × 10회, 그 전은 23채널, 호스트별 갈래 병렬: CRIS와 Mantle 리전마다 한 갈래 — v2.38.0부터 cris, mantle-us-east-1, TTFB/TTFT)
│   ├── pricing_sources.py        # 채널별 단가 식별자, 출처 매핑, 면책 문구, 참고 페이지 (v2.30.0)
│   ├── pricing_seed.py           # 활성 63채널과 OpenAI 공식 가격 11채널 공식 단가 seed(v2.49.0, v2.48.0은 57과 11, v2.47.0은 56과 11, 그 전은 53과 10), ensure_price_columns + ensure_seed
│   ├── pricing_parsers.py        # agreement offer, Price List, Anthropic, OpenAI pricing.md 파서
│   ├── pricing_sync.py           # 12시간 동기화: 가져오기, 비교, 50% 안전장치, 기록
│   ├── pricing_sync_runner.py    # PricingSync 태스크 진입점: python -m pricing_sync_runner --once
│   ├── price_history.py          # 유효 단가, 행 단위 비용 서브쿼리, 계산 상태
│   ├── pricing_payload.py        # /api/pricing 응답 (순서, 각주, 참고 자료)
│   ├── pricing_export.py         # CSV, Markdown, JSON 내보내기
│   ├── agent/                    # 챗봇 core: Bedrock model id, 4개 도구, AgentCore Memory, 스트리밍
│   ├── parity/                   # 패리티 런 엔진: 카탈로그(6 surface × 20 피처), 엔진, 프로브, 러너
│   ├── claude_features/          # 카탈로그(39행 × 5 surface × 9모델), 전송기, 프로브, 엔진, 러너 (v2.23.0)
│   ├── routers/                  # 18개 라우터 모듈 (auth, admin, analysis, cost, pricing, gptbench, features, …)
│   └── tests/                    # pytest 테스트
├── frontend/                     # Next.js 16 standalone + 12 라우트 (설치형 PWA)
│   ├── src/app/                  # /, /models, /parity, /gpt-on-aws, /claude-features, /chat, /prompts, /cost, /pricing, /reliability, /efficiency, /analysis + manifest.ts / PWA 아이콘
│   ├── src/components/           # 30+ React 컴포넌트 (대시보드, 패널, 챗)
│   ├── src/lib/                  # API 클라이언트, i18n, sortModels, pricingTable, version + vitest 단위 테스트
│   └── e2e/                      # Playwright 브라우저 회귀 스펙 (모의 API)
├── cdk/                          # 8개 CDK TypeScript 스택
│   ├── lib/stacks/               # Network, Data, Cluster, AgentCore, AppServices, …
│   └── lib/constructs/           # 재사용 가능한 FargateServiceConstruct (L3) + pinned-image.ts (digest 고정 이미지 context)
├── docs/
│   ├── architecture.md           # 전체 시스템 설계
│   ├── api-reference.md          # 엔드포인트 레퍼런스
│   ├── onboarding.md             # 온보딩 가이드: 로컬 환경 구성, 핵심 개념, 자주 하는 작업
│   ├── decisions/                # ADR-001 ~ ADR-045
│   ├── images/                   # README 스크린샷 (ui/*-en.png, ui/*-ko.png), 아키텍처 구성도와 인포그래픽 (architecture/)
│   └── runbooks/                 # 배포, 롤백, 트러블슈팅
├── scripts/readme-art/           # README 아키텍처 구성도와 인포그래픽 생성 스크립트 (build.sh)
├── CHANGELOG.md                  # Keep a Changelog 형식 (bilingual, 저장소 루트)
└── Makefile                      # `make verify` — CDK/백엔드 검사 + 프론트엔드 타입·단위 테스트
```

## 테스트

```bash
# 전체 검증: CDK lint, typecheck, jest, cdk-nag synth + 백엔드 ruff(미설치 시
# 건너뜀), pytest + 프론트엔드 typecheck, vitest
make verify

# 백엔드 테스트만
cd backend && pytest -q

# CDK 테스트만
cd cdk && npm test

# 프론트엔드 단위 테스트(vitest)와 타입 체크
cd frontend && npm test && npm run typecheck
```

브라우저 회귀 검증은 모의 API를 사용하며 유료 모델 호출을 실행하지 않습니다.

```bash
cd frontend
npm ci
npx playwright install --with-deps chromium webkit
npm run test:e2e
```

대시보드에서 정상·오류·과부하·수집 지연·미수집을 구분하고, 검색·상태·정렬·추세 선택을 URL로 유지합니다. 공용 메뉴·로그인·언어·오류 복구 동작을 모니터링 화면 전반에 적용했습니다. 리뷰와 검증 기록은 `docs/reviews/2026-09-22-monitoring-ux.md`에 있습니다.

## API 문서

FastAPI 백엔드는 자동 생성된 OpenAPI 문서를 제공합니다:

```text
https://<your-cloudfront-domain>/docs    # Swagger UI
https://<your-cloudfront-domain>/openapi.json
```

주요 엔드포인트 그룹:

| 그룹 | 경로 prefix | 인증 |
|------|-------------|------|
| 인증 | `/api/auth/*` | login/register 공개, `/me` JWT 필요 |
| 자동 프로빙 | `/api/auto-probe/*` | 조회 공개, 실행은 JWT 필요 |
| 결과 조회 | `/api/results/*` | 공개 |
| 모델 목록 | `/api/models` | 공개 |
| 수동 프로빙 | `/api/probes/run` | JWT 필요 |
| 비교 실험실 | `/api/compare/run` | JWT 필요 |
| 프롬프트 | `/api/prompts/*` | 목록 공개, 생성, 삭제, 최적화는 JWT 필요 |
| 비용 / 신뢰성 / 효율성 / 분석 | `/api/{cost,reliability,efficiency,analysis}/*` | 공개 |
| 비용 단가 | `/api/pricing`, `/api/pricing/export` | 공개, 검토 대기 승인(`/api/admin/pricing/*`)은 admin 전용 |
| 패리티 런 | `/api/parity/*` | 조회 공개, 실행은 JWT 필요 |
| Claude API 기능 검증 | `/api/features/*` | 조회 공개, 실행은 JWT 필요 |
| GPT on AWS | `/api/gptbench/*` | 공개 |
| 챗봇 | `/api/chat/*` | 공개; 서명된 브라우저 세션 또는 로그인 사용자별 대화 |
| 인사이트 | `/api/insights/*` | 재생성 시 JWT 필요 |
| 관리자 | `/api/admin/*` | admin 전용 |
| 헬스 체크 | `/api/health` | 공개 |
| 접속 통계 | `/api/presence` | GET 공개, POST는 허용된 Origin과 서명된 방문자 쿠키 필요 |

엔드포인트별 요청과 응답 상세는 `docs/api-reference.md`를 참고합니다.

## 기여 방법

1. GitHub에서 저장소를 **Fork**합니다.
2. `main`에서 **브랜치**를 생성합니다: `git checkout -b feat/your-feature`.
3. Conventional Commits 형식으로 **커밋**합니다: `feat(scope): add X` / `fix(scope): handle Y`.
4. 브랜치를 **Push**합니다: `git push origin feat/your-feature`.
5. `main`을 향한 **Pull Request**를 등록하고 요약과 테스트 증거(`make verify` 출력)를 첨부합니다.

Push 전에 `make verify`를 실행합니다. CI(`.github/workflows/ci.yml`)는 `make verify`를 호출하지 않고, `main` push와 모든 pull request에서 세 job을 따로 실행합니다. backend(Python 3.11 pytest), frontend(typecheck, vitest, production build, 그 빌드 대상 Playwright e2e), cdk(`tsc --noEmit`, jest)입니다. ruff, CDK ESLint 검사, cdk-nag `cdk synth`는 `make verify`에서만 실행됩니다.

## 라이선스

이 프로젝트는 MIT 라이선스 하에 배포됩니다.

## 연락처

- 메인테이너: **최우형 (WooHyung Choi)** ([@whchoi98](https://github.com/whchoi98))
- 이슈: [github.com/whchoi98/model-monitoring/issues](https://github.com/whchoi98/model-monitoring/issues)
- 이메일: whchoi98@gmail.com

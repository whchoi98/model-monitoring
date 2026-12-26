# Onboarding Guide — Bedrock LLM Monitor

## Prerequisites

- AWS account with Bedrock access (us-east-1, ap-northeast-2)
- Python 3.11+ installed (production and CI run 3.11; on the dev host the system `python3` is 3.9, so use `python3.12`)
- Node.js 20.9+ and npm installed
- Docker and docker compose installed

## Local Development Setup

### 1. Clone the repository
```bash
git clone https://github.com/whchoi98/model-monitoring.git
cd model-monitoring
```

### 2. Start PostgreSQL
```bash
docker compose up -d
docker exec monitoring-postgres pg_isready -U postgres
```

### 3. Backend setup
```bash
cd backend
cp ../.env.example .env   # Edit with your values
pip install -r requirements.txt
python -m uvicorn main:app --host 0.0.0.0 --port 8000
```

### 4. Frontend setup
```bash
cd frontend
npm install
npm run dev
```

### 5. Access the dashboard
- Frontend: http://localhost:3000
- Backend API: http://localhost:8000/docs (Swagger UI)

## Environment Variables

| Variable | Description | Example |
|----------|-------------|---------|
| `JWT_SECRET_KEY` | JWT signing key (required) | `your-secret-key-here` |
| `DATABASE_URL` | PostgreSQL connection | `postgresql://postgres:yourpass@localhost:5432/monitoring` |
| `SEED_ADMIN_USERNAME` | Seed admin username | `admin` |
| `SEED_ADMIN_PASSWORD` | Initial admin password (8+ chars) | `changeme123` |
| `PUBLIC_BASE_URL` | Public URL for email links (falls back to the first `PRESENCE_ALLOWED_ORIGINS` entry) | `https://your-domain.com` |

> `ADMIN_EMAIL` is hardcoded in `backend/auth.py` (`whchoi98@gmail.com`), not an env var.

## Key Concepts

- **Auto Prober**: Separate Fargate task (EventBridge Scheduler, every 5 min) that probes all models — `run_cycle()` in `auto_prober.py`, NOT an in-process daemon
- **Manual Probe**: Authenticated SSE streaming probe via `/api/probes/run`
- **Model Cards**: Catalog coverage, current failures, stale results and unmeasured channels; search/filter/sort and select cards to compare trends. TTFT / total latency / TPS values are graded per workload category — blue normal, amber ▲ warning, rose ◆ critical; thresholds live in `frontend/src/lib/metricGrade.ts` (v2.28.0, ADR-029).
- **Trend Charts**: Actual elapsed time with explicit gaps for failed or missing measurements. Filter/selection state is preserved in dashboard URLs.
- **Shared UI**: Public pages render during sign-in checks. Failed reads keep same-query cached results with a warning and retry; a changed filter cannot display an older query's data.
- **Model Explorer** (`/models`, v2.9.0): per-model cards with channel info, unit prices from `/api/pricing`, and copy-paste code examples per API (Converse / InvokeModel / Messages / Responses)
- **Unit Prices** (`/pricing`, v2.30.0; v2.31.0 adds prompt-caching prices on every channel, GPT long-context prices and an OpenAI official price column): Standard input/output price per model family and channel with source footnotes and CSV / Markdown / JSON download. The PricingSync Fargate task refreshes prices from official sources every 12 hours into `price_history`; costs use the price in effect at each probe's time, and a change above 50% waits for admin approval — see ADR-030
- **Parity Run** (`/parity`, v2.11.0): Fargate sweep every 12 hours probing model × API surface × feature with execution evidence — see `backend/parity/CLAUDE.md` and ADR-021
- **Comparison Lab**: one prompt → N models in parallel via `/api/compare/run` (SSE, auth)
- **GPT on AWS** (`/gpt-on-aws`, v2.18.0): GPT TTFB/TTFT bench on 26 channels every 15 minutes (GptBench Fargate task, parallel lanes per host — `cris` and `mantle-us-east-1` since v2.38.0, GPT 5.4 dropped in v2.39.0, GPT 5.5 and GPT 5.6 Terra in v2.43.0, GPT 6.2 Astra and GPT 6.2 Sol added in v2.44.0, GPT 5.6 Terra back on Global and us-east-1 in v2.45.0, GPT 6.3 Astra added in v2.47.0, whose env is not deployed, so production measures 23 channels) — see `backend/gptbench.py`
- **Claude API Features** (`/claude-features`, v2.23.0): daily (17:30 UTC) execution-evidence sweep of 39 rows × 5 surfaces × 9 representative models (1755 cells since v2.49.0, which added Claude Opus 5.6 and Claude Sonnet 5.6; 7 models and 1365 cells in v2.42.0 to v2.48.x) — see `backend/claude_features/CLAUDE.md` and ADR-026
- **Insights**: Claude Haiku 5.5 (`INSIGHTS_MODEL_ID`) KO and EN summaries every 5 minutes (Insights Fargate task, `insights_runner.py`)
- **Channels**: 63 active channels (v2.49.0 added Claude Opus 5.6 and Claude Sonnet 5.6 on three channels each, the Bedrock Global and US cross-region profiles and Claude Platform on AWS, after AWS announced both models on 2026-12-21, with no new env, IAM or CDK change, ADR-045; v2.49.0 was deployed on 2026-12-22, `docs/runbooks/deploy.md` §5-23; 57 in v2.48.0, which added the Seoul in-region channel of Claude Opus 5.5, `bedrock:ap-northeast-2:anthropic.claude-opus-5-5`, after AWS announced in-region support for the model in Seoul on 2026-12-18, with no new env, IAM or CDK resource, ADR-044; v2.48.0 was deployed on 2026-12-19; 56 in v2.47.0, which added OpenAI GPT 6.3 Astra — Global, US and Mantle us-east-1, one model id env `BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID` on both CDK stacks, no IAM change, ADR-043; the env of v2.47.0 is not deployed, because the account's applied Service Quotas for the model are 0 TPM and all three channels returned 429 on 2026-12-11 and again on 2026-12-18, so production runs without them (v2.49.0, 60 channels since 2026-12-22) until the quota exists, `docs/runbooks/deploy.md` §5-20 and §5-21; 53 in v2.46.0, which added Amazon Ergo 1.0 on the Bedrock Global and US cross-region profiles (`global.amazon.ergo-1.0` called from ap-northeast-2, `us.amazon.ergo-1.0` from us-east-1) and put Nova 2.0 Lite and Ergo 1.0 in one Amazon group, with no new env, IAM or CDK change; Ergo always reasons before it answers, so its probes send an output limit of at least 4096 tokens and its TPS is output tokens divided by total response time; it is not on `/gpt-on-aws` or `/claude-features`, ADR-041; 51 in v2.45.0, which brought OpenAI GPT 5.6 Sol, Terra and Luna back — Global CRIS and Mantle us-east-1 each, no US CRIS channel, three model id envs back on both CDK stacks, the hide pattern `GPT 5.6` removed, ADR-040; 45 in v2.44.0, which added OpenAI GPT 6.2 Astra and GPT 6.2 Sol — Global, US and Mantle us-east-1 each, two model id envs on both CDK stacks, ADR-039; 39 in v2.43.0, which dropped Claude Opus 4.8 Global, US and CP, GPT 5.6 Sol, Terra and Luna Global and us-east-1 and GPT 5.5 us-east-1, their stored rows hidden by `Claude Opus 4.8`, `GPT 5.6`, `GPT 5.5`, ADR-038; 49 in v2.42.0, which dropped Claude Fable 5 Global, US and CP, its stored rows hidden by the pattern `Claude Fable 5 (`, ADR-037; 52 in v2.41.0, which added Claude Fable 5.2, ADR-036; 49 in v2.39.0 — Claude Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5 and GPT 5.4 left monitoring, their stored rows hidden by `backend/visibility.py`, ADR-034) — Bedrock Global, US and Seoul in-region (`bedrock:<region>:<fm-id>` keys, ADR-031), Claude Platform on AWS, OpenAI Mantle (us-east-1 only since v2.38.0, ADR-033) and Global/US CRIS; adding a model touches both `backend/prober.py` and the pricing tables (`pricing_sources.py`, `pricing_seed.py`)

## Common Tasks

> Production runs on ECS Fargate (not systemd/EC2). Use ECS, not `systemctl`.

| Task | Command |
|------|---------|
| Redeploy backend (prod) | `aws ecs update-service --cluster bedrock-monitor --service backend --force-new-deployment` |
| Redeploy frontend (prod) | `aws ecs update-service --cluster bedrock-monitor --service frontend --force-new-deployment` |
| View backend logs (prod) | `aws logs tail /ecs/backend --follow` |
| View autoprober logs | `aws logs tail /ecs/autoprober --since 1h` |
| View parity run logs | `aws logs tail /ecs/parityrun --since 1d` |
| View price sync logs | `aws logs tail /ecs/pricingsync --since 13h` |
| View GPT bench logs | `aws logs tail /ecs/gptbench --since 1h` |
| View Claude API Features logs | `aws logs tail /ecs/features --since 1d` |
| View insights logs | `aws logs tail /ecs/insights --since 1h` |
| Run backend tests | `cd backend && python3.12 -m pytest tests/ -q` |
| Run every local check (CDK, backend, frontend; no e2e) | `make verify` |
| Trigger probe (local, JWT) | `curl -X POST -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/auto-probe/trigger` |
| Access DB (local) | `docker exec -it monitoring-postgres psql -U postgres -d monitoring` |

## UI regression checks

```bash
cd frontend
npm ci
npx playwright install --with-deps chromium webkit
npm test
npm run test:e2e
# Run the same browser flows against a production build:
npm run build
PLAYWRIGHT_USE_PRODUCTION=1 npm run test:e2e
```

Browser tests intercept API requests and use fixtures. They do not start paid
probes or write monitoring data. Stop a development server on port 3100 before
using production mode; the local test runner reuses an existing server.

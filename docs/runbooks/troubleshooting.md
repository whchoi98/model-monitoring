# Runbook — 트러블슈팅

증상별 확인과 조치. 배포 절차는 [deploy.md](deploy.md), 되돌리기는 [rollback.md](rollback.md)를 본다.

## 인사이트 — EN 요약 누락(KO만 저장), 태스크 겹침, 요약 중 DB 락 (2026-09-30, v2.32.2)

**배경**: Insights 태스크(`rate(5 minutes)`, `python -m insights_runner --window 6h`, 로그 그룹 `/ecs/insights`)는 KO와 EN 요약을
Sonnet 4.6(`global.anthropic.claude-sonnet-4-6`)으로 만든다. v2.32.1까지는 비스트림 `converse`를 기본 boto3 client(read timeout
60초, legacy 재시도 5회)로 KO 다음 EN 순서로 불렀다. `converse`는 생성이 끝나야 첫 바이트가 오는데 요약이 5.4k~6.3k토큰이라
55~75초가 걸렸고(초당 90~110토큰), 48시간 호출 로그에서 EN 첫 시도의 85%, KO의 37%가 60초를 넘었다. EN이 실패하면 KO만 저장했고
(`summary_md_en`이 null이면 인사이트 패널의 EN 화면은 KO 본문을 보여 준다) 24시간 279건 중 109건이 그랬다. 실패 한 번이 5 × 60초 +
backoff라 태스크가 6~7분으로 늘어 다음 태스크와 겹쳤고, 서버는 클라이언트가 포기한 시도도 끝까지 생성해 과금했다(호출의 72%).
같은 태스크는 통계를 읽은 세션을 요약 내내 열어 두어 `probe_runs`, `probe_results`(+ 인덱스)의 ACCESS SHARE 락을 쥐었다. 그동안
backend가 기동하면 lifespan 마이그레이션 블록의 `ALTER TABLE probe_runs ADD COLUMN IF NOT EXISTS …`(열이 있는지 보기 전에 ACCESS
EXCLUSIVE를 요청한다)가 5초 뒤 `LockNotAvailable`로 실패했다(2026-09-30 기동 네 번 중 두 번, 블록은 non-fatal이라 backend는 떴다).

v2.32.2부터:

1. 통계를 읽은 세션은 요약 전에 닫고, 저장은 요약 뒤 새 세션의 짧은 트랜잭션이다. `POST /api/insights/regenerate` 스레드도 같은
   함수이고, `/stream-regenerate`는 generator 세션을 통계 뒤에 rollback하고 인증의 요청 세션을 스트림 전에 닫는다. 챗봇, OptimizePrompt,
   Comparison Lab, 패리티 런, Claude API Features 런도 느린 호출 전에 읽기 트랜잭션을 끝낸다. `POST /api/probes/run`은 아직이다.
2. 요약은 인사이트 전용 client(connect 10초, read 60초, standard 재시도 total_max_attempts 2)의 `converse_stream`이다. read
   timeout은 청크 사이 대기 상한이고, 호출 전체는 `INSIGHTS_CALL_WALL_CLOCK_S`(기본 180초, max_tokens 8192를 초당 약 45토큰으로
   만드는 시간)에서 끊는다. botocore 재시도는 응답 헤더 전에만 일어나 생성을 다시 과금하지 않는다. KO와 EN은 동시에 만든다.
3. 스트림이 열린 뒤 끊기면(청크 사이 read timeout, 연결 끊김, 스트림 안의 오류 이벤트) 호출 상한이 90초 이상 남았을 때만 한 번
   다시 부른다. wall-clock 만료는 다시 부르지 않는다. 프롬프트, max_tokens 8192, temperature 0.1은 그대로다.
4. 태스크 예산 `INSIGHTS_TASK_BUDGET_S`(기본 240초, 프로세스 시작부터, CLI만): 호출 상한은 마감 15초 전까지로 줄고, 메인 스레드는
   마감에서 워커를 포기하고 KO를 저장하며, 마감 + 15초에 백스톱이 exit 1로 끝낸다. 태스크는 늦어도 기동 약 255초 뒤에 끝나므로 5분
   주기와 겹치지 않는다. 조사 시뮬레이션(48시간 실측 지연)의 예상은 EN 성공 약 99%, 태스크 p50 약 105초, 호출 수 run당 약 2건이다.
5. 언어마다 `insights summary <ko|en>: <초>s, output_tokens=…, input_tokens=…, stop_reason=…, chars=…, attempts=…`(INFO)를
   남기고, max_tokens에서 멈추면 `insights summary <lang> stopped at max_tokens (8192), …`(WARNING)이다.

### 증상

- 인사이트 패널의 EN 화면이 한국어 본문이다. `GET /api/insights?limit=10`의 `summary_md_en`이 null이다.
- `/ecs/insights`에 `EN insight generation failed; KO만 저장`이 있다. v2.32.1 이하는 그 아래 `ReadTimeoutError … read timeout=60`
  traceback, v2.32.2는 바로 앞에 `insights summary en failed after …` 한 줄이 원인을 적는다.
- Insights 태스크가 5분 넘게 돈다(v2.32.1 이하: EN 실패 run 6분 30초~6분 45초, EN 성공 run 2분 15초~2분 35초).
- `/ecs/backend` 기동 로그에서 기동 5초 뒤에 `Migration block failed`와 `LockNotAvailable … ALTER TABLE probe_runs ADD COLUMN IF NOT
  EXISTS is_auto`가 나온다.

### 확인

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net

# 1. 최근 인사이트 10건 — EN이 빠진 건
curl -s "https://$CF_DOMAIN/api/insights?limit=10" | jq '[.[] | {id, created_at, en: (.summary_md_en != null)}]'

# 2. 언어별 결과(v2.32.2) — 소요 시간, 출력 토큰, 재시도, 실패, 예산 초과, 저장
aws logs tail /ecs/insights --since 1h --region $REGION \
  | grep -E "insights summary|EN insight generation failed|insights_runner 실패|task budget|deadline|insight id="

# 3. 태스크 길이 — 정지한 태스크는 약 1시간만 조회된다. 컨테이너 이름은 insightstaskdef(containers[0]은 GuardDuty 사이드카일 수 있다)
FAM=$(aws ecs list-task-definition-families --family-prefix BedrockMonitorSchedulerInsightsTaskDef --status ACTIVE \
  --region $REGION --query 'families[0]' --output text)
for T in $(aws ecs list-tasks --cluster bedrock-monitor --family "$FAM" --desired-status STOPPED \
    --region $REGION --query 'taskArns[]' --output text); do
  aws ecs describe-tasks --cluster bedrock-monitor --tasks "$T" --region $REGION \
    --query "tasks[].[startedAt,stoppedAt,containers[?name=='insightstaskdef'].exitCode|[0]]" --output text
done

# 4. backend 기동의 마이그레이션 블록 — 기동 시각과 5초 뒤 실패
aws logs tail /ecs/backend --since 6h --region $REGION | grep -E "Migration block|LockNotAvailable"
```

| 표지(2번) | 뜻 | 조치 |
|-----------|----|------|
| `insights summary en: 7x.xs, output_tokens=6xxx, …, attempts=1` | 정상. 60초를 넘는 생성도 스트림으로 받았다 | 없음 |
| `… interrupted after …, retrying (attempt 2/2)` 뒤 `insights summary en: …, attempts=2` | 스트림이 끊겨 한 번 다시 불러 성공 | 드물면 없음. 매 run이면 Bedrock 쪽(리전 배분, 스로틀링) 확인 |
| `insights summary en failed after 18x.xs … exceeded the 180s wall-clock limit` | 처리량이 초당 약 45토큰 밑(관측상 1% 미만) | 몇 건이면 없음(KO만 저장). 계속되면 출력 크기를 본다(아래) |
| `… stopped at max_tokens (8192), …` | 요약이 잘렸다. 모델 수에 비례해 EN 출력이 늘어 약 75모델부터 자주 걸린다 | 프롬프트로 출력을 줄이는 결정이 필요하다(프롬프트 골든 `backend/tests/fixtures/insights_prompts_v2320.json`이 바뀐다) |
| `insights summary ko: … left for the call (< 30s), not calling Bedrock` 또는 `summary did not finish before the task deadline` | 태스크 예산 부족(DB 조회나 헤더 대기가 길었다) | 반복되면 DB 지연(`streamed read over the …`)과 Bedrock 헤더 지연을 본다 |
| `insights_runner: task budget 240s + 15s grace passed, exiting 1 …` | 백스톱이 프로세스를 끝냈다(요약이 예산 안에 돌아오지 않았다) | 다음 태스크는 정상 시작한다. 반복되면 로그 스트림을 보관하고 원인을 본다 |

- 3번 태스크가 약 255초를 넘게 RUNNING이면 v2.32.1 이하 이미지이거나 새 유형이다. 이미지 digest를 확인한다.
- 4번 실패가 v2.32.2 이미지에서도 Insights 태스크와 겹쳐 나오면 다른 경로가 락을 쥔 것이다. 느린 외부 호출(Bedrock, AgentCore,
  HTTP) 동안 세션 트랜잭션을 열어 두는 코드를 찾는다(`backend/tests/test_insights_locks.py`, `test_session_release.py`의 패턴).

### 조치

- 설정은 env로만 바꾼다(Insights 태스크 정의, 기본값이 권장값이다): `INSIGHTS_CALL_WALL_CLOCK_S`(호출 상한), `INSIGHTS_TASK_BUDGET_S`
  (태스크 예산). 예산을 5분 주기에 가깝게 올리면 태스크가 다시 겹칠 수 있다(백스톱은 예산 + 15초).
- `POST /api/insights/regenerate`(backend 스레드)에는 태스크 예산이 없고 호출 상한 180초만 있다. `/stream-regenerate`의 Bedrock
  호출은 바뀌지 않았다(기본 client의 converse_stream, 청크 사이 60초, wall-clock 상한 없음).
- 새 코드를 추가할 때: 느린 외부 호출 전에 읽기 트랜잭션을 끝낸다(세션 close, rollback, commit). 요청 세션을 쓰는 스트리밍
  엔드포인트는 FastAPI 0.142에서 세션이 스트림 끝까지 살아 있으므로, `Depends(get_db)`로 같은 세션을 받아 스트림 전에 닫는다.

## backend OOM — 전체 API 502/503/504, 컨테이너 exit 137 (2026-09-30 `/analysis`)

**배경**: backend 서비스는 태스크 하나(1024 MiB, desiredCount 1)다. 컨테이너가 메모리 한도를 넘으면 ECS가 SIGKILL로 죽이고(exit
137), 새 태스크가 헬스체크를 통과할 때까지 `/api/*` 전체가 CloudFront에서 502/503/504다(2026-09-30은 약 1~2분). 2026-09-30 16:01 UTC
(v2.32.0)에는 공개 `/analysis` 화면이 `/api/analysis/stop-reasons`와 `/api/analysis/output-length`(기본 7d)를 동시에 불렀고, 두 요청이
창 안의 success 행(약 12만 행)을 `prompt`, `output_text`까지 담은 ORM 엔티티로 모두 읽었다. psycopg2가 결과 전체를 버퍼링하는 몫까지
요청 하나가 0.3~0.55 GB라 첫 로드에서 메모리가 20%에서 57%로 올랐고, 두 번째 로드에서 OOM이 났다. 같은 유형의 앞선 사고는 2026-09-01
`/api/results/stats`(기간을 주지 않으면 테이블 전체, v2.22.1에서 24시간 기본값)다.

수정 뒤에는 공개 집계 엔드포인트가 엔티티를 읽지 않는다. 분석 두 엔드포인트는 DB에서 `GROUP BY`로 센 값만 읽고, 신뢰성, 효율성, 비용
추이, 결과 통계는 쓰는 열만 `yield_per`로 나눠 읽는다(PostgreSQL 서버 측 커서). 창은 화면이 고를 수 있는 가장 긴 창까지다. 분석과 비용
(요약, 채널 비교, 추이)은 30d, 신뢰성과 효율성은 7d다. 이를 넘는 `window`, 0 이하인 `window`(`0h`, `-5d`), 읽을 수 없는 `window`, now − 창이
datetime 범위를 벗어나는 `window`는 DB를 읽기 전에 422로 끝난다(`backend/window_spec.py`). 예전(v2.32.0)에는 `?window=`를 받는 공개 조회
엔드포인트 모두 창 상한이 없었고, 0과 음수 창은 빈 응답(200), 읽을 수 없거나 datetime 범위를 넘는 창은 500이었다. 결과 통계는 `run_id` 없이 31일보다 이른 `start_time`을 31일 전으로
당긴다(그래서 `end_time`까지 31일보다 이르면 빈 결과다).

JWT 엔드포인트인 인사이트 재생성(`POST /api/insights/regenerate`, `/api/insights/stream-regenerate`)도 backend 프로세스 안에서
`probe_results`를 읽는다. 예전에는 body `window`에 상한이 없었고(`3650d`도 받았다), `insights_runner.collect_stats_for_window`와
`run_once`가 `ProbeResult` 엔티티를 `.all()`로 적재했다. `run_once`의 `ProbeRun` 엔티티 조회는 `ProbeRun.results`(`lazy="selectin"`)로 그
run들의 결과 엔티티를 한 번 더 끌어왔다. 지금은 body `window`가 최대 24h(인사이트 패널은 6h를 보낸다)이고 넘거나, 0 이하이거나, 읽을 수
없으면 스레드와 스트림을 시작하기 전에 422다. 통계는 `compute_stats`가 쓰는 다섯 열(`model_name`, `status`, `ttft_ms`,
`total_latency_ms`, `tps`)만 `yield_per`로 읽고, `run_once`는 run id만 읽는다. 스케줄 태스크(`python -m insights_runner --window 6h`)의
CLI에는 상한이 없다.

### 증상

- 모든 화면이 불러오기 오류이고 `/api/health`까지 502/503/504다. 몇 분 안에 저절로 돌아온다(새 태스크 기동).
- ECS 서비스 이벤트에 backend 태스크 정지와 새 태스크 시작이 연달아 있다. 정지한 태스크의 `backend` 컨테이너는 `exitCode` 137,
  `reason` `OutOfMemoryError: Container killed due to memory usage`다.
- `/ecs/backend` 로그는 traceback 없이 끊긴다(SIGKILL이라 Python이 남기지 못한다). uvicorn access log는 응답을 보낼 때 찍히므로 OOM을
  낸 요청 자체는 남지 않고, 직전에 끝난 같은 종류의 요청(2026-09-30은 첫 `/analysis` 로드의 두 요청)이 남는다.
- 서비스 `MemoryUtilization`이 요청 몇 번에 수십 %씩 계단처럼 오른다.

### 확인

```bash
REGION=ap-northeast-2
# 1. 서비스 이벤트 — 태스크 정지와 시작 시각
aws ecs describe-services --cluster bedrock-monitor --services backend --region $REGION \
  --query 'services[0].events[:10].[createdAt,message]' --output text

# 2. 정지한 태스크의 종료 사유 — 정지한 태스크는 약 1시간만 조회된다. containers[0]은 GuardDuty 사이드카일 수 있어 이름으로 고른다
for T in $(aws ecs list-tasks --cluster bedrock-monitor --service-name backend --desired-status STOPPED \
    --region $REGION --query 'taskArns[]' --output text); do
  aws ecs describe-tasks --cluster bedrock-monitor --tasks "$T" --region $REGION \
    --query 'tasks[].[stoppedAt,stoppedReason,containers[?name==`backend`].[exitCode,reason]]' --output text
done

# 3. 메모리 추이(1분 최대값, 사고 전후 1시간) — 계단 모양이면 요청 단위 적재
aws cloudwatch get-metric-statistics --namespace AWS/ECS --metric-name MemoryUtilization \
  --dimensions Name=ClusterName,Value=bedrock-monitor Name=ServiceName,Value=backend \
  --start-time <UTC 시작> --end-time <UTC 끝> --period 60 --statistics Maximum --region $REGION

# 4. OOM 직전에 끝난 요청 — access log의 마지막 줄들(죽인 요청은 응답 전에 끊겨 없다)
aws logs tail /ecs/backend --since 2h --region $REGION | grep -E '"GET /api/' | tail -40
```

- 2번이 `exitCode` 137이고 `OutOfMemoryError`면 이 문서의 경우다. 다른 `stoppedReason`(헬스체크 실패, 배포 서킷 브레이커)은
  [rollback.md](rollback.md)와 [deploy.md](deploy.md)를 본다.
- 4번 마지막 줄들에 창이 큰 공개 집계 요청(`window=`, `start_time=`, `hours=`)이나 `POST /api/insights/regenerate`,
  `/api/insights/stream-regenerate`가 몰려 있으면 요청 단위 적재다. 인사이트 재생성은 body에 창이 있어 access log에 창이 남지 않는다.
  `insight regenerate requested by user=… window=…` 로그 줄(`/regenerate`만 남긴다)로 창을 확인한다.

### 조치

- 이미 복구된 뒤라면 할 일은 원인 요청 확인이다. 운영 이미지가 v2.32.0 이하(창 상한 없음)면 이 수정이 들어간 이미지로 배포한다.
- 새 엔드포인트나 조회를 추가할 때 지킬 것: 집계에서 `db.query(ProbeResult)` 엔티티를 읽지 않고, run 목록도 `db.query(ProbeRun)`
  엔티티로 읽지 않는다(`results`가 `selectin`이라 그 run들의 결과 엔티티를 함께 적재한다, `routers/auto_probe.py`처럼 `ProbeRun.id` 같은
  열만 읽는다). 가능하면 SQL로 집계하고, 값 목록이 필요하면(백분위) 쓰는 열만 `yield_per`로 읽는다. 창에는 화면 최대값의 상한을 둔다(`window_spec.parse_window`, `Query(le=…)`,
  JWT 엔드포인트의 body 창도 같다). 응답은 `backend/tests/test_read_scan_bounds.py`의 골든으로, 인사이트 프롬프트는
  `backend/tests/test_insights_scan_bounds.py`의 골든으로 고정돼 있다.
- 태스크 메모리를 늘리는 것(`cdk/lib/constructs/fargate-service.ts` `memoryMiB`, 기본 1024)은 임시방편이다. 창 상한이 없는
  엔드포인트는 창을 키우면 다시 넘는다.

## 기동 마이그레이션 블록 실패 — `Migration block failed` `LockNotAvailable` (2026-09-30, v2.32.2에서 수정)

**배경**: backend lifespan은 `create_tables()` 다음에 한 트랜잭션에서 `SET LOCAL statement_timeout = '30000'`,
`SET LOCAL lock_timeout = '5000'`, `pg_advisory_xact_lock(917350001)`을 건 뒤 열 5개(`probe_runs.is_auto`, `users.approved`,
`insights.summary_md_en`, `probe_results.category`, `probe_results.stop_reason`)를 확인하고, 옛 라벨 삭제 2문장, rename 21문장, 제거 모델
삭제 6문장을 실행한다(`backend/main.py`). 설정 두 개와 advisory 락은 그 트랜잭션 한정이라 커밋이나 롤백에 풀린다(v2.32.2, 아래 조치 3).
실패해도 기동은 계속하지만(non-fatal) 블록 전체가 롤백되고, 다음 기동에 다시 한다. 운영 DB에는 열 5개가 모두 있고, 삭제와 rename은
0행으로 예상된다. 그래서 실패 한 번으로 기능이 빠지지는 않는다.

v2.32.1까지는 열 5개를 기동마다 `ALTER TABLE … ADD COLUMN IF NOT EXISTS`로 실행했다. PostgreSQL은 이 문장에서 열이 있는지 보기 전에
ACCESS EXCLUSIVE 잠금부터 요청한다. 그래서 그 테이블을 읽은 트랜잭션이 하나라도 열려 있으면 no-op인데도 5초(`lock_timeout`) 뒤
`LockNotAvailable`로 블록이 실패했고, 기다리는 5초 동안 뒤에 온 `probe_runs` 조회(`/api/auto-probe/*`, AutoProber 예약, 챗봇 도구)도
그 뒤에 줄을 섰다. 2026-09-30 운영 기동 4번 중 2번이 `probe_runs.is_auto`에서 이렇게 실패했다. 두 번 모두 Insights 태스크(5분 주기, 한 번에
2~7분)가 Bedrock 요약을 기다리는 동안 `probe_runs`, `probe_results`를 읽은 트랜잭션을 열어 두고 있었다.

v2.32.2부터 블록은 advisory 락 다음에 카탈로그(`sqlalchemy.inspect`)로 열 5개를 먼저 확인하고, 빠진 열만 예전과 같은 ALTER 문장으로
더한다(`main._add_missing_startup_columns`). 열이 다 있는 평소 기동은 DDL이 없어 열린 읽기 트랜잭션을 기다리지 않는다. 로컬 postgres:16에서
`probe_results` 100만 행(1.3 GB, 캐시가 데워진 상태)으로 잰 블록 시간은 읽기 트랜잭션이 없을 때 v2.32.1과 v2.32.2 모두 0.66초였고,
`probe_runs`, `probe_results`를 읽은 트랜잭션이 열려 있을 때 v2.32.1은 5.01초 뒤 실패, v2.32.2는 0.69초에 성공했다. 열이 정말 빠진
기동(새 열을 이 블록에 넣은 릴리스)만 예전처럼 그 ALTER가 최대 5초 기다리고, 넘기면 블록이 실패해 다음 기동에 다시 한다.

### 증상

- `/ecs/backend` 기동 로그에 `Migration block failed (non-fatal, backend continues)`와 traceback이 있다. traceback 끝의 `[SQL: …]`가 막힌
  문장이다.
  1. `ALTER TABLE probe_runs ADD COLUMN IF NOT EXISTS is_auto …`(또는 다른 열)와 `canceling statement due to lock timeout`: v2.32.1 이하
     이미지면 위 배경의 원인이다. v2.32.2 이상이면 그 열이 정말 없는 DB이고, 그 테이블을 읽은 트랜잭션이 5초 넘게 열려 있었다.
  2. `SELECT pg_advisory_xact_lock(917350001)`(v2.32.1 이하는 `SELECT pg_advisory_lock(917350001)`)와 `canceling statement due to lock
     timeout`: 다른 세션이 advisory 락을 쥐고 있다. 겹친 기동의 블록이 5초 넘게 돌고 있거나, v2.32.1 이하 이미지면 앞서 실패한 블록이
     남긴 락이다(아래 조치 3).
  3. `DELETE FROM probe_results …`나 `UPDATE probe_results …`와 `canceling statement due to statement timeout`: `probe_results` 스캔이
     30초를 넘었다. 선행 와일드카드 `LIKE` 삭제 2문장은 기동마다 테이블 전체를 읽는다.
- 빠진 열을 더한 기동은 커밋 뒤 `Startup columns added: <테이블.열>` INFO 한 줄을 남긴다. 블록이 실패하면(커밋 실패 포함) 이 줄은 없다.
- v2.32.1 이하 이미지는 평범한 기동 뒤에도 세션 설정을 풀 커넥션에 남겼다. 블록의 `SET lock_timeout`(5초)과 `SET statement_timeout`
  (30초), 성능 인덱스 스레드의 `SET statement_timeout = '600000'`(10분), 라벨 복구의 `SET statement_timeout`(1분)이 그 커넥션을 쓰는
  이후 요청에 그대로 걸렸다(설정값은 `DB_STATEMENT_TIMEOUT_MS`, 기본 30초, lock_timeout 0). 기동 직후 평범한 조회가
  `canceling statement due to lock timeout`으로 실패하거나 30초를 넘겨 돌면 이 경우일 수 있다. 다른 세션의 설정은 DB에서 볼 수
  없으므로 이미지 버전으로 판단한다. v2.32.2부터 블록과 라벨 복구는 `SET LOCAL`, 인덱스 스레드는 끝날 때(실패해도)
  `RESET statement_timeout`이라 남지 않는다(`backend/tests/test_startup_pool_state.py`).

### 확인

```bash
REGION=ap-northeast-2
# 최근 24시간의 블록 실패와 열 추가 — 실패 줄 뒤 traceback의 [SQL: …]까지 본다
aws logs filter-log-events --log-group-name /ecs/backend --region $REGION \
  --start-time $(( ($(date +%s) - 24 * 3600) * 1000 )) \
  --filter-pattern '?"Migration block failed" ?"Startup columns added" ?LockNotAvailable ?"[SQL:"' \
  --query 'events[].message' --output text | head -40
```

잠금을 쥔 세션은 DB에서 찾는다(psql로 RDS에 접속할 수 있을 때). `idle in transaction`이고 `xact_age`가 긴 세션이 원인이다.

```sql
-- 블록이 건드리는 네 테이블의 잠금
SELECT a.pid, c.relname, l.mode, l.granted, a.state, now() - a.xact_start AS xact_age, left(a.query, 120) AS query
FROM pg_locks l JOIN pg_class c ON c.oid = l.relation JOIN pg_stat_activity a ON a.pid = l.pid
WHERE c.relname IN ('probe_runs', 'probe_results', 'users', 'insights')
ORDER BY l.granted, xact_age DESC;
-- advisory 락 917350001을 쥔 세션
SELECT a.pid, a.state, a.backend_start, now() - a.state_change AS idle_for, left(a.query, 120) AS query
FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid
WHERE l.locktype = 'advisory' AND l.objid = 917350001;
```

### 조치

1. 블록의 문장이 지금처럼 모두 no-op이면 실패 한 번은 그대로 둔다. 다음 기동에 다시 한다.
2. 새 열을 이 블록에 넣은 릴리스라서 1번 서명으로 실패했으면, 위 SQL로 그 테이블을 쥔 세션이 끝나기를 기다렸다가 backend를 한 번 다시
   기동한다. 기동 로그에 `Startup columns added: <테이블.열>`이 있으면 끝이다. digest 고정 태스크 정의라 같은 이미지로 재기동된다.

   ```bash
   REGION=ap-northeast-2
   aws ecs update-service --cluster bedrock-monitor --service backend --force-new-deployment --region $REGION
   ```

3. 2번 서명(advisory 락)이면 락을 쥔 pid를 위 SQL로 본다. v2.32.2부터 락은 트랜잭션 한정(`pg_advisory_xact_lock`)이라 커밋이나
   롤백에 풀리고 풀 커넥션에 남지 않는다. 쥔 세션은 state `active`나 `idle in transaction`인 다른 기동의 블록이고, 그 블록이 끝나면
   풀린다. 실패 한 번은 그대로 두고 다음 기동에 다시 한다(조치 1). v2.32.1 이하 이미지는 세션 수준 `pg_advisory_lock`이었다. 블록이
   실패하면 `finally`의 `pg_advisory_unlock`이 이미 중단된 트랜잭션에서 실행돼 실패하고, 락이 그 backend 태스크의 풀 커넥션(state
   `idle`)에 남았다. 그 커넥션이 재활용(`pool_recycle` 300초, 체크아웃 시점)되거나 태스크가 끝나야 풀리므로 약 5분 뒤 다시 기동했고,
   두 기동이 5분 안에 이어지면(재배포 반복, 서킷 브레이커 교체) 뒤 기동도 같은 서명으로 실패했다. 그 이미지에서 쥔 세션이 `idle`이면
   `SELECT pg_terminate_backend(<pid>)`로 끝내도 된다(그 커넥션은 풀이 다음 체크아웃에서 버린다).
4. DB에서 열을 직접 추가하지 않는다. 열은 이 블록(`_STARTUP_COLUMNS`)이나 `pricing_seed.ensure_price_columns`처럼 카탈로그를 먼저 보는
   멱등 경로로만 추가한다.

## 단가 열 마이그레이션 실패 — `/api/pricing` 500 `UndefinedColumn` (v2.31.0, ADR-030 v2.31.0 부록)

**배경**: v2.31.0은 이미 있는 `price_history` 테이블에 캐시와 긴 컨텍스트 단가 열 7개(`cache_read_per_mtok`,
`cache_write_per_mtok`, `cache_write_1h_per_mtok`, `long_input_per_mtok`, `long_output_per_mtok`, `long_cache_read_per_mtok`,
`long_cache_write_per_mtok`)를 추가한다. backend 기동(lifespan `_ensure_price_schema`, price seed 바로 앞의 자체 `try` 블록)과
PricingSync 러너(`create_tables()` 바로 뒤)가 `pricing_seed.ensure_price_columns`를 부른다. 이 함수는 빠진 열이 있을 때만 한
트랜잭션에서 `SET LOCAL statement_timeout = '30000'`, `SET LOCAL lock_timeout = '5000'` 뒤 `ALTER TABLE price_history ADD COLUMN IF NOT
EXISTS …`를 실행한다. ALTER는 테이블의 ACCESS EXCLUSIVE 잠금이 필요하고, 이 잠금은 읽기가 잡는 ACCESS SHARE와도 충돌한다. 그래서
그 순간 `price_history`를 읽거나 쓰는 트랜잭션이 있으면 5초 안에 잠금을 못 잡고 실패한다. 롤링 배포 중 다른 backend 태스크(v2.30.0 또는
v2.31.0)의 `/api/cost/*`, `/api/efficiency/score`(`with_row_cost` 조인), `/api/pricing` 조회가 가장 흔한 원인이고(2026-09-27 운영 실측
5~17초, 비용과 효율성 화면은 30초마다 자동 새로고침한다), 실행 중인 PricingSync 런도 원인이 된다. ALTER가 잠금을 기다리는 최대 5초 동안에는 뒤따르는
`price_history` 조회(비용 화면 포함)도 그 뒤에 줄을 선다. backend는 이 실패를 non-fatal로 넘기고 기동을 계속한다. 같은 기동의 seed도
새 열에 값을 넣으므로 함께 실패한다.

v2.31.0 backend는 열 추가나 seed가 실패하면 백그라운드 스레드(`price-schema-retry`)에서 30초 간격으로 최대 3번 `ensure_price_columns` →
`ensure_seed`(기동 때와 같은 활성 채널 집합)를 다시 하고, 처음 성공하면 멈춘다. 기동과 `/api/health`는 이 재시도를 기다리지 않는다.

### 증상

- `/pricing` 화면이 불러오기 오류이고 `/api/pricing`, `/api/pricing/export`가 HTTP 500이다. 관리자 검토 대기 목록
  (`/api/admin/pricing/pending`)도 500이다.
- `/models` 모델 카드와 상세의 단가가 "단가 정보 없음"이고 비용 단가 불러오기 오류 안내가 뜬다(단가는 `/api/pricing` `models`에서 읽는다).
- `/ecs/backend` 로그에 기동 때 `Price column migration failed (non-fatal, backend continues)`와 traceback(대개
  `canceling statement due to lock timeout`)이 있고, 요청마다 `UndefinedColumn`(`column price_history.cache_read_per_mtok does not
  exist` 등)이 찍힌다. 같은 기동의 `Price seed failed (non-fatal, backend continues)`도 함께 있을 수 있다(seed가 새 열에 값을 넣는다).
  재시도 스레드는 `Price schema retry n/3 failed`(traceback 포함)나 `Price schema retry n/3 succeeded`를 남기고, 3번 모두 실패하면
  `Price schema retries exhausted (3); …`로 끝난다.
- 비용 화면(`/api/cost/*`)과 효율성 점수(`/api/efficiency/score`)는 정상이다. 비용 조인은 입력, 출력 열만 고른다.
- PricingSync 런은 열 추가 단계에서 exit 1로 끝난다. `/ecs/pricingsync`에 `pricing_sync_runner: ensure_price_columns failed`와
  traceback이 있고, 그 뒤 모델 등록과 `pricing_sync_runner: … active channels` 줄이 없으며, 새 런 행이 없다(`last_sync`가 그대로).

### 확인

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
curl -s -o /dev/null -w '%{http_code}\n' "https://$CF_DOMAIN/api/pricing"
# 최근 6시간의 열 추가 실패, 재시도 결과, UndefinedColumn
aws logs filter-log-events --log-group-name /ecs/backend --region $REGION \
  --start-time $(( ($(date +%s) - 6 * 3600) * 1000 )) \
  --filter-pattern '?"Price column migration failed" ?"Price schema retry" ?"Price schema retries exhausted" ?UndefinedColumn' \
  --query 'events[].message' --output text | head -40
```

잠금을 쥔 세션은 DB에서 `price_history` 관계의 잠금으로 찾는다(psql로 RDS에 접속할 수 있을 때).

```sql
SELECT a.pid, l.mode, l.granted, a.state, now() - a.xact_start AS xact_age, left(a.query, 120) AS query
FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid
WHERE l.relation = 'price_history'::regclass
ORDER BY l.granted DESC, xact_age DESC;
```

### 조치

1. 먼저 재시도 결과를 본다. backend가 30초 간격으로 3번 다시 시도하므로, 위 로그에 `Price schema retry n/3 succeeded`가 있고
   `/api/pricing`이 200이면 끝이다. 재시도가 아직 도는 중이면(기동 뒤 약 2분 안) 끝나기를 기다린다. 실패 줄이 이어지면 위 SQL로
   `price_history` 잠금을 쥔 세션(granted true, 오래된 `xact_age`)을 확인한다. 대개 다른 backend 태스크의 비용, 효율성, 단가 조회나
   실행 중인 PricingSync 런이다.
2. 재시도도 모두 실패했으면(`Price schema retries exhausted`) PricingSync를 1회 수동 실행한다(`deploy.md` §5-5의 2번 명령). 러너는
   `create_tables()` 바로 뒤에 같은 열 추가를 먼저 하고, 이어서 seed와 동기화를 한다. 또는 backend 서비스 태스크를 다시 기동한다. 새
   태스크의 lifespan이 빠진 열을 다시 확인하고 추가한다(실패하면 다시 재시도 스레드가 돈다). digest 고정 태스크 정의라 같은 이미지로
   재기동되고 코드는 바뀌지 않는다. 롤아웃이 끝난 뒤, 비용과 효율성 화면을 열어 둔 창이 적을 때 실행한다.

   ```bash
   REGION=ap-northeast-2
   aws ecs update-service --cluster bedrock-monitor --service backend --force-new-deployment --region $REGION
   ```

3. `/api/pricing`이 200이면 끝이다. 같은 기동에서 seed가 실패했어도 재시도, 재기동한 태스크나 러너가 seed를 다시 넣는다(model_id 단위
   멱등, 기존 seed 행의 빈 확장 열 채우기).
4. DB에서 열을 직접 추가하지 않는다. 열은 타임아웃을 건 멱등 경로(`ensure_price_columns`)로만 추가한다.

## 비용 단가 동기화 실패 — "자동 확인 안 됨" 배지 (v2.30.0, ADR-030)

**배경**: PricingSync 태스크(`python -m pricing_sync_runner --once`, `rate(12 hours)`)가 공식 출처 4개에서 활성 49채널(v2.39.0)과 OpenAI 공식
가격 9채널(표시 전용 `openai-list:<family_key>`, v2.31.0)의 단가(입력, 출력, 캐시, 긴 컨텍스트)를 읽는다. Bedrock agreement offer rate
card(Bedrock Claude 18 + OpenAI 22, FM 17개를 순차 호출 — v2.39.0, 서울 in-region 2채널은 `APN2_*_standard`, v2.32.0. v2.48.0의 서울 Claude Opus 5.5 채널은 오퍼가 2026-12-18부터 리전 접두가 없어 접두 없는 `*_standard` 값을 읽는다), AWS Price List API(Nova 2.0 Lite, v2.46.0부터 Ergo 1.0 Global과 US), Anthropic
`https://platform.claude.com/docs/en/about-claude/pricing.md`(Claude Platform on AWS 8), OpenAI
`https://developers.openai.com/api/docs/pricing.md`(OpenAI 공식 가격 9)다. 2026-10-27 확인으로 OpenAI 문서 Standard 표의 "cache writes" 열이
"30m write"와 "12h write"로 바뀌어 OpenAI 공식 가격의 캐시 쓰기 두 필드는 동기화가 읽지 못한다(None 관측은 변경이 아니라 seed 값이 남는다, ADR-033 후속). 공식 값을 구하지 못한 채널은
기존 단가를 그대로 두고(`skipped:<reason>`) 화면에 "자동 확인 안 됨"으로 드러난다. 비용 계산은 멈추지 않는다 — 마지막 유효 단가를
계속 쓴다.

### 증상

- `/pricing` 셀에 "자동 확인 안 됨" 배지. `verification`이 `stale`(마지막 확인이 가장 최근에 끝난 런보다 이전, 배지 옆 설명
  "공식 출처 확인 <날짜>", `observed_at`이 없으면 "공식 출처 확인일 없음") 또는 `seed_only`(한 번도 확인되지 않음, 배지 옆 설명 "초기값")다.
- 한 출처만 실패하면 그 출처의 채널만 `stale`이 된다. 예: Anthropic 문서가 실패한 `partial` 런 뒤에는 Claude Platform on AWS 열 10셀만
  배지가 붙는다.
- "마지막 공식 단가 동기화" 시각이 12시간보다 오래됐으면 태스크가 돌지 않은 것이다.

### 확인

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 1. 마지막 런과 확인되지 않은 셀
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{last_sync, pending_review, not_verified: [.families[] | .family as $f
  | ([(.tiers.cp, .tiers.openai_list, .tiers.global, .tiers.us) // empty] + .tiers.in_region)[]
  | select(.verification != "verified") | {family: $f, model_ids, verification, observed_at, pending}]}'

# 2. 최근 런 로그 (런 요약 한 줄 = 상태, 채널별 결과 수 — unchanged, enriched(v2.31.0), changed, pending, no_baseline, rejected, skipped:<reason> — 와 오류 수.
#    요약 앞에는 런 오류마다 "pricing sync: <출처> …" WARNING 한 줄이 찍힌다(호출 실패, 파서 오류, 표에 없는 모델, 5분 상한 초과).
#    같은 문구가 런 행 price_sync_runs.summary.errors(앞 50개)에도 저장되지만, 그 값을 보여 주는 API는 없으니 이 로그로 본다.
#    출처 호출이 재시도되면 "pricing sync: … retry n/3" 경고도 찍힌다)
aws logs tail /ecs/pricingsync --since 13h --region $REGION
aws logs tail /ecs/pricingsync --since 13h --region $REGION --filter-pattern WARNING   # 오류와 재시도 경고만

# 3. 최근 태스크 종료 사유 — 멈춘 태스크는 약 1시간만 조회되므로 수동 run-task 직후에 쓴다. 그보다 오래된 스케줄 런은 2번 로그로 본다.
#    컨테이너 이름은 pricingsynctaskdef (containers[0]은 GuardDuty 사이드카일 수 있다)
FAM=$(aws ecs list-task-definition-families --family-prefix BedrockMonitorSchedulerPricingSyncTaskDef --status ACTIVE \
  --region $REGION --query 'families[0]' --output text)
for T in $(aws ecs list-tasks --cluster bedrock-monitor --family "$FAM" --desired-status STOPPED \
    --region $REGION --query 'taskArns[]' --output text); do
  aws ecs describe-tasks --cluster bedrock-monitor --tasks "$T" --region $REGION \
    --query "tasks[].[createdAt,stoppedReason,containers[?name=='pricingsynctaskdef'].exitCode|[0]]" --output text
done
```

| 원인 | 표지 | 조치 |
|------|------|------|
| 스케줄이 태스크를 실행하지 못함 | `last_sync.started_at`이 12시간보다 오래됨, `/ecs/pricingsync`에 새 로그 없음 | Scheduler 역할의 `RunTaskFamilyWildcard`에 PricingSync family `:*`, `PassTaskRoles`에 `PricingSyncTaskRole`이 있는지 확인(ADR-011). 없으면 digest 고정 CDK로 Scheduler 스택을 다시 배포 |
| 출처 권한 거부 | 로그에 `AccessDeniedException` (`ListFoundationModelAgreementOffers` 또는 `GetProducts`) | `PricingSyncTaskRole` 인라인 정책의 두 액션 확인. 다른 권한은 필요 없다(모델 호출 권한은 의도적으로 없음) |
| Anthropic 문서 형식 변경 | CP 10셀만 `stale`, 채널 결과 `skipped:parse_failed`, 로그에 `pricing sync: anthropic_doc: <파서 메시지>` 경고 한 줄. 메시지는 `'## Model pricing' heading not found`, `no pricing table under '## Model pricing'`, `pricing table headers not recognised: [...]`(헤더 "Model", "Base input tokens", "Output tokens" 중 하나가 없음), `pricing table has no parseable rows`, 그 밖의 예외면 `<예외 타입>: <문구>`다. 파서 예외는 종류와 상관없이 그 출처 채널만 건너뛰고, 다른 출처가 성공했으면 런은 `partial`로 끝난다. 표는 읽혔는데 모델명만 없으면 그 채널만 `skipped:not_found`이고 경고는 `pricing sync: anthropic_doc: model '<이름>' not in the table`이다. 캐시 열("Cache hits and refreshes", "5m cache writes", "1h cache writes", v2.31.0)만 없어지면 오류 없이 그 필드만 관측 없음이고 저장 값은 그대로다 | 문서를 열어 표 구조를 확인하고 `backend/pricing_parsers.py` `parse_anthropic_pricing_md`와 fixture를 고친다. 모델명이 바뀌었으면(`not in the table`) `pricing_sources.ANTHROPIC_DOC_NAMES`도 고친다 |
| OpenAI 문서 형식 변경 (v2.31.0) | OpenAI 공식 가격 9셀만 `stale`, 채널 결과 `skipped:parse_failed`, 로그에 `pricing sync: openai_doc: <파서 메시지>` 경고 한 줄. 제목이 없으면 메시지는 `'### Standard pricing data' heading not found`이고, 제목 아래 표가 없거나 필수 헤더("Model", "Short context input", "Short context output")가 없거나 읽을 행이 없어도 `PriceParseError` 메시지가 찍힌다. 다른 출처가 성공했으면 런은 `partial`이다. 표는 읽혔는데 모델 이름만 없으면 그 채널만 `skipped:not_found`이고 경고는 `pricing sync: openai_doc: model '<이름>' not in the table`이다(같은 모델 이름이 입력이나 출력이 다른 두 행으로 나와 모호할 때도 같다). 추적하는 모델 행의 값만 이상하면(예: 0으로 반올림되는 캐시 값) 그 채널만 `skipped:parse_failed`이고 경고는 `pricing sync: openai_doc <이름>: <메시지>`다. 캐시나 긴 컨텍스트 열만 없어지면 오류 없이 그 필드만 관측 없음이고 저장 값은 그대로다 | `curl -s https://developers.openai.com/api/docs/pricing.md \| grep -A3 '^### Standard pricing data'`로 제목과 헤더를 보고 `backend/pricing_parsers.py` `parse_openai_pricing_md`와 fixture(`backend/tests/fixtures/pricing/openai_pricing.md`)를 고친다. 문서의 모델 이름은 패밀리 키(`gpt-6-astra` 등)와 정확히 일치해야 한다 |
| 오퍼 형식 변경 | 특정 모델 채널만 `skipped:<reason>`(오퍼 수 ≠ 1, 필수 차원 없음) | `aws bedrock list-foundation-model-agreement-offers --model-id <FM id> --offer-type PUBLIC --region us-east-1 --query 'offers[].termDetails.usageBasedPricingTerm.rateCard[].[dimension, price, unit]' --output table`로 차원 이름을 보고 `pricing_parsers.DIMENSION_RE`와 선택 순서를 고친다(출력에 `offerToken`과 `legalTerm.url`이 나오지 않도록 `--query`를 유지한다) |
| Price List 단위 변경 | Nova 1셀과 Ergo 2셀(v2.46.0)만 `stale` | `unit`이 `1K tokens`가 아니면 파서가 변경 없음으로 둔다. 새 단위를 확인하고 `parse_pricelist`를 고친다. 캐시 usagetype(`USE1-Nova2.0Lite-cache-read-input-token-count`, `USE1-Nova2.0Lite-cache-write-input-token-count`, v2.31.0)은 fail-soft라 형식이 달라도 그 필드만 관측 없음이고 셀은 `verified`로 남는다 |
| 5분 상한 초과 | 런 `partial`, 채널 결과 `skipped:deadline`, 로그에 `pricing sync: deadline: 300s exceeded before <출처> <호출>` 경고 한 줄(예: `before offers openai.gpt-5.6-sol`). 적힌 호출은 상한을 넘긴 뒤 처음 건너뛴 호출이고, 호출 순서가 Anthropic 문서 → OpenAI 문서(v2.31.0) → Price List → 오퍼(FM id 사전순)라 그 호출과 뒤의 호출이 모두 `skipped:deadline`이다 | 대개 출처 응답 지연이다. 다음 런에서 회복하는지 본다. 상한은 호출 직전에만 검사한다. 재시도된 호출은 `retry n/3` 경고를 남기지만, 재시도 없이 느리게 성공한 호출(시도 1회에 연결 10초, 읽기 대기 30초 상한)은 로그를 남기지 않고 호출별 소요 시간도 기록하지 않는다. 그래서 반복되는데 재시도 경고가 없으면 특정 출처가 아니라 호출들이 고르게 느린 것이다. 태스크의 외부 경로(NAT 게이트웨이 경유 us-east-1, `platform.claude.com`, `developers.openai.com`)를 확인한다 |
| 다른 런이 실행 중 | 로그에 잠금을 못 잡아 종료했다는 한 줄(`lock 917350004 held by another sync`), 새 런 행 없음, exit code 1 | 정상이다(`pg_try_advisory_lock(917350004)`로 수동 실행과 스케줄 실행이 겹치지 않게 한다. 기다리지 않는 잠금이라 두 번째 런은 즉시 끝난다). 앞 런이 끝난 뒤 다시 실행한다 |
| seed 또는 테이블 준비 실패 | 로그에 `pricing_sync_runner: create_tables failed`, `pricing_sync_runner: ensure_price_columns failed`(v2.31.0, 위 "단가 열 마이그레이션 실패"), `pricing_sync_runner: ensure_seed failed — sync skipped` 중 하나와 예외 traceback 한 묶음, 런 요약 줄 없음, 새 런 행 없음(`last_sync`가 그대로), exit code 1 | 동기화 전에 멈춘 것이다. 먼저 DB 연결(RDS 상태, 태스크 보안 그룹, DB secret)을 확인한다. `ensure_seed` 예외가 `canceling statement due to lock timeout`이면 seed 잠금 `pg_advisory_xact_lock(917350003)`을 5초(`lock_timeout`) 안에 못 잡은 것이다. 같은 잠금을 쓰는 backend 기동 seed와 겹쳤으면 backend 배포가 끝난 뒤 다시 실행한다. 반복되면 잠금을 쥔 세션을 찾는다(`SELECT a.pid, a.state, a.xact_start, a.query FROM pg_locks l JOIN pg_stat_activity a USING (pid) WHERE l.locktype = 'advisory' AND l.objid = 917350003`). `canceling statement due to statement timeout`이면 30초 안에 끝나지 않은 느린 쿼리다 |
| CP 디스커버리 실패 | CP 8셀만 `stale`, 런 `partial`. 로그에 `pricing_sync_runner: 50 active channels`(평소 58 = 49 + OpenAI 공식 가격 9, v2.39.0. v2.38.0에서는 60과 71, v2.33.0에서는 64와 75, v2.32.x에서는 61과 71, v2.31.x에서는 54와 63, v2.30.0에서는 46과 55)와 경고 `pricing sync: anthropic_doc: no active channels`가 있고, 그 앞에 prober의 `Failed to discover CP on AWS models`(예외 traceback) 또는 `ANTHROPIC_API_KEY or ANTHROPIC_WORKSPACE_ID not set - skipping CP on AWS models`가 있다. 등록 함수가 예외를 밖으로 던지면(CP, OpenAI 공통) `pricing_sync_runner: model registration failed (non-fatal)`이다. 일부 CP 모델만 빠지면 모델마다 `CP on AWS model substring '<substring>' not found in /v1/models` 경고가 찍히고 그 셀만 `stale`이며, 남은 CP 채널이 있으니 `no active channels`는 없고 런은 `completed`일 수 있다 | Claude Platform on AWS `/v1/models` 호출이 실패한 것이다(키, workspace, 조직 상태). 표는 최근 30일에 관측된 CP model_id로 계속 채워진다 |

### 조치

- 원인을 고친 뒤 `deploy.md` §5-4의 2번(수동 `run-task`)으로 한 번 더 돌리고 1번으로 `verified`가 돌아왔는지 본다.
- DB를 직접 고치지 않는다. 단가를 바꿔야 하면 동기화가 새 값을 관측하게 하거나, 검토 대기 행을 아래 절차로 승인한다.
- 동기화가 실패해도 비용 화면은 마지막 유효 단가로 계속 계산된다. 공식 값이 실제로 바뀌었는데 동기화가 못 읽는 동안에는 그 차이가
  비용에 반영되지 않는다.

## 검토 대기 단가 승인 — "검토 대기" 배지 (v2.30.0, ADR-030)

**배경**: 동기화가 관측한 새 공식 값이 현재 유효 단가보다 어느 필드든(입력, 출력, v2.31.0부터 캐시와 긴 컨텍스트 필드도) 50%를 넘게
다르면(정확히 50%는 자동 적용) 자동으로 적용하지 않고 `pending_review` 행으로 남긴다. 저장 값이 비어 있던 필드를 처음 관측한 것은
변경이 아니라 현재 행을 채우는 것(`enriched`)이라 대기열에 오지 않는다. 단위 오류(1000배)나 파서 오류가 비용에 그대로 들어가는 것을 막는 안전장치다.
seed에도 없는 새 model_id(`no_baseline`)도 같은 대기열에 들어간다. 승인 전까지 비용은 기존 단가로 계산된다.

### 확인

```bash
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
curl -s "https://$CF_DOMAIN/api/pricing" | jq '.pending_review'
TOKEN=$(curl -sX POST "https://$CF_DOMAIN/api/auth/login" -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"<SEED_ADMIN_PASSWORD>"}' | jq -r .access_token)
# 행마다 현재 유효 값, 새 값(v2.31.0부터 캐시와 긴 컨텍스트 필드 포함), 필드별 변화율, 출처, 사유(changed 또는 no_baseline)
curl -s "https://$CF_DOMAIN/api/admin/pricing/pending" -H "Authorization: Bearer $TOKEN" | jq .
```

### 판단과 조치

1. 새 값을 공식 페이지에서 직접 확인한다. Bedrock 채널은 AWS 모델 카드나 Amazon Bedrock 요금 페이지, Claude Platform on AWS는
   Anthropic 요금 문서, Nova와 Ergo(v2.46.0)는 Amazon Bedrock 요금 페이지, OpenAI 공식 가격(v2.31.0)은 OpenAI 요금 문서
   (`https://developers.openai.com/api/docs/pricing`)다. v2.31.1부터 `/pricing` 참고 자료에는 셀이 인용한 출처만 있고(오퍼 요금표,
   Price List, Anthropic 문서, OpenAI 문서) 모델 카드와 Amazon Bedrock 요금 페이지 항목은 없다. 세 요금 페이지 링크는 화면 상단 안내
   상자와 Markdown 다운로드 머리말(`공식 요금 페이지:` 줄)에 있다.
2. 공식 값이 맞으면 승인한다. 승인한 단가는 그 값을 처음 관측한 런의 시작 시각부터 적용되고, `no_baseline`이면 과거 전체에 적용된다.
   응답의 `warnings`는 단가 조회 순서 `(effective_from, id)`에서 뒤에 오는 verified 단가(더 늦게 시작하거나, 같은 시각에 시작한 더 큰
   id의 행)가 이미 있다는 뜻이다 — 그 구간은 뒤의 단가가 계속 우선한다.

   ```bash
   curl -s -X POST "https://$CF_DOMAIN/api/admin/pricing/pending/<id>/approve" -H "Authorization: Bearer $TOKEN" | jq .
   ```

3. 오류 값이면 거부한다. 거부한 값은 공식 값이 다시 바뀔 때까지 대기열에 올라오지 않는다. 파서 오류가 원인이면 위 "비용 단가 동기화
   실패"의 표대로 코드를 고친다.

   ```bash
   curl -s -X POST "https://$CF_DOMAIN/api/admin/pricing/pending/<id>/reject" -H "Authorization: Bearer $TOKEN" | jq .
   ```

- 승인이나 거부를 처리한 backend 태스크는 `/api/pricing` 캐시를 바로 비우지만, 다른 backend 태스크(오토스케일 1~3개)는 최대 60초
  동안 이전 표를 줄 수 있다. 60초 뒤 다시 조회해서 확인한다.
- `401`은 토큰 없음이나 만료, `403`은 admin이 아닌 계정, `404`는 없는 id(`단가 행 <id>을(를) 찾을 수 없습니다`), `409`는 이미
  승인이나 거부로 처리된 행(`단가 행 <id>는 검토 대기 상태가 아닙니다 (현재: <status>)`)이다. `pending_review` 숫자는 검토 대기
  행이 있는 채널 수라, 한 채널에 대기 행이 여러 개면 관리자 목록의 행 수가 더 많다. 런 요약 로그의 `pending=N`은 그 런이 검토
  대기로 분류한 채널 수라서, 앞선 런이 남긴 대기 행을 다시 관측하지 못한 채널은 빠지고 `pending_review`보다 작을 수 있다.

## GPT-5.6 Sol 프로모션 종료 확인 — 2026-11-21 이후 (v2.30.0, OpenAI 문서 인용 v2.31.0)

**배경**: GPT-5.6 Sol 단가 OpenAI 공식 가격과 Global $4 / $20, In-Region, Geo $4.40 / $22는 프로모션 단가다(v2.28.1). OpenAI 공식 요금
문서가 "GPT-5.6 Sol’s promotional pricing is available at least through November 21, 2026."라고 명시한다. 그래서 v2.31.0부터
`pricing_sources.PRICE_NOTES`의 Sol 메모는 이 문서를 출처로 인용한다(`source` `openai_doc`, `source_id` `openai-pricing`). 동기화는 표 단가만
읽고 이 문장은 다시 읽지 않으므로(각주의 확인일은 단가 확인일이다), 메모 문구에 문장을 확인한 날짜를 적는다("2026-09-27 기준 OpenAI 공식
요금 문서에 …"). v2.30.0에서는 공식 출처에 표시가 없어 수동 메모였다. `/pricing`의 Sol 셀(OpenAI 공식 가격, Global, In Region)에는
"프로모션(최소 2026-11-21까지)" 배지와 OpenAI 참고 자료 각주가 붙고, 날짜가 지나면 "프로모션 종료 여부 확인 필요"로 바뀐다.

### 확인

```bash
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
curl -s "https://$CF_DOMAIN/api/pricing" | jq '[.families[] | select(.family_key == "gpt-5.6-sol")
  | {openai_list: (.tiers.openai_list | {input, output, verification, pending}),
     global: (.tiers.global | {input, output, verification, pending}),
     in_region: [.tiers.in_region[] | {regions, input, output, verification, pending}], notes}]'
# OpenAI 공식 요금 문서 — Sol 행(첫 번째 표가 Standard, 아래 Batch 표에도 같은 이름이 있다)과 프로모션 문장
curl -s https://developers.openai.com/api/docs/pricing.md | grep -m1 -E '^\| gpt-5\.6-sol \|'
curl -s https://developers.openai.com/api/docs/pricing.md | grep -o 'promotional pricing is available[^.]*'
# 공식 오퍼 값 직접 조회 (offerToken, legalTerm.url은 출력하지 않는다)
aws bedrock list-foundation-model-agreement-offers --model-id openai.gpt-5.6-sol --offer-type PUBLIC --region us-east-1 \
  --query "offers[].termDetails.usageBasedPricingTerm.rateCard[?dimension=='input_tokens_standard' || dimension=='output_tokens_standard' || dimension=='input_tokens_global_standard' || dimension=='output_tokens_global_standard'][].[dimension, price]" \
  --output table
```

2026-09-27 기준 문서 출력은 `| gpt-5.6-sol | $4.00 | $0.40 | $5.00 | $20.00 | $8.00 | $0.80 | $10.00 | $30.00 |`와
`promotional pricing is available at least through November 21, 2026`이다.

### 해석과 조치

- 문서와 오퍼가 여전히 4 / 20(OpenAI 공식 가격, Global), 4.4 / 22(In-Region, Geo)이고 문서에 프로모션 문장이 있으면 프로모션이 계속되는
  것이다. 문장의 날짜가 바뀌었으면 `pricing_sources.PRICE_NOTES`의 `min_until`, `text_ko`, `text_en`을 고쳐 다음 릴리스로 배포한다.
  문구 앞의 기준일("2026-09-27 기준", "As of 2026-09-27")도 문장을 다시 확인한 날짜로 바꾼다.
- 프로모션이 끝나 이전 단가(OpenAI 공식 가격과 Global $5 / $30, In-Region, Geo $5.50 / $33)로 돌아가면 입력 +25%, 출력 +50%라 경계 포함
  규칙으로 **자동 적용**된다(`verified`, 관측한 런의 시작 시각부터). 캐시와 긴 컨텍스트 필드도 필드마다 같은 규칙이라, 어느 한 필드라도
  50%를 넘게 바뀌면 그 채널은 검토 대기로 간다. 동기화가 어느 티어에서든 `prior_price`와 같은 값을 관측하면 메모는 응답에서 빠진다.
- 이전 단가가 아닌 다른 값으로 바뀌어 50%를 넘으면 검토 대기로 간다. 위 "검토 대기 단가 승인"을 따른다.
- 단가는 그대로인데 프로모션 문장만 문서에서 사라지면, 메모는 `min_until`까지 그대로 보이고 그 뒤 "프로모션 종료 여부 확인 필요"로
  바뀐다. 문장이 사라진 것을 확인했으면 메모를 지우거나 고쳐 배포한다.

## Claude Platform on AWS 채널 전부 429 — 월간 사용량 상한 (2026-09-23, v2.29.0에서 재시도 제거)

**배경**: 2026-09-23 19:52 UTC부터 CP on AWS 호출이 전부 429로 거부됐다. 조직이 API 등급(tier)에 따라 정해진 월간
사용량 상한을 넘겼기 때문이며, 상한은 2026-10-01 00:00 UTC에 풀린다. v2.28.2까지는 이 429를 일시 rate limit으로 보고
prober 루프(4회 시도)와 anthropic SDK(시도마다 2회 더)가 재시도해 프로브 하나가 최대 12요청이 됐고, `/ecs/autoprober`에
시간당 1,600~1,700줄이 쌓였다. v2.29.0부터는 재시도 없이 프로브당 요청 1회, 오류 행 1개로 끝난다. v2.29.0은 CP 채널을 10분 주기로 늘려 호출 수도
절반(시간당 54회)이었지만, v2.29.1에서 기본값을 다시 매 사이클(시간당 108회)로 되돌렸다(2026-09-26 사용자 결정).
재시도 제거는 그대로이고, 10분 주기는 `ANTHROPIC_CP_PROBE_INTERVAL_S=600` 운영 레버로 남아 있다(아래 조치).

### 증상

- 대시보드 CP 카드 11장(`Anthropic Claude … (US)`, v2.32.0부터 Sonnet 5.5, v2.33.0부터 Haiku 5.5 포함)이 모두 "오류", 이상 징후 박스에 CP 채널이 나란히 뜬다. Bedrock Claude
  (`Bedrock Claude …`)와 OpenAI 채널은 정상이다.
- 오류 행 `error_message`(서명):
  `Unexpected: Error code: 429 - {'type': 'error', 'error': {'type': 'rate_limit_error', 'message': "You have reached your API usage limits: your organization has crossed its monthly API usage threshold, set based on your organization's API tier. You will regain access on 2026-10-01 at 00:00 UTC.", 'details': {'error_code': 'enforced_spend_limit_reached'}}, …}`
- v2.29.0 이후 로그: CP 프로브마다 `Probe error for anthropic:<id> (iter 1): usage cap reached, not retried: …` 경고 한 줄.
  v2.28.2 이하 이미지는 프로브마다 `Retryable error for anthropic:<id> (attempt 1/4 … 3/4)` 세 줄 + `Probe error` traceback.
- 일시 rate limit(메시지에 "rate limit", 예: "per-minute rate limit")은 이 항목이 아니다 — 계속 2/4/8초 backoff로 재시도된다.

### 확인

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 1. 상한 429 서명과 재시도 흔적 (최근 1시간)
aws logs filter-log-events --region $REGION --log-group-name /ecs/autoprober \
  --start-time $(( ($(date +%s) - 3600) * 1000 )) --filter-pattern '"usage cap reached"' --query 'length(events)'
aws logs filter-log-events --region $REGION --log-group-name /ecs/autoprober \
  --start-time $(( ($(date +%s) - 3600) * 1000 )) --filter-pattern '"Retryable error for anthropic:"' --query 'length(events)'
# 기댓값(v2.39.0 기본값): 첫 번째 ≈ 96(8채널 × 12회/시간, ANTHROPIC_CP_PROBE_INTERVAL_S=600이면 ≈ 48 — v2.33.0~v2.38.x는 11채널 132, 66), 두 번째 0

# 2. 대시보드에 보이는 마지막 오류 — "regain access on <날짜>"가 상한 해제 시각
curl -s "https://$CF_DOMAIN/api/auto-probe/anomalies?hours=1" \
  | jq '.models[] | select(.model_name|startswith("Anthropic")) | {model_name, failures, total, last_error}'
```

### 조치

- 모니터 쪽에서 할 일은 없다. 상한 해제 시각(메시지의 "regain access on …", 이번에는 2026-10-01 00:00 UTC)까지 CP 카드는
  오류로 남는 것이 정상이며, 해제 뒤 첫 CP 사이클(기본 최대 5분, 600 설정이면 최대 10분)에 자동으로 정상으로 돌아온다.
- 더 빨리 복구하려면 Anthropic Console에서 조직의 API 등급 또는 사용량 한도를 올린다(조직 관리자 권한). 키 교체나 재배포는
  필요 없다.
- CP 채널을 끄지 않는다 — 오류 행이 상한 기간을 기록하는 증거이고, 재시도가 없어 기본 주기에서도 호출은 시간당 96회다(v2.39.0, 8채널. v2.33.0~v2.38.x는 11채널 132회, v2.32.0은 10채널 120회).
  상한 기간에 호출을 줄여야 하면 AutoProber task env `ANTHROPIC_CP_PROBE_INTERVAL_S=600`(초, 5분 단위로 반올림)을 CDK에서
  넣고 backend 서비스에도 같은 값을 넣은 뒤(`/api/auto-probe/status` `channel_intervals` 표시용) digest 고정
  AppServices + Scheduler 경로로 배포한다. 그러면 v2.29.0처럼 CP만 두 사이클에 한 번, 카테고리를 따로 순환하며 시간당
  48회가 된다(v2.39.0, 8채널. v2.33.0~v2.38.x 11채널은 66회, v2.32.0 10채널은 60회, v2.29.0 당시 9채널은 54회. 확인은 `deploy.md` §5-2의 3~4번). 상한이 풀리면 300으로 되돌린다. 600 모드에서는 대시보드가 `/status`를
  받기 전에(첫 `/status` 요청이 실패하면 다음 새로고침에서 성공할 때까지) 10분을 넘긴 CP 카드를 잠시 "수집 지연"으로 표시할
  수 있다. v2.29.1 대시보드는 `/status` 전에 600을 가정하지 않기 때문이며, `/status`가 오면 600 기준으로 돌아온다.
- 로그에 `usage cap reached` 대신 `Retryable error for anthropic:`가 계속 보이면 상한 메시지 문구가 바뀐 것이다 —
  `backend/prober.py` `_USAGE_CAP_MARKERS`에 새 문구를 추가한다.

## 대시보드 동결 / "skipping overlapping cycle" (2026-09-23 장애, v2.28.2에서 수정)

**배경**: 모델 하나의 스트림이 200 뒤 멈추거나 드문드문 흐르면(2026-09-23 Mantle us-east-1 GPT-5.6 Sol)
청크 간 read timeout이 발동하지 않는다. v2.28.1까지는 그 스레드 하나가 run 전체를 failed로 만들고,
`with ThreadPoolExecutor` 종료가 멈춘 스레드를 join해 autoprober 태스크가 30~46분 RUNNING으로 남았다.
그동안 running 예약(900초) 때문에 다음 스케줄 태스크가 빠지고, `/api/auto-probe/latest`는 마지막 **완료**
run만 보여 주므로 대시보드가 동결됐다. v2.28.2부터는 프로브 wall-clock watchdog(`PROBE_WALL_CLOCK_S`,
기본 90초)과 모델별 사이클 타임아웃(120초)이 그 모델만 오류 행으로 기록하고 run을 완료한다.

### 증상

- 대시보드 카드와 트렌드가 갱신되지 않는다. `/api/auto-probe/status`의 `last_completed_time`이 10분 넘게 전이고
  `cycle_state`가 `running`에 머문다(같은 `last_run_id`).
- `/ecs/autoprober` 로그에 5분마다 같은 run_id로 `AutoProber: skipping overlapping cycle (run_id=N)`.
- v2.28.1 이하 이미지의 로그: `AutoProber: model probe failed` + `TimeoutError` traceback, 수십 분 뒤
  `RuntimeError: 1 model probes did not finish normally`.
- v2.28.2 이후에는 동결 대신 아래 경고가 남고 사이클은 `AutoProber: cycle completed`로 끝나야 정상이다.
  - `Probe error for <model> (iter 1): WallClockTimeout: probe exceeded 90s wall-clock` — watchdog이 스트림을 끊음
  - `AutoProber: <model> — probe did not finish within 120s (cycle timeout); recording an error row` — watchdog이
    끊지 못한 구간(응답 헤더 대기 등)까지 넘김
  - `AutoProber: N model probe(s) timed out — recorded as error rows, run completes`
  - `AutoProber: discarded late result for <model> …` — 포기한 워커가 늦게 끝남(행 중복 없음, 정상)

### 확인

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net

# 1. 마지막 run과 마지막 완료 run
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq '{cycle_state, last_run_id, last_run_status, last_run_time,
  last_completed_run_id, last_completed_time}'

# 2. 최근 사이클 로그 — 시작/완료/겹침 skip/타임아웃
aws logs tail /ecs/autoprober --since 1h --region $REGION \
  | grep -E "starting probe cycle|cycle completed|skipping overlapping|model probe failed|did not finish|WallClockTimeout|timed out"

# 3. 실행 중인 autoprober 태스크와 시작 시각 — 정상 사이클은 1~4분, 10분 넘게 RUNNING이면 멈춘 태스크
FAM=$(aws ecs list-task-definition-families --family-prefix BedrockMonitorSchedulerAutoProberTaskDef \
  --status ACTIVE --region $REGION --query 'families[0]' --output text)
for T in $(aws ecs list-tasks --cluster bedrock-monitor --family "$FAM" --desired-status RUNNING \
    --region $REGION --query 'taskArns[]' --output text); do
  aws ecs describe-tasks --cluster bedrock-monitor --tasks "$T" --region $REGION \
    --query 'tasks[].[taskArn,startedAt,lastStatus,containers[0].image]' --output text
done

# 4. 어느 모델이 문제인지 — 이상 징후 박스와 같은 데이터(최근 N시간 실패 요약)
curl -s "https://$CF_DOMAIN/api/auto-probe/anomalies?hours=2" | jq '.models[] | {model_name, failures, total, last_error}'
```

- 3번 이미지 digest가 v2.28.1 이하이면 수정 전 동작이다 — 아래 조치 후 v2.28.2 이상으로 배포한다.
- v2.28.2 이상인데도 10분 넘게 RUNNING이면 새 유형이다. 태스크를 멈추기 전에 로그 스트림 전체를 보관한다.

### 조치

```bash
# 멈춘 태스크 정지 — 로그와 DB 행은 남는다(이미 쓴 결과 행은 그대로).
aws ecs stop-task --cluster bedrock-monitor --task <taskArn> --region $REGION \
  --reason "hung autoprober cycle (stream stall), see docs/runbooks/troubleshooting.md"
```

- 정지해도 그 run의 `probe_runs.status`는 `running`으로 남고, 예약은 run 생성 **900초 뒤** 만료된다. 그 뒤 첫
  5분 스케줄이 새 사이클을 시작한다(그 전의 수동 `POST /api/auto-probe/trigger`는 409). DB를 직접 고치지 않는다.
- 새 사이클이 `cycle completed`로 끝나고 `last_completed_time`이 전진하는지 2번, 1번으로 확인한다.
- 같은 모델이 매 사이클 `WallClockTimeout`이면 그 채널 쪽 문제다(대시보드는 동결되지 않는다). 이상 징후 박스와
  신뢰성 화면(`network` 버킷)에 오류로 보이는 것이 의도한 동작이다. 상한 조정이 필요하면 `PROBE_WALL_CLOCK_S`
  env를 바꾼다(모델별 사이클 타임아웃은 max(120초, 상한 + 30초)로 따라간다).

## GPT on AWS 벤치 카드 누락 — `skipped=`, 갈래 정지 (v2.32.1 호스트별 갈래, v2.38.0부터 두 갈래, v2.47.0부터 26채널)

**배경**: GptBench 태스크(`python -m gptbench_runner --once`, `rate(15 minutes)`)가 GPT 26채널(Mantle 인리전 us-east-1 9 + CRIS 17 — v2.47.0, GPT 6.3 Astra 편입, ADR-043, GPT 6.3 Astra env를 아직 배포하지 않아 운영은 23채널이다. v2.45.0~v2.46.x는 23채널 = 8 + 15(GPT 5.6 Terra 복귀, ADR-040), v2.44.0은 21채널 = 7 + 14(GPT 6.2 Astra와 GPT 6.2 Sol 편입, ADR-039), v2.43.0은 15채널 = 5 + 10, v2.39.0~v2.42.x는 18채널 = 7 + 11)을
호스트별 갈래로 동시에 측정한다(ADR-031, ADR-033, GPT 5.4 제외 ADR-034). `cris` 갈래는 Global, US CRIS 17채널(Bedrock Runtime OpenAI 호환 호스트, v2.45.0~v2.46.x는 15채널, v2.44.0은 14채널, v2.43.0은 10채널, v2.39.0~v2.42.x는 11채널)이고, 인리전
채널은 Mantle 리전(`bedrock-mantle.<region>`)마다 한 갈래 `mantle-<region>`이다. v2.38.0부터 Mantle 인리전이 us-east-1 하나라
`mantle-us-east-1` 한 갈래이고, v2.47.0은 9채널이다(v2.45.0~v2.46.x는 8채널, v2.44.0은 7채널, v2.43.0은 5채널, v2.39.0~v2.42.x는 GPT 5.4를 빼 7채널, v2.38.0은 8채널, v2.32.1~v2.37.x는 `mantle-us-east-1` 6, `mantle-us-east-2` 3, `mantle-us-west-2` 3). 새 Mantle 리전이나
되살린 리전은 코드 수정 없이 자기 갈래를 얻는다. 갈래 안에서는 채널을 `_BENCH_SPECS` 순서대로
하나씩 측정한다(워밍업 1 + `GPT_BENCH_RUNS` 10회, 같은 호스트 호출은 겹치지 않는다). 사이클 데드라인 `GPT_BENCH_DEADLINE`(780초)은
모든 갈래가 공유하는 같은 시각이고, 넘긴 갈래는 자기 남은 채널만 건너뛴다(v2.47.0부터 GPT 6.3 Astra가, v2.45.0~v2.46.x는 GPT 5.6 Terra가, v2.44.0은 GPT 6.2 Sol이, 그 앞이 GPT 6.2 Astra — v2.38.0~v2.43.x는 GPT 6.1 Terra가 — `cris`와 `mantle-us-east-1` 갈래의 끝이라 그
갈래의 컷이 신규 채널부터 떨어진다. v2.32.0~v2.37.x는 GPT 6.1 Sol이 끝). 데드라인 + 호출 상한 + `LANE_JOIN_GRACE_S` 15초(기본 885초)가 지나도 끝나지 않는 갈래는
기다리지 않는다. 이미 큐에 도착한 진행은 모두 저장하고, 진행 중 채널은 끝난 회차를 저장해 `라벨 (run N+)`, 시작하지 못한 채널은
`라벨`로 skip에 보고한다. DB 저장은 메인 스레드가 채널 단위로 한다.

**이력**: 18채널을 한 줄로 순차 측정하던 v2.31.x의 2026-09-30 24시간 실측(96사이클)은 중앙값 623초, p90 750초, 최대 790초였고
9사이클이 끝 채널을 건너뛰었다. v2.32.0은 `cris` 9, `mantle` 12 두 갈래였다. 배포 뒤 GPT 5.4 (us-east-2)가 업스트림 저하로 느려지자
(TTFT 중앙값 34초, 11호출 합계 427초, 527초) `mantle` 갈래가 783초, 802초로 데드라인을 넘겨 us-east-1 끝 채널(GPT 6 Sol, GPT 6 Luna,
GPT 6.1 Sol)이 잘렸다(210행 중 205행, 181행). 그래서 v2.32.1에서 사용자 결정(2026-09-30)으로 Mantle을 리전별 갈래로 나눴다.
v2.38.0(2026-10-27 사용자 결정)에서 Mantle 인리전을 us-east-1로 모아 갈래가 둘이 됐다. 직전 24시간 실측은 `cris` 9채널 p90 244초,
`mantle-us-east-1` 6채널 p90 138초였다.

### 증상

- `/gpt-on-aws`에 카드가 26장(v2.47.0, GPT 6.3 Astra env를 배포하지 않은 운영과 v2.45.0~v2.46.x는 23장, v2.44.0은 21장, v2.43.0은 15장, v2.39.0~v2.42.x는 18장, v2.38.0은 19장, 그 전에는 21장)보다 적거나 특정 채널 카드만 오래된 값이다. `/api/gptbench/latest`는 시작 후 14분이 지난 사이클만
  완료로 보므로(`_CYCLE_COMPLETE_AFTER`) 진행 중에는 직전 사이클을 돌려준다 — 배포 직후 약 15분은 옛 사이클이다(v2.38.0 배포 직후에는 21장, Terra 6.1 열 비어 있음).
  v2.39.0 배포 직후 옛 사이클의 GPT 5.4 카드는 숨김 패턴(`visibility.py`)이 가리므로 18장으로 보인다.
- GPT 6.3 Astra env를 배포하지 않은 동안(2026-12-19부터의 운영, v2.48.0 이미지)에는 `/gpt-on-aws`에 빈 "GPT 6.3 Astra" 컬럼
  ("이번 사이클 결과가 없습니다.")과 "26개 채널"이라는 설명 문구가 표시되고 카드는 23장이다. 이 상태는 장애가 아니다. 패밀리 목록
  (`FAMILY_GROUPS`)과 설명 문구는 프론트엔드 코드에 고정되어 있고 벤치 채널은 env가 있어야 등록되기 때문이다. 빈 컬럼과 카드 23장은 2026-12-19 운영 화면에서 확인했다.
  설명 문구는 접힌 "측정 방법과 지표" 안에 있고 펼쳐 보지는 않았다.
  env를 배포하면(`deploy.md` §5-20) 카드가 26장이 된다.
- 로그 `GPT bench cycle done: … skipped=[…]`에 채널 라벨(채널 전체를 건너뜀) 또는 `라벨 (run N+)`(도중부터 건너뜀)이 찍힌다.

### 확인

```bash
REGION=ap-northeast-2
# 사이클 시작, 갈래 구성, 갈래별 종료, 사이클 결과, 정지와 예외
aws logs tail /ecs/gptbench --since 2h --region $REGION \
  | grep -E "cycle start|GPT bench lanes|lane done|cycle done|did not finish|lane .* stopped|WallClockTimeout|deadline exceeded"
```

- v2.47.0의 정상은 `GPT bench lanes: cris=17 mantle-us-east-1=9`, rows=260이다. GPT 6.3 Astra env를 배포하지 않은 운영(2026-12-19부터 v2.48.0 이미지)은 v2.45.0과 같은 `cris=15 mantle-us-east-1=8`, rows=230이다(2026-12-19 배포 뒤 첫 회차에서 확인).
  아래의 정상 줄과 elapsed 기록은 v2.39.0까지의 것이다.
- 정상(v2.39.0): `GPT bench lanes: cris=11 mantle-us-east-1=7`, 갈래마다 `GPT bench lane done: <lane> channels=N elapsed=Ns` 한 줄(두 줄),
  끝에 `GPT bench cycle done: rows=180 errors=0 skipped=none elapsed=…s`. v2.38.0의 정상은 `mantle-us-east-1=8`, rows=190이었고, 배포 첫 사이클
  실측은 `cris` 278초, `mantle-us-east-1`(8채널) 165초였다(2026-10-27). v2.38.0 배포 전에 직전 실측으로 추정한 elapsed는 `cris` 약 300초, `mantle-us-east-1`
  약 185초다(2026-10-26~27, 9채널 p90 244초, 6채널 p90 138초에서 채널당 시간으로 늘림). 사이클 elapsed는 가장 느린 갈래가 정한다.
  v2.32.1~v2.37.x의 정상은 `cris=9 mantle-us-east-1=6 mantle-us-east-2=3 mantle-us-west-2=3`, 네 줄, rows=210이었다(채널별 실측 기준
  `mantle-us-east-1` 약 240초, `mantle-us-east-2` 약 590초 — 느린 GPT 5.4 포함, `mantle-us-west-2` 약 80초, `cris`는 v2.32.0 실측 409초, 443초).
- **느린 호스트 하나 찾기**: 한 갈래의 `lane done` elapsed만 780초 가까이 가고 다른 갈래는 일찍 끝나면 그 갈래의 호스트(리전) 하나가
  느린 것이다. `skipped=`에는 그 갈래의 뒤 채널만 찍힌다(예: v2.37.x의 `mantle-us-east-2`면 GPT 5.5, GPT 5.6 Terra의 us-east-2). 어느 채널이
  느린지는 그 리전 채널의 TTFT로 본다.

  ```bash
  curl -s https://d36s7ml54xwemr.cloudfront.net/api/gptbench/latest \
    | jq -r '.channels[] | select(.region=="us-east-1") | "\(.model_name) ttft=\(.median_ttft_ms) p95=\(.p95_ttft_ms)"'
  ```

  2026-09-30 사례는 GPT 5.4 (us-east-2) TTFT 중앙값 34초였다.
- `cycle deadline exceeded - skipping <라벨>`과 `skipped=[…]`만 있으면 데드라인 컷이다. `lane done`의 `elapsed`가 780초 가까운
  갈래가 원인이다.
- `GPT bench lane <lane> did not finish within 885s - abandoning N channel(s)`(예: `GPT bench lane mantle-us-east-2 …`)는
  watchdog(`GPT_BENCH_CALL_TIMEOUT`)도 풀지 못한 정지다(N은 skip으로 보고되는 그 갈래의 채널 수이고, 측정이 덜 끝난 진행 중 채널을
  포함한다. 다 측정한 진행 중 채널은 완료로 저장돼 세지 않는다). 진행 중이던 채널은 끝난 회차까지 저장되고 `skipped=`에
  `라벨 (run N+)`로, 시작하지 못한 채널은 `라벨`로 찍힌다. 워밍업에서 멈췄으면 `(run 1+)`다. 스레드는 daemon이라 태스크 종료를
  막지 않는다.
- `GPT bench lane <lane> stopped: <예외>`는 갈래가 예외로 멈춘 것이다. 그 갈래의 진행 중 채널은 끝난 회차까지 저장되고 `라벨 (run N+)`로
  보고된다. 다른 갈래는 끝까지 저장하고 사이클 로그를 남긴 뒤 그 예외를 다시 던지므로 태스크가 traceback과 함께 비정상 종료한다.

### 조치

- 컷이 한 갈래에만 반복되면 그 호스트의 업스트림 저하다. 다른 갈래는 영향을 받지 않고 컷은 그 갈래의 뒤 채널에만 떨어지므로 코드로
  고칠 것이 없다. 위 TTFT 확인으로 원인 채널을 기록하고 회복을 기다린다.
- 여러 갈래에서 데드라인 컷이 반복되면 GptBench task env로 `GPT_BENCH_RUNS`(채널당 호출 수, 기본 10)를 줄이는 것이 첫 레버다(전 채널의
  표본 수가 바뀐다). `GPT_BENCH_DEADLINE`은 올릴 여유가 없다 — 기본값에서 데드라인 780초 + 호출 상한 90초 + 15초 = 885초라 15분
  스케줄(900초)까지 15초뿐이다. 데드라인을 올려야 하면 `GPT_BENCH_CALL_TIMEOUT`을 같은 만큼 낮춰 합계를 900초 미만으로 유지한다.
  대안 비교(갈래 수, 주기 변경)는 ADR-031 Options "21채널 벤치 데드라인"과 Decision 5의 v2.32.1 후속에 있다.
- 같은 채널이 매 사이클 `WallClockTimeout`이면 그 채널 호스트 문제다. 갈래를 호스트별로 나눴으므로(호스트가 다르면 서로의 대기열에
  끼지 않는다) 다른 갈래의 채널은 영향을 받지 않는다. v2.32.1부터 Mantle 리전도 갈래가 따로라 다른 Mantle 리전 채널도 영향을 받지 않는다.
- 갈래 예외는 코드 결함이다. traceback을 보관하고 `backend/gptbench.py`를 고친다. 그 사이클의 다른 갈래 결과는 이미 저장돼 있다.

---

## Amazon Ergo 1.0: 빈 TTFT, 경고색 카드, OpenAI 호환 셀 실패 (v2.46.0, ADR-041)

**배경**: Ergo 1.0(`global.amazon.ergo-1.0`, `us.amazon.ergo-1.0`)은 답하기 전에 항상 추론하고 끌 수 없다. 추론 토큰이 출력 한도에
들어가고 본문은 추론 뒤에 한 번에 온다. 그래서 Ergo에만 두 규칙을 쓴다. 프로브가 출력 한도를 4096토큰 이상으로 보내고, TPS는 출력
토큰 수를 총 응답시간으로 나눈다(다른 모델은 첫 토큰 이후 시간 기준). 자동 프로브, 수동 프로브, Comparison Lab이 같은 prober 경로를 쓴다.

| 증상 | 원인 | 조치 |
|------|------|------|
| Ergo 카드의 TTFT가 비어 있고 stop reason이 `max_tokens`인데 status는 success | reasoning 카테고리 회차다. 한도 4096을 추론에 다 써 본문 없이 끝난다. 여섯 회차에 한 번꼴이다 | 정상 동작이다. 다른 카테고리 회차에서 본문이 오는지 본다 |
| Ergo 카드의 TTFT, TPS가 자주 경고색이나 위험색 | TTFT가 추론 시간(2026-12-02 측정 5~11초)만큼 길고 TPS가 전체 시간 기준이라 낮다. 임계치(ADR-029)는 그대로다 | 정상 동작이다. 기준을 바꾸려면 `frontend/src/lib/metricGrade.ts`의 표를 다시 도출한다 |
| 다른 카테고리에서도 Ergo가 매번 본문 없이 `max_tokens` | 출력 한도가 4096보다 작게 나갔을 수 있다 | `prober._REASONING_FIRST_MODEL_PATTERNS`에 `"amazon.ergo"`가 있는지, 배포한 이미지가 v2.46.0 이상인지 확인한다 |
| `/parity`에서 Ergo의 `chat_completions`, `responses` 셀이 `executor: …` broken | OpenAI 호환 호출은 운영 `OPENAI_API_KEY` bearer를 쓴다. 키가 태스크에 없거나 Bedrock이 그 키의 Ergo 호출을 거부했다 | 증거 모달의 오류 문구를 본다. SSM `/bedrock-monitor/openai-api-key`와 태스크 secret 주입, 키 사용자의 정책(2026-12-02 확인 때는 `AmazonBedrockLimitedAccess`)을 확인한다. `converse` 셀은 태스크 역할의 IAM 자격이라 영향이 없다 |
| `/models`에서 Ergo의 Responses 예제가 건너뜀 "자격 증명 미주입" | ExplorerVerify 태스크에 `OPENAI_API_KEY`가 없다 | 위와 같다. Converse, InvokeModel 예제는 IAM 자격이라 따로 통과한다 |
| Ergo에 temperature를 보낸 호출이 400 | Ergo는 temperature를 받지 않는다("doesn't support the temperature field") | prober는 보내지 않는다(`_REASONING_MODEL_PATTERNS`). 직접 호출할 때는 필드를 뺀다 |

운영 키로 Ergo를 호출한 기록은 2026-12-02 현재 없다(단기 토큰으로만 확인). 배포 뒤 첫 ParityRun과 ExplorerVerify 런의 결과가 첫 확인이다
(`deploy.md` §5-18의 5번, 6번).

v2.46.1부터 전용 키가 주입된 환경에서는 Ergo의 OpenAI 호환 호출이 `OPENAI_API_KEY`가 아니라 전용 키로 서명한 단기 bearer를 쓴다.
위 표의 `OPENAI_API_KEY` 행을 보기 전에 아래 절을 먼저 본다.

## Amazon Ergo 1.0 전용 키: Ergo 두 채널만 오류 (v2.46.1, ADR-042)

**배경**: v2.46.1부터 Ergo 호출은 SSM `/bedrock-monitor/ergo-aws-access-key-id`, `/bedrock-monitor/ergo-aws-secret-access-key`의
access key로 서명한다(다른 AWS 계정의 Ergo 전용 IAM 사용자). 다른 52채널은 태스크 역할 그대로다. 전용 키 호출이 실패해도 태스크 역할로
되돌아가지 않으므로, 키 문제는 Ergo 오류 행으로 그대로 보인다. 어느 모델이 전용 키를 쓰는지는 `backend/bedrock_credentials.py` 한 곳에 있다.

### 증상과 조치

| 증상 | 원인 | 조치 |
|------|------|------|
| Ergo 두 행만 `UnrecognizedClientException`("The security token included in the request is invalid") | access key id가 틀렸거나 그 키가 지워졌거나 비활성이다 | 전용 키 계정에서 `aws iam list-access-keys --user-name bedrock-monitor-ergo`로 상태를 보고, `deploy.md` §4-0.7의 2번으로 새 키를 넣은 뒤 backend 서비스를 다시 배포한다 |
| Ergo 두 행만 `InvalidSignatureException` | secret이 access key id와 짝이 아니다(한쪽만 덮어썼다) | 두 파라미터를 같은 키로 다시 넣는다 |
| Ergo 행이 `AccessDeniedException … is not authorized to perform: bedrock:InvokeModelWithResponseStream` | IAM 사용자 정책에 `InvokeErgo` 문장이 없거나 리소스가 다르다(프로파일 ARN의 리전, 계정) | 정책을 ADR-042의 것과 비교한다. Global 프로파일은 ap-northeast-2, US 프로파일은 us-east-1 ARN이다 |
| `/parity`에서 Ergo의 Responses 셀이 401 "not authorized … on resource: …:project/default" | 정책에 `ResponsesApiDefaultProject` 문장이 없다 | 문장을 더한다 |
| `/parity`에서 Ergo의 `chat_completions`, `responses` 셀 전부 401이나 403 | 정책에 `bedrock:CallWithBearerToken`이 없거나 키가 틀렸다 | Converse 셀이 통과하면 bearer 문장, Converse도 실패하면 키를 본다 |
| US 채널 `responses/web_search`만 403 "You don't have access to the model with the specified model ID" | 정책에 `bedrock-websearch:InvokeSearch`, `InvokeFetch`, `ExternalWebAccess` 가운데 빠진 것이 있다(`bedrock:*`로는 풀리지 않는다) | `WebSearchTool` 문장을 더한다 |
| `converse/count_tokens`가 미지원이 아니라 broken(AccessDenied) | 정책에 `bedrock:CountTokens`가 없다 | 더한다. 있으면 모델이 "doesn't support counting tokens"로 답해 미지원으로 판정된다 |
| 로그에 `dedicated ergo access key ending in` 줄이 없고 Ergo는 성공 | 태스크에 키가 없어 태스크 역할로 호출했다(운영 계정) | task def의 secret 두 개(`deploy.md` §5-19의 1번)를 보고, 파라미터가 `disabled`로 덮어써졌는지 `aws ssm describe-parameters`의 `LastModifiedDate`, `LastModifiedUser`로 확인한다(값은 읽지 않는다) |
| 로그에 `ERGO_AWS_ACCESS_KEY_ID and ERGO_AWS_SECRET_ACCESS_KEY must be set together` WARNING | 두 값 중 하나만 있다. Ergo는 태스크 역할로 호출한다 | 빠진 파라미터를 넣는다 |
| backend 새 태스크나 스케줄 태스크가 `ResourceInitializationError: unable to pull secrets` 로 뜨지 않는다 | SSM 파라미터 두 개 중 없는 것이 있다 | `deploy.md` §4-0.7의 3번으로 확인하고 만든다. 파라미터는 지우지 않는다 |
| `responses/system_instructions` 같은 셀이 런마다 broken과 지원을 오간다 | 권한 문제가 아니다. 응답에 지시한 표지가 빠질 때가 있다(2026-12-03 네 번 중 한 번) | 다음 런에서 다시 본다 |

### 확인

```bash
REGION=ap-northeast-2
# 전용 키로 만든 클라이언트 로그 (키 끝 네 글자만 나온다)
aws logs tail /ecs/autoprober --since 30m --region $REGION | grep -E 'dedicated ergo access key|must be set together'
# Ergo 행의 오류 문구
curl -s https://d36s7ml54xwemr.cloudfront.net/api/auto-probe/latest | jq '[.[] | select(.model_id | test("amazon\\.ergo"))
  | {model_id, status, error_message: (.error_message // "" | .[0:200])}]'
```

IAM 거부 문구에는 호출자의 ARN(전용 키 계정)이 들어 있다. 프로브 오류 행과 패리티 증거는 문구를 그대로 저장하고 공개 화면에 보여 준다.

## GPT 6.3 Astra 세 채널 429: 할당량 0 (v2.47.0, ADR-043)

**배경**: v2.47.0은 GPT 6.3 Astra 3채널을 더한다(`openai:global:global.openai.gpt-6.3-astra`, `openai:us:us.openai.gpt-6.3-astra`,
`openai:us-east-1:openai.gpt-6.3-astra`). 2026-12-11, 2026-12-12, 2026-12-18, 2026-12-21 확인에서 세 채널이 모두 HTTP 429였다. 원인은 이 계정에 적용된
교차 리전 할당량 두 개가 0 TPM인 것이다(US 채널은 us-east-1, Global 채널은 서울의 항목). Mantle us-east-1 채널은 적용값이 0이 아닌데도 429였고 그 원인은 확인하지 못했다.
그래서 GPT 6.3 Astra env는 아직 배포하지 않았고 운영은 v2.48.0, 54채널이다(`deploy.md` §5-20, §5-21). v2.47.0 코드는 운영 이미지에
있지만 env가 없어 세 채널이 등록되지 않는다. 사용자가 2026-12-18에 GPT 6.3 Astra 배포를 대기하기로 했다.

이 절은 할당량이 생기기 전에 배포했거나 배포한 뒤에 세 채널이 429로 바뀌었을 때 본다. 아래 증상 가운데 프로브와 벤치의 동작은
코드에서 읽은 것이고 운영에서 본 것은 아니다.

| Service Quotas 항목 | 리전 | 코드 | 2026-12-12 적용값 | 비고 |
|------|------|------|------|------|
| Cross-region model inference tokens per minute for GPT-6.3 Astra | us-east-1 | `L-490FC1B8` | 0 | AWS 기본값 2,000,000, 조정 가능. US CRIS 채널(us-east-1에서 호출) |
| Global cross-region model inference tokens per minute for GPT-6.3 Astra | 서울 | `L-1A0A5807` | 0 | AWS 기본값 2,000,000, 조정 가능. Global CRIS 채널(서울에서 호출) |
| Mantle 입력 | us-east-1 | `L-69D02AF3` | 1,000,000 TPM | 0이 아닌데도 Mantle us-east-1 호출은 429였다 |
| Mantle 출력 | us-east-1 | `L-847533F4` | 100,000 TPM | 위와 같다 |

교차 리전 할당량은 호출하는 리전의 Service Quotas에서 관리하므로 Global 채널에는 서울의 `L-1A0A5807`이 적용된다. 이 항목은
2026-12-11 22:18 UTC에는 서울에 없었고 2026-12-12 02:24 UTC에 있었다. us-east-1에도 같은 코드의 항목이 있지만(적용값 0)
us-east-1에서 Global 프로파일을 호출할 때의 할당량이라 이 프로젝트의 채널과는 관계가 없다. 2026-12-12 현재 할당량 변경 요청 이력은 없다.
2026-12-18에도 `L-490FC1B8`(us-east-1)과 `L-1A0A5807`(서울)의 적용값은 0이었고 두 코드 모두 증가 요청 이력이 없었다.
2026-12-21 21:42 UTC에도 두 적용값은 0이었고 증가 요청 이력이 없었다.

### 증상

- GPT 6.3 Astra 세 채널이 매 회차 오류 행이고 대시보드의 확인 필요 수가 3 늘어난다. `/reliability`의 GPT 6.3 Astra 성공률이 0%다.
- 오류 문구는 Global과 US CRIS가 "Too many tokens, please wait before trying again.", Mantle us-east-1이
  "Rate limit exceeded: tpm (InputTokens)"다.
- AutoProber는 429를 일시 오류로 보고 2, 4, 8초 간격으로 세 번 다시 호출한 뒤 오류 행을 남긴다(`_should_retry_probe`).
- 벤치는 채널마다 11호출(워밍업 1 + 10)이 429로 끝나 GPT 6.3 Astra 세 채널에 오류 행만 남는다.
- 같은 시각 GPT 6.2 Astra 세 채널이 success면 키나 네트워크 경로의 문제가 아니다. 2026-12-11과 2026-12-18에도 같은 방식의 호출이
  GPT 6.2 Astra에서는 모두 200이었다.

### 확인

```bash
REGION=ap-northeast-2
CF_DOMAIN=$(aws cloudformation describe-stacks --region $REGION --stack-name BedrockMonitor-Edge \
  --query "Stacks[0].Outputs[?OutputKey=='CloudFrontDomain'].OutputValue" --output text)
# 세 행의 상태와 오류 문구
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '[.[] | select(.model_id | test("gpt-6\\.3-astra"))
  | {model_id, status, error_message: (.error_message // "" | .[0:200])}]'
# 적용된 할당량 — US 채널은 us-east-1, Global 채널은 서울
aws service-quotas get-service-quota --service-code bedrock --quota-code L-490FC1B8 --region us-east-1 \
  --query 'Quota.[QuotaName, Value]' --output text
aws service-quotas get-service-quota --service-code bedrock --quota-code L-1A0A5807 --region $REGION \
  --query 'Quota.[QuotaName, Value]' --output text
# 상향 요청 이력과 상태
aws service-quotas list-requested-service-quota-change-history-by-quota --service-code bedrock --quota-code L-490FC1B8 \
  --region us-east-1 --query 'RequestedQuotas[].[Created, Status, DesiredValue]' --output text
aws service-quotas list-requested-service-quota-change-history-by-quota --service-code bedrock --quota-code L-1A0A5807 \
  --region $REGION --query 'RequestedQuotas[].[Created, Status, DesiredValue]' --output text
```

### 해석과 조치

- **적용값이 0이면** 원인은 할당량이다. 항목이 있는 리전의 Service Quotas에서 두 할당량의 상향을 요청한다(요청 값은 사용자가 정한다). 승인되기 전까지
  세 채널은 계속 오류다. 그 사이 오류 행을 멈추려면 `rollback.md` "v2.47.0에서 v2.46.1로 되돌릴 때"로 되돌린다.
  env `BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID`가 없는 태스크는 세 채널을 등록하지 않는다.
- **적용값이 0보다 큰데 Mantle us-east-1 채널만 429면** 2026-12-11의 Mantle과 같은 상태다. 그날 Mantle은 적용값(`L-69D02AF3`,
  `L-847533F4`)이 0이 아닌데도 429였고 원인은 확인하지 못했다. 오류 문구와 시각을 기록하고 원인을 확인한다. Mantle 채널이 200이
  되기 전에는 배포 조건(`deploy.md` §5-20의 0-2)이 맞지 않는다.
- **승인된 뒤**에는 `deploy.md` §5-20의 0-2(세 채널 단건 호출)로 200을 확인하고 다음 AutoProber 회차에서 세 행이 success인지 본다.
- 오류가 429가 아니라 401 "Your subscription to the model is being set up"이나 timeout이고 배포 뒤 첫 회차라면 운영 키의 구독 개시
  과도 상태일 수 있다. GPT 6.2 때 Mantle us-east-1 채널이 그랬고 다음 회차부터 success였다(`deploy.md` §5-16의 2번, ADR-039).
- GPT 6.3 Astra의 지연 시간, 벤치 요청 형태(`cached_tokens`), `reasoning_tokens`는 2026-12-11 현재 측정값이 없다. 호출이 되면
  `deploy.md` §5-20의 "배포 뒤 처음 측정할 것"을 한다.

## Claude Opus 5.6, Claude Sonnet 5.6: `inconclusive` 셀 4개, Mantle 측정 불가, 400 두 가지 (v2.49.0, ADR-045)

**배경**: v2.49.0은 Claude Opus 5.6과 Claude Sonnet 5.6을 여섯 채널(모델마다 Bedrock Global, Bedrock US, Claude Platform on AWS)로 더한다.
2026-12-21 기준으로 배포하지 않았다(`deploy.md` §5-23). 아래 원인은 2026-12-21의 직접 호출과 스모크 런에서 확인한 것이고, 증상은 배포한 뒤에 본다.

| 증상 | 원인 | 조치 |
|------|------|------|
| `/claude-features`에서 두 모델의 `bedrock_converse` 열 `effort`, `extended_thinking` 셀 4개가 매 런 `inconclusive` | Bedrock Converse는 두 모델의 모델 쪽 검증 실패를 모두 `The model returned the following errors: The provided request is not valid`로 돌려주고 어느 파라미터인지 알려 주지 않는다. InvokeModel, Bedrock Messages API, Claude Platform on AWS는 파라미터 이름을 알려 준다. 프로브는 `engine.is_generic_model_rejection()`으로 이 문구를 찾아 `inconclusive`로 기록한다 | 정상 동작이다. 2026-12-21 개발 호스트 스모크에서 확인했다. 지원 여부는 같은 행의 다른 surface 셀에서 본다 |
| `/claude-features`에서 두 모델의 Mantle 열이 측정 불가 | Mantle us-east-1이 두 모델에 404 `not_found_error`를 돌려준다(2026-12-21 측정, 같은 곳의 `anthropic.claude-opus-5-5`는 200) | 정상 동작이다. 카탈로그가 `mantle_reason`과 함께 측정 불가로 표시한다 |
| 두 모델에 forced `tool_choice`를 보낸 호출이 400 | Bedrock과 Claude Platform on AWS 모두 forced `tool_choice`를 거부하고 `auto`는 받는다 | 패리티 프로브는 `auto`로 보낸다(`_NO_FORCED_TOOL_CHOICE_MARKERS`의 `opus-5-6`, `sonnet-5-6`). 직접 호출할 때도 `auto`를 쓴다 |
| 두 모델에 temperature를 보낸 호출이 400 | 두 모델은 temperature를 받지 않는다 | prober는 보내지 않는다(`_REASONING_MODEL_PATTERNS`의 `opus-5`, `sonnet-5`). 직접 호출할 때는 필드를 뺀다 |

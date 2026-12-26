# Runbook — v2 배포 절차

## 0. 사전 요구사항

1. **AWS CLI 자격** — 대상 계정/리전(ap-northeast-2)에 admin 권한.
2. **CDK Bootstrap** — `npx cdk bootstrap aws://ACCOUNT/ap-northeast-2`가 완료된 계정. 모든 스택이 ap-northeast-2에
   배포된다(`cdk/bin/app.ts` — `CDK_DEFAULT_REGION`이 없을 때의 기본값). CDK CLI는 셸의 AWS 기본 리전으로
   `CDK_DEFAULT_REGION`을 채우므로 기본 리전이 다르면 먼저 `export AWS_REGION=ap-northeast-2`. us-east-1 bootstrap은 필요 없다.
3. **ACM 인증서 2개**
   - ALB internal listener용 (ADR-005) — ALB와 같은 **ap-northeast-2** 인증서. `-c albCertificateArn`으로 주입
     (운영 계정 값은 `cdk/cdk.json` context에 있다. ARN의 `ACCOUNT` 자리는 `cdk/bin/app.ts`가 배포 계정 ID로 채운다).
   - CloudFront 대체 도메인용 — **us-east-1** 인증서(CloudFront viewer cert 제약). EdgeStack은 ARN으로 가져오기만
     하므로(`fromCertificateArn`) us-east-1에 스택이나 bootstrap은 없다. 기본값은 운영 계정의 `llm-monitor.whchoi.net`과
     `*.whchoi.net` 인증서 — 다른 계정은 `-c monitorDomain=… -c monitorCertArn=…`.
4. **Docker / Node 20 / Python 3.11** — 로컬 빌드 환경.

## 1. 로컬 검증

v2.35.0부터 접속 집계는 `site_visitors`와 `site_presence_totals`를 사용한다. 새 테이블은
공통 `create_tables()`가 트랜잭션 advisory lock으로 생성하며 총 접속수의 초기값 10,000은
첫 방문 기록과 함께 한 번만 저장한다. 재배포 때 값을 덮어쓰거나 초기화하지 않는다.
`cdk/cdk.json`의 `presenceAllowedOrigins`에는 운영 별칭과 CloudFront Origin을 함께 지정한다.
이 값은 backend와 여섯 예약 태스크에 공통 주입되므로 두 스택을 함께 배포한다.

```bash
make verify
```

CDK lint + typecheck + jest + synth(cdk-nag) + ruff + pytest + frontend typecheck + vitest를 차례로 돌린다. 마지막 줄
`✓ make verify PASS`를 확인한다. 테스트 수는 릴리스마다 바뀌므로 여기에 적지 않는다 — 스위트별로 따로 돌릴 때:

```bash
(cd cdk && npm test)                          # jest
(cd backend && python3.12 -m pytest tests/ -q) # Python 3.10+ 필요 — 시스템 python3가 3.9면 수집 단계에서 실패
(cd frontend && npm test)                     # vitest run
```

브라우저 회귀(Playwright, `make test-ui`)는 `make verify`에 포함되지 않는다.

## 2. 컨테이너 이미지 빌드 + ECR push

첫 deploy는 저장소 준비 → push 두 단계다. CDK(`BedrockMonitor-Cluster`)는 `bedrock-monitor-frontend`와 옛
`bedrock-monitor-backend`(둘 다 MUTABLE)만 만든다. 운영 backend 저장소 `bedrock-monitor-backend-v2`(IMMUTABLE, ADR-018)는
CDK가 만들지 않으므로 최초 1회 CLI로 만든다.

> **중요 (ADR-010)**: `:latest` tag는 **로컬 dev 전용**. Production task definition에는 **immutable tag (`v<timestamp>` 또는 `v<git-sha>`)** 만 사용. `:latest`로 push하면 Docker layer dedupe + ECS image cache 콤보로 새 코드가 production에 silent 반영 안 되는 사고가 발생.

```bash
# (a) ECR repo 준비 (최초 1회).
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGION=ap-northeast-2
# (a-1) CDK 관리 repo(frontend + 옛 backend). 의존 스택 Network도 함께 배포된다.
(cd cdk && npx cdk deploy BedrockMonitor-Cluster)
# (a-2) 운영 backend repo — CDK 밖에서 생성 (이미 있으면 RepositoryAlreadyExistsException, 무시)
aws ecr create-repository --repository-name bedrock-monitor-backend-v2 \
  --image-tag-mutability IMMUTABLE --image-scanning-configuration scanOnPush=true --region $REGION

# (b) 로그인 → 빌드 → push. 항상 immutable tag 사용.
TAG="v$(date +%s)"   # 또는 v$(git rev-parse --short HEAD)
aws ecr get-login-password --region $REGION \
  | docker login --username AWS --password-stdin $ACCOUNT.dkr.ecr.$REGION.amazonaws.com

# Backend — 2026-05-20부터 ECR repository: bedrock-monitor-backend-v2 사용 (ADR-018)
docker build --no-cache --pull --platform linux/arm64 \
  -t bedrock-monitor-backend:$TAG backend/
docker tag bedrock-monitor-backend:$TAG \
  $ACCOUNT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-backend-v2:$TAG
docker push $ACCOUNT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-backend-v2:$TAG

# Frontend — ⚠️ RUM build args 누락 시 RUM 꺼진 이미지가 나감 (v2.16.5, .env.example 참고)
docker build --no-cache --pull --platform linux/arm64 \
  --build-arg NEXT_PUBLIC_RUM_ENDPOINT="$NEXT_PUBLIC_RUM_ENDPOINT" \
  --build-arg NEXT_PUBLIC_RUM_API_KEY="$NEXT_PUBLIC_RUM_API_KEY" \
  -t bedrock-monitor-frontend:$TAG frontend/
docker tag bedrock-monitor-frontend:$TAG \
  $ACCOUNT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-frontend:$TAG
docker push $ACCOUNT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-frontend:$TAG

# (c) push한 이미지의 digest — §3 CDK 배포의 -c backendImage/-c frontendImage에 쓴다 (값은 "sha256:…")
BE_DIGEST=$(aws ecr describe-images --repository-name bedrock-monitor-backend-v2 --image-ids imageTag=$TAG \
  --region $REGION --query 'imageDetails[0].imageDigest' --output text)
FE_DIGEST=$(aws ecr describe-images --repository-name bedrock-monitor-frontend --image-ids imageTag=$TAG \
  --region $REGION --query 'imageDetails[0].imageDigest' --output text)
echo "$BE_DIGEST $FE_DIGEST"
```

### 2-1. Task Definition을 새 tag로 update (incremental redeploy)

`:latest`를 사용하지 않으므로 push 후 task definition을 새 revision으로 register하는 단계가 추가된다:

```bash
# Backend — 서비스가 지금 쓰는 task def에서 시작 (--task-definition은 와일드카드를 받지 않는다)
BE_TD=$(aws ecs describe-services --cluster bedrock-monitor --services backend --region $REGION \
  --query 'services[0].taskDefinition' --output text)
aws ecs describe-task-definition --task-definition "$BE_TD" \
  --region $REGION > /tmp/td-be.json
python3 -c "
import json
td = json.load(open('/tmp/td-be.json'))['taskDefinition']
out = {k:v for k,v in td.items() if k in ['family','containerDefinitions','volumes','taskRoleArn','executionRoleArn','networkMode','cpu','memory','requiresCompatibilities','runtimePlatform']}
for c in out['containerDefinitions']:
    if 'bedrock-monitor-backend' in c.get('image',''):
        c['image'] = '${ACCOUNT}.dkr.ecr.${REGION}.amazonaws.com/bedrock-monitor-backend-v2:${TAG}'  # ADR-018 repo
open('/tmp/td-be-new.json','w').write(json.dumps(out))
"
BE_ARN=$(aws ecs register-task-definition --region $REGION \
  --cli-input-json file:///tmp/td-be-new.json \
  --query 'taskDefinition.taskDefinitionArn' --output text)
aws ecs update-service --cluster bedrock-monitor --service backend \
  --task-definition "$BE_ARN" --region $REGION

# 스케줄 태스크 7개 모두 동일하게 (각각 별도 Fargate Task — backend image 공용). 하나라도 빠지면 그 태스크만 옛 이미지로 돈다.
# AutoProber:     family BedrockMonitorSchedulerAutoProberTaskDef*,     schedule rate(5 minutes),  CLI auto_prober_runner --once (env ANTHROPIC_CP_PROBE_INTERVAL_S=300 = CP도 매 사이클 — v2.29.1, 600이면 CP만 두 사이클에 한 번)
# Insights:       family BedrockMonitorSchedulerInsightsTaskDef*,       schedule rate(5 minutes),  CLI insights_runner --window 6h
# ParityRun:      family BedrockMonitorSchedulerParityRunTaskDef*,      schedule rate(12 hours),   CLI parity_runner --once (v2.11.0)
# GptBench:       family BedrockMonitorSchedulerGptBenchTaskDef*,       schedule rate(15 minutes), CLI gptbench_runner --once (v2.18.0)
# FeaturesVerify: family BedrockMonitorSchedulerFeaturesVerifyTaskDef*, schedule cron(30 17 * * ? *) Etc/UTC, CLI features_runner --once (v2.23.0, 고정 cron v2.29.0)
# PricingSync:    family BedrockMonitorSchedulerPricingSyncTaskDef*,    schedule rate(12 hours),   CLI pricing_sync_runner --once (v2.30.0, 전용 task role — 최초 배포는 CDK로만)
# ExplorerVerify: family BedrockMonitorSchedulerExplorerVerifyTaskDef*, schedule cron(0 18 * * ? *) Etc/UTC, CLI explorer_runner --once (v2.40.0 — 최초 배포는 CDK로만)
# 정확한 family 이름: aws ecs list-task-definition-families --family-prefix BedrockMonitorScheduler --status ACTIVE --region $REGION
AP_FAM=$(aws ecs list-task-definition-families --family-prefix BedrockMonitorSchedulerAutoProberTaskDef \
  --status ACTIVE --region $REGION --query 'families[0]' --output text)
aws ecs describe-task-definition --task-definition "$AP_FAM" \
  --region $REGION > /tmp/td-ap.json
# ... (위와 동일하게 image 교체 + register) ...
AP_ARN=...
# 스케줄 이름 — AutoProber/Insights는 Scheduler 스택 output(AutoProberScheduleName / InsightsScheduleName)에 있다.
# 7개 전부: aws scheduler list-schedules --name-prefix BedrockMonitor-Scheduler- --region $REGION --query 'Schedules[].Name'
AP_SCHED=$(aws cloudformation describe-stacks --stack-name BedrockMonitor-Scheduler --region $REGION \
  --query "Stacks[0].Outputs[?OutputKey=='AutoProberScheduleName'].OutputValue" --output text)
aws scheduler get-schedule --name "$AP_SCHED" --region $REGION > /tmp/sched.json
python3 -c "
import json
d = json.load(open('/tmp/sched.json'))
d['Target']['EcsParameters']['TaskDefinitionArn'] = '$AP_ARN'
for k in ('Arn','CreationDate','LastModificationDate'): d.pop(k,None)
open('/tmp/sched-upd.json','w').write(json.dumps(d))
"
aws scheduler update-schedule --region $REGION --cli-input-json file:///tmp/sched-upd.json
```

> **ADR-011 주의**: Scheduler IAM role의 `ecs:RunTask` Resource가 task def revision pinned면 위 schedule update가 silent fail. 정책의 Resource를 task def family `:*` wildcard로 유지할 것.

## 3. 전체 CDK 배포

> ⚠️ **CDK 배포 시 이미지 context 필수 (2026-07-09 도입)**: 모든 `cdk deploy`에
> 현재 운영 중인 이미지 digest URI를 context로 주입해야 한다. 미주입 시 legacy `:latest`
> fallback으로 synth되며(경고 출력), 그대로 배포하면 서비스가 옛 이미지로 되돌아간다
> (2026-07-09 실사고 — Edge만 배포해도 의존 스택 AppServices가 함께 갱신됨).
>
> ```bash
> # 현재 운영 image URI 확인 (backend, frontend 순서로 한 줄씩 — 레지스트리 호스트 포함 전체 URI)
> for s in backend frontend; do
>   TD=$(aws ecs describe-services --cluster bedrock-monitor --services $s --region ap-northeast-2 \
>     --query 'services[0].taskDefinition' --output text)
>   aws ecs describe-task-definition --task-definition "$TD" --region ap-northeast-2 \
>     --query 'taskDefinition.containerDefinitions[0].image' --output text
> done
> # 새 이미지(§2-(c)) 또는 위에서 확인한 URI로 — 앱 스택 두 개만, 의존 스택은 건드리지 않는다 (cdk/에서 실행)
> npx cdk deploy --exclusively BedrockMonitor-AppServices BedrockMonitor-Scheduler --require-approval never \
>   -c backendImage=<acct>.dkr.ecr.ap-northeast-2.amazonaws.com/bedrock-monitor-backend-v2:<tag>@sha256:<digest> \
>   -c frontendImage=<acct>.dkr.ecr.ap-northeast-2.amazonaws.com/bedrock-monitor-frontend:<tag>@sha256:<digest>
> ```
>
> repo 이름만 넘기면(레지스트리 호스트 누락) ECS가 `docker.io/library/…`로 해석해 pull에 실패하고 서킷 브레이커가
> 롤백한다. `make deploy`(= `cdk deploy --all`)는 이미지 context를 넘기지 않으므로 운영 배포에 쓰지 않는다.
>
> Scheduler 스택을 갱신하면 예약 작업 한 회차가 빠질 수 있다. 2026-10-26에는 Scheduler가 이전 리비전으로 `RunTask`를
> 호출하기 몇 초 전에 CloudFormation 정리 단계가 그 리비전을 INACTIVE로 해제해 AutoProber 한 회차가
> `TaskDefinition is inactive`로 거부됐다(CloudTrail `RunTask`에서 확인). 그날 두 번 배포했는데 두 번 모두 빠졌다(01:06:56, 06:16:56).
> 다음 회차는 새 리비전으로 정상 실행되므로 배포 확인은 갱신 뒤 첫 회차가 아니라 그다음 회차의 리비전과 종료 코드로 한다.
> 예약 작업 컨테이너 이름은 `App`이 아니라 `autoprobertaskdef`, `insightstaskdef`처럼 작업 정의 이름을 소문자로 쓴 것이다.
> 작업에는 GuardDuty 사이드카도 붙으므로 종료 코드는 `aws-guardduty`로 시작하지 않는 컨테이너에서 읽는다.
>
> 대체 도메인(`llm-monitor.whchoi.net`)과 ACM cert 연결도 CDK(edge-stack)가 소유한다(인증서 자체는 ARN으로 가져옴) —
> 콘솔에서 수동 추가한 배포판 설정은 다음 cdk deploy 때 제거되므로 금지.

최초 전체 배포(§2 push 직후, 같은 셸의 `$ACCOUNT`/`$REGION`/`$TAG`/`$BE_DIGEST`/`$FE_DIGEST` 사용). `--all`도 이미지
context 없이 돌리면 AppServices/Scheduler가 `:latest`로 synth된다.

```bash
cd cdk
npx cdk deploy --all --require-approval never \
  -c albCertificateArn="arn:aws:acm:ap-northeast-2:$ACCOUNT:certificate/UUID" \
  -c alarmEmail="ops@example.com" \
  -c backendImage="$ACCOUNT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-backend-v2:$TAG@$BE_DIGEST" \
  -c frontendImage="$ACCOUNT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-frontend:$TAG@$FE_DIGEST"
```

이후 릴리스는 위 경고 블록의 `--exclusively BedrockMonitor-AppServices BedrockMonitor-Scheduler` 형태를 쓴다.
`alarmEmail`을 빼고 `BedrockMonitor-Observability`를 배포하면 SNS 이메일 구독이 삭제된다. 이 스택은 사용자 결정(2026-12-26)으로 배포하지 않는다(ADR-046).

`-c existingVpcId=vpc-xxx -c appSubnetIds=... -c dataSubnetIds=...` 옵션으로 기존 VPC 재사용 가능 (`cdk/cdk.json` context에는
운영 계정의 VPC/서브넷/ALB 인증서 값이 들어 있다 — 다른 계정은 `-c`로 덮어쓴다).

## 4. 배포 후 수동 설정

### 4-0. OpenAI (Bedrock Mantle) 키 등록 (v2.4.0 신규, 최초 1회)

```bash
# OpenAI (Bedrock Mantle) bearer key — Path 4. 배포 전 1회, 운영 리전(ap-northeast-2).
aws ssm put-parameter --region ap-northeast-2 \
  --name /bedrock-monitor/openai-api-key --type SecureString \
  --value '<bedrock-long-term-api-key>'
```

> ⚠️ 키 값을 평문으로 공유한 적이 있으면 반드시 교체 후 등록할 것.

### 4-0.5. OpenAI 1P direct 키 등록 (v2.6.0 신규, 최초 1회)

```bash
# OpenAI 1P direct — Path 5. api.openai.com용 OpenAI *platform* 키(sk-proj-…).
# Mantle bearer(ABSK-…)와 다른 자격증명이므로 별도 파라미터. billing 활성 계정 키여야 함
# (미충전 계정 키는 insufficient_quota로 모든 프로브 실패). 배포 전 1회, 운영 리전(ap-northeast-2).
aws ssm put-parameter --region ap-northeast-2 \
  --name /bedrock-monitor/openai-1p-api-key --type SecureString \
  --value '<openai-platform-api-key sk-proj-...>'
```

> ⚠️ `cdk deploy`가 아닌 수동 immutable-digest 배포 시(§2-1), 실행 롤은 파라미터 ARN별로 권한이
> 필요하다. `ssm:GetParameters`를 `/bedrock-monitor/openai-1p-api-key`에 대해 **BackendExecRole +
> Scheduler TaskExecRole** 둘 다에 추가할 것(누락 시 태스크가 secret 로드 실패로 기동 안 됨).

### 4-0.7. Amazon Ergo 1.0 전용 AWS access key 등록 (v2.46.1 신규, 최초 1회 — CDK 배포보다 먼저)

v2.46.1부터 Ergo 호출만 다른 AWS 계정의 access key로 서명한다(ADR-042). 그 계정에 Ergo만 호출할 수 있는 IAM 사용자를 만들고
키를 운영 SSM에 넣는다. **두 파라미터가 없으면 backend 새 태스크와 스케줄 태스크 일곱 개가 secret을 풀지 못해 뜨지 않는다.**
계정 id와 키 값은 저장소, 로그, 문서에 적지 않는다.

```bash
REGION=ap-northeast-2
ERGO_PROFILE=<Ergo 계정의 IAM 관리 권한 프로파일>      # 운영 계정 프로파일이 아니다
ERGO_USER=bedrock-monitor-ergo
ERGO_ACCOUNT_ID=$(aws sts get-caller-identity --profile "$ERGO_PROFILE" --query Account --output text)

# 1. Ergo만 호출할 수 있는 IAM 사용자 (정책의 문장별 이유는 ADR-042)
aws iam create-user --profile "$ERGO_PROFILE" --user-name "$ERGO_USER" >/dev/null
aws iam put-user-policy --profile "$ERGO_PROFILE" --user-name "$ERGO_USER" --policy-name ErgoInvokeOnly \
  --policy-document "$(cat <<EOF
{"Version": "2012-10-17", "Statement": [
  {"Sid": "InvokeErgo", "Effect": "Allow",
   "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream", "bedrock:CountTokens"],
   "Resource": ["arn:aws:bedrock:ap-northeast-2:${ERGO_ACCOUNT_ID}:inference-profile/global.amazon.ergo-1.0",
                "arn:aws:bedrock:us-east-1:${ERGO_ACCOUNT_ID}:inference-profile/us.amazon.ergo-1.0",
                "arn:aws:bedrock:*::foundation-model/amazon.ergo-1.0"]},
  {"Sid": "ResponsesApiDefaultProject", "Effect": "Allow",
   "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
   "Resource": ["arn:aws:bedrock:ap-northeast-2:${ERGO_ACCOUNT_ID}:project/default",
                "arn:aws:bedrock:us-east-1:${ERGO_ACCOUNT_ID}:project/default"]},
  {"Sid": "BedrockBearerToken", "Effect": "Allow", "Action": "bedrock:CallWithBearerToken", "Resource": "*"},
  {"Sid": "WebSearchTool", "Effect": "Allow",
   "Action": ["bedrock-websearch:InvokeSearch", "bedrock-websearch:InvokeFetch", "bedrock-websearch:ExternalWebAccess"],
   "Resource": "*"}]}
EOF
)"

# 2. 키를 만들어 화면에 찍지 않고 운영 계정 SSM에 바로 넣는다 (put-parameter는 운영 계정 자격으로 실행된다)
aws iam create-access-key --profile "$ERGO_PROFILE" --user-name "$ERGO_USER" \
  --query 'AccessKey.[AccessKeyId,SecretAccessKey]' --output text | {
  read -r AK SK
  aws ssm put-parameter --region $REGION --name /bedrock-monitor/ergo-aws-access-key-id \
    --type SecureString --value "$AK" --overwrite >/dev/null
  aws ssm put-parameter --region $REGION --name /bedrock-monitor/ergo-aws-secret-access-key \
    --type SecureString --value "$SK" --overwrite >/dev/null
  echo "stored the access key ending in ${AK: -4}"
}

# 3. 배포 전 확인: 두 줄, 둘 다 SecureString (값은 읽지 않는다)
aws ssm describe-parameters --region $REGION --parameter-filters \
  "Key=Name,Values=/bedrock-monitor/ergo-aws-access-key-id,/bedrock-monitor/ergo-aws-secret-access-key" \
  --query 'Parameters[].[Name,Type]' --output text
```

- 키 교체: 2번을 다시 실행하고(새 키 생성, 파라미터 덮어쓰기) backend 서비스를 다시 배포한다
  (`aws ecs update-service --cluster bedrock-monitor --service backend --force-new-deployment --region $REGION`).
  스케줄 태스크는 다음 실행부터 새 키를 쓴다. `aws iam get-access-key-last-used`로 새 키가 쓰이는 것을 본 뒤 옛 키를 지운다.
- 전용 키 끄기: 파라미터를 지우지 않는다(지우면 태스크가 뜨지 않는다). 두 값을 `disabled`로 덮어쓰고(`--value disabled --overwrite`)
  backend 서비스를 다시 배포하면 Ergo가 태스크 역할로 돌아간다. 스케줄 태스크는 다음 실행부터다. 코드는 `disabled`(대소문자 무관)와
  공백만 있는 값을 없는 값으로 읽는다(`bedrock_credentials._value`, `tests/test_ergo_dedicated_key.py`가 고정). 한쪽만 `disabled`면
  `ERGO_AWS_ACCESS_KEY_ID and ERGO_AWS_SECRET_ACCESS_KEY must be set together` WARNING이 남고 역시 태스크 역할을 쓴다.
- 전용 키 없이 처음 배포하는 계정: 같은 이유로 두 파라미터를 `disabled` 값으로 만들어 둔다. Ergo는 다른 Bedrock 채널처럼 태스크 역할로 호출한다.
- 대화나 메신저로 전달된 적이 있는 키는 저장하지 않는다. 새 키를 만들어 넣고 전달된 키는 교체한다.

### 4-1. JWT_SECRET_KEY 실 값으로 교체

```bash
NEW_SECRET=$(openssl rand -base64 48)
aws ssm put-parameter --region ap-northeast-2 \
  --name /bedrock-monitor/jwt-secret-key \
  --value "$NEW_SECRET" \
  --type SecureString --overwrite
```

backend Fargate Service를 한 번 force-deploy해서 새 값 로드 (같은 task def로 task만 재기동 — secret은 기동 시 읽힌다):

```bash
aws ecs update-service --region ap-northeast-2 \
  --cluster bedrock-monitor \
  --service backend \
  --force-new-deployment
```

### 4-2. SES sender 검증 (회원가입 승인 이메일)

`backend/auth.py`의 `ADMIN_EMAIL`이 SES sandbox에서 verified여야 한다.

### 4-3. SNS 알림 구독 확인

`alarmEmail` 컨텍스트 지정 시 해당 주소로 SNS 구독 확인 이메일 발송 → 클릭.

## 5. 동작 확인

```bash
# CloudFront 도메인은 EdgeStack output 또는 콘솔에서 확인.
CF_DOMAIN=$(aws cloudformation describe-stacks --region ap-northeast-2 \
  --stack-name BedrockMonitor-Edge \
  --query "Stacks[0].Outputs[?OutputKey=='CloudFrontDomain'].OutputValue" \
  --output text)

# 헬스 체크.
curl -i "https://$CF_DOMAIN/api/health"

# 첫 자동 프로빙 결과 (5분 후).
curl -i "https://$CF_DOMAIN/api/auto-probe/latest"

# OpenAI (v2.39.0 기준) — 22개 채널 토큰 수 확인 (Mantle 인리전 us-east-1 9 + Global CRIS 8 + US CRIS 5).
#   v2.38.0부터 Mantle 인리전은 모든 모델이 us-east-1 하나다(사용자 결정 2026-10-27, ADR-033) — openai:us-east-2:, openai:us-west-2: 행은 없는 것이 정상.
#   v2.39.0부터 GPT 5.4 계열은 모니터링하지 않는다(ADR-034) — openai:*:openai.gpt-5.4 행은 없는 것이 정상.
# Bedrock Mantle 엔드포인트가 stream_options.include_usage를 무시하면
# input_tokens/output_tokens 가 0 으로 silent drop → TPS·비용도 0.
# 1P direct 채널(openai:1p:*)은 v2.19.1부터 휴면(env 미주입 + visibility "(1P)" 필터) — 0행이 정상.
# Global CRIS 8채널(openai:global:global.openai.gpt-5.6-*, gpt-6-*, gpt-6.1-sol, gpt-6.1-terra)은 첫 success 확인 필수:
#   bedrock-runtime.ap-northeast-2 호스트는 BedrockRuntime interface VPC endpoint 경유라
#   로컬 라이브 검증과 Fargate 내부의 네트워크 경로가 다름 (ADR-025).
# US CRIS 5채널(openai:us:us.openai.gpt-6-*, gpt-6.1-sol, gpt-6.1-terra)은 OPENAI_US_BASE_URL(bedrock-runtime.us-east-1) 주입 필수.
#   미주입이면 prober가 조용히 skip해 22행이 17행이 된다 (ADR-027).
# GPT-6 Astra Mantle us-east-1/us-east-2는 현재 미지원(2026-09-23 사용자 결정으로 제외, 정기 재확인 대상 아님),
#   GPT-6 Sol/Luna Mantle us-east-2/us-west-2도 현재 미지원(404, 2026-09-23 사용자 결정으로 제외) — 그 채널은 없는 것이 정상 (ADR-027, ADR-028).
#   Sol/Luna env(BEDROCK_OPENAI_GPT_6_{SOL,LUNA}_MODEL_ID)가 빠지면 6채널이 조용히 사라진다 — 이미지-only 배포 금지,
#   CDK 양 스택 배포 (v2.27.0). GPT-6.1 Sol env(BEDROCK_OPENAI_GPT_61_SOL_MODEL_ID)도 같다 — 빠지면 3채널이 조용히 사라진다 (v2.32.0).
#   GPT-6.1 Sol Mantle us-east-2/us-west-2는 404라 제외 — 그 채널은 없는 것이 정상 (ADR-031).
#   GPT-6.1 Terra env(BEDROCK_OPENAI_GPT_61_TERRA_MODEL_ID)도 같다 — 빠지면 3채널이 조용히 사라진다 (v2.38.0, ADR-033).
#   v2.38.0부터 GPT-6 Astra의 Mantle 인리전은 us-east-1이다(2026-10-27 200, 위 2026-09-23 제외 결정은 그날까지의 기록).
# v2.28.0부터 GPT-6 Sol/Luna 6채널도 비용이 표시된다(agreement offer rate card 단가 — Sol $2.20/$11, Global $2/$10,
#   Luna $0.11/$0.55, Global $0.10/$0.50). /cost에서 이 6채널이 "-"면 이미지가 v2.28.0이 아니다(pricing 키 누락).
# 첫 프로브 cycle 후 아래 명령으로 22행 + non-zero 토큰 수를 반드시 확인 (응답은 배열).
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" \
  | jq '[.[] | select(.model_id|startswith("openai:")) | {model_name, status, input_tokens, output_tokens}]'
# 기댓값: 22개 행 (Mantle us-east-1 9 + Global 8 + US 5), status "success", input_tokens > 0, output_tokens > 0.
#   v2.38.0은 23개 행(Mantle 10 + Global 8 + US 5), v2.32.0~v2.37.x는 28개 행(Mantle 17 + Global 7 + US 4)이었다.
# CP(anthropic:*)는 8행(v2.39.0, v2.33.0~v2.38.x는 11행 — Opus 4.7, Sonnet 4.6, Haiku 4.5 타깃을 뺐다) — anthropic:claude-opus-5가 "Anthropic Claude Opus 5 (US)", anthropic:claude-opus-5-5가
#   "Anthropic Claude Opus 5.5 (US)", anthropic:claude-sonnet-5-5가 "Anthropic Claude Sonnet 5.5 (US)",
#   anthropic:claude-sonnet-5가 "Anthropic Claude Sonnet 5 (US)", anthropic:claude-haiku-5-5가 "Anthropic Claude Haiku 5.5 (US)"인지 확인
#   (v2.27.0 점 버전 오등록 수정 ADR-028, v2.32.0 ADR-031, v2.33.0 ADR-032).
# Bedrock 서울 in-region(bedrock:*)은 2행 — 라벨 "(ap-northeast-2)", status "success" (v2.32.0, ADR-031).
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" \
  | jq '[.[] | select(.model_id|startswith("bedrock:")) | {model_id, model_name, status, input_tokens, output_tokens}]'
```

- v2.23.0: `aws ecs run-task`로 FeaturesVerify 1회 실행 후 `/ecs/features` 로그에 `bedrock_messages` AccessDenied 0건 +
  `GET /api/features/latest` run.status completed, 드리프트 25건(Mantle fable-5 23 + fallback_credit 2) 대조.
  (v2.28.0부터 Mantle fallback_credit 2건은 프로브 수정으로 해소 — 아래 v2.28.0 확인 참조.)

### 5-1. v2.28.0 배포 경로와 확인 (2026-09-23)

**배포 경로**: 신규 env, IAM 변경 없음. CDK 변경은 주석과 `FeaturesVerifySchedule` description
("Claude API Features verification: 39 rows x CP/Mantle/Bedrock(Messages,InvokeModel,Converse) x 5 models, daily")뿐이다.
backend 서비스와 스케줄 태스크 5개가 함께 새 이미지로 가도록 **digest 고정 CDK로 `BedrockMonitor-AppServices` +
`BedrockMonitor-Scheduler`**를 배포한다(§3 경고 — `-c backendImage=<전체 URI>:$TAG@sha256:…`, `-c frontendImage=…`).
배포 후 두 스택의 task def image가 새 digest인지 확인한다(`aws ecs describe-task-definition … --query 'taskDefinition.containerDefinitions[].image'`).

**GPT on AWS 벤치 (18채널)**:

```bash
# 첫 18채널 사이클 로그 — "cycle start: 18 channels x 10 runs", 끝에 "cycle done: rows=180 errors=0 skipped=none elapsed=…s"
aws logs tail /ecs/gptbench --since 30m --region ap-northeast-2 | grep -E "cycle (start|done)|WallClockTimeout"
# 스코어 카드 — 18장, 그중 GPT 6 Sol/Luna 6장(Global, US, us-east-1)
curl -s "https://$CF_DOMAIN/api/gptbench/latest" | jq '{cycle_ts, n: (.channels|length),
  sol_luna: [.channels[] | select(.family|test("^GPT 6 (Sol|Luna)$")) | {model_name, runs, success, cache_hit_rate, median_reasoning_tokens}]}'
```

- 기댓값: `n` = 18, Sol/Luna 6장 모두 `runs` 10, `success` 10, `cache_hit_rate` ≈ 1.0(워밍업 1회가 콜드 캐시를 흡수 — 저장되는
  10회는 캐시 히트), Sol `median_reasoning_tokens` 0은 정상(결함 아님), Luna는 수십 토큰.
- `/api/gptbench/latest`는 **시작 후 14분이 지난 사이클만 "완료"로 보고** 진행 중이면 직전 사이클을 돌려주므로 최신
  사이클보다 약 15~30분 늦다. 배포 직후 12장이 보이면 아직 옛 사이클이다 — 다음 15분 뒤 다시 확인.
- 사이클 예측 p50 약 10분, p95 약 775초(데드라인 780초). `skipped=`에 Sol/Luna가 찍히면 데드라인 컷이다(뒤 채널부터 잘리도록
  Sol/Luna를 목록 끝에 둠). 반복되면 `GPT_BENCH_RUNS` 또는 `GPT_BENCH_DEADLINE`을 조정한다.
- `WallClockTimeout: wall-clock timeout after 90s` 오류 행은 호출당 상한(`GPT_BENCH_CALL_TIMEOUT`)에 걸린 호출이다 — 드물어야 정상.

**FeaturesVerify 수동 1회 (975셀)** — 일 1회 스케줄을 기다리지 않고 확인:

```bash
REGION=ap-northeast-2
FAM=$(aws ecs list-task-definition-families --family-prefix BedrockMonitorSchedulerFeaturesVerifyTaskDef   --status ACTIVE --region $REGION --query 'families[0]' --output text)
# 네트워크 설정은 스케줄 타깃에서 복사: aws scheduler get-schedule … --query 'Target.EcsParameters.NetworkConfiguration'
#   (Scheduler는 Subnets/SecurityGroups/AssignPublicIp, run-task는 subnets/securityGroups/assignPublicIp 키)
aws ecs run-task --cluster bedrock-monitor --task-definition "$FAM" --launch-type FARGATE --region $REGION   --network-configuration '{"awsvpcConfiguration":{"assignPublicIp":"DISABLED","securityGroups":["<sg>"],"subnets":["<subnet-a>","<subnet-b>"]}}'
# 약 9분 뒤
curl -s "https://$CF_DOMAIN/api/features/latest" | jq '{id: .run.id, cv: .run.catalog_version, totals: .run.totals,
  n: (.results|length), opus55: ([.results[]|select(.model_key=="opus-5-5")]|length),
  catalog_changes: ([.changes[]|select(.kind=="catalog")]|length),
  measured: [.changes[]|select(.kind=="measured")|{feature,surface,model_key,before,after}],
  fc_mantle: [.results[]|select(.feature=="fallback_credit" and .surface=="mantle")|{model_key,status,verdict}]}'
```

- 기댓값: `cv` = `2026-09-23`, `n` = 975(totals 6상태 합도 975), `opus55` = 195, broken 0 목표.
- 변경 배너: **카탈로그 변경 195건**(직전 런에 없던 `opus-5-5` 셀) — 정상. 실측 변경에는 Mantle `fallback_credit`
  opus-5, sonnet-5의 `unsupported → supported`가 보여야 한다(beta 이름 수정).
- `fc_mantle`: opus-5-5, opus-5, sonnet-5 = supported / match, fable-5 = unsupported / drift(데이터 보존 opt-in — 기존 클러스터),
  fable-5-1 = not_applicable. Mantle fallback_credit이 여전히 drift ×3이면 이미지가 v2.28.0이 아니다.
- 스케줄 런은 이후 일 1회 그대로다. 수동 트리거(`POST /api/features/trigger`, JWT)도 가능하나 backend 스레드에서 약 9분 돈다.

**비용 화면**: `/cost`에서 GPT-6 Sol/Luna 6채널에 금액이 나오는지(위 §5 주석) 확인.

**운영 후속 (코드 없음)**: 패리티 구 라벨 확인은 릴리스 12시간 뒤(다음 패리티 런 이후)로 예약돼 있다.

### 5-2. v2.29.0 배포 경로와 확인 (CP 10분 주기, FeaturesVerify 고정 cron)

> v2.29.1부터 CP 기본 주기는 다시 매 사이클이다(§5-3). 아래 CP 확인(2~4번과 대시보드, 카테고리 항목, 사용량 상한 항목의
> 시간당 54개 — v2.32.0부터 CP 10채널이라 60개, 로그는 "10 due", v2.33.0부터 11채널이라 66개, "11 due")은 `ANTHROPIC_CP_PROBE_INTERVAL_S=600`을 다시 넣었을 때의 기댓값으로 쓴다. FeaturesVerify cron 확인(1번)은
> 그대로 유효하다.

**배포 경로**: CDK 변경이 있다(FeaturesVerify 스케줄 `rate(24 hours)` → `cron(30 17 * * ? *)` Etc/UTC, AutoProber task def
env `ANTHROPIC_CP_PROBE_INTERVAL_S=600`). 이미지-only 경로(§2-1) 금지 — env가 복사되지 않는다(v2.29.0 당시에는 코드 기본값도 600이라
동작은 같았지만, v2.29.1부터 코드 기본값은 300이므로 600 모드는 env가 있어야만 동작한다). **digest 고정 CDK로 `BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**를
배포한다(§3 경고). IAM 변경 없음, DB 마이그레이션 없음.

```bash
REGION=ap-northeast-2
# 1. FeaturesVerify 스케줄 — cron + Etc/UTC, rate(1 day)가 남아 있지 않아야 한다
N=$(aws scheduler list-schedules --region $REGION --query 'Schedules[].Name' --output text | tr '\t' '\n' | grep FeaturesVerify)
aws scheduler get-schedule --name "$N" --region $REGION --query '{e:ScheduleExpression,tz:ScheduleExpressionTimezone,d:Description}'
# 기댓값: {"e": "cron(30 17 * * ? *)", "tz": "Etc/UTC", "d": "… daily at 17:30 UTC"}

# 2. AutoProber task def env
FAM=$(aws ecs list-task-definition-families --family-prefix BedrockMonitorSchedulerAutoProberTaskDef --status ACTIVE \
  --region $REGION --query 'families[0]' --output text)
aws ecs describe-task-definition --task-definition "$FAM" --region $REGION \
  --query 'taskDefinition.containerDefinitions[0].environment[?name==`ANTHROPIC_CP_PROBE_INTERVAL_S`]'

# 3. CP 채널이 두 사이클에 한 번만 프로빙되는지 — 사이클마다 한 줄, "10 due"와 "0 due … 10 not due"가 번갈아 나온다
#    (v2.33.0부터 CP 11채널, v2.32.0은 10, v2.29.0 당시는 9)
aws logs tail /ecs/autoprober --since 30m --region $REGION | grep "Claude Platform on AWS 600s cadence"
# 예: … 600s cadence - 10 due ['code-gen'], 0 not due   /   … 600s cadence - 0 due [], 10 not due

# 4. CP를 건너뛴 사이클에도 /latest에 CP 10행이 남는다(직전 run의 행, run_id가 다름, v2.29.0 당시 9행)
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '[.[] | select(.model_id|startswith("anthropic:")) | {model_name, run_id, category, timestamp}]'
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq '{interval_seconds, channel_intervals, channel_category_intervals}'
# 기댓값: channel_intervals {"anthropic": 600}, channel_category_intervals {"anthropic": 3600}
```

- 대시보드 수집 상태 줄에 "5분 주기"와 "Claude Platform on AWS 10분 주기"가 함께 보인다. CP 카드는 10분 + 5분 유예
  안에서는 "수집 지연"으로 바뀌지 않는다. 추세 차트의 CP 선은 10분 간격 점을 끊김 없이 잇는다.
  단, v2.29.1 대시보드는 `/status`를 받기 전에는 600을 가정하지 않는다. 그래서 600 모드에서는 첫 렌더 중에(첫 `/status`
  요청이 실패하면 다음 새로고침에서 성공할 때까지) 마지막 CP 행이 10분(5분 + 유예 5분)을 넘긴 카드가 잠시 "수집 지연"으로
  보일 수 있다. `/status`가 오면 `channel_intervals` 600이 적용되어 "정상"으로 돌아오므로 이상이 아니다.
- CP 카테고리는 채널별로 따로 돈다 — 같은 run 안에서 CP 행의 `category`가 다른 모델과 다른 것이 정상이다. 워크로드 필터에서
  CP 채널은 약 60분마다 갱신된다(다른 채널은 30분).
- **2026-10-01 00:00 UTC 전까지 CP 행은 전부 오류가 정상이다**(조직 월간 사용량 상한 429 — `troubleshooting.md` 참고).
  확인할 것은 재시도가 없어졌는지다: `/ecs/autoprober`에 CP 프로브마다 `usage cap reached, not retried` 경고 한 줄,
  `Retryable error for anthropic:` 0건. 시간당 CP 오류 행은 9채널 × 6회 = 54개 안팎이어야 한다(이전 108개).
- FeaturesVerify 첫 스케줄 런은 배포 뒤 첫 17:30 UTC다. 그 전에 확인하려면 §5-1의 수동 1회 절차를 쓴다.

### 5-3. v2.29.1 배포 경로와 확인 (CP 매 사이클 복귀)

**배포 경로**: CDK 변경이 있다(AutoProber task def env `ANTHROPIC_CP_PROBE_INTERVAL_S` 600 → 300). 이미지-only 경로(§2-1)
금지 — 기존 task def의 `600`이 그대로 복사되고 env가 코드 기본값(300)보다 우선하므로 CP가 계속 두 사이클에 한 번 돈다.
**digest 고정 CDK로 `BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**를 backend, frontend 이미지 모두로 배포한다
(§3 경고). backend 서비스에는 이 env를 넣지 않는다(코드 기본값 300으로 `/status`가 맞는다). IAM 변경 없음, DB 마이그레이션 없음.

```bash
REGION=ap-northeast-2
# 1. AutoProber task def env — 300
FAM=$(aws ecs list-task-definition-families --family-prefix BedrockMonitorSchedulerAutoProberTaskDef --status ACTIVE \
  --region $REGION --query 'families[0]' --output text)
aws ecs describe-task-definition --task-definition "$FAM" --region $REGION \
  --query 'taskDefinition.containerDefinitions[0].environment[?name==`ANTHROPIC_CP_PROBE_INTERVAL_S`]'
# 기댓값: [{"name": "ANTHROPIC_CP_PROBE_INTERVAL_S", "value": "300"}]

# 2. 기본 주기에서는 _plan_cycle이 CP 이력을 조회하지 않으므로 cadence 로그 줄이 없다
aws logs tail /ecs/autoprober --since 15m --region $REGION | grep -c "Claude Platform on AWS .*s cadence"
# 기댓값: 0 (배포 뒤 첫 사이클 이후 기준 — 그 전 사이클의 "600s cadence" 줄이 범위에 들어가면 1 이상)

# 3. CP 행이 다른 모델과 같은 run, 같은 category
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" \
  | jq 'group_by(.model_id|startswith("anthropic:")) | map({cp: (.[0].model_id|startswith("anthropic:")), n: length, run_ids: ([.[].run_id]|unique), categories: ([.[].category]|unique)})'
# 기댓값: cp false 46행, cp true 9행, 둘 다 같은 run_id 하나와 같은 category 하나
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq '{interval_seconds, channel_intervals, channel_category_intervals}'
# 기댓값: interval_seconds 300, channel_intervals {"anthropic": 300}, channel_category_intervals {"anthropic": 1800}
```

- 대시보드 수집 상태 줄에는 "5분 주기"만 보이고 "Claude Platform on AWS 10분 주기"는 사라진다(값이 기본 주기와 같은 채널
  안내는 숨긴다). `/status`를 불러오기 전에도 10분을 가정하지 않으므로, CP 카드의 신선도와 추세 끊김도 다른 채널과 같은 기준이다.
- 배포 뒤 첫 사이클부터 CP가 사이클 카테고리에 합류한다(직전 CP 행의 자체 회전 카테고리를 읽지 않는다). 워크로드 필터에서
  CP 채널도 다른 채널처럼 30분마다 갱신된다.
- CP 호출은 시간당 54회에서 108회(9채널 × 12회)로 두 배가 된다. 월간 사용량 상한이 다시 걸려도 429는 재시도하지 않으므로
  프로브당 요청 1회이고, 그 기간 시간당 CP 오류 행은 108개 안팎이다(`troubleshooting.md`). 호출을 줄여야 하면
  `ANTHROPIC_CP_PROBE_INTERVAL_S=600`을 AutoProber task와 backend 서비스에 넣고 같은 경로로 배포한 뒤 §5-2의 2~4번으로 확인한다.
- FeaturesVerify는 바뀌지 않는다(`cron(30 17 * * ? *)` Etc/UTC).

### 5-4. v2.30.0 배포 경로와 확인 (비용 단가 메뉴, PricingSync)

**배포 경로**: CDK 변경이 있다. Scheduler 스택에 `PricingSyncTaskRole`(`bedrock:ListFoundationModelAgreementOffers`,
`pricing:GetProducts`만), `PricingSyncTaskDef`(`python -m pricing_sync_runner --once`, 로그 그룹 `/ecs/pricingsync`),
`PricingSyncSchedule`(`rate(12 hours)`), Scheduler 역할의 RunTask family `:*`와 PassRole 추가, output `PricingSyncScheduleName`이
생긴다. 이미지-only 경로(§2-1) 금지 — 새 태스크 정의와 스케줄은 CDK로만 생긴다. **digest 고정 CDK로
`BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**를 backend, frontend 이미지 모두로 배포한다(§3 경고). 신규 env는 없다.
DB는 새 테이블 2개(`price_history`, `price_sync_runs`)를 backend 기동 시 `create_all`이 만들고, 같은 기동에서 seed(활성 55채널,
`effective_from` 1970-01-01)를 넣는다. 그래서 배포 직후부터 `/cost`의 Bedrock Claude US 10채널과 Nova 2.0 Lite 비용이 과거까지
교정된 값으로 보인다.

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 1. 스케줄 — rate(12 hours), PricingSync task def를 가리킨다
SCHED=$(aws cloudformation describe-stacks --stack-name BedrockMonitor-Scheduler --region $REGION \
  --query "Stacks[0].Outputs[?OutputKey=='PricingSyncScheduleName'].OutputValue" --output text)
aws scheduler get-schedule --name "$SCHED" --region $REGION \
  --query '{e:ScheduleExpression,td:Target.EcsParameters.TaskDefinitionArn}'
# 기댓값: {"e": "rate(12 hours)", "td": "arn:aws:ecs:ap-northeast-2:…:task-definition/BedrockMonitorSchedulerPricingSyncTaskDef…:N"}

# 2. 첫 스케줄 런(배포 뒤 최대 12시간)을 기다리지 않고 1회 수동 실행 — 네트워크 설정은 스케줄 타깃에서 복사
FAM=$(aws ecs list-task-definition-families --family-prefix BedrockMonitorSchedulerPricingSyncTaskDef --status ACTIVE \
  --region $REGION --query 'families[0]' --output text)
NETCFG=$(aws scheduler get-schedule --name "$SCHED" --region $REGION \
  --query 'Target.EcsParameters.NetworkConfiguration.awsvpcConfiguration' --output json \
  | jq -c '{awsvpcConfiguration: {subnets: .Subnets, securityGroups: .SecurityGroups, assignPublicIp: .AssignPublicIp}}')
aws ecs run-task --cluster bedrock-monitor --task-definition "$FAM" --launch-type FARGATE --region $REGION \
  --network-configuration "$NETCFG" --query 'tasks[0].taskArn' --output text
# 약 1분 뒤 로그 (런 요약 한 줄: run_id, status, 채널별 결과 수, 오류 수. 오류가 있으면 그 앞에 오류마다 "pricing sync: …" WARNING 한 줄)
aws logs tail /ecs/pricingsync --since 15m --region $REGION

# 3. 그 런이 completed이고 55채널이 verified인지
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{last_sync, pending_review, families: (.families | length),
  models: (.models | length), references: (.references | length),
  verification: ([.models[] | .verification] | group_by(.) | map({(.[0]): length}) | add)}'
# 기댓값: last_sync.status "completed", pending_review 0, families 19, models 55, verification {"verified": 55},
#   references 21(v2.31.1 이후 이미지 — 오퍼 18, Price List 1, Anthropic 1, OpenAI 1, 인용된 출처만).
#   v2.30.0 이미지는 약 30(오퍼 18, Price List 1~2, Anthropic 1, 공식 페이지 9, 수동 메모 1)이었다.

# 4. 교정 11채널 — 비용이 seed 단가와 맞는지 (첫 동기화가 값을 바꾸지 않았으면 과거 전체가 이 단가다)
curl -s "https://$CF_DOMAIN/api/cost/summary?window=24h" | jq '[.rows[]
  | select(.model_id == "us.amazon.nova-2-lite-v1:0" or .model_id == "us.anthropic.claude-opus-5-5" or .model_id == "global.anthropic.claude-opus-5-5")
  | {model_id, cost_usd, expected: ((.input_tokens * (if (.model_id | startswith("us.amazon")) then 0.33 elif (.model_id | startswith("us.")) then 4.4 else 4 end)
      + .output_tokens * (if (.model_id | startswith("us.amazon")) then 2.75 elif (.model_id | startswith("us.")) then 22 else 20 end)) / 1000000)}]'
# 기댓값: 행마다 cost_usd ≈ expected (부동소수 반올림 차이만). US Opus 5.5는 Global의 1.1배 단가다.

# 5. 다운로드 3형식 — 첨부 파일 이름과 면책 문구
for f in csv md json; do
  curl -s -D - -o /dev/null "https://$CF_DOMAIN/api/pricing/export?format=$f&lang=ko" | grep -i '^content-disposition'
done
curl -s "https://$CF_DOMAIN/api/pricing/export?format=csv&lang=ko" | head -2
# 기댓값: attachment; filename="llm-monitor-unit-prices-YYYY-MM-DD.csv" (md, json 동일 형식),
#   CSV 첫 줄은 BOM + 따옴표로 감싼 필드 하나 "# 이 가격표는 공개 자료를 …" (문구의 쉼표가 열을 나누지 않는다)
```

- 화면 확인: `/pricing`(헤더 메뉴 "대시보드" 바로 뒤 "비용 단가", v2.31.2부터)에 면책 상자, 마지막 공식 단가 동기화 시각, 다운로드 버튼 3개, 제공사별 표,
  각주 번호, 참고 자료 목록이 보인다. 첫 런 전에는 모든 셀에 "자동 확인 안 됨"(초기값) 배지가 붙는 것이 정상이다.
- `pending_review`가 0보다 크면 `troubleshooting.md`의 "검토 대기 단가 승인"을 따른다. 3번에서 `verified`가 55보다 적으면
  같은 문서의 "비용 단가 동기화 실패"로 원인을 찾는다.
- 모델 탐색(`/models`) 카드 단가와 `/cost` 방법론 문단의 `/pricing` 링크도 확인한다.
- **v2.30.0을 v2.29.1 CDK로 되돌렸다가 다시 배포하는 경우**: 최초 배포에는 `/ecs/pricingsync`가 없어 충돌하지 않는다. 그러나 되돌린
  뒤에는 이 로그 그룹이 `RemovalPolicy.RETAIN`으로 남아, 재배포 때 Scheduler 스택이 `… '/ecs/pricingsync' already exists`로 실패하고
  AppServices만 새 이미지로 가는 혼합 상태가 된다. 재배포 전에 `aws logs describe-log-groups --log-group-name-prefix /ecs/pricingsync`로
  확인하고, 남아 있으면 삭제(`aws logs delete-log-group --log-group-name /ecs/pricingsync --region $REGION`, 보존이 필요하면 먼저
  export)하거나 `cdk deploy`에 `--import-existing-resources`를 붙인다. 자세한 명령은 [rollback.md A-2](./rollback.md)에 있다.

### 5-5. v2.31.0 배포 경로와 확인 (단가 열 이름, OpenAI 공식 가격, 캐시와 긴 컨텍스트 단가)

**배포 경로**: CDK 코드, IAM, env 변경이 없다. OpenAI 요금 문서(`developers.openai.com`)는 기존 NAT egress로 나간다(PricingSync
태스크 보안 그룹은 모든 outbound를 허용한다). 새 이미지는 평소처럼 **digest 고정 CDK로 `BedrockMonitor-AppServices` +
`BedrockMonitor-Scheduler`**를 backend, frontend 이미지 모두로 배포한다(§3 경고, §6). 릴리스 전에 frontend 이미지를 로컬에서 한 번
빌드한다(`make build-frontend`, v2.30.0 `.dockerignore` 빌드 실패 사고). DB는 새 테이블이 없고 `price_history`에 nullable 열 7개
(`cache_read_per_mtok`, `cache_write_per_mtok`, `cache_write_1h_per_mtok`, `long_input_per_mtok`, `long_output_per_mtok`,
`long_cache_read_per_mtok`, `long_cache_write_per_mtok`)가 생긴다. backend 기동 시 `pricing_seed.ensure_price_columns`가 빠진 열만
`ALTER TABLE price_history ADD COLUMN IF NOT EXISTS`로 추가하고(열이 다 있으면 DDL 없음, 실패하면 백그라운드에서 30초 간격 최대 3번 재시도), 같은 기동의 seed가 OpenAI 공식 가격
8채널(`openai-list:<family_key>`) seed 행을 넣고 기존 seed 행의 빈 캐시, 긴 컨텍스트 열을 채운다. PricingSync 러너도
`create_tables()` 바로 뒤에서 같은 열 추가를 먼저 한다. 롤아웃 중 함께 도는 v2.30.0 태스크는 새 열을 모르지만 nullable이라 영향이 없다.

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 1. 열 마이그레이션 — 새 backend 태스크의 기동 로그에 실패 줄이 없고 /api/pricing이 200이다
aws logs filter-log-events --log-group-name /ecs/backend --region $REGION \
  --start-time $(( ($(date +%s) - 3600) * 1000 )) \
  --filter-pattern '?"Price column migration failed" ?"Price schema retry"' --query 'events[].message' --output text
# 기댓값: 빈 출력. 실패 줄이 있으면 뒤에 "Price schema retry n/3 succeeded"가 있어야 한다(backend가 30초 간격으로 최대 3번 다시 시도한다).
curl -s -o /dev/null -w '%{http_code}\n' "https://$CF_DOMAIN/api/pricing"
# 기댓값: 200. 재시도가 끝난 뒤(기동 후 약 2분)에도 500이면 troubleshooting.md의 "단가 열 마이그레이션 실패"를 따른다.

# 2. 첫 스케줄 런을 기다리지 않고 PricingSync 1회 수동 실행 — 네트워크 설정은 스케줄 타깃에서 복사
SCHED=$(aws cloudformation describe-stacks --stack-name BedrockMonitor-Scheduler --region $REGION \
  --query "Stacks[0].Outputs[?OutputKey=='PricingSyncScheduleName'].OutputValue" --output text)
FAM=$(aws ecs list-task-definition-families --family-prefix BedrockMonitorSchedulerPricingSyncTaskDef --status ACTIVE \
  --region $REGION --query 'families[0]' --output text)
NETCFG=$(aws scheduler get-schedule --name "$SCHED" --region $REGION \
  --query 'Target.EcsParameters.NetworkConfiguration.awsvpcConfiguration' --output json \
  | jq -c '{awsvpcConfiguration: {subnets: .Subnets, securityGroups: .SecurityGroups, assignPublicIp: .AssignPublicIp}}')
aws ecs run-task --cluster bedrock-monitor --task-definition "$FAM" --launch-type FARGATE --region $REGION \
  --network-configuration "$NETCFG" --query 'tasks[0].taskArn' --output text
# 약 1분 뒤 러너 로그
aws logs tail /ecs/pricingsync --since 15m --region $REGION | grep 'pricing_sync_runner:'
# 기댓값: "pricing_sync_runner: 63 active channels"(55 + OpenAI 공식 가격 8),
#   런 요약 "status=completed changes=0 pending=0 results={'unchanged': 63} errors=0".
#   seed가 이미 채운 채널은 unchanged다. v2.30.0 동기화가 만든 verified 행처럼 빈 확장 열이 남은 채널은 'enriched'로 세고
#   (예: results={'enriched': 2, 'unchanged': 61}), changes와 pending은 그래도 0이다.

# 3. /api/pricing — 표 순서, openai_list, 확장 필드
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{last_sync: .last_sync.status, pending_review,
  families: (.families | length), providers: (.families | map(.provider) | [.[0], .[10], .[18]]),
  models: (.models | length), tier_keys: (.families[0].tiers | keys_unsorted),
  openai_list: ([.families[] | select(.provider == "openai") | .tiers.openai_list.verification] | group_by(.) | map({(.[0]): length}) | add),
  opus55_global: (.families[] | select(.family_key == "claude-opus-5-5") | .tiers.global | {input, output, cache_read, cache_write, cache_write_1h, long}),
  astra_global: (.families[] | select(.family_key == "gpt-6-astra") | .tiers.global | {input, output, cache_read, cache_write, long}),
  nova_us: (.families[] | select(.family_key == "nova-2-lite") | .tiers.us | {input, output, cache_read, cache_write}),
  references: (.references | length)}'
# 기댓값: last_sync "completed", pending_review 0, families 19, providers ["anthropic", "openai", "amazon"],
#   models 55(openai_list 채널은 비용 맵에 없다), tier_keys ["cp", "openai_list", "global", "us", "in_region"],
#   openai_list {"verified": 8},
#   opus55_global {"input": 4, "output": 20, "cache_read": 0.2, "cache_write": 5, "cache_write_1h": 8, "long": null},
#   astra_global {"input": 10, "output": 50, "cache_read": 1, "cache_write": 12.5,
#     "long": {"input": 20, "output": 75, "cache_read": 2, "cache_write": 25}},
#   nova_us {"input": 0.33, "output": 2.75, "cache_read": 0.0825, "cache_write": 0},
#   references 21(오퍼 18, Price List 1, Anthropic 1, OpenAI 1 — 수동 메모 참고 자료는 없다).
#   v2.31.1부터 셀 각주나 패밀리 메모가 인용한 출처만 싣는다. v2.31.0 이미지는 인용되지 않는 공식 페이지 9개를 더해 30이었다.
curl -s "https://$CF_DOMAIN/api/pricing" | jq -c '[.references[].kind] | group_by(.) | map({(.[0]): length}) | add'
# 기댓값: {"agreement_offer":18,"anthropic_doc":1,"openai_doc":1,"price_list":1} (official_page 없음)

# 4. 다운로드 — CSV 머리글 18열, Markdown OpenAI 표 머리글
curl -s "https://$CF_DOMAIN/api/pricing/export?format=csv&lang=en" | sed -n 2p
# 기댓값: provider,family,channel,regions,model_ids,input_usd_per_1m,output_usd_per_1m,cache_read_usd_per_1m,cache_write_usd_per_1m,cache_write_1h_usd_per_1m,long_input_usd_per_1m,long_output_usd_per_1m,long_cache_read_usd_per_1m,long_cache_write_usd_per_1m,verification,observed_at,footnotes,source_ids
curl -s "https://$CF_DOMAIN/api/pricing/export?format=md&lang=ko" | grep -m1 'OpenAI 공식 가격'
# 기댓값: | 모델 | OpenAI 공식 가격 | AWS Bedrock - Global CRIS | AWS Bedrock - US CRIS | AWS Bedrock - In Region |
curl -s "https://$CF_DOMAIN/api/pricing/export?format=md&lang=ko" | grep -E '^- 공식 요금 페이지:|^3\. GPT의'
# 기댓값(v2.31.1): 머리말 링크 한 줄(각주 없음)과 고정 안내 3번째 항목
#   - 공식 요금 페이지: [Amazon Bedrock 요금](https://aws.amazon.com/bedrock/pricing/), [Anthropic 요금](https://platform.claude.com/docs/en/about-claude/pricing), [OpenAI 요금](https://developers.openai.com/api/docs/pricing)
#   3. GPT의 AWS Bedrock - US CRIS와 In Region 단가는 같다. AWS가 두 채널 모두 OpenAI 공식 가격에 10%를 더하고, Global CRIS는 OpenAI 공식 가격과 같다.
```

- 화면 확인: `/pricing` 표가 Anthropic Claude → OpenAI → Amazon Nova 순서이고, 열 머리글이 "AWS Bedrock - Global CRIS",
  "AWS Bedrock - US CRIS", "AWS Bedrock - In Region"이다. OpenAI 표 첫 열은 "OpenAI 공식 가격"이고 Amazon Nova 표 첫 열은 머리글과
  칸이 모두 비어 있다. 셀 둘째 줄에 캐시 단가(예 Opus 5.5 Global "캐시 읽기 $0.20, 쓰기 $5.00, 1시간 쓰기 $8.00"), GPT 셋째 줄에 긴
  컨텍스트 단가(예 GPT 6 Astra Global "긴 컨텍스트 $20.00 / $75.00, 캐시 읽기 $2.00, 쓰기 $25.00")가 보인다. GPT 5.6 Sol 프로모션
  배지의 각주를 누르면 참고 자료 "OpenAI API 요금 (Standard)"로 이동한다. 상단 안내 상자에 "OpenAI 요금" 링크가 있다.
  v2.31.1부터 참고 자료 목록에 공식 페이지(Amazon Bedrock 요금, OpenAI 모델 카드) 항목이 없고, 참고 사항에 "GPT의 AWS Bedrock - US
  CRIS와 In Region 단가는 같다…" 항목이 있다.
- 비용 화면(`/cost`)과 효율성 점수는 바뀌지 않는다(입력, 출력 단가만 쓴다). 배포 전후 같은 기간의 합계가 같으면 정상이다.
- `pending_review`가 0보다 크면 `troubleshooting.md`의 "검토 대기 단가 승인"을 따른다. 관리자 목록의 `change`에 필드별 변화율이 있다.
  2번 결과에 `skipped:<reason>`이 있으면 같은 문서의 "비용 단가 동기화 실패"로 원인을 찾는다(OpenAI 문서는 "OpenAI 문서 형식 변경" 행).
- **v2.30.0 이미지로 되돌리는 경우**: 새 열과 `openai-list:*` 행은 DB에 남는다. v2.30.0 `/api/pricing`과 PricingSync는
  `openai-list` 행을 활성 채널로 보지 않는다(관리자 검토 대기 목록 `/api/admin/pricing/pending`에는 그 행의 `pending_review`가 그대로
  보인다). 둘은 `AVAILABLE_MODELS`와 최근 CP 행만 활성 채널로 본다. 다시 v2.31.0으로 올리면 그사이 v2.30.0 동기화가 만든 행의 빈 확장
  열은 다음 동기화에서 `enriched`로 채워진다.
- v2.31.0으로 다시 올린 뒤에는 §5-5의 2번(PricingSync 1회 수동 실행)을 다시 실행한다. 그러지 않으면 다음 스케줄 런까지 OpenAI 공식 가격
  8칸이 "자동 확인 안 됨"으로 보인다. 되돌린 사이 v2.30.0 런이 한 번이라도 돌면 그 런이 마지막으로 끝난 런이 되는데, v2.30.0은
  `openai-list` 채널을 관측하지 않아 그 8칸의 관측 시각이 런 시작보다 이르기 때문이다. `troubleshooting.md`의 "OpenAI 문서 형식 변경"과
  달리 로그에 `skipped:parse_failed`가 없다.
- 배포 뒤 README 스크린샷 `docs/images/ui/pricing-{en,ko}.png`를 새 열 이름과 캐시 줄이 보이게 다시 캡처하고(운영, 다크 테마,
  1440x900), README 캡션의 캡처 날짜와 버전을 함께 고친다.

### 5-6. v2.32.0 배포 경로와 확인 (Claude Sonnet 5.5, GPT-6.1 Sol, 서울 In-Region Opus 5와 Sonnet 5)

**배포 경로**: 신규 env `BEDROCK_OPENAI_GPT_61_SOL_MODEL_ID=openai.gpt-6.1-sol`이 있다(AppServices `backendEnv`와 Scheduler
`buildTaskDef` 공용 environment). 이미지-only 경로(§2-1)는 쓰지 않는다 — 기존 task def를 복사하면 env가 빠지고 prober와
gptbench가 GPT-6.1 Sol 3채널을 조용히 건너뛴다. **digest 고정 CDK로 `BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**를
backend, frontend 이미지 모두로 배포한다(§3 경고 — `-c backendImage=<전체 URI>:$TAG@sha256:…`). IAM은 바뀌지 않는다(두 역할 모두
`arn:aws:bedrock:*::foundation-model/*`라 서울 in-region FM도 이미 허용된다). 서울 in-region 채널은 리전이 키에 있어 env가 없다.
DB 스키마 변경도 없다. backend 기동 seed가 새 7채널과 `openai-list:gpt-6.1-sol` 단가 행을 넣는다.

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 0. 두 스택의 task def에 새 env가 있는지 (backend 서비스 + 스케줄 태스크 6개)
BE_TD=$(aws ecs describe-services --cluster bedrock-monitor --services backend --region $REGION \
  --query 'services[0].taskDefinition' --output text)
for td in "$BE_TD" $(aws ecs list-task-definition-families --family-prefix BedrockMonitorScheduler --status ACTIVE \
  --region $REGION --query 'families[]' --output text); do
  echo "$td $(aws ecs describe-task-definition --task-definition "$td" --region $REGION \
    --query "taskDefinition.containerDefinitions[].environment[?name=='BEDROCK_OPENAI_GPT_61_SOL_MODEL_ID'].value[]" --output text)"
done
# 기댓값: 7줄(backend + 스케줄 태스크 6개) 모두 openai.gpt-6.1-sol. 빈 줄이 있으면 그 스택이 배포되지 않았다.

# 1. 카탈로그 — /status 62, /api/models 62
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq '{expected_model_count, channel_intervals}'
curl -s "https://$CF_DOMAIN/api/models" | jq 'length'
# 기댓값: expected_model_count 62, channel_intervals {"anthropic": 300} (bedrock:, openai: 키는 기본 주기라 항목이 없다), 62

# 2. 새 7채널 — 첫 사이클(5분) 뒤 /latest에 라벨이 맞게 있는지
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '[.[] | select(.model_id | test("sonnet-5-5|gpt-6\\.1-sol|^bedrock:")) | {model_id, model_name, status}]'
# 기댓값: 7행
#   global.anthropic.claude-sonnet-5-5               "Bedrock Claude Sonnet 5.5 (Global)"
#   anthropic:claude-sonnet-5-5                      "Anthropic Claude Sonnet 5.5 (US)"
#   bedrock:ap-northeast-2:anthropic.claude-opus-5   "Bedrock Claude Opus 5 (ap-northeast-2)"
#   bedrock:ap-northeast-2:anthropic.claude-sonnet-5 "Bedrock Claude Sonnet 5 (ap-northeast-2)"
#   openai:global:global.openai.gpt-6.1-sol          "OpenAI GPT 6.1 Sol (Global)"
#   openai:us:us.openai.gpt-6.1-sol                  "OpenAI GPT 6.1 Sol (US)"
#   openai:us-east-1:openai.gpt-6.1-sol              "OpenAI GPT 6.1 Sol (us-east-1)"
#   GPT-6.1 Sol us-east-1의 첫 사이클 401 "subscription is being set up"은 Marketplace 구독 개시 과도 상태다(수 분 뒤 200).
#   몇 시간 지나도 401이면 Marketplace 구독 페이지를 확인한다.
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq 'group_by(.model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end) | map({(.[0].model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end): length}) | add'
# 기댓값: {"anthropic": 10, "bedrock": 24, "openai": 28} (bedrock = Global 11 + US 11 + 서울 in-region 2)

# 3. GPT on AWS 벤치 21채널, 두 갈래(v2.32.1부터 네 갈래: cris + Mantle 리전마다 한 갈래)
aws logs tail /ecs/gptbench --since 30m --region $REGION | grep -E "cycle (start|done)|GPT bench lane|WallClockTimeout"
# 기댓값: "cycle start: 21 channels x 10 runs", "GPT bench lanes: cris=9 mantle=12",
#   v2.32.1부터는 "GPT bench lanes: cris=9 mantle-us-east-1=6 mantle-us-east-2=3 mantle-us-west-2=3"이다(Mantle 리전마다 한 갈래라 lane done 네 줄, ADR-031 후속).
#   갈래마다 "GPT bench lane done: <lane> channels=N elapsed=Ns" 한 줄, 끝에 "cycle done: rows=210 errors=0 skipped=none elapsed=…s"
curl -s "https://$CF_DOMAIN/api/gptbench/latest" | jq '{n: (.channels | length), first: .channels[0].family,
  sol61: [.channels[] | select(.family == "GPT 6.1 Sol") | {model_name, runs, success, cache_hit_rate, median_reasoning_tokens}]}'
# 기댓값: n 21, first "GPT 6.1 Sol", sol61 3장(Global, US, us-east-1) runs 10, success 10, median_reasoning_tokens 0은 정상
#   /latest는 시작 후 14분이 지난 사이클만 완료로 본다 — 배포 직후 18장이면 아직 옛 사이클이니 15분 뒤 다시 확인한다.
#   skipped=에 GPT 6.1 Sol이 찍히면 그 갈래의 데드라인 컷이다(v2.32.0은 갈래마다 목록 끝, v2.32.1부터는 cris와 mantle-us-east-1의 끝이고
#   mantle-us-east-2는 GPT 5.6 Terra (us-east-2), mantle-us-west-2는 GPT 6 Astra (us-west-2)부터 잘린다). "did not finish within 885s"는 정지한 갈래다.

# 4. PricingSync 수동 1회 — §5-5의 2번과 같은 명령(SCHED, FAM, NETCFG, run-task)
aws logs tail /ecs/pricingsync --since 15m --region $REGION | grep -E 'pricing_sync_runner:|long-context price below'
# 기댓값: "pricing_sync_runner: 71 active channels"(62 + OpenAI 공식 가격 9), 런 요약 "status=completed changes=0 pending=0
#   results={'unchanged': 71} errors=0". GPT-6.1 Sol offer의 긴 컨텍스트 이상값 WARNING
#   "pricing sync: offers openai.gpt-6.1-sol <channel>: long-context price below the short-context price, long prices dropped"는
#   정상이다(run errors 아님, 채널은 unchanged).

# 5. /api/pricing — families 21, models 62, references 23, 서울 In Region 셀, GPT-6.1 Sol 긴 컨텍스트 없음
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{last_sync: .last_sync.status, pending_review,
  families: (.families | length), models: (.models | length), references: (.references | length),
  seoul: [.families[] | select(.provider == "anthropic") | select(.tiers.in_region | length > 0) | {family, in_region: [.tiers.in_region[] | {regions, input, output}]}],
  sol61: (.families[] | select(.family_key == "gpt-6.1-sol") | {global_long: .tiers.global.long, us_long: .tiers.us.long,
    in_region_long: [.tiers.in_region[].long], openai_list: (.tiers.openai_list | {input, output, long})})}'
# 기댓값: last_sync "completed", pending_review 0, families 21, models 62, references 23(오퍼 20, Price List 1, Anthropic 1, OpenAI 1),
#   seoul [{"family": "Claude Opus 5", in_region [{"regions": ["ap-northeast-2"], "input": 5.5, "output": 27.5}]},
#          {"family": "Claude Sonnet 5", in_region [{"regions": ["ap-northeast-2"], "input": 2.2, "output": 11}]}],
#   sol61 global_long null, us_long null, in_region_long [null], openai_list {"input": 2, "output": 10, "long": {"input": 4, "output": 15, …}}

# 6. FeaturesVerify 수동 1회 — §5-1과 같은 run-task, 약 11분 뒤
curl -s "https://$CF_DOMAIN/api/features/latest" | jq '{cv: .run.catalog_version, n: (.results | length),
  sonnet55: ([.results[] | select(.model_key == "sonnet-5-5")] | length),
  sonnet55_mantle: ([.results[] | select(.model_key == "sonnet-5-5" and .surface == "mantle") | .status] | unique),
  catalog_changes: ([.changes[] | select(.kind == "catalog")] | length)}'
# 기댓값: cv "2026-09-30", n 1170(totals 6상태 합도 1170 = 프로브 946 + 사전판정 224), sonnet55 195,
#   sonnet55_mantle ["not_applicable"], catalog_changes 195(직전 런에 없던 sonnet-5-5 셀 — 정상, 한 번만)
```

- 화면 확인: 대시보드 카드 62장(Claude Sonnet 5.5 행이 Sonnet 5 바로 앞, 서울 In-Region 카드가 각 패밀리의 US 카드 뒤), `/models`의
  서울 카드 배지 "In-Region"과 엔드포인트 `bedrock-runtime.ap-northeast-2.amazonaws.com`, `/reliability`와 `/cost`의
  `Bedrock ap-northeast-2` 채널, `/gpt-on-aws`의 "GPT 6.x 세대" 첫 열 GPT 6.1 Sol, `/claude-features` 모델 칩 Sonnet 5.5,
  `/prompts` 대상 "Bedrock Claude Sonnet 5.5 (Global)", `/pricing` Claude 표 In Region 열의 Opus 5와 Sonnet 5(ap-northeast-2).
- CP 호출은 시간당 108회에서 120회(10채널 × 12회)로 는다. 월간 사용량 상한이 다시 걸리면 `ANTHROPIC_CP_PROBE_INTERVAL_S=600`이
  레버다(AutoProber task와 backend 서비스 둘 다, §5-2).
- AutoProber 사이클 소요(`/ecs/autoprober`)가 300초에 가까워지면(62채널, worker 3, reasoning 사이클) `CycleAlreadyRunning` 위험이 있으니
  보고한다. GPT 벤치 `skipped=` 빈도는 24시간 뒤 한 번 더 본다.
- 오등록 확인(선택): `SELECT DISTINCT model_id, model_name FROM probe_results WHERE model_id LIKE 'anthropic:claude-sonnet-5%'` — 두 id가 각자
  자기 라벨이면 정상이다(가드가 막았다면 오등록 행이 없다).

### 5-7. v2.32.1 배포 경로와 확인 (/analysis OOM 핫픽스, 벤치 호스트별 갈래)

**배포 경로**: env, IAM, 스키마 변경이 없다. 그래도 GptBench 이미지를 함께 바꿔야 하므로 §5-6과 같이 **digest 고정 CDK로
`BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**를 배포한다(diff는 이미지와 태그별 ECR pull 권한만 나와야 한다).
운영 화면 점검에서는 `/analysis`를 메모리 지표를 보면서 연다. v2.32.0 배포 확인 중 이 페이지 로드가 backend를 OOM으로 종료시켰다.

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 1. 창 상한 — 상한 초과는 422, 화면이 보내는 값은 200
for q in "analysis/stop-reasons?window=30d" "analysis/stop-reasons?window=31d" "analysis/output-length?window=3650d" \
         "reliability/multi-channel?window=7d" "reliability/multi-channel?window=8d" "efficiency/score?window=30d" \
         "cost/trend?window=30d" "cost/trend?window=31d" "cost/summary?window=31d" "analysis/stop-reasons?window=0d" "results/stats?run_id=0"; do
  echo "$q $(curl -s -o /dev/null -w '%{http_code}' "https://$CF_DOMAIN/api/$q")"; done
# 기댓값: 30d 200, 31d 422, 3650d 422, 7d 200, 8d 422, efficiency 30d 422, cost 30d 200, 31d 422, cost summary 31d 422, 0d 422, run_id=0 422

# 2. /analysis 메모리 — 7일과 30일 창을 연 뒤 1분 최댓값이 크게 오르지 않고 태스크가 그대로인지
curl -s -o /dev/null -w '%{http_code} %{time_total}s\n' "https://$CF_DOMAIN/api/analysis/stop-reasons?window=7d"
curl -s -o /dev/null -w '%{http_code} %{time_total}s\n' "https://$CF_DOMAIN/api/analysis/output-length?window=30d"
aws cloudwatch get-metric-statistics --namespace AWS/ECS --metric-name MemoryUtilization --region $REGION \
  --dimensions Name=ClusterName,Value=bedrock-monitor Name=ServiceName,Value=backend --period 60 --statistics Maximum \
  --start-time $(date -u -d '-10 min' +%FT%TZ) --end-time $(date -u +%FT%TZ) --query 'sort_by(Datapoints,&Timestamp)[].Maximum'
aws ecs describe-services --cluster bedrock-monitor --services backend --region $REGION \
  --query 'services[0].events[:3].[createdAt,message]' --output text
# 기댓값: 두 요청 200, 메모리 최댓값이 평소(약 15~20%)에서 크게 벗어나지 않는다, 새 "has started 1 tasks" 이벤트가 없다

# 3. GPT 벤치 호스트별 갈래 — 배포 뒤 첫 GptBench 사이클
aws logs tail /ecs/gptbench --since 30m --region $REGION | grep -E "cycle (start|done)|GPT bench lane"
# 기댓값: "GPT bench lanes: cris=9 mantle-us-east-1=6 mantle-us-east-2=3 mantle-us-west-2=3", "lane done" 네 줄,
#   느린 호스트가 있어도 그 갈래만 780초 근처이고 나머지 갈래는 일찍 끝난다. "cycle done: rows=210 errors=0 skipped=none"이 목표다
#   (한 호스트가 업스트림에서 느리면 그 갈래의 끝 채널만 잘린다 — 2026-09-30 GPT 5.4 (us-east-2) 저하).
```

### 5-8. v2.32.2 배포 경로와 확인 (Insights 트랜잭션과 스트리밍 요약, 기동 마이그레이션)

**배포 경로**: env, IAM, 스키마 변경이 없다(`INSIGHTS_CALL_WALL_CLOCK_S`, `INSIGHTS_TASK_BUDGET_S`는 코드 기본값 180, 240). Insights 태스크 이미지가
바뀌어야 하므로 §5-7과 같이 digest 고정 CDK로 `BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`를 배포한다.

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 1. backend 기동 — 마이그레이션 블록이 Insights 런과 겹쳐도 실패하지 않는다
aws logs tail /ecs/backend --since 15m --region $REGION | grep -E "Migration block failed|Startup columns added|Application startup complete"
# 기댓값: "Migration block failed" 없음, "Startup columns added" 없음(열이 다 있다), "Application startup complete"

# 2. Insights — 언어별 소요와 토큰, 태스크 소요, 영어 요약
aws logs tail /ecs/insights --since 30m --region $REGION | grep -E "insights summary|EN insight generation failed|insights_runner 실패|task budget|deadline|insight id=|Traceback"
curl -s "https://$CF_DOMAIN/api/insights?limit=12" | jq '[.[] | {id, created_at, en: (.summary_md_en != null)}]'
# 기댓값: 언어별 "insights summary ko|en: …s, output_tokens=…, stop_reason=…" 줄과 "insight id=… 저장", "EN insight generation failed" 없음 또는 드묾,
#   배포 뒤 insight의 en이 모두 true에 가깝다(이전 24시간은 279건 중 109건 false)
FAM=$(aws ecs list-task-definition-families --family-prefix BedrockMonitorSchedulerInsightsTaskDef --status ACTIVE --region $REGION --query 'families[0]' --output text)
aws ecs list-tasks --cluster bedrock-monitor --family "$FAM" --desired-status STOPPED --region $REGION --query 'taskArns[:5]' --output text \
  | xargs -r aws ecs describe-tasks --cluster bedrock-monitor --region $REGION --query 'tasks[].[startedAt,stoppedAt,containers[?name==`insightstaskdef`].exitCode|[0]]' --output text --tasks
# 기댓값: 태스크 소요 240초 + 기동 안(이전 2분 15초~6분 44초), 다음 스케줄과 겹치지 않는다, exit 0
```

### 5-9. v2.33.0 배포 경로와 확인 (Claude Haiku 5.5, Claude Sonnet 5.5 US, Sonnet 5.5 캐시 읽기 인하)

**배포 경로**: 신규 env, IAM, DB 스키마 변경이 없다(새 4채널은 Bedrock 프로파일과 CP 등록이라 env가 없고, 두 역할 모두
`arn:aws:bedrock:*::foundation-model/*`라 Haiku 5.5 FM도 이미 허용된다). CDK 변경은 주석과 `FeaturesVerifySchedule` description(7 models)뿐이지만,
backend 서비스와 스케줄 태스크 6개가 함께 새 이미지로 가도록 **digest 고정 CDK로 `BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**를
배포한다(§3 경고). backend 기동 seed가 새 4채널(Haiku 5.5 Global, US, CP와 Sonnet 5.5 US) 단가 행을 넣는다. 배포 후 PricingSync를 **수동으로 1회** 돌린다
(Sonnet 5.5 Global 캐시 읽기 인하는 동기화가 반영한다 — 기존 seed 행은 다시 쓰지 않는다). 자세히는 ADR-032.

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 1. 카탈로그 — /status 66, /api/models 66
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq '{expected_model_count, channel_intervals}'
curl -s "https://$CF_DOMAIN/api/models" | jq 'length'
# 기댓값: expected_model_count 66, channel_intervals {"anthropic": 300}, 66

# 2. 새 4채널 — 첫 사이클(5분) 뒤 /latest에 라벨이 맞게 있는지
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '[.[] | select(.model_id | test("haiku-5-5|us\\.anthropic\\.claude-sonnet-5-5")) | {model_id, model_name, status}]'
# 기댓값: 4행, status "success"
#   global.anthropic.claude-haiku-5-5   "Bedrock Claude Haiku 5.5 (Global)"
#   us.anthropic.claude-haiku-5-5       "Bedrock Claude Haiku 5.5 (US)"
#   anthropic:claude-haiku-5-5          "Anthropic Claude Haiku 5.5 (US)"   (CP /v1/models 첫 항목, Haiku 4.5로 오등록되면 안 된다)
#   us.anthropic.claude-sonnet-5-5      "Bedrock Claude Sonnet 5.5 (US)"
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq 'group_by(.model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end) | map({(.[0].model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end): length}) | add'
# 기댓값: {"anthropic": 11, "bedrock": 27, "openai": 28} (bedrock = Global 12 + US 13 + 서울 in-region 2)

# 3. PricingSync 수동 1회 — §5-5의 2번과 같은 명령(SCHED, FAM, NETCFG, run-task)
aws logs tail /ecs/pricingsync --since 15m --region $REGION | grep -E 'pricing_sync_runner:|long-context price below'
# 기댓값: "pricing_sync_runner: 75 active channels"(66 + OpenAI 공식 가격 9), 런 요약 pending=0, errors=0.
#   Sonnet 5.5 Global 캐시 읽기 0.2 → 0.1은 정확히 50%라 자동 적용된다(changed 1 — 0.5 경계 포함, 관리자 승인 없음).
#   나머지 출처가 그대로면 results는 {'unchanged': 74, 'changed': 1}이다. GPT-6.1 Sol 긴 컨텍스트 WARNING은 v2.32.0과 같이 정상이다.

# 4. /api/pricing — families 22, models 66, references 24, Haiku 5.5 긴 컨텍스트, Sonnet 5.5 US와 캐시 읽기, CP 문서 불일치 메모
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{last_sync: .last_sync.status, pending_review,
  families: (.families | length), models: (.models | length), references: (.references | length),
  haiku55: (.families[] | select(.family_key == "claude-haiku-5-5") | {cp: (.tiers.cp | {input, output, long}),
    global: (.tiers.global | {input, output, cache_read, long}), us: (.tiers.us | {input, output, long})}),
  sonnet55: (.families[] | select(.family_key == "claude-sonnet-5-5") | {cp_cache_read: .tiers.cp.cache_read,
    global_cache_read: .tiers.global.cache_read, us: (.tiers.us | {input, output, cache_read}), notes: [.notes[] | .kind]})}'
# 기댓값: last_sync "completed", pending_review 0, families 22, models 66, references 24(오퍼 21, Price List 1, Anthropic 1, OpenAI 1),
#   haiku55 cp {0.1, 0.5, long {0.5, 2.5, …}}, global {0.1, 0.5, cache_read 0.01, long {0.5, 2.5, …}}, us {0.11, 0.55, long {0.55, 2.75, …}},
#   sonnet55 cp_cache_read 0.2(Anthropic 문서 표 값), global_cache_read 0.1(수동 PricingSync 뒤, 전에는 0.2), us {2.2, 11, cache_read 0.11},
#   notes ["doc_conflict"] — Anthropic 문서 표가 0.1로 바뀌어 동기화가 CP에서 0.1을 관측하면 메모가 빠진다(그때는 [])

# 5. FeaturesVerify — 다음 스케줄 런(17:30 UTC) 또는 §5-1과 같은 run-task 수동 1회 뒤
curl -s "https://$CF_DOMAIN/api/features/latest" | jq '{cv: .run.catalog_version, n: (.results | length),
  haiku55: ([.results[] | select(.model_key == "haiku-5-5")] | length),
  haiku55_mantle: ([.results[] | select(.model_key == "haiku-5-5" and .surface == "mantle") | .status] | unique),
  catalog_changes: ([.changes[] | select(.kind == "catalog")] | length)}'
# 기댓값: cv "2026-10-07", n 1365(totals 6상태 합도 1365 = 프로브 1079 + 사전판정 286), haiku55 195,
#   haiku55_mantle ["not_applicable"], catalog_changes 195(직전 런에 없던 haiku-5-5 셀 — 정상, 한 번만)
```

- 화면 확인: 대시보드 카드 66장(Claude Haiku 5.5 행이 Haiku 4.5 바로 앞, Sonnet 5.5 행에 US 카드), `/pricing` Claude 표의 Haiku 5.5 행
  (셋째 줄 긴 컨텍스트, 단위 안내 "GPT와 Claude Haiku 5.5 셋째 줄: 긴 컨텍스트"와 고정 안내 5번), Sonnet 5.5 행의 AWS Bedrock - US CRIS 셀,
  수동 PricingSync 뒤 Sonnet 5.5 Global CRIS 셀의 "캐시 읽기 $0.10", Sonnet 5.5 Claude Platform on AWS 셀의 "문서 불일치" 배지(주황,
  "문서 본문과 발표: 캐시 읽기 $0.10", Anthropic 참고 자료 각주), `/claude-features` 모델 칩 Haiku 5.5(Sonnet 5 뒤),
  `/prompts` 대상 "Bedrock Claude Haiku 5.5 (Global)", "Bedrock Claude Haiku 5.5 (US)", "Bedrock Claude Sonnet 5.5 (US)", 추이 차트의
  Haiku 5.5 3색(Global 실선, US 파선, CP 점선)과 Sonnet 5.5 US 올리브.
- CP 호출은 시간당 120회에서 132회(11채널 × 12회)로 는다. 월간 사용량 상한이 다시 걸리면 `ANTHROPIC_CP_PROBE_INTERVAL_S=600`이
  레버다(AutoProber task와 backend 서비스 둘 다, §5-2).
- AutoProber 사이클 소요(`/ecs/autoprober`)가 300초에 가까워지면(66채널) `CycleAlreadyRunning` 위험이 있으니 보고한다.
- 오등록 확인(선택): `SELECT DISTINCT model_id, model_name FROM probe_results WHERE model_id LIKE 'anthropic:claude-haiku%'` — 두 id가 각자
  자기 라벨이면 정상이다.

### 5-10. v2.38.0 배포 경로와 확인 (GPT-6.1 Terra, OpenAI Mantle 인리전 us-east-1 일원화)

**배포 경로**: 새 env `BEDROCK_OPENAI_GPT_61_TERRA_MODEL_ID`가 있어 이미지-only 경로(§6)는 쓰지 않는다. backend 서비스와 스케줄 태스크 6개에
env가 들어가도록 **digest 고정 CDK로 `BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**를 배포한다(§3 경고, jest가 두 스택의 env를 고정).
IAM, DB 스키마 변경은 없다. backend 기동 seed가 GPT-6.1 Terra 3채널과 `openai-list:gpt-6.1-terra` 단가 행을 넣는다. 사용자 결정(2026-10-27)으로
Mantle us-east-2, us-west-2 채널 8개는 더 이상 등록되지 않고, GPT 6 Astra 인리전은 us-east-1로 옮긴다. 빠진 채널의 저장 행과 `price_history` 행은
그대로 둔다. 자세히는 ADR-033.

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 1. 카탈로그 — /status 61, /api/models 61
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq '{expected_model_count, channel_intervals}'
curl -s "https://$CF_DOMAIN/api/models" | jq 'length'
# 기댓값: expected_model_count 61, channel_intervals {"anthropic": 300}, 61

# 2. OpenAI 23채널 — 첫 사이클(5분) 뒤. Mantle 인리전은 us-east-1만, GPT-6.1 Terra 3채널 success
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '[.[] | select(.model_id | startswith("openai:")) | .model_id | split(":")[1]] | group_by(.) | map({(.[0]): length}) | add'
# 기댓값: {"global": 8, "us": 5, "us-east-1": 10} — us-east-2, us-west-2 키가 없어야 한다(빠진 채널 행은 15분 안에 /latest에서 사라진다)
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '[.[] | select(.model_id | test("gpt-6.1-terra|gpt-6-astra")) | {model_id, model_name, status}]'
# 기댓값: 6행, status "success"
#   openai:global:global.openai.gpt-6.1-terra   "OpenAI GPT 6.1 Terra (Global)"
#   openai:us:us.openai.gpt-6.1-terra           "OpenAI GPT 6.1 Terra (US)"
#   openai:us-east-1:openai.gpt-6.1-terra       "OpenAI GPT 6.1 Terra (us-east-1)"
#   openai:us-east-1:openai.gpt-6-astra         "OpenAI GPT 6 Astra (us-east-1)"   (v2.37.x까지는 us-west-2)
#   (Global, US Astra 2행 포함). Mantle us-east-1 첫 호출이 401 "subscription is being set up"이면 Marketplace 구독 개시 과도 상태다 —
#   2026-10-27 스파이크에서 약 2분 뒤 200이 됐다(스파이크 계정에서 이미 개시됐으므로 운영 첫 사이클은 바로 200일 가능성이 높다).
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq 'group_by(.model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end) | map({(.[0].model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end): length}) | add'
# 기댓값: {"anthropic": 11, "bedrock": 27, "openai": 23}

# 3. GPT on AWS 벤치 — 배포 뒤 첫 15분 사이클
aws logs tail /ecs/gptbench --since 20m --region $REGION | grep -E 'GPT bench (lanes|lane done|cycle)'
# 기댓값: "cycle start: 19 channels x 10 runs", "GPT bench lanes: cris=11 mantle-us-east-1=8", "lane done" 두 줄,
#   "cycle done: rows=190 errors=0 skipped=none"(GPT_BENCH_RUNS 10).
#   직전 24시간(2026-10-26~27) 실측은 cris 9채널 p90 244초, mantle-us-east-1 6채널 p90 138초 — 두 갈래가 2채널씩 늘어도 780초 안이다.

# 4. PricingSync 수동 1회 — §5-5의 2번과 같은 명령(SCHED, FAM, NETCFG, run-task)
aws logs tail /ecs/pricingsync --since 15m --region $REGION | grep -E 'pricing_sync_runner:|long-context price below'
# 기댓값: "pricing_sync_runner: 71 active channels"(61 + OpenAI 공식 가격 10), 런 요약 pending=0, errors=0.
#   GPT-6.1 Terra 오퍼는 긴 컨텍스트가 정상값이라 WARNING이 없다(GPT-6.1 Sol WARNING은 v2.32.0과 같이 정상).

# 5. /api/pricing — families 23, models 61, references 25, GPT 6.1 Terra 셀, OpenAI In Region은 us-east-1만
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{last_sync: .last_sync.status, pending_review,
  families: (.families | length), models: (.models | length), references: (.references | length),
  terra61: (.families[] | select(.family_key == "gpt-6.1-terra") | {list: (.tiers.openai_list | {input, output}),
    global: (.tiers.global | {input, output, long}), us: (.tiers.us | {input, output}), in_region: [.tiers.in_region[] | {regions, input, output}]}),
  openai_regions: ([.families[] | select(.provider == "openai") | .tiers.in_region[].regions[]] | unique)}'
# 기댓값: families 23, models 61, references 25(오퍼 22, Price List 1, Anthropic 1, OpenAI 1),
#   terra61 list {1, 5}, global {1, 5, long {2, 7.5, 0.1, 2.5}}, us {1.1, 5.5}, in_region [{["us-east-1"], 1.1, 5.5}],
#   openai_regions ["us-east-1"]
```

- 화면 확인: 대시보드 카드 61장(GPT 6.1 Terra 행이 6.1 Sol 바로 뒤, OpenAI 인리전 카드는 모두 `(us-east-1)`), `/gpt-on-aws` GPT 6.x 세대 다섯 열
  (6.1 Sol, 6.1 Terra, Astra, Sol, Luna — 1799px까지 3 + 2 두 줄, 1800px부터 한 줄), 벤치 범례 19개(배포 뒤 7일 동안은 지난 us-east-2, us-west-2 선도
  보인다), `/pricing` OpenAI 표의 GPT 6.1 Terra 행(셋째 줄 긴 컨텍스트), 추이 차트의 GPT 6.1 Terra 보라 3색과 GPT 6 Astra (us-east-1) 세룰리안.
- 빠진 채널의 지난 측정은 신뢰성(7일), 비용(30일), 벤치 추세(7일)에 기간이 지날 때까지 남는다. 바로 숨기려면 코드 수정 없이
  `HIDDEN_MODEL_PATTERNS="(1P),(us-east-2),(us-west-2)"`를 backend와 스케줄 태스크에 주입한다(v2.38.0에서는 적용하지 않음).
- 롤백 지점은 v2.37.1(`v705c6ea`)이다. 되돌리면 us-east-2, us-west-2 채널과 Astra us-west-2가 다시 등록되고 6.1 Terra 3채널은 조용히 빠진다.

### 5-11. v2.39.0 배포 경로와 확인 (Claude Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5와 GPT 5.4 모니터링 제외)

**배포 경로**: CDK env `BEDROCK_OPENAI_GPT_54_MODEL_ID`(휴면 1P의 `OPENAI_1P_GPT_54_MODEL_ID` 포함)를 뺀 릴리스다. 작업 정의에서 env를 지우도록
**digest 고정 CDK로 `BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**를 배포한다(§3 경고, jest가 두 스택에 env가 없음을 고정).
이미지만 바꿔도 남은 env는 prober가 읽지 않아 해롭지 않지만, 작업 정의를 코드와 맞추려고 CDK로 배포한다. IAM, DB 스키마 변경은 없다.
사용자 결정(2026-10-27, ADR-034)으로 Claude Opus 4.7(Global, US, CP), Opus 4.6(Global, US), Sonnet 4.6(Global, US, CP), Haiku 4.5(Global, US, CP)와
GPT 5.4(Mantle us-east-1) 12채널이 더 이상 등록되지 않는다(활성 61 → 49). 저장 행(probe_results, gpt_bench_results, parity_results, price_history)은
지우지 않고, backend `visibility.py` 기본 숨김 패턴과 프런트 `EXCLUDED_FAMILIES`가 모든 화면에서 가린다. 그래서 신뢰성(7일), 비용(30일),
벤치 추세(7일), 패리티 매트릭스에서도 배포 직후 바로 사라진다(v2.38.0의 리전 제외와 다르다).

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 1. 카탈로그 — /status 49, /api/models 49
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq '{expected_model_count, channel_intervals}'
curl -s "https://$CF_DOMAIN/api/models" | jq 'length'
# 기댓값: expected_model_count 49, channel_intervals {"anthropic": 300}, 49

# 2. 첫 새 AutoProber 회차(새 리비전) 뒤 — 제공자별 행 수와 빠진 다섯 패밀리
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq 'group_by(.model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end) | map({(.[0].model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end): length}) | add'
# 기댓값: {"anthropic": 8, "bedrock": 19, "openai": 22}
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '[.[] | select(.model_name | test("Opus 4\\.[67]|Sonnet 4\\.6|Haiku 4\\.5|GPT 5\\.4")) | .model_name]'
# 기댓값: [] — 숨김 패턴이라 옛 리비전 회차의 행도 처음부터 보이지 않는다.
#   v2.38.0 배포 때처럼 Scheduler 갱신 직전에 이전 리비전으로 시작한 회차가 있으면(옛 코드, 61채널) 그 회차 행은 /latest의 15분 창에 남지만,
#   다섯 패밀리 행은 숨김 패턴이 가리므로 위 두 기댓값은 그 회차가 끝나도 같다.

# 3. GPT on AWS 벤치 — 배포 뒤 첫 15분 사이클
aws logs tail /ecs/gptbench --since 20m --region $REGION | grep -E 'GPT bench (lanes|lane done|cycle)'
# 기댓값: "cycle start: 18 channels x 10 runs", "GPT bench lanes: cris=11 mantle-us-east-1=7", "lane done" 두 줄,
#   "cycle done: rows=180 errors=0 skipped=none"(GPT_BENCH_RUNS 10). v2.38.0 첫 사이클은 cris 278초, mantle-us-east-1(8채널) 165초였다.
curl -s "https://$CF_DOMAIN/api/gptbench/latest" | jq '{n: (.channels | length), gpt54: [.channels[] | select(.family == "GPT 5.4")] | length}'
# 기댓값: n 18, gpt54 0 — 새 사이클이 완료로 보이기 전(시작 뒤 14분)의 옛 사이클에서도 GPT 5.4 카드는 숨는다.

# 4. PricingSync 수동 1회 — §5-5의 2번과 같은 명령(SCHED, FAM, NETCFG, run-task)
aws logs tail /ecs/pricingsync --since 15m --region $REGION | grep -E 'pricing_sync_runner:'
# 기댓값: "pricing_sync_runner: 58 active channels"(49 + OpenAI 공식 가격 9), "ensure_seed inserted 0 rows", 런 요약 pending=0, errors=0.

# 5. /api/pricing — families 18, models 49, references 20
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{last_sync: .last_sync.status, pending_review,
  families: (.families | length), models: (.models | length), references: (.references | length),
  kinds: ([.references[].kind] | group_by(.) | map({(.[0]): length}) | add),
  retired: [.families[] | select(.family | test("Opus 4\\.[67]|Sonnet 4\\.6|Haiku 4\\.5|GPT 5\\.4")) | .family]}'
# 기댓값: families 18, models 49, references 20, kinds {"agreement_offer": 17, "anthropic_doc": 1, "openai_doc": 1, "price_list": 1}, retired []
```

- 화면 확인: 어느 메뉴에도 Claude Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5, GPT 5.4가 없어야 한다 — 대시보드 카드 49장과 추세 선택,
  `/reliability`, `/cost`, `/efficiency`, `/analysis`, `/models`, `/parity`, `/pricing`(OpenAI 표 고정 안내는 "GPT 5.5는 272K"), `/prompts` OptimizePrompt
  대상 목록(Bedrock 17개), 수동 프로브 모델 목록, `/gpt-on-aws`(GPT 5.x 세대 두 열 — 5.6 Terra, 5.5, 범례 18개, 7일 추세에도 GPT 5.4 선 없음).
- AI 인사이트와 챗봇도 숨김 패턴을 쓴다(`insights_runner`, `agent/tools.py`). 배포 전에 만든 인사이트 본문에는 다섯 패밀리 이름이 남을 수 있다.
- 시간당 CP 호출은 132회에서 96회(8채널 × 12)가 된다.
- 롤백 지점은 v2.38.0(`v2d64a44`, digest는 `docs/reviews/2026-10-27-v238-deployment.md`)이다. 절차는 [rollback.md](rollback.md)의
  "v2.39.0에서 v2.38.0으로 되돌릴 때"를 따른다.

### 5-12. v2.40.0 배포 경로와 확인 (비용 단가 런 대비 변경, 모델 탐색 일일 검증 런)

**배포 경로**: CDK 변경이 있다. Scheduler 스택에 `ExplorerVerifyTaskDef`(`python -m explorer_runner --once`, autoprober task role, 기본 env와 secret,
로그 그룹 `/ecs/explorer` 14일)와 `ExplorerVerifySchedule`(`cron(0 18 * * ? *)` Etc/UTC = 03:00 KST)이 생기고, Scheduler 역할 RunTask family `:*` 목록에
새 family가 들어간다(ADR-011). 이 태스크는 처음이라 §2-1 이미지-only 경로로는 만들 수 없다 — **digest 고정 CDK로 `BedrockMonitor-AppServices` +
`BedrockMonitor-Scheduler`**를 배포한다. 새 env, 새 IAM 정책은 없고, 새 테이블 `explorer_runs`, `explorer_results`는 `create_all`이 만든다(러너도
`create_tables()`를 먼저 부른다). `/api/pricing`은 `changes`를 더 보낸다. 내보내기 내용은 그대로다(ADR-035).

배포 전 로컬 스모크 — `-I`가 사용자 site-packages를 끄므로 venv에서 돌린다(SSM 키는 화면에 찍지 않는다):

```bash
python3.12 -m venv /tmp/explorer-venv && /tmp/explorer-venv/bin/pip install -q -r backend/requirements.txt
export ANTHROPIC_API_KEY=$(aws ssm get-parameter --name /bedrock-monitor/anthropic-api-key --with-decryption --query Parameter.Value --output text --region ap-northeast-2)
export ANTHROPIC_WORKSPACE_ID=$(aws ssm get-parameter --name /bedrock-monitor/anthropic-workspace-id --with-decryption --query Parameter.Value --output text --region ap-northeast-2)
export OPENAI_API_KEY=$(aws ssm get-parameter --name /bedrock-monitor/openai-api-key --with-decryption --query Parameter.Value --output text --region ap-northeast-2)
# OpenAI 22채널 등록용 env — cdk/lib/stacks/scheduler-stack.ts buildTaskDef environment와 같은 값
export OPENAI_US_EAST_1_BASE_URL=https://bedrock-mantle.us-east-1.api.aws/openai/v1
export OPENAI_GLOBAL_BASE_URL=https://bedrock-runtime.ap-northeast-2.amazonaws.com/openai/v1
export OPENAI_US_BASE_URL=https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1
export BEDROCK_OPENAI_GPT_55_MODEL_ID=openai.gpt-5.5 BEDROCK_OPENAI_GPT_56_SOL_MODEL_ID=openai.gpt-5.6-sol \
  BEDROCK_OPENAI_GPT_56_TERRA_MODEL_ID=openai.gpt-5.6-terra BEDROCK_OPENAI_GPT_56_LUNA_MODEL_ID=openai.gpt-5.6-luna \
  BEDROCK_OPENAI_GPT_6_ASTRA_MODEL_ID=openai.gpt-6-astra BEDROCK_OPENAI_GPT_6_SOL_MODEL_ID=openai.gpt-6-sol \
  BEDROCK_OPENAI_GPT_6_LUNA_MODEL_ID=openai.gpt-6-luna BEDROCK_OPENAI_GPT_61_SOL_MODEL_ID=openai.gpt-6.1-sol \
  BEDROCK_OPENAI_GPT_61_TERRA_MODEL_ID=openai.gpt-6.1-terra
cd backend && /tmp/explorer-venv/bin/python -m explorer_runner --smoke
# 기댓값: 85줄(Bedrock Claude 18 × 3 + Nova 1 + CP 8 + OpenAI 22), 전부 passed, exit 0. failed가 있으면 예제 결함인지(같은 API 전체가 실패)
#   서비스 쪽인지(한 모델만, 재시도 뒤에도) 먼저 가리고 보고한다.
```

배포 뒤 확인:

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 1. 스케줄 — cron + Etc/UTC, ExplorerVerify task def
N=$(aws scheduler list-schedules --region $REGION --query 'Schedules[].Name' --output text | tr '\t' '\n' | grep ExplorerVerify)
aws scheduler get-schedule --name "$N" --region $REGION \
  --query '{e: ScheduleExpression, tz: ScheduleExpressionTimezone, td: Target.EcsParameters.TaskDefinitionArn}'
# 기댓값: {"e": "cron(0 18 * * ? *)", "tz": "Etc/UTC", "td": "…:task-definition/BedrockMonitorSchedulerExplorerVerifyTaskDef…:N"}
#   task def image는 이번 릴리스 digest여야 한다(§3 확인과 같은 방법).

# 2. ExplorerVerify 수동 1회 — 네트워크 설정은 스케줄 타깃에서 복사
FAM=$(aws ecs list-task-definition-families --family-prefix BedrockMonitorSchedulerExplorerVerifyTaskDef --status ACTIVE \
  --region $REGION --query 'families[0]' --output text)
NETCFG=$(aws scheduler get-schedule --name "$N" --region $REGION \
  --query 'Target.EcsParameters.NetworkConfiguration.awsvpcConfiguration' --output json \
  | jq -c '{awsvpcConfiguration: {subnets: .Subnets, securityGroups: .SecurityGroups, assignPublicIp: .AssignPublicIp}}')
aws ecs run-task --cluster bedrock-monitor --task-definition "$FAM" --launch-type FARGATE --region $REGION \
  --network-configuration "$NETCFG" --query 'tasks[0].taskArn' --output text
# 약 2~3분 뒤
aws logs tail /ecs/explorer --since 10m --region $REGION | grep -E 'Explorer run|explorer_runner'
curl -s "https://$CF_DOMAIN/api/explorer/latest" | jq '{run: .run, running, prev: .previous_run_id,
  models: (.models | length), examples: ([.models[].examples[]] | length),
  failed: [.models | to_entries[] | .key as $m | .value.examples[] | select(.result.status == "failed") | {m: $m, api: .api_id, e: (.result.error_message | split("\n")[0])}]}'
# 기댓값: run.totals 합 85, models 49, examples 85, prev null(첫 런), failed []

# 3. PricingSync 수동 2회 — §5-5의 2번과 같은 명령(SCHED, FAM, NETCFG, run-task). 첫 런이 끝난 뒤(약 1분) 두 번째를 시작한다
#    (pg_try_advisory_lock — 겹치면 두 번째는 exit 1).
curl -s "https://$CF_DOMAIN/api/pricing" | jq '.changes | {available, run_id, previous_run_id, n: (.items | length)}'
# 기댓값: 첫 런 뒤 {"available": false, "run_id": <첫 런>}, 두 번째 런 뒤 {"available": true, …, "n": 0}("변경 없음")
#   — 60초 프로세스 캐시가 있으므로 각 런 뒤 1분 지나서 확인한다.
curl -s "https://$CF_DOMAIN/api/pricing/export?format=json" | jq 'has("changes")'
# 기댓값: false
```

- 화면 확인(Playwright, KO/EN, 390px): `/models` 머리글 "최근 검증 런 #N", 카드 검증 배지 "✓ 3/3 통과"(Bedrock Claude), 상세 모달의 검증 상자와
  코드, "검증 실패만" 토글. `/pricing` 마지막 동기화 상자 아래 "이전 동기화(#N, …) 대비 변경 없음." 카드.
- 첫 스케줄 런은 배포 뒤 첫 18:00 UTC다. 두 번째 런부터 `/models`에 "이전 런(#N) 대비 변경" 배너가 보인다.
- 토큰 비용은 첫 런의 Bedrock, CP, OpenAI 사용량으로 실측해 ADR-035에 적는다(예상 하루 $1 미만).
- 롤백 지점은 v2.39.0이다. 되돌리면 ExplorerVerify 스케줄과 task def가 CDK에서 지워지고, `explorer_runs`, `explorer_results` 테이블과
  `price_sync_runs.summary.snapshot` 키는 남지만 v2.39.0 코드는 읽지 않는다. 로그 그룹 `/ecs/explorer`도 이름이 고정이고 `RemovalPolicy.RETAIN`이라 남는다.
  되돌린 뒤 다시 배포하거나 첫 Scheduler 배포가 롤백됐다면 재배포가 `… '/ecs/explorer' already exists`로 실패하므로,
  [rollback.md](./rollback.md)의 `/ecs/pricingsync`와 같은 절차(확인 후 삭제 또는 `--import-existing-resources`)를 `/ecs/explorer`에도 적용한다.

### 5-13. v2.41.0 배포 경로와 확인 (Claude Fable 5.2)

**배포 경로**: 새 env, IAM, CDK 변경이 없다. v2.40.0 브랜치 위에서 만들었으므로 v2.40.0과 함께(한 번의 배포) 또는 v2.40.0 뒤에 배포한다.
v2.40.0을 함께 배포하면 §5-12의 CDK 경로(**digest 고정 CDK로 `BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**)를 그대로 쓰고,
§5-12의 기댓값 중 85건, 49채널은 92건, 52채널로 읽는다(로컬 스모크도 92줄 — Bedrock Claude 20 × 3 + Nova 1 + CP 9 + OpenAI 22).
v2.40.0이 이미 운영에 있으면 §6 이미지-only 경로도 가능하지만, 작업 정의를 코드와 맞추려고 같은 CDK 경로를 권한다. backend 기동 seed가 Fable 5.2
3채널의 단가 행을 넣는다. Fable 5.2는 Covered Model이고 서울과 us-east-1의 기존 `provider_data_share` 옵트인이 덮는다(2026-11-09 converse 200).
자세히는 ADR-036.

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 1. 카탈로그 — /status 52, /api/models 52
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq '{expected_model_count, channel_intervals}'
curl -s "https://$CF_DOMAIN/api/models" | jq 'length'
# 기댓값: expected_model_count 52, channel_intervals {"anthropic": 300}, 52

# 2. 새 3채널 — 첫 새 AutoProber 회차(5분) 뒤 /latest에 라벨이 맞게 있는지
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '[.[] | select(.model_id | test("fable")) | {model_id, model_name, status}]'
# 기댓값: 6행, status "success"
#   global.anthropic.claude-fable-5-2   "Bedrock Claude Fable 5.2 (Global)"
#   us.anthropic.claude-fable-5-2       "Bedrock Claude Fable 5.2 (US)"
#   anthropic:claude-fable-5-2          "Anthropic Claude Fable 5.2 (US)"   (CP /v1/models 첫 항목)
#   Fable 5.1, Fable 5의 Global, US, CP 행은 각자 자기 라벨이다(5.2 id가 Fable 5나 5.1 라벨로 오등록되면 안 된다)
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq 'group_by(.model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end) | map({(.[0].model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end): length}) | add'
# 기댓값: {"anthropic": 9, "bedrock": 21, "openai": 22} (bedrock = Global 9 + US 10 + 서울 in-region 2)

# 3. PricingSync 수동 1회 — §5-5의 2번과 같은 명령(SCHED, FAM, NETCFG, run-task). v2.40.0과 함께 배포했으면 §5-12의 3번(2회)으로 대신한다
aws logs tail /ecs/pricingsync --since 15m --region $REGION | grep -E 'pricing_sync_runner:'
# 기댓값: "pricing_sync_runner: 61 active channels"(52 + OpenAI 공식 가격 9), "ensure_seed inserted 0 rows"(기동 seed가 먼저 넣었다),
#   런 요약 pending=0, errors=0. Fable 5.2 세 채널은 seed 값 그대로 관측된다(변경 없음).
#   예상 관측: 2026-11-09 Anthropic 문서 표가 Sonnet 5.5 캐시 히트를 $0.10으로 고쳤다. 운영 CP Sonnet 5.5 캐시 읽기가 아직 0.2이면
#   이번 런이 0.2 → 0.1(정확히 50%, 관리자 승인 없이 자동 적용)을 기록하고 `doc_conflict` 메모가 빠진다. 이미 0.1이면 변경 없음이다.

# 4. /api/pricing — families 19, models 52, references 21, Fable 5.2 단가, Sonnet 5.5 메모
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{last_sync: .last_sync.status, pending_review,
  families: (.families | length), models: (.models | length), references: (.references | length),
  kinds: ([.references[].kind] | group_by(.) | map({(.[0]): length}) | add), first: .families[0].family,
  fable52: (.families[] | select(.family_key == "claude-fable-5-2") | {cp: (.tiers.cp | {input, output, cache_read}),
    global: (.tiers.global | {input, output, cache_read, cache_write, cache_write_1h, long}), us: (.tiers.us | {input, output, cache_read})}),
  sonnet55: (.families[] | select(.family_key == "claude-sonnet-5-5") | {cp_cache_read: .tiers.cp.cache_read, notes: [.notes[] | .kind]}),
  changes: (.changes | {available, n: (.items | length)})}'
# 기댓값: last_sync "completed", pending_review 0, families 19, models 52, references 21,
#   kinds {"agreement_offer": 18, "anthropic_doc": 1, "openai_doc": 1, "price_list": 1}, first "Claude Fable 5.2",
#   fable52 cp {8, 40, 0.2}, global {8, 40, 0.2, 10, 16, long null}, us {8.8, 44, 0.22},
#   sonnet55 cp_cache_read 0.1, notes [] (3번에서 0.1을 관측한 뒤 — 아직이면 0.2, ["doc_conflict"]),
#   changes — v2.40.0이 먼저 배포돼 스냅샷이 있었다면 이 배포 뒤 첫 비교에 Fable 5.2 새 채널 3건(과 위 Sonnet 5.5 캐시 변경)이 나온다.
#     v2.40.0과 함께 배포했으면 첫 스냅샷부터 Fable 5.2가 있어 새 채널 항목은 없다.

# 5. FeaturesVerify — 다음 스케줄 런(17:30 UTC) 또는 §5-1과 같은 run-task 수동 1회 뒤
curl -s "https://$CF_DOMAIN/api/features/latest" | jq '{cv: .run.catalog_version, n: (.results | length),
  fable52: ([.results[] | select(.model_key == "fable-5-2")] | length),
  fable52_mantle: ([.results[] | select(.model_key == "fable-5-2" and .surface == "mantle") | .status] | unique),
  fable52_broken: ([.results[] | select(.model_key == "fable-5-2" and .status == "broken")] | length),
  catalog_changes: ([.changes[] | select(.kind == "catalog")] | length)}'
# 기댓값: cv "2026-11-09", n 1560(totals 6상태 합도 1560 = 프로브 1212 + 사전판정 348), fable52 195,
#   fable52_mantle ["not_applicable"], fable52_broken 0, catalog_changes 195(직전 런에 없던 fable-5-2 셀 — 정상, 한 번만).
#   2026-11-09 스모크는 Fable 5.2 195셀이 운영 Fable 5.1(런 70)과 셀마다 같았다(supported 100, unsupported 29, 해당 없음 63, skipped 3).

# 6. ExplorerVerify — 다음 스케줄 런(18:00 UTC) 또는 §5-12의 2번 수동 1회 뒤
curl -s "https://$CF_DOMAIN/api/explorer/latest" | jq '{models: (.models | length), examples: ([.models[].examples[]] | length),
  fable52: [.models | to_entries[] | select(.key | test("fable-5-2")) | {m: .key, r: [.value.examples[] | .result.status]}]}'
# 기댓값: models 52, examples 92, fable52 세 채널 — Global, US ["passed","passed","passed"], CP ["passed"]
```

- 화면 확인(Playwright, KO/EN, 390px): 대시보드 카드 52장(Claude Fable 5.2 행이 맨 위, Fable 5.1 앞), 추세 차트의 Fable 5.2 청록 3색(Global
  `#245860` 실선, US `#aed3e0` 파선, CP `#47def5` 점선), `/pricing` Claude 표 첫 행 Claude Fable 5.2(캐시 읽기 $0.20, 1시간 쓰기 $16),
  `/claude-features` 모델 칩 첫 항목 Fable 5.2와 Mantle 열 참조 블록의 404 사유, `/models` Fable 5.2 카드 세 장, `/prompts` 대상
  "Bedrock Claude Fable 5.2 (Global)", "(US)"(Bedrock 19개).
- 시간당 CP 호출은 96회에서 108회(9채널 × 12)가 된다. 월간 사용량 상한이 다시 걸리면 `ANTHROPIC_CP_PROBE_INTERVAL_S=600`이 레버다(§5-2).
- 오등록 확인(선택): `SELECT DISTINCT model_id, model_name FROM probe_results WHERE model_id LIKE 'anthropic:claude-fable%'` — 세 id가 각자
  자기 라벨이면 정상이다.
- 롤백 지점은 v2.40.0이 먼저 배포됐으면 v2.40.0, 함께 배포했으면 v2.39.0이다(§5-12 롤백 주의 포함). 되돌리면 Fable 5.2 채널은 등록되지 않고,
  저장 행과 `price_history` 행은 남는다. CP `claude-fable-5-2`는 점 버전 가드가 계속 건너뛴다.

### 5-14. v2.42.0 배포 경로와 확인 (Claude Fable 5 모니터링 제외)

**배포 경로**: 새 env, IAM, CDK 변경이 없다(사용자 결정 2026-11-10, ADR-037). 이미지만 바뀌므로 §6 이미지-only 경로도 가능하지만, 작업 정의를 코드와
맞추려고 평소처럼 **digest 고정 CDK로 `BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**를 배포한다. 저장 행(`probe_results`, `parity_results`,
`feature_results`, `explorer_results`, `price_history`)은 지우지 않는다 — 기본 숨김 패턴 `Claude Fable 5 (`가 조회에서 가린다(괄호까지가 패턴이다.
`Claude Fable 5`만 쓰면 Fable 5.1, 5.2 라벨까지 숨는다). `HIDDEN_MODEL_PATTERNS`를 주입하고 있다면 이 패턴도 함께 적어야 한다.

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 1. 카탈로그 — 49채널, fable-5 id 없음(5.1, 5.2는 그대로)
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq '{expected_model_count}'
curl -s "https://$CF_DOMAIN/api/models" | jq '[length, ([.[] | select(.id | test("fable-5$"))] | length), ([.[] | select(.id | test("fable-5-[12]$"))] | length)]'
# 기댓값: expected_model_count 49, [49, 0, 6]

# 2. 첫 새 AutoProber 회차(5분) 뒤 — 49행, Fable 5 라벨 없음, Fable 5.1, 5.2 라벨은 그대로
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '{n: length,
  fable: [.[] | select(.model_id | test("fable")) | .model_name] | sort,
  groups: (group_by(.model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end)
           | map({(.[0].model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end): length}) | add)}'
# 기댓값: n 49, fable 6개(Anthropic, Bedrock Global, Bedrock US × Fable 5.1, 5.2 — "Claude Fable 5 ("로 시작하는 라벨 없음),
#   groups {"anthropic": 8, "bedrock": 19, "openai": 22}. 배포 직전 회차의 Fable 5 행이 15분 창에 남아 있어도 숨김 패턴이 거른다.

# 3. PricingSync 수동 1회 — §5-5의 2번과 같은 명령(SCHED, FAM, NETCFG, run-task)
aws logs tail /ecs/pricingsync --since 15m --region $REGION | grep -E 'pricing_sync_runner:'
# 기댓값: "pricing_sync_runner: 58 active channels"(49 + OpenAI 공식 가격 9), "ensure_seed inserted 0 rows", pending=0, errors=0

# 4. /api/pricing — families 18, models 49, references 20, 변경 목록의 채널 제외 3건(한 번만)
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{families: (.families | length), models: (.models | length),
  references: (.references | length), first: [.families[0:3][] | .family],
  fable5: [.families[] | select(.family_key == "claude-fable-5")] | length,
  removed: [.changes.items[]? | select(.kind == "channel" and .after == null) | .model_id]}'
# 기댓값: families 18, models 49, references 20(약정 오퍼 17 — offer-vk3fuman5qwzy가 빠졌다),
#   first ["Claude Fable 5.2", "Claude Fable 5.1", "Claude Opus 5.5"], fable5 0,
#   removed — 배포 뒤 첫 동기화가 Fable 5가 있던 스냅샷과 비교하므로 3건(global., us.anthropic.claude-fable-5, anthropic:claude-fable-5)이
#   한 번 나오고, 그다음 동기화부터는 없다. 60초 캐시가 있으니 런 뒤 1분 지나 확인한다.

# 5. /api/features/latest — 배포 직후(다음 17:30 UTC 런 전)에도 fable-5 셀 없음, 합계 = 보이는 셀
curl -s "https://$CF_DOMAIN/api/features/latest" | jq '{cv: .run.catalog_version, n: (.results | length),
  fable5: ([.results[] | select(.model_key == "fable-5")] | length),
  totals_sum: ([.run.totals | to_entries[] | select(.key != "drift") | .value] | add),
  models: ([.results[].model_key] | unique)}'
# 기댓값: fable5 0, totals_sum == n(지난 런이 Fable 5를 담고 있으면 라우터가 남은 셀로 다시 센 값),
#   models 7종(fable-5-2, fable-5-1, haiku-5-5, opus-5, opus-5-5, sonnet-5, sonnet-5-5 — v2.41.0 첫 런 전이면 fable-5-2 없이 6종),
#   다음 정기 런 뒤 cv "2026-11-10", n 1365(프로브 1042 + 사전판정 323).

# 6. ExplorerVerify — 다음 스케줄 런(18:00 UTC) 또는 §5-12의 2번 수동 1회 뒤
curl -s "https://$CF_DOMAIN/api/explorer/latest" | jq '{models: (.models | length), examples: ([.models[].examples[]] | length),
  fable5: [.models | keys[] | select(test("fable-5$"))]}'
# 기댓값: models 49, examples 85, fable5 [] (지난 런의 Fable 5 결과는 visible_models 밖이라 보이지 않는다)
```

- 화면 확인(Playwright, KO/EN, 390px): 대시보드 카드 49장(Claude Fable 5 그룹 없음, Fable 5.2와 5.1 그룹은 그대로), 추세 차트 범례에 Fable 5 없음,
  `/pricing` Claude 표에 Fable 5 행 없음과 변경 배너의 채널 제외 3건, `/claude-features` 모델 칩 7개(Fable 5 없음, Mantle 열 참조 블록에 Fable 5.2,
  Fable 5.1, Sonnet 5.5, Haiku 5.5 사유), `/models` 카드 49장, `/reliability`(7일)와 `/cost`(30일)에 Fable 5 계열 없음, `/prompts` Bedrock 대상 17개.
- 시간당 CP 호출은 108회에서 96회(8채널 × 12)가 된다.
- 롤백 지점은 v2.41.0 이미지 `vd6dc431`(backend `:96`, frontend `:101`)이다. 되돌리면 Fable 5 3채널이 다시 등록되고 저장 행도 다시 보인다
  (숨김 패턴이 v2.41.0 기본값으로 돌아간다). 다시 노출하려면 카탈로그(`prober`, `pricing_sources`, `pricing_seed`, `claude_features.catalog`)를 되살리고
  `Claude Fable 5 (` 패턴과 프런트 `EXCLUDED_FAMILIES` 항목을 지운다(ADR-037).

### 5-15. v2.43.0 배포 경로와 확인 (Claude Opus 4.8, GPT 5.5, GPT 5.6 모니터링 제외)

**배포 경로**: CDK 변경이 있다(사용자 결정 2026-11-10, ADR-038). AppServices `backendEnv`와 Scheduler `buildTaskDef`에서 모델 id env 8개
(`BEDROCK_OPENAI_GPT_55_MODEL_ID`, `BEDROCK_OPENAI_GPT_56_{SOL,TERRA,LUNA}_MODEL_ID`, 휴면 `OPENAI_1P_GPT_55_MODEL_ID`,
`OPENAI_1P_GPT_56_{SOL,TERRA,LUNA}_MODEL_ID`)를 뺐으므로 **digest 고정 CDK로 `BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**를 배포한다 —
§6 이미지-only 경로로는 작업 정의에 옛 env가 남는다. 새 IAM은 없다. 저장 행(`probe_results`, `gpt_bench_results`, `parity_results`,
`explorer_results`, `price_history`)은 지우지 않는다 — 기본 숨김 패턴 `Claude Opus 4.8`, `GPT 5.6`, `GPT 5.5`가 조회에서 가린다.
`HIDDEN_MODEL_PATTERNS`를 주입하고 있다면 이 패턴들도 함께 적어야 한다.

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 0. 작업 정의 — 뺀 env가 없는지(backend와 스케줄 7개)
for td in $(aws ecs describe-services --cluster bedrock-monitor --services backend --region $REGION --query 'services[0].taskDefinition' --output text) \
  $(for n in $(aws scheduler list-schedules --region $REGION --query 'Schedules[?starts_with(Name, `BedrockMonitor`)].Name' --output text); do
      aws scheduler get-schedule --name $n --region $REGION --query 'Target.EcsParameters.TaskDefinitionArn' --output text; done); do
  aws ecs describe-task-definition --task-definition $td --region $REGION \
    --query 'length(taskDefinition.containerDefinitions[0].environment[?contains(name, `GPT_55`) || contains(name, `GPT_56`)])' --output text
done
# 기댓값: 줄마다 0

# 1. 카탈로그 — 39채널, 뺀 id 없음
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq '{expected_model_count}'
curl -s "https://$CF_DOMAIN/api/models" | jq '[length, ([.[] | select(.id | test("opus-4-8|gpt-5\\.[56]"))] | length)]'
# 기댓값: expected_model_count 39, [39, 0]

# 2. 첫 새 AutoProber 회차(5분) 뒤 — 39행, 뺀 계열 라벨 없음
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '{n: length,
  retired: [.[] | select(.model_name | test("Opus 4\\.8|GPT 5\\.[56]")) | .model_name],
  groups: (group_by(.model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end)
           | map({(.[0].model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end): length}) | add)}'
# 기댓값: n 39, retired [], groups {"anthropic": 7, "bedrock": 17, "openai": 15}

# 3. GptBench — 다음 15분 회차 뒤
aws logs tail /ecs/gptbench --since 20m --region $REGION | grep -E 'GPT bench lanes|cycle done'
curl -s "https://$CF_DOMAIN/api/gptbench/latest" | jq '{n: (.channels | length), families: ([.channels[].family] | unique)}'
# 기댓값: "GPT bench lanes: cris=10 mantle-us-east-1=5", "cycle done: rows=150 errors=0", n 15,
#   families ["GPT 6 Astra", "GPT 6 Luna", "GPT 6 Sol", "GPT 6.1 Sol", "GPT 6.1 Terra"]. 직전 회차가 아직 완료 전이면 latest는 그 전 회차(18채널)다 —
#   단, 숨김 패턴이 GPT 5.5, 5.6 Terra 행을 거르므로 15채널로 보인다.

# 4. PricingSync 수동 1회 — §5-5의 2번과 같은 명령(SCHED, FAM, NETCFG, run-task)
aws logs tail /ecs/pricingsync --since 15m --region $REGION | grep -E 'pricing_sync_runner:'
# 기댓값: "pricing_sync_runner: 44 active channels"(39 + OpenAI 공식 가격 5), "ensure_seed inserted 0 rows", pending=0, errors=0

# 5. /api/pricing — families 13, models 39, references 15, 변경 목록의 채널 제외 14건(한 번만)
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{families: (.families | length), models: (.models | length),
  references: (.references | length), kinds: ([.references[].kind] | group_by(.) | map({(.[0]): length}) | add),
  last: .families[-1].family, retired: [.families[] | select(.family | test("Opus 4\\.8|GPT 5\\.[56]"))] | length,
  promo: [.families[].notes[]? | select(.kind == "promo")] | length,
  removed: ([.changes.items[]? | select(.kind == "channel" and .after == null)] | length)}'
# 기댓값: families 13, models 39, references 15, kinds {"agreement_offer": 12, "anthropic_doc": 1, "openai_doc": 1, "price_list": 1},
#   last "Nova 2.0 Lite"(제공사 순서 Anthropic → OpenAI → Amazon), retired 0, promo 0(GPT-5.6 Sol 프로모션 메모 삭제),
#   removed — 배포 뒤 첫 동기화가 이 채널들이 있던 스냅샷과 비교하므로 14건(10채널 + openai-list:gpt-5.6-sol, -terra, -luna, openai-list:gpt-5.5)이
#   한 번 나오고, 그다음 동기화부터는 없다. 60초 캐시가 있으니 런 뒤 1분 지나 확인한다.

# 6. ExplorerVerify — 다음 스케줄 런(18:00 UTC) 또는 §5-12의 2번 수동 1회 뒤
curl -s "https://$CF_DOMAIN/api/explorer/latest" | jq '{models: (.models | length), examples: ([.models[].examples[]] | length),
  retired: [.models | keys[] | select(test("opus-4-8|gpt-5\\.[56]"))]}'
# 기댓값: models 39, examples 71, retired []
```

- 화면 확인(Playwright, KO/EN, 390px): 대시보드 카드 39장(Opus 4.8, GPT 5.5, GPT 5.6 그룹 없음), 추세 차트 범례에 그 계열 없음, `/pricing` 패밀리 13개와
  변경 배너의 채널 제외 14건, GPT-5.6 Sol 프로모션 배지 없음, 긴 컨텍스트 안내에 "(GPT 5.5는 272K)" 없음, `/gpt-on-aws` 15채널과 GPT 6.x 세대 묶음 하나(GPT 5.x 묶음 없음),
  `/models` 카드 39장, `/parity`, `/reliability`(7일), `/cost`(30일)에 그 계열 없음, `/prompts` Bedrock 대상 15개.
- 시간당 CP 호출은 96회에서 84회(7채널 × 12)가 된다. Claude API Features는 그대로다(1365셀, 대표 모델이 아니다).
- 롤백 지점은 v2.42.0 이미지 `vd626eb9`(backend `:97`, frontend `:102`)이다. 되돌리면 10채널과 모델 id env가 다시 생기고 저장 행도 다시 보인다
  (숨김 패턴이 v2.42.0 기본값으로 돌아간다). 다시 노출하려면 카탈로그(`prober`, `gptbench`, `pricing_sources`, `pricing_seed`)와 CDK env를 되살리고
  세 패턴과 프런트 `EXCLUDED_FAMILIES` 항목을 지운다(ADR-038). 1P를 다시 노출할 때는 새 모델의 1P 스펙부터 만든다 — 남은 1P 스펙이 없다.

### 5-16. v2.44.0 배포 경로와 확인 (GPT-6.2 Astra, GPT-6.2 Sol)

**배포 경로**: 새 env 두 개(`BEDROCK_OPENAI_GPT_62_ASTRA_MODEL_ID`, `BEDROCK_OPENAI_GPT_62_SOL_MODEL_ID`)가 있어 이미지-only 경로(§6)는 쓰지 않는다.
backend 서비스와 스케줄 태스크 7개에 env가 들어가도록 **digest 고정 CDK로 `BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**를 배포한다
(§3 경고, jest가 두 스택의 env를 고정). 이미지만 배포하면 두 모델의 6채널이 오류 없이 빠진다. IAM, DB 스키마 변경은 없다. backend 기동 seed가
6채널과 `openai-list:gpt-6.2-astra`, `openai-list:gpt-6.2-sol` 단가 행을 넣는다. 사용자 요청(2026-11-17), 자세히는 ADR-039.
2026-11-18 01:58–02:03 UTC에 이미지 `vb4d374e`로 배포했고 아래 기댓값이 모두 맞았다(기록 `docs/reviews/2026-11-18-v244-deployment.md`).

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 0. 작업 정의 — 새 env 두 개가 있는지(backend와 스케줄 7개)
for td in $(aws ecs describe-services --cluster bedrock-monitor --services backend --region $REGION --query 'services[0].taskDefinition' --output text) \
  $(for n in $(aws scheduler list-schedules --region $REGION --query 'Schedules[?starts_with(Name, `BedrockMonitor`)].Name' --output text); do
      aws scheduler get-schedule --name $n --region $REGION --query 'Target.EcsParameters.TaskDefinitionArn' --output text; done); do
  aws ecs describe-task-definition --task-definition $td --region $REGION \
    --query 'length(taskDefinition.containerDefinitions[0].environment[?contains(name, `GPT_62`)])' --output text
done
# 기댓값: 줄마다 2

# 1. 카탈로그 — /status 45, /api/models 45, 새 id 6개
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq '{expected_model_count}'
curl -s "https://$CF_DOMAIN/api/models" | jq '[length, ([.[] | select(.id | test("gpt-6\\.2-(astra|sol)"))] | length)]'
# 기댓값: expected_model_count 45, [45, 6]

# 2. 첫 새 AutoProber 회차(5분) 뒤 — OpenAI 21행, GPT-6.2 6채널 success
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '{n: length,
  groups: (group_by(.model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end)
           | map({(.[0].model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end): length}) | add),
  openai: ([.[] | select(.model_id | startswith("openai:")) | .model_id | split(":")[1]] | group_by(.) | map({(.[0]): length}) | add)}'
# 기댓값: n 45, groups {"anthropic": 7, "bedrock": 17, "openai": 21}, openai {"global": 7, "us": 7, "us-east-1": 7}
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '[.[] | select(.model_id | test("gpt-6\\.2-")) | {model_id, model_name, status}]'
# 기댓값: 6행, status "success"
#   openai:global:global.openai.gpt-6.2-astra   "OpenAI GPT 6.2 Astra (Global)"
#   openai:us:us.openai.gpt-6.2-astra           "OpenAI GPT 6.2 Astra (US)"
#   openai:us-east-1:openai.gpt-6.2-astra       "OpenAI GPT 6.2 Astra (us-east-1)"
#   openai:global:global.openai.gpt-6.2-sol     "OpenAI GPT 6.2 Sol (Global)"
#   openai:us:us.openai.gpt-6.2-sol             "OpenAI GPT 6.2 Sol (US)"
#   openai:us-east-1:openai.gpt-6.2-sol         "OpenAI GPT 6.2 Sol (us-east-1)"
#   2026-11-17 실측은 호스트 IAM 자격의 단기 토큰으로 했고 여섯 채널 모두 첫 호출부터 200이었다. 그래도 운영 장기 키(OPENAI_API_KEY)의
#   첫 회차(2026-11-18 02:07 UTC, run 50026)에서는 Mantle us-east-1 두 채널이 오류였다 — GPT 6.2 Sol은 401 "Your subscription to the model
#   is being set up", GPT 6.2 Astra는 61초 뒤 "Request timed out". Global과 US CRIS 네 채널은 첫 회차부터 success였고, 다음 회차
#   (02:12 UTC, run 50027)에는 여섯 채널 모두 success였다. 단기 토큰으로 미리 호출해 두어도 운영 키의 Marketplace 구독 개시 과도 상태는
#   따로 생기므로, 첫 회차 오류만 보고 되돌리지 말고 두 번째 회차까지 본다.

# 3. GPT on AWS 벤치 — 배포 뒤 첫 15분 사이클
aws logs tail /ecs/gptbench --since 20m --region $REGION | grep -E 'GPT bench (lanes|lane done|cycle)'
curl -s "https://$CF_DOMAIN/api/gptbench/latest" | jq '{n: (.channels | length), first: [.channels[:6][].model_name]}'
# 기댓값: "GPT bench lanes: cris=14 mantle-us-east-1=7", "lane done" 두 줄, "cycle done: rows=210 errors=0 skipped=none"(GPT_BENCH_RUNS 10).
#   latest는 시작 후 14분이 지난 사이클만 돌려주므로 배포 직후 약 15분은 옛 사이클(15채널)이다. 그 뒤 n 21, first는 GPT 6.2 Astra 3채널과
#   GPT 6.2 Sol 3채널(Global, US, us-east-1 순). 갈래가 데드라인(780초)을 넘기면 목록 끝인 GPT 6.2 Sol, 6.2 Astra부터 skipped에 나온다.

# 4. PricingSync 수동 1회 — §5-5의 2번과 같은 명령(SCHED, FAM, NETCFG, run-task)
aws logs tail /ecs/pricingsync --since 15m --region $REGION | grep -E 'pricing_sync_runner:|long-context price below'
# 기댓값: "pricing_sync_runner: 52 active channels"(45 + OpenAI 공식 가격 7), pending=0, errors=0.
#   GPT-6.2 두 오퍼는 긴 컨텍스트가 정상값이라 새 WARNING이 없다(GPT-6.1 Sol WARNING은 v2.32.0과 같이 정상).

# 5. /api/pricing — families 15, models 45, references 17, GPT 6.2 셀, 변경 목록의 신규 채널 8건(한 번만)
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{families: (.families | length), models: (.models | length),
  references: (.references | length), kinds: ([.references[].kind] | group_by(.) | map({(.[0]): length}) | add),
  openai: [.families[] | select(.provider == "openai") | .family_key],
  astra62: (.families[] | select(.family_key == "gpt-6.2-astra") | {list: (.tiers.openai_list | {input, output}),
    global: (.tiers.global | {input, output, long}), us: (.tiers.us | {input, output}), in_region: [.tiers.in_region[] | {regions, input, output}]}),
  sol62: (.families[] | select(.family_key == "gpt-6.2-sol") | {list: (.tiers.openai_list | {input, output}),
    global: (.tiers.global | {input, output}), us: (.tiers.us | {input, output})}),
  added: ([.changes.items[]? | select(.kind == "channel" and .before == null)] | length)}'
# 기댓값: families 15, models 45, references 17, kinds {"agreement_offer": 14, "anthropic_doc": 1, "openai_doc": 1, "price_list": 1},
#   openai ["gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-sol", "gpt-6.1-terra", "gpt-6-astra", "gpt-6-sol", "gpt-6-luna"],
#   astra62 list {8, 40}, global {8, 40, long {16, 60, 0.8, 20}}, us {8.8, 44}, in_region [{["us-east-1"], 8.8, 44}],
#   sol62 list {2, 10}, global {2, 10}, us {2.2, 11},
#   added — 배포 뒤 첫 동기화가 새 채널이 없던 스냅샷과 비교하므로 8건(6채널 + openai-list:gpt-6.2-astra, openai-list:gpt-6.2-sol)이
#   한 번 나오고, 그다음 동기화부터는 없다. 60초 캐시가 있으니 런 뒤 1분 지나 확인한다.

# 6. ExplorerVerify — 다음 스케줄 런(18:00 UTC) 또는 §5-12의 2번 수동 1회 뒤
curl -s "https://$CF_DOMAIN/api/explorer/latest" | jq '{models: (.models | length), examples: ([.models[].examples[]] | length)}'
# 기댓값: models 45, examples 77(새 6채널은 Responses 예제 1건씩)
```

- 화면 확인(Playwright, KO/EN, 390px): 대시보드 카드 45장(GPT 6.2 Astra, GPT 6.2 Sol 묶음이 Nova 다음, GPT 6.1 Sol 앞), 추세 차트의 GPT 6.2 Astra
  분홍 3색(Global `#ff1fa5` 실선, US `#f4a6c6` 파선, us-east-1 `#6a394e` 일점쇄선)과 GPT 6.2 Sol 주황 3색(`#ff5500`, `#7d4b36`, `#f5c09a`),
  `/gpt-on-aws` 21채널과 GPT 6.x 세대 일곱 열(1479px까지 3 + 3 + 1, 1480px부터 4 + 3 — 첫 줄 GPT 6.2와 6.1, 둘째 줄 GPT 6 세대), 벤치 범례의
  6.2 Astra 실선과 6.2 Sol 점선, `/pricing` OpenAI 표 첫 두 행(셋째 줄 긴 컨텍스트)과 변경 배너의 신규 채널 8건, `/models` 카드 45장,
  `/parity`, `/reliability`, `/cost`, `/efficiency`, `/analysis`의 새 6채널. Claude 화면(`/claude-features`, `/prompts`)은 그대로다.
- 벤치 추가 비용은 캐시 읽기 단가 기준 추정으로 하루 약 $100이다(6.2 Astra 약 $79, 6.2 Sol 약 $20). 줄이려면 `gptbench._BENCH_SPECS`의 두 줄을 빼거나
  `GPT_BENCH_RUNS`를 낮춘다. 시간당 CP 호출(84회)과 Claude API Features(1365셀)는 그대로다.
- Mantle us-east-1 `GET /v1/models`에는 2026-11-17 현재 두 모델이 없어(단건 조회 503) 모델별 데이터 보존 `allowed_modes`는 조회되지 않는다.
- 롤백 지점은 v2.43.1 이미지 `v4038207`(backend `:98`, frontend `:103`, `docs/reviews/2026-11-11-v243-deployment.md`)이다. v2.44.0은 CDK env를 더한
  릴리스라 v2.43.1 tag의 `cdk/`로 되돌린다(`rollback.md` "v2.44.0에서 v2.43.1로 되돌릴 때").

### 5-17. v2.45.0 배포 경로와 확인 (GPT 5.6 Sol, Terra, Luna 복귀)

**배포 경로**: v2.43.0에 뺐던 모델 id env 세 개(`BEDROCK_OPENAI_GPT_56_SOL_MODEL_ID`, `BEDROCK_OPENAI_GPT_56_TERRA_MODEL_ID`,
`BEDROCK_OPENAI_GPT_56_LUNA_MODEL_ID`)가 AppServices `backendEnv`와 Scheduler `buildTaskDef`에 돌아왔으므로 이미지-only 경로(§6)는 쓰지 않는다.
backend 서비스와 스케줄 태스크 7개에 env가 들어가도록 **digest 고정 CDK로 `BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**를 배포한다
(§3 경고, jest가 두 스택의 env를 고정). 이미지만 배포하면 prober가 GPT 5.6 여섯 채널을, gptbench가 GPT 5.6 Terra 두 채널을 오류 없이 건너뛴다.
IAM, DB 스키마 변경은 없다. 휴면 1P env(`OPENAI_1P_GPT_56_*`)와 GPT 5.5 env는 되살리지 않았다. 저장 행은 지운 적이 없어, 기본 숨김 패턴에서
`GPT 5.6`이 빠지면 v2.42.x까지 쌓인 GPT 5.6 행이 조회에 다시 잡힌다. `HIDDEN_MODEL_PATTERNS`를 주입하고 있다면 그 값에서도 `GPT 5.6`을 뺀다.
사용자 요청(2026-11-25), 자세히는 ADR-040.

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 0. 작업 정의 — 되살린 env 세 개가 있고 GPT 5.5 env는 없는지(backend와 스케줄 7개)
for td in $(aws ecs describe-services --cluster bedrock-monitor --services backend --region $REGION --query 'services[0].taskDefinition' --output text) \
  $(for n in $(aws scheduler list-schedules --region $REGION --query 'Schedules[?starts_with(Name, `BedrockMonitor`)].Name' --output text); do
      aws scheduler get-schedule --name $n --region $REGION --query 'Target.EcsParameters.TaskDefinitionArn' --output text; done); do
  aws ecs describe-task-definition --task-definition $td --region $REGION \
    --query '[length(taskDefinition.containerDefinitions[0].environment[?contains(name, `GPT_56`)]), length(taskDefinition.containerDefinitions[0].environment[?contains(name, `GPT_55`)])]' --output text
done
# 기댓값: 줄마다 3과 0 (BEDROCK_OPENAI_GPT_56_* 세 개, OPENAI_1P_GPT_56_*와 GPT 5.5 env는 없음)

# 1. 카탈로그 — /status 51, /api/models 51, GPT 5.6 id 6개, GPT 5.5와 Opus 4.8 id 없음
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq '{expected_model_count}'
curl -s "https://$CF_DOMAIN/api/models" | jq '[length, ([.[] | select(.id | test("gpt-5\\.6-(sol|terra|luna)"))] | length),
  ([.[] | select(.id | test("opus-4-8|gpt-5\\.5|openai:us:us\\.openai\\.gpt-5\\.6|openai:1p:"))] | length)]'
# 기댓값: expected_model_count 51, [51, 6, 0] (US CRIS와 1P 채널은 없다)

# 2. 첫 새 AutoProber 회차(5분) 뒤 — 51행, OpenAI 27행, GPT 5.6 6채널 success
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '{n: length,
  groups: (group_by(.model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end)
           | map({(.[0].model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end): length}) | add),
  openai: ([.[] | select(.model_id | startswith("openai:")) | .model_id | split(":")[1]] | group_by(.) | map({(.[0]): length}) | add)}'
# 기댓값: n 51, groups {"anthropic": 7, "bedrock": 17, "openai": 27}, openai {"global": 10, "us": 7, "us-east-1": 10}
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '[.[] | select(.model_id | test("gpt-5\\.6-")) | {model_id, model_name, status}]'
# 기댓값: 6행, status "success"
#   openai:global:global.openai.gpt-5.6-sol     "OpenAI GPT 5.6 Sol (Global)"
#   openai:us-east-1:openai.gpt-5.6-sol         "OpenAI GPT 5.6 Sol (us-east-1)"
#   openai:global:global.openai.gpt-5.6-terra   "OpenAI GPT 5.6 Terra (Global)"
#   openai:us-east-1:openai.gpt-5.6-terra       "OpenAI GPT 5.6 Terra (us-east-1)"
#   openai:global:global.openai.gpt-5.6-luna    "OpenAI GPT 5.6 Luna (Global)"
#   openai:us-east-1:openai.gpt-5.6-luna        "OpenAI GPT 5.6 Luna (us-east-1)"
#   2026-11-25 실측은 호스트 IAM 자격의 단기 토큰으로 했고 여섯 채널 모두 첫 호출부터 200이었다(운영 장기 키로는 호출하지 않았다).
#   v2.44.0 때는 단기 토큰으로 미리 확인했어도 운영 장기 키(OPENAI_API_KEY)의 첫 회차에 Mantle us-east-1 채널이 401 "Your subscription
#   to the model is being set up"이었고 다음 회차부터 success였다(§5-16의 2번). 이번에도 Mantle us-east-1 세 채널이 첫 회차에 같은 구독
#   과도 상태일 수 있으니, 첫 회차 오류만 보고 되돌리지 말고 두 번째 회차까지 본다.

# 3. GPT on AWS 벤치 — 배포 뒤 첫 15분 사이클
aws logs tail /ecs/gptbench --since 20m --region $REGION | grep -E 'GPT bench (lanes|lane done|cycle)'
curl -s "https://$CF_DOMAIN/api/gptbench/latest" | jq '{n: (.channels | length), last: [.channels[-2:][].model_name]}'
# 기댓값: "cycle start: 23 channels x 10 runs", "GPT bench lanes: cris=15 mantle-us-east-1=8", "lane done" 두 줄,
#   "cycle done: rows=230 errors=0 skipped=none"(GPT_BENCH_RUNS 10).
#   latest는 시작 후 14분이 지난 사이클만 돌려주므로 배포 직후 약 15분은 옛 사이클(21채널)이다. 그 뒤 n 23,
#   last ["OpenAI GPT 5.6 Terra (Global)", "OpenAI GPT 5.6 Terra (us-east-1)"](GPT 6 Luna 뒤, fam_rank 7).
#   GPT 5.6 Sol과 Luna는 벤치 대상이 아니다. 갈래가 데드라인(780초)을 넘기면 목록 끝인 GPT 5.6 Terra부터 skipped에 나온다.

# 4. PricingSync 수동 1회 — §5-5의 2번과 같은 명령(SCHED, FAM, NETCFG, run-task)
aws logs tail /ecs/pricingsync --since 15m --region $REGION | grep -E 'pricing_sync_runner:|long-context price below'
# 기댓값: "pricing_sync_runner: 61 active channels"(51 + OpenAI 공식 가격 10), pending=0, errors=0.
#   운영 price_history에는 GPT 5.6 채널의 행이 남아 있어 seed는 이 채널들을 건너뛴다(ADR-040).
#   GPT 5.6 세 오퍼는 긴 컨텍스트가 정상값이라 새 WARNING이 없다(GPT-6.1 Sol WARNING은 v2.32.0과 같이 정상).

# 5. /api/pricing — families 18, models 51, references 20, GPT 5.6 셀과 프로모션 메모, 변경 목록의 신규 채널 9건(한 번만)
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{families: (.families | length), models: (.models | length),
  references: (.references | length), kinds: ([.references[].kind] | group_by(.) | map({(.[0]): length}) | add),
  openai: [.families[] | select(.provider == "openai") | .family_key],
  sol56: (.families[] | select(.family_key == "gpt-5.6-sol") | {list: (.tiers.openai_list | {input, output}),
    global: (.tiers.global | {input, output}), us: .tiers.us, in_region: [.tiers.in_region[] | {regions, input, output}],
    notes: [.notes[] | {kind, min_until}]}),
  terra56: (.families[] | select(.family_key == "gpt-5.6-terra") | {global: (.tiers.global | {input, output}),
    in_region: [.tiers.in_region[] | {input, output}]}),
  luna56: (.families[] | select(.family_key == "gpt-5.6-luna") | {global: (.tiers.global | {input, output}),
    in_region: [.tiers.in_region[] | {input, output}]}),
  added: ([.changes.items[]? | select(.kind == "channel" and .before == null)] | length)}'
# 기댓값: families 18, models 51, references 20, kinds {"agreement_offer": 17, "anthropic_doc": 1, "openai_doc": 1, "price_list": 1},
#   openai ["gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-sol", "gpt-6.1-terra", "gpt-6-astra", "gpt-6-sol", "gpt-6-luna",
#           "gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna"],
#   sol56 list {4, 20}, global {4, 20}, us null(US CRIS 채널 없음), in_region [{["us-east-1"], 4.4, 22}],
#     notes [{"kind": "promo", "min_until": "2026-11-30"}],
#   terra56 global {2, 12}, in_region [{2.2, 13.2}], luna56 global {0.2, 1.2}, in_region [{0.22, 1.32}],
#   added — 배포 뒤 첫 동기화가 GPT 5.6이 없던 스냅샷과 비교하므로 9건(6채널 + openai-list:gpt-5.6-sol, -terra, -luna)이
#   한 번 나오고, 그다음 동기화부터는 없다. 60초 캐시가 있으니 런 뒤 1분 지나 확인한다.

# 6. ExplorerVerify — 다음 스케줄 런(18:00 UTC) 또는 §5-12의 2번 수동 1회 뒤
curl -s "https://$CF_DOMAIN/api/explorer/latest" | jq '{models: (.models | length), examples: ([.models[].examples[]] | length)}'
# 기댓값: models 51, examples 83(GPT 5.6 6채널은 Responses 예제 1건씩)
```

- 화면 확인(Playwright, KO/EN, 390px): 대시보드 카드 51장(GPT 5.6 Sol, Terra, Luna 묶음이 GPT 6 Luna 뒤), 추세 차트의 GPT 5.6 색(Global 실선과
  us-east-1 일점쇄선 순으로 Sol `#594077`, `#0038e0`, Terra `#3c5214`, `#d0f500`, Luna `#dbc6bd`, `#ff3b0a` — v2.42.x의 초록 계열이 아니다),
  `/gpt-on-aws` 23채널과 GPT 6.x 세대 묶음 아래의 GPT 5.x 세대 묶음(GPT 5.6 Terra 한 열, 카드 2장), 벤치 범례의 5.6 Terra 파선,
  `/pricing` OpenAI 표 끝 세 행(패밀리 18개)과 GPT 5.6 Sol 프로모션 배지, 변경 배너의 신규 채널 9건, `/models` 카드 51장,
  `/parity`(다음 12시간 런부터), `/reliability`, `/cost`, `/efficiency`, `/analysis`의 GPT 5.6 6채널. Claude 화면(`/claude-features`, `/prompts` 대상 15개)은 그대로다.
- `/cost`(30일)와 이력처럼 긴 창의 화면에는 2026-11-10까지의 GPT 5.6 행이 다시 잡히고 2026-11-11부터 배포까지는 공백이다. v2.37.x까지 수집한
  us-east-2, us-west-2 라벨의 행도 30일 창에 며칠 더 보인다(ADR-040). 1P 라벨은 `(1P)` 패턴이 계속 숨긴다.
- 벤치 추가 비용은 캐시 읽기 단가 기준 추정으로 하루 약 $25다(GPT 5.6 Terra 2채널). 줄이려면 `gptbench._BENCH_SPECS`의 마지막 줄을 빼거나
  `GPT_BENCH_RUNS`를 낮춘다. 시간당 CP 호출(84회)과 Claude API Features(1365셀)는 그대로다.
- GPT-5.6 Sol 프로모션은 OpenAI 요금 문서 기준 2026-11-30까지다. 그 뒤 동기화가 이전 단가를 관측하면 입력 +25%, 출력 +50%라 관리자 승인 없이
  적용되고 메모가 빠진다. 단가가 그대로면 2026-12-01(UTC)부터 배지가 "프로모션 종료 여부 확인 필요"로 바뀐다(ADR-040).
- 롤백 지점은 v2.44.2 이미지 `v4db0ea2`(backend `:100`, frontend `:105`, `docs/reviews/2026-11-21-v2442-deployment.md`)다. v2.45.0은 CDK env를 더한
  릴리스라 v2.44.2 tag의 `cdk/`로 되돌린다(`rollback.md` A-2의 규칙). 되돌리면 GPT 5.6 6채널이 등록되지 않고 v2.44.2의 기본 숨김 패턴 `GPT 5.6`이
  저장 행을 다시 가린다.

### 5-18. v2.46.0 배포 경로와 확인 (Amazon Ergo 1.0, Amazon 묶음)

**배포 경로**: 새 env, IAM 변경, CDK 변경, DB 스키마 변경이 없는 릴리스다. backend와 스케줄 태스크 역할이 이미 `foundation-model/*`,
`inference-profile/*`, `bedrock:OptimizePrompt`, `pricing:GetProducts`를 허용하고, Ergo 프로파일 id는 코드에 있어 모델 id env가 없다.
배포는 평소처럼 **digest 고정 CDK로 `BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**를 한다(§3 경고, `-c backendImage`,
`-c frontendImage`). 활성 채널이 51에서 53이 된다. `global.amazon.ergo-1.0`(라벨 `Bedrock Ergo 1.0 (Global)`, ap-northeast-2에서 호출)과
`us.amazon.ergo-1.0`(`Bedrock Ergo 1.0 (US)`, us-east-1에서 호출)이 늘고, Nova 2.0 Lite와 Ergo 1.0이 Amazon 묶음으로 나온다.
`/gpt-on-aws`와 `/claude-features`에는 Ergo를 넣지 않았다. 사용자 요청과 결정(2026-12-02), 자세히는 ADR-041.

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 1. 카탈로그: /status 53, /api/models 53, Ergo id 2개
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq '{expected_model_count}'
curl -s "https://$CF_DOMAIN/api/models" | jq '[length, ([.[] | select(.id | test("amazon\\.ergo")) | .name] | sort)]'
# 기댓값: expected_model_count 53, [53, ["Bedrock Ergo 1.0 (Global)", "Bedrock Ergo 1.0 (US)"]]

# 2. 첫 새 AutoProber 회차(5분) 뒤: 53행, Bedrock 19행, Ergo 2채널 success
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '{n: length,
  groups: (group_by(.model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end)
           | map({(.[0].model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end): length}) | add)}'
# 기댓값: n 53, groups {"anthropic": 7, "bedrock": 19, "openai": 27}
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '[.[] | select(.model_id | test("amazon\\.ergo"))
  | {model_id, model_name, status, category, stop_reason, ttft_ms, tps}]'
# 기댓값: 2행, status "success"
#   global.amazon.ergo-1.0   "Bedrock Ergo 1.0 (Global)"
#   us.amazon.ergo-1.0       "Bedrock Ergo 1.0 (US)"
#   Ergo는 답하기 전에 항상 추론한다. 프로브는 출력 한도를 4096토큰 이상으로 보내고 TPS는 출력 토큰 수를 총 응답시간으로 나눈 값이다.
#   reasoning 카테고리 회차에서는 한도를 추론에 다 써 stop_reason이 "max_tokens"이고 ttft_ms가 비어 있다. 성공 행이니 오류로 보지 않는다.

# 3. PricingSync 수동 1회: §5-5의 2번과 같은 명령(SCHED, FAM, NETCFG, run-task)
aws logs tail /ecs/pricingsync --since 15m --region $REGION | grep -E 'pricing_sync_runner:|long-context price below'
# 기댓값: "pricing_sync_runner: 63 active channels"(53 + OpenAI 공식 가격 10), pending=0, errors=0.
#   Ergo는 agreement offer가 없어 Nova처럼 AWS Price List에서 읽는다(usagetype APN2-amazon.ergo-1.0-mantle-*-global-standard,
#   USE1-amazon.ergo-1.0-mantle-*-standard).

# 4. /api/pricing: families 19, models 53, references 22, Ergo 셀, 변경 목록의 신규 채널 2건(한 번만)
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{families: (.families | length), models: (.models | length),
  references: (.references | length), kinds: ([.references[].kind] | group_by(.) | map({(.[0]): length}) | add),
  amazon: [.families[] | select(.provider == "amazon") | .family_key],
  ergo: (.families[] | select(.family_key == "ergo-1.0") | {cp: .tiers.cp,
    global: (.tiers.global | {input, output, cache_read, cache_write}),
    us: (.tiers.us | {input, output, cache_read, cache_write}), in_region: .tiers.in_region}),
  added: ([.changes.items[]? | select(.kind == "channel" and .before == null)] | length)}'
# 기댓값: families 19, models 53, references 22, kinds {"agreement_offer": 17, "anthropic_doc": 1, "openai_doc": 1, "price_list": 3},
#   amazon ["nova-2-lite", "ergo-1.0"],
#   ergo cp null, global {1, 3, 0.03, 1.25}, us {1.1, 3.3, 0.033, 1.375}, in_region [],
#   added: 배포 뒤 첫 동기화가 Ergo가 없던 스냅샷과 비교하므로 2건이 한 번 나오고, 그다음 동기화부터는 없다.
#   60초 캐시가 있으니 런 뒤 1분 지나 확인한다.

# 5. ExplorerVerify: 다음 스케줄 런(18:00 UTC) 또는 §5-12의 2번 수동 1회 뒤
curl -s "https://$CF_DOMAIN/api/explorer/latest" | jq '{models: (.models | length), examples: ([.models[].examples[]] | length),
  ergo: [.models | to_entries[] | select(.key | test("amazon\\.ergo")) | {(.key): [.value.examples[] | {api_id, status: .result.status}]}]}'
# 기댓값: models 53, examples 89. Ergo 두 채널에 converse, invoke_model, responses 예제가 있고 런 뒤 status "passed".

# 6. ParityRun: 다음 12시간 런 뒤
curl -s "https://$CF_DOMAIN/api/parity/latest" | jq '[.results[] | select(.model_id | test("amazon\\.ergo"))]
  | group_by(.model_id) | map({(.[0].model_id): (group_by(.surface) | map({(.[0].surface): (group_by(.status) | map({(.[0].status): length}) | add)}) | add)}) | add'
# 기댓값: 채널마다 surface가 converse, chat_completions, responses 셋이고 broken이 없다. 프로브하는 셀은 채널당 32개다
#   (converse 10, chat_completions 11, responses 11). 2026-12-02 단기 토큰 런에서는 Global이 지원 29, 미지원 3
#   (converse count_tokens, chat_completions models_api, responses web_search), US가 지원 30, 미지원 2(count_tokens, models_api)였다.
```

- **운영 키 확인이 남아 있다.** 패리티의 `chat_completions`, `responses` 셀과 모델 탐색의 Responses 예제는 운영 `OPENAI_API_KEY` bearer로
  `bedrock-runtime.<region>.amazonaws.com/openai/v1`을 호출한다. 2026-12-02에는 호스트 IAM 자격의 단기 토큰으로만 확인했고 운영 키로는
  호출하지 않았다. 계정의 Bedrock API 키 사용자는 하나이고 정책이 `AmazonBedrockLimitedAccess`라 모델을 제한하지 않는다(읽기 전용 확인).
  그래서 5번과 6번은 배포 뒤 첫 ExplorerVerify, ParityRun 런에서 꼭 본다. 키가 없으면 패리티는 그 셀을 `executor: …` broken으로,
  모델 탐색은 "자격 증명 미주입" skipped로 기록한다(ADR-041). 자동 프로브와 Converse, InvokeModel 예제는 태스크 역할의 IAM 자격을 쓴다.
- 화면 확인(Playwright, KO/EN, 390px): 대시보드 카드 53장(Ergo 1.0 묶음이 Nova 2.0 Lite 다음, GPT 6.2 Astra 앞), 추세 차트의 Ergo 색
  (Global 카키 `#c0c080` 실선, US 노랑 `#f8f000` 파선), `/pricing`의 Amazon 표(표 이름이 Amazon Nova에서 Amazon으로 바뀌고 Nova 2.0 Lite,
  Ergo 1.0 두 행, 패밀리 19개, Ergo 행은 Global CRIS와 US CRIS 두 칸)와 변경 배너의 신규 채널 2건, `/models` 카드 53장,
  `/cost`의 채널 "Bedrock Amazon"(Nova의 지난 비용도 이 이름 아래에 나온다), `/prompts` 대상 17개(`Bedrock Ergo 1.0 (Global)`, `(US)` 추가),
  수동 프로브 선택기의 "Bedrock Amazon (Global)", "Bedrock Amazon (US)" 묶음, `/parity`(다음 12시간 런부터, 제공사 카드 Amazon),
  `/reliability`(Ergo 채널은 "Bedrock Global", "Bedrock US"), `/efficiency`, `/analysis`. `/gpt-on-aws`(23채널, 사이클당 230행)와
  `/claude-features`(대표 7모델, 1365셀)는 그대로다.
- Ergo 카드는 경고색과 위험색이 자주 보인다. TTFT가 추론 시간만큼 길고 TPS가 전체 응답시간 기준이라 낮게 나온다. 임계치(ADR-029)를
  그대로 적용한 결과이고 이번에 기준을 바꾸지 않았다(ADR-041).
- 자동 프로브 호출은 사이클마다 Ergo 2회가 늘고, 호출당 5~11초가 걸린다(wall-clock 상한 90초 안). 시간당 CP 호출(84회)은 그대로다.
- README 스크린샷(`docs/images/ui/`)은 2026-11-21 캡처(v2.44.0) 그대로다. 운영에 Ergo가 올라간 뒤 `scripts/readme-art/capture.js`로 다시 찍는다.
- 롤백 지점은 v2.45.0 이미지 `vc9e956b`(backend `:101`, frontend `:106`, `docs/reviews/2026-11-25-v245-deployment.md`)다. v2.46.0은 CDK를
  바꾸지 않았으므로 현재 `cdk/`로 그 digest를 배포한다(`rollback.md` "v2.46.0에서 v2.45.0으로 되돌릴 때").

### 5-19. v2.46.1 배포 경로와 확인 (Amazon Ergo 1.0 전용 AWS access key)

**배포 경로**: secret 두 개가 늘어나는 릴리스다(`ERGO_AWS_ACCESS_KEY_ID`, `ERGO_AWS_SECRET_ACCESS_KEY`). DB 스키마, 모델 카탈로그,
화면은 그대로다. **순서가 중요하다**: §4-0.7로 SSM 파라미터 두 개를 먼저 만들고, 그다음 **digest 고정 CDK로
`BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**를 배포한다(§3 경고, `-c backendImage`, `-c frontendImage`).
파라미터 없이 배포하면 backend 새 태스크가 뜨지 못해 서킷 브레이커가 되돌리고, 스케줄 태스크는 실행마다 실패한다.
배포 뒤 Ergo 2채널의 호출(자동 프로브, 수동 프로브, Comparison Lab, 패리티, 모델 탐색)은 전용 키의 계정으로 간다.
다른 52채널과 `/prompts`의 OptimizePrompt는 태스크 역할 그대로다. 사용자 요청과 결정(2026-12-03), 자세히는 ADR-042.

```bash
REGION=ap-northeast-2
CF_DOMAIN=d36s7ml54xwemr.cloudfront.net
# 0. 배포 전: 파라미터 두 개가 있는지 (§4-0.7의 3번) — 두 줄이 아니면 배포하지 않는다

# 1. task def가 secret 두 개를 받는지 (backend + 스케줄 태스크 일곱 개)
TD=$(aws ecs describe-services --cluster bedrock-monitor --services backend --region $REGION --query 'services[0].taskDefinition' --output text)
aws ecs describe-task-definition --task-definition "$TD" --region $REGION \
  --query 'taskDefinition.containerDefinitions[0].secrets[?starts_with(name, `ERGO_`)].name' --output text
# 기댓값: ERGO_AWS_ACCESS_KEY_ID  ERGO_AWS_SECRET_ACCESS_KEY

# 2. 첫 새 AutoProber 회차(5분) 뒤: 전용 키로 만든 클라이언트 로그 두 줄(리전마다 하나), Ergo 2채널 success, 전체 53행
aws logs tail /ecs/autoprober --since 10m --region $REGION | grep 'dedicated ergo access key'
# 기댓값: "Bedrock client ap-northeast-2: dedicated ergo access key ending in <끝 네 글자>"와 us-east-1 한 줄.
#   끝 네 글자가 §4-0.7에서 저장한 키와 같다. 이 줄이 없으면 태스크에 키가 없어 태스크 역할로 호출한 것이다.
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '{n: length, ergo: [.[] | select(.model_id | test("amazon\\.ergo"))
  | {model_id, status, error_message: (.error_message // "" | .[0:120])}]}'
# 기댓값: n 53, ergo 2행 status "success"

# 3. 전용 키 계정에서: 키가 방금 Bedrock에 쓰였는지 (값이 아니라 키 id의 사용 기록)
AKID=$(aws iam list-access-keys --profile "$ERGO_PROFILE" --user-name bedrock-monitor-ergo --query 'AccessKeyMetadata[0].AccessKeyId' --output text)
aws iam get-access-key-last-used --profile "$ERGO_PROFILE" --access-key-id "$AKID" --query 'AccessKeyLastUsed'
# 기댓값: ServiceName "bedrock", LastUsedDate가 몇 분 안쪽

# 4. ParityRun 수동 1회(§5-18의 6번과 같은 조회): Ergo 두 채널 broken 없음
#   Global 지원 29, 미지원 3 / US 지원 30, 미지원 2 근처. US responses/web_search가 403 broken이면 정책의 WebSearchTool 문장을 본다.
#   system_instructions 셀은 권한과 무관하게 가끔 broken이다(응답에 표지가 빠진다) — 다음 런에서 다시 본다.

# 5. ExplorerVerify 수동 1회(§5-12의 2번, §5-18의 5번과 같은 조회): Ergo 여섯 예제 passed
```

- **실패 표지**: Ergo 두 행만 오류이고 다른 51행은 성공이면 전용 키 문제다. `UnrecognizedClientException`이나
  `InvalidSignatureException`은 키 값이 틀렸거나 지워졌다는 뜻이고, `AccessDeniedException`은 정책이 그 호출을 허용하지 않는다는 뜻이다.
  코드는 태스크 역할로 되돌아가지 않으므로 Ergo 오류 행이 그대로 쌓인다(`troubleshooting.md` "Amazon Ergo 1.0 전용 키").
- 수동 프로브와 Comparison Lab은 backend 서비스 안에서 돈다. backend 로그(`/ecs/backend`)에도 같은 `dedicated ergo access key` 줄이
  그 프로세스의 첫 Ergo 호출 때 한 번 남는다.
- 비용: Ergo 호출 요금은 전용 키의 계정에 청구된다. `/cost` 화면은 토큰 수와 공개 단가로 계산하므로 그대로다.
- 롤백: v2.46.0 이미지 `v0d09fbc`를 현재 `cdk/`로 배포한다. secret 두 개는 계속 주입되지만 v2.46.0 코드는 읽지 않아 Ergo가
  태스크 역할로 돌아간다. SSM 파라미터는 지우지 않는다(`rollback.md` "v2.46.1에서 v2.46.0으로 되돌릴 때").

### 5-20. v2.47.0 배포 경로와 확인 (GPT-6.3 Astra)

**GPT 6.3 Astra env는 아직 배포하지 않았다(2026-12-19 현재).** 운영은 v2.48.0, 54채널이다(§5-21). v2.47.0 코드는 운영 이미지에 있지만
env `BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID`가 없어 세 채널이 등록되지 않는다. 2026-12-11, 2026-12-12, 2026-12-18에 GPT 6.3 Astra 세 채널이 모두 HTTP 429였다.
이 계정에 적용된 Service Quotas 두 개가 0 TPM이기 때문이다(US 채널은 us-east-1의 `L-490FC1B8` cross-region, 서울에서 호출하는
Global 채널은 서울의 `L-1A0A5807` global cross-region).
Mantle us-east-1 채널도 429였고 그 원인은 확인하지 못했다. 2026-12-18에 다시 확인했을 때도 두 할당량의 적용 값은 0.0이었고 증가 요청
이력은 없었다. 같은 방법으로 호출한 대조군 GPT 6.2 Astra는 세 채널 모두 200이었다(ADR-043). 사용자가 2026-12-18에 GPT 6.3 Astra 배포를
대기하기로 했다. **아래 0번 조건이 둘 다 맞기 전에는 배포하지 않는다.** 조건 전에 배포하면
세 채널이 회차마다 오류 행만 남긴다. 아래 1번부터의 기댓값은 코드와 테스트에서 읽은 값이고 운영에서 본 값이 아니다. 지연 시간,
벤치 요청 형태(`cached_tokens`), `reasoning_tokens`는 측정하지 못했다(ADR-043).

이 절의 수치는 v2.47.0만의 값이다. 코드는 그 위에 v2.48.0(서울 in-region Claude Opus 5.5 한 채널, §5-21)을 더한 상태이고 운영도 2026-12-19부터 v2.48.0이라서, 이 절의 절차로 env를
배포하면 채널 수가 하나씩 많다(56이 아니라 57). 달라지는 기댓값은 §5-21에 있다.

**배포 경로**: 새 env 한 개(`BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID=openai.gpt-6.3-astra`)가 있어 이미지-only 경로(§6)는 쓰지 않는다.
backend 서비스와 스케줄 태스크 7개에 env가 설정되도록 **digest 고정 CDK로 `BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`**를 배포한다
(§3 경고, jest가 두 스택의 env를 고정). Global, US 프로파일 id는 prober가 이 값에서 파생한다. 이미지만 배포하면 세 채널이 오류 없이 빠진다.
IAM, DB 스키마 변경은 없다. backend 기동 seed가 3채널과 `openai-list:gpt-6.3-astra` 단가 행을 추가한다. 활성 채널이 53에서 56이 된다.
사용자 요청(2026-12-11), 자세히는 ADR-043.

```bash
REGION=ap-northeast-2
CF_DOMAIN=$(aws cloudformation describe-stacks --region $REGION --stack-name BedrockMonitor-Edge \
  --query "Stacks[0].Outputs[?OutputKey=='CloudFrontDomain'].OutputValue" --output text)

# 0. 배포 전 조건 — 0-1과 0-2가 둘 다 맞기 전에는 배포하지 않는다
# 0-1. Service Quotas의 적용값이 0보다 큰지 — 교차 리전 할당량은 호출하는 리전의 것이 적용된다
#   US 채널(us-east-1에서 호출)
aws service-quotas get-service-quota --service-code bedrock --quota-code L-490FC1B8 --region us-east-1 \
  --query 'Quota.[QuotaName, Value]' --output text
#   Global 채널(서울에서 호출)
aws service-quotas get-service-quota --service-code bedrock --quota-code L-1A0A5807 --region $REGION \
  --query 'Quota.[QuotaName, Value]' --output text
# 기댓값: 두 값 모두 0보다 크다. 2026-12-12에는 둘 다 0이었다(AWS 기본값은 각각 2,000,000, 둘 다 조정 가능, 변경 요청 이력 없음).
#   0이면 그 리전의 Service Quotas에서 상향을 요청하고(콘솔 또는 aws service-quotas request-service-quota-increase, 요청 값은
#   사용자가 정한다) 승인된 뒤에 다시 확인한다. 서울의 L-1A0A5807 항목은 2026-12-11 22:18 UTC에는 없었고 2026-12-12 02:24 UTC에
#   있었다. us-east-1에도 같은 코드의 항목이 있지만(적용값 0) us-east-1에서 Global 프로파일을 호출할 때의 할당량이라 이 프로젝트의
#   채널과는 관계가 없다.

# 0-2. 세 채널의 단건 호출이 200인지 (Mantle us-east-1 포함)
#   2026-12-11 확인과 같은 방식이다: 호스트 IAM 자격으로 만든 단기 Bedrock 토큰(Bearer), Responses API 스트리밍.
#   openai와 aws-bedrock-token-generator가 설치된 Python으로 실행한다(backend/requirements.txt). 운영 장기 키는 쓰지 않는다.
python3 - <<'PY'
from aws_bedrock_token_generator import provide_token
from openai import APIStatusError, OpenAI

CHANNELS = [
    ("Global",    "ap-northeast-2", "https://bedrock-runtime.ap-northeast-2.amazonaws.com/openai/v1", "global.openai.gpt-6.3-astra"),
    ("US",        "us-east-1",      "https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1",      "us.openai.gpt-6.3-astra"),
    ("us-east-1", "us-east-1",      "https://bedrock-mantle.us-east-1.api.aws/openai/v1",             "openai.gpt-6.3-astra"),
]
for label, region, base_url, model in CHANNELS:
    client = OpenAI(api_key=provide_token(region=region), base_url=base_url, max_retries=0, timeout=90)
    try:
        stream = client.responses.create(model=model, input="Hello!", stream=True)
        text = "".join(e.delta for e in stream if e.type == "response.output_text.delta")
        print(label, 200, repr(text[:40]))
    except APIStatusError as exc:
        print(label, exc.status_code, str(exc)[:160])
PY
# 기댓값: 세 줄 모두 200. 2026-12-11과 2026-12-12에는 세 줄 모두 429였다 — Global과 US는 "Too many tokens, please wait before trying again.",
#   Mantle us-east-1은 "Rate limit exceeded: tpm (InputTokens)". Mantle은 적용된 할당량이 0이 아닌데도(입력 L-69D02AF3 1,000,000,
#   출력 L-847533F4 100,000 TPM) 429였으므로 0-1이 맞아도 이 호출로 따로 확인한다. 같은 날 GPT 6.2 Astra 세 채널은 같은 방식으로 모두 200이었다.
#   한 줄이라도 200이 아니면 배포하지 않는다.

# --- 여기부터는 0번이 맞은 뒤, §2와 §3으로 이미지와 두 스택을 배포한 다음에 본다 ---

# 1. 작업 정의 — 새 env가 있는지(backend와 스케줄 7개)
for td in $(aws ecs describe-services --cluster bedrock-monitor --services backend --region $REGION --query 'services[0].taskDefinition' --output text) \
  $(for n in $(aws scheduler list-schedules --region $REGION --query 'Schedules[?starts_with(Name, `BedrockMonitor`)].Name' --output text); do
      aws scheduler get-schedule --name $n --region $REGION --query 'Target.EcsParameters.TaskDefinitionArn' --output text; done); do
  aws ecs describe-task-definition --task-definition $td --region $REGION \
    --query 'length(taskDefinition.containerDefinitions[0].environment[?contains(name, `GPT_63`)])' --output text
done
# 기댓값: 줄마다 1

# 2. 카탈로그 — /status 56, /api/models 56, 새 id 3개
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq '{expected_model_count}'
curl -s "https://$CF_DOMAIN/api/models" | jq '[length, ([.[] | select(.id | test("gpt-6\\.3-astra"))] | length)]'
# 기댓값: expected_model_count 56, [56, 3]

# 3. 첫 새 AutoProber 회차(5분) 뒤 — 56행, OpenAI 30행, GPT-6.3 Astra 3채널 success
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '{n: length,
  groups: (group_by(.model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end)
           | map({(.[0].model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end): length}) | add),
  openai: ([.[] | select(.model_id | startswith("openai:")) | .model_id | split(":")[1]] | group_by(.) | map({(.[0]): length}) | add)}'
# 기댓값: n 56, groups {"anthropic": 7, "bedrock": 19, "openai": 30}, openai {"global": 11, "us": 8, "us-east-1": 11}
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq '[.[] | select(.model_id | test("gpt-6\\.3-astra"))
  | {model_id, model_name, status, error_message: (.error_message // "" | .[0:160])}]'
# 기댓값: 3행, status "success"
#   openai:global:global.openai.gpt-6.3-astra   "OpenAI GPT 6.3 Astra (Global)"
#   openai:us:us.openai.gpt-6.3-astra           "OpenAI GPT 6.3 Astra (US)"
#   openai:us-east-1:openai.gpt-6.3-astra       "OpenAI GPT 6.3 Astra (us-east-1)"
#   0-2는 단기 토큰으로 한 확인이고 운영은 장기 키(OPENAI_API_KEY)로 호출한다. GPT 6.2 때는 운영 키의 첫 회차에 Mantle us-east-1 채널이
#   401 "Your subscription to the model is being set up"과 timeout이었고 다음 회차부터 success였다(§5-16의 2번, ADR-039).
#   이번에도 같은 과도 상태가 있을 수 있으니 401이나 timeout은 두 번째 회차까지 본다.
#   오류가 429면 할당량 문제다 — troubleshooting.md "GPT 6.3 Astra 세 채널 429: 할당량 0"을 본다.

# 4. GPT on AWS 벤치 — 배포 뒤 첫 15분 사이클
aws logs tail /ecs/gptbench --since 20m --region $REGION | grep -E 'GPT bench (lanes|lane done|cycle)'
curl -s "https://$CF_DOMAIN/api/gptbench/latest" | jq '{n: (.channels | length), first: [.channels[:3][].model_name]}'
# 기댓값: "cycle start: 26 channels x 10 runs", "GPT bench lanes: cris=17 mantle-us-east-1=9", "lane done" 두 줄,
#   "cycle done: rows=260 errors=0 skipped=none"(GPT_BENCH_RUNS 10).
#   latest는 시작 후 14분이 지난 사이클만 돌려주므로 배포 직후 약 15분은 이전 사이클(23채널)이다. 그 뒤 n 26,
#   first는 GPT 6.3 Astra 3채널(Global, US, us-east-1 순, fam_rank 0).
#   GPT 6.3 Astra는 _BENCH_SPECS의 끝이라 갈래가 데드라인(780초)을 넘기면 이 채널부터 skipped에 나온다.
#   cris 갈래가 15채널에서 17채널이 된다. 14채널일 때 갈래 소요는 중앙값 381초, 최대 539초였다. "lane done"의 cris elapsed를 본다.

# 5. PricingSync 수동 1회 — §5-5의 2번과 같은 명령(SCHED, FAM, NETCFG, run-task)
aws logs tail /ecs/pricingsync --since 15m --region $REGION | grep -E 'pricing_sync_runner:|long-context price below'
# 기댓값: "pricing_sync_runner: 67 active channels"(56 + OpenAI 공식 가격 11), pending=0, errors=0.
#   GPT-6.3 Astra 오퍼(offer-o2oyxix362ndg)는 긴 컨텍스트가 정상값이라 새 WARNING이 없다(GPT-6.1 Sol WARNING은 v2.32.0과 같이 정상).

# 6. /api/pricing — families 20, models 56, references 23, GPT 6.3 Astra 셀, 변경 목록의 신규 채널 4건(한 번만)
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{families: (.families | length), models: (.models | length),
  references: (.references | length), kinds: ([.references[].kind] | group_by(.) | map({(.[0]): length}) | add),
  openai: [.families[] | select(.provider == "openai") | .family_key],
  astra63: (.families[] | select(.family_key == "gpt-6.3-astra") | {list: (.tiers.openai_list | {input, output}),
    global: (.tiers.global | {input, output, long}), us: (.tiers.us | {input, output}), in_region: [.tiers.in_region[] | {regions, input, output}]}),
  added: ([.changes.items[]? | select(.kind == "channel" and .before == null)] | length)}'
# 기댓값: families 20, models 56, references 23, kinds {"agreement_offer": 18, "anthropic_doc": 1, "openai_doc": 1, "price_list": 3},
#   openai ["gpt-6.3-astra", "gpt-6.2-astra", "gpt-6.2-sol", "gpt-6.1-sol", "gpt-6.1-terra", "gpt-6-astra", "gpt-6-sol", "gpt-6-luna",
#           "gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna"],
#   astra63 list {8, 40}, global {8, 40, long {16, 60, 0.8, 20}}, us {8.8, 44}, in_region [{["us-east-1"], 8.8, 44}]
#     (GPT 6.2 Astra와 같은 단가),
#   added — 배포 뒤 첫 동기화가 새 채널이 없던 스냅샷과 비교하므로 4건(3채널 + openai-list:gpt-6.3-astra)이
#   한 번 나오고 그다음 동기화부터는 없다. 60초 캐시가 있으니 런 뒤 1분 지나 확인한다.

# 7. ExplorerVerify — 다음 스케줄 런(18:00 UTC) 또는 §5-12의 2번 수동 1회 뒤
curl -s "https://$CF_DOMAIN/api/explorer/latest" | jq '{models: (.models | length), examples: ([.models[].examples[]] | length)}'
# 기댓값: models 56, examples 92(새 3채널은 Responses 예제 1건씩)

# 8. ParityRun — 다음 12시간 런 뒤: GPT 6.3 Astra 3채널이 패리티 행으로 들어온다(런마다 3행 추가)
```

- **조건 전에 배포하면**(코드에서 읽은 것이고 운영에서 본 것은 아니다): AutoProber는 429를 일시 오류로 보고 2, 4, 8초 간격으로 세 번
  다시 호출한 뒤 오류 행을 남긴다(`_should_retry_probe`). 벤치는 채널마다 11호출이 429로 끝난다. 대시보드의 확인 필요 수가 3 늘고
  `/reliability`의 GPT 6.3 Astra 성공률이 0%가 된다.
- **배포 뒤 처음 측정할 것**: 지연 시간, 벤치 요청 형태(둘째 호출의 `cached_tokens`), 패리티 reasoning 형태(`reasoning_tokens`).
  `reasoning_tokens`가 0보다 크면 `backend/parity/catalog.py`의 `_REASONING_MARKERS`를 고친다(지금은 `gpt-6` 미포함 규칙 그대로다).
- 화면 확인(Playwright, KO/EN, 390px): 대시보드 카드 56장(GPT 6.3 Astra 묶음이 Ergo 1.0 다음, GPT 6.2 Astra 앞), 추세 차트의 GPT 6.3 Astra
  연두 3색(Global `#9dff00` 실선, US `#ddf1c6` 파선, us-east-1 `#4d7000` 일점쇄선), `/gpt-on-aws` 26채널과 GPT 6.x 세대 여덟 열
  (1479px까지 3 + 3 + 2, 1480px부터 4 + 4 — 첫 줄 GPT 6.3 Astra, 6.2 Astra, 6.2 Sol, 6.1 Sol, 둘째 줄 6.1 Terra와 GPT 6 세대), 벤치 범례의
  6.3 Astra 짧은 파선 둘 묶음, `/pricing` OpenAI 표 첫 행(패밀리 20개)과 변경 배너의 신규 채널 4건, `/models` 카드 56장,
  `/parity`(다음 12시간 런부터), `/reliability`, `/cost`, `/efficiency`, `/analysis`의 새 3채널. Claude 화면(`/claude-features`, `/prompts`)은 그대로다.
- AutoProber 한 사이클의 OpenAI 호출이 27회에서 30회가 된다. 벤치 추가 비용은 캐시 읽기 단가 기준 추정으로 하루 약 $79다
  (GPT 6.2 Astra와 단가가 같다). 줄이려면 `gptbench._BENCH_SPECS`의 마지막 줄을 빼거나 `GPT_BENCH_RUNS`를 낮춘다.
  시간당 CP 호출과 Claude API Features 셀 수는 그대로다.
- README의 아키텍처 그림과 인포그래픽(`docs/images/architecture/`)은 2026-12-19에 v2.48.0 운영 기준(54채널, 패밀리 19개)으로
  다시 만들었고 GPT 6.3 Astra는 없다. 운영 구성을 표현한
  그림이므로 이 배포가 끝난 뒤에 `scripts/readme-art/build.sh`로 다시 만든다. 인포그래픽은 패밀리 행이 20개가 되어 행 높이를 다시 맞춘다.
- **배포를 마치면 문서의 미배포 문구를 고친다.** 문서는 코드 기준 수치(v2.47.0은 56채널, v2.48.0은 57채널)와 운영
  수치(2026-12-19부터 54채널)를 함께 적고 "GPT 6.3 Astra env를 아직 배포하지 않았다"는 문장을 여러 파일에 두었다. 이 env를 배포하면
  아래 명령으로 찾아 운영 상태 문단
  (README, `docs/architecture.md`, `CLAUDE.md`)과 운영 수치를 따로 적은 줄을 지우거나 고치고, 측정한 지연 시간과 배포 기록
  (`docs/reviews/`)을 더한다. v2.48.0의 미배포 문장과 운영 수치(53채널)는 2026-12-19 배포(§5-21) 뒤에 고쳤고
  GPT 6.3 Astra의 미배포 문장은 남겼다.
  `grep -rnE "not deployed|is deployed|아직 배포하지 않|배포하기 전까지|배포 전인 운영|배포 전이라|미배포" --include=*.md . | grep -vE "node_modules|CHANGELOG|docs/(reviews|decisions)"`
- 롤백 지점은 배포 직전에 운영 중인 이미지다. 2026-12-19 현재는 v2.48.0 이미지(`v64a9bee`)를 env가 없는 v2.46.1의 `cdk/`로 배포한
  상태다. 태그와 digest는 배포 전에 `rollback.md` "배포 전 롤백 포인트 기록"대로 적어 둔다.
  v2.47.0은 CDK env를 더한 릴리스라 env를 되돌릴 때는 v2.46.1 tag의 `cdk/`로 배포한다(`rollback.md` "v2.47.0에서 v2.46.1로 되돌릴 때").

### 5-21. v2.48.0 배포 경로와 확인 (Claude Opus 5.5 서울 In-Region)

**2026-12-19에 배포했다(UTC 00:01:45부터 00:05:27까지).** 사용자가 2026-12-18에 "커밋, 푸쉬, 배포. GPT 6.3 Astra는 대기 합니다."라고
지시했다. 운영은 v2.48.0, 54채널이다(Bedrock 20, CP 7, OpenAI 27). 이미지 태그는 `v64a9bee`이고 브랜치 `feat/claude-opus-5-5-seoul`에서
빌드했다(backend는 커밋 `64a9bee`, frontend는 `frontend/` 트리가 같은 한 커밋 앞 `2b1425b`). 배포할 때는 main 병합과 태그가 없었고 같은 날 PR #94로 main에 병합했다(태그는 만들지 않았다). 실행한 경로는 아래 표의 셋째 행이고 배포 기록은
`docs/reviews/2026-12-19-v248-deployment.md`에 있다. 배포 직후 `/api/models`가 54개였고 그중 서울 키가 1개, GPT 6.3 Astra 키가 0개였다.

아래 기댓값은 코드와 테스트에서 읽은 값이다. 배포 뒤에 운영에서 확인한 결과는 배포 기록에 있다. 배포하기 전인 2026-12-18에 서울에서 직접 호출해 확인한 것은 다음이다(ADR-044): `list-foundation-models`의 ON_DEMAND
표시, `converse_stream`, `converse`, `invoke_model` 각 200, temperature 400, forced `tool_choice`(tool, any) 400과 auto 200, 패리티 프로브의 구조화 출력 4셀
(`json_schema`, `strict_tool_use`, converse와 invoke_model) supported.

**v2.48.0의 변경**: 서울 in-region 채널 `bedrock:ap-northeast-2:anthropic.claude-opus-5-5`(라벨
`Bedrock Claude Opus 5.5 (ap-northeast-2)`) 한 개를 더한다. 리전이 키에 있어 새 env가 없고 IAM도 바뀌지 않는다(두 역할 모두
`arn:aws:bedrock:*::foundation-model/*`). CDK 리소스와 DB 스키마 변경도 없다. 배포하는 것은 backend와 frontend 이미지이고, §2대로
immutable tag(`v<epoch>`)로 push한 뒤 digest를 고정해 배포한다. backend 기동 seed가 이 채널의 단가 행 한 개를 추가한다.
AWS 발표(2026-12-18)와 같은 날의 사용자 요청, 자세히는 ADR-044.

**v2.47.0 위에 있는 릴리스다**: v2.48.0 코드에는 env를 배포하지 않은 v2.47.0이 들어 있다. 현재 `cdk/`에 v2.47.0의 env
(`BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID`)가 있어서 v2.48.0 이미지를 현재 `cdk/`로 배포하면 GPT 6.3 Astra 3채널도 함께 등록된다. §5-20은 그
3채널을 할당량이 생길 때까지 배포하지 않도록 했다. 그래서 배포 전에 적어 둔 경로가 둘이었고 2026-12-19에는 GPT 6.3 Astra를 대기하라는 지시에 맞춰 셋째 경로로 배포했다.
**앞의 두 경로는 실행한 적이 없다.**

| 경로 | 방법 | 배포 뒤 활성 채널 |
|---|---|---|
| 함께 배포 (실행한 적 없음) | §5-20의 0번 조건이 맞은 뒤 v2.48.0 이미지를 digest 고정 CDK(`BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`, §3 경고)로 배포한다. §5-20의 확인도 함께 한다 | 57 (Bedrock 20, CP 7, OpenAI 30) |
| 서울 채널 먼저 (실행한 적 없음) | v2.48.0 이미지만 §2-1 경로로 배포한다(backend와 frontend 서비스, 스케줄 태스크 7개의 task def를 복사해 다시 등록). task def에 GPT 6.3 Astra env가 없어 그 3채널은 오류 없이 등록되지 않는다. 나중에 §5-20대로 CDK를 배포하면 57채널이 된다 | 54 (Bedrock 20, CP 7, OpenAI 27) |
| v2.46.1 `cdk/`로 CDK 배포 (2026-12-19 실행) | v2.48.0 이미지를 digest 고정 CDK(`BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`)로 배포하되 `cdk/`는 v2.46.1의 것(커밋 `0592668`)을 쓴다. 그 `cdk/`에 GPT 6.3 Astra env가 없어 그 3채널은 등록되지 않는다. `cdk diff`의 변경은 task def 9개(backend, frontend, 스케줄 태스크 7개)의 이미지 교체뿐이었다. 나중에 §5-20대로 현재 `cdk/`를 배포하면 57채널이 된다 | 54 (Bedrock 20, CP 7, OpenAI 27) |

§5-20의 0번 조건이 맞기 전에 현재 `cdk/`로 CDK를 배포하면 GPT 6.3 Astra 3채널이 회차마다 오류 행만 남긴다. 함께 배포하면 §5-20의 기댓값은 이 채널만큼
달라진다: 2번 57, 3번 n 57과 `"bedrock": 20`, 5번 `68 active channels`, 6번 models 57과 신규 채널 5건(families 20, references 23은 그대로),
7번 models 57과 examples 95, 화면 확인의 카드 57장. 서울 채널 먼저 경로의 수치(54, 64, 92)는 v2.46.1 수치에 이 채널을 더해 계산한 값이다.
2026-12-19에 실행한 셋째 경로도 GPT 6.3 Astra env 없이 이미지만 바꾸므로, 아래에서 "(서울 채널 먼저)"로 적은 기댓값이 그대로 적용된다.

**GPT 6.3 Astra를 대기하는 동안의 CDK 배포**: 현재 `cdk/`로 `BedrockMonitor-AppServices`나 `BedrockMonitor-Scheduler`를 배포하면 배포하는
이유와 상관없이 GPT 6.3 Astra env도 함께 배포된다. 대기하는 동안 CDK 배포가 필요하면 v2.46.1의 `cdk/`(커밋 `0592668`)를 쓰거나 §5-20의
0번 조건을 먼저 확인한다.

```bash
REGION=ap-northeast-2
CF_DOMAIN=$(aws cloudformation describe-stacks --region $REGION --stack-name BedrockMonitor-Edge \
  --query "Stacks[0].Outputs[?OutputKey=='CloudFrontDomain'].OutputValue" --output text)
KEY=bedrock:ap-northeast-2:anthropic.claude-opus-5-5

# 0. 배포 전 확인. 2026-12-19 배포 직전에 두 명령을 실행했다(0-1은 ON_DEMAND와 INFERENCE_PROFILE, 0-2는 200이고 첫 토큰까지 493 ms.
#    0-2는 첫 토큰 시각을 측정하는 줄을 더한 형태로 실행했다).
# 0-1. 서울에서 FM이 온디맨드인지
aws bedrock list-foundation-models --region $REGION --by-provider anthropic \
  --query "modelSummaries[?modelId=='anthropic.claude-opus-5-5'].inferenceTypesSupported[]" --output text
# 기댓값: ON_DEMAND가 있다. 2026-12-18에는 ON_DEMAND와 INFERENCE_PROFILE이었다. 2026-09-30에는 ON_DEMAND가 아니었다(ADR-031).

# 0-2. converse_stream 단건 호출이 200인지 (boto3가 설치된 Python, 호스트 IAM 자격. temperature는 보내지 않는다)
python3 - <<'PY'
import boto3
from botocore.exceptions import ClientError

rt = boto3.client("bedrock-runtime", region_name="ap-northeast-2")
try:
    r = rt.converse_stream(modelId="anthropic.claude-opus-5-5", inferenceConfig={"maxTokens": 64},
                           messages=[{"role": "user", "content": [{"text": "Reply with the single word: pong"}]}])
    text = "".join(e["contentBlockDelta"]["delta"].get("text", "") for e in r["stream"] if "contentBlockDelta" in e)
    print(200, repr(text[:40]))
except ClientError as exc:
    print(exc.response["ResponseMetadata"]["HTTPStatusCode"], exc.response["Error"]["Message"][:160])
PY
# 기댓값: 200. 2026-12-18에는 200이었고 첫 토큰까지 467 ms였다(한 번 호출한 값). 200이 아니면 배포하지 않는다.
# 함께 배포하는 경로면 §5-20의 0번도 여기서 확인한다.

# --- 여기부터는 이미지를 배포한 다음에 본다 ---

# 1. 카탈로그 — 새 키가 있는지
curl -s "https://$CF_DOMAIN/api/models" | jq --arg k "$KEY" '[length, ([.[] | select(.id == $k)] | length)]'
# 기댓값: [57, 1](함께 배포) 또는 [54, 1](서울 채널 먼저). 2026-12-19 배포 직후에는 [54, 1]이었다.

# 2. 다음 AutoProber 회차(5분) 뒤 — 새 채널의 행
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq --arg k "$KEY" '{n: length, seoul: [.[] | select(.model_id == $k)
  | {model_name, status, error_message: (.error_message // "" | .[0:160])}]}'
# 기댓값: n 57 또는 54, seoul 1행 {"model_name": "Bedrock Claude Opus 5.5 (ap-northeast-2)", "status": "success", "error_message": ""}

# 3. 단가 — 기동 seed 행 한 개를 다음 PricingSync(12시간 주기, 또는 §5-5의 2번 수동 1회)가 확인한다
aws logs tail /ecs/pricingsync --since 15m --region $REGION | grep -E 'pricing_sync_runner:'
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{pending_review, opus55: (.families[] | select(.family_key == "claude-opus-5-5")
  | {global: (.tiers.global | {input, output}), us: (.tiers.us | {input, output}),
     in_region: [.tiers.in_region[] | {regions, input, output, cache_write_1h}]})}'
# 기댓값: "pricing_sync_runner: 68 active channels"(함께 배포, 57 + OpenAI 공식 가격 11) 또는 64(서울 채널 먼저, 54 + 10), pending=0, errors=0.
#   pending_review 0, opus55 global {4, 20}, us {4.4, 22}, in_region [{["ap-northeast-2"], 4.4, 22, 8.8}]
#   오퍼(offer-7sp77cpl4rveu)는 2026-12-18부터 리전 접두가 없는 10개 항목이고, 이 채널은 그 Standard 값(US 채널과 같은 값)을 읽는다.
#   첫 동기화 뒤 변경 목록에 이 채널이 신규 채널로 한 번 나온다(§5-20의 6번과 같은 이유). 60초 캐시가 있으니 런 뒤 1분 지나 확인한다.

# 4. ParityRun — 다음 12시간 런 뒤: 이 채널이 패리티 행으로 들어온다(converse와 invoke_model, 40셀 중 23셀 프로빙).
#   forced tool_choice는 기존 "opus-5-5" 마커로 auto로 대체된다. 구조화 출력 셀(json_schema, strict_tool_use)은 2026-12-18에
#   parity.runner._execute로 converse와 invoke_model에서 한 번씩 호출했고 네 셀 모두 supported였다. 서울 Opus 5와 Sonnet 5는
#   2026-10-20에 unsupported였으므로(backend/parity/CLAUDE.md) 서울 세 행 중 이 행만 supported인 것이 기댓값이다.
#   2026-12-19에 개발 호스트에서 프로브 23셀을 parity.runner._execute로 한 번씩 실행했다(운영 DB에는 쓰지 않았다). converse는 지원 8,
#   미지원 1(count_tokens), invoke_model은 지원 9, 미지원 5(count_tokens, web_search, computer_use, url_sources, code_execution), broken 0이다.
#   운영 ParityRun의 이 행은 배포 뒤 첫 정기 런에서 처음 본다(2026-12-19 배포 때는 아직 실행되지 않았다).

# 5. ExplorerVerify — 다음 스케줄 런(18:00 UTC) 또는 §5-12의 2번 수동 1회 뒤
curl -s "https://$CF_DOMAIN/api/explorer/latest" | jq --arg k "$KEY" '{models: (.models | length),
  examples: ([.models[].examples[]] | length), seoul: [.models[$k].examples[]? | {api: .api_id, r: .result.status}]}'
# 기댓값: models 57, examples 95(함께 배포) 또는 models 54, examples 92(서울 채널 먼저),
#   seoul 3건(converse, invoke_model, messages). 2026-12-19 배포 뒤 수동 run 45에서 models 54, examples 92, 서울 3건 모두 passed였다.
```

- 화면 확인(Playwright, KO/EN, 390px): 대시보드의 Claude Opus 5.5 묶음에 넷째 카드(US 카드 다음), 추세 차트의 장미색 `#ff3385` 일점쇄선,
  `/models`의 서울 카드 배지 "In-Region"과 엔드포인트 `bedrock-runtime.ap-northeast-2.amazonaws.com`, `/pricing` Claude 표 Claude Opus 5.5 행의
  In Region 칸(ap-northeast-2, $4.40과 $22), `/reliability`와 `/cost`의 `Bedrock ap-northeast-2` 채널, 수동 프로브 모델 선택의
  "Bedrock Anthropic (ap-northeast-2)" 묶음 3개 모델. `/gpt-on-aws`와 `/claude-features`는 v2.47.0과 같다.
  GPT 6.3 Astra env 없이 배포한 운영(2026-12-19)에서는 `/gpt-on-aws`에 빈 "GPT 6.3 Astra" 컬럼과 "26개 채널" 설명이 표시된다. 빈 컬럼은
  운영 화면에서 확인했고 장애가 아니다(`troubleshooting.md` "GPT on AWS 벤치 카드 누락"의 증상).
- AutoProber 한 사이클의 Bedrock 호출이 한 번 늘어난다. CP 호출 수, 벤치 채널 수, Claude API Features 셀 수는 그대로다.
- v2.48.0의 미배포 문장과 운영 수치는 2026-12-19 배포 뒤에 고쳤다(§5-20의 "문서의 미배포 문구를 고친다" 항목). GPT 6.3 Astra env의
  미배포 문장은 남겼다.
- 롤백은 배포 직전 이미지 digest를 다시 배포하는 것이다. 2026-12-19 배포의 롤백 포인트는 v2.46.1 이미지 `v0592668`
  (backend `sha256:cd60003c…7a1c5`, frontend `sha256:fc87ffce…3e31a`)이고 v2.46.1 tag의 `cdk/`로 배포한다
  (`rollback.md` "v2.48.0을 되돌릴 때").

### 5-22. v2.48.1 배포 경로와 확인 (추이 그래프 표시 변경, frontend 이미지만)

**2026-12-19에 배포했다(UTC 07:23:03부터 07:25:24까지).** 사용자가 같은 날 "측정 규칙은 그대로 두고 표시만 바꾸는 것"을 선택하고
"푸쉬, 배포"라고 지시했다. 바뀐 코드가 `frontend/`뿐이라 frontend 이미지(`v47c4256`)만 빌드해 배포했다. backend 서비스와 예약 태스크 7개는
v2.48.0 이미지 `v64a9bee` 그대로다. 배포 기록은 `docs/reviews/2026-12-19-v2481-deployment.md`에 있다.

frontend만 바뀐 릴리스는 아래 순서로 배포한다. backend 이미지를 빌드하지 않으므로 그날의 최신 SDK가 설치되는 일이 없고 수집 경로를 건드리지 않는다.
backend 코드가 한 줄이라도 바뀌었으면 이 경로를 쓰지 않고 두 이미지를 함께 배포한다(`git diff <운영 backend 커밋> HEAD -- backend/`로 확인한다.
2026-12-19에는 `backend/main.py`의 버전 문자열 한 줄이었다).

```bash
REGION=ap-northeast-2
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
TAG="v$(git rev-parse --short HEAD)"

# 1. frontend 이미지만 빌드해 push한다(§2-(b)의 Frontend 부분, RUM build arg 포함). 깨끗한 트리는 git archive로 꺼낸다.
# 2. backend는 운영 중인 이미지 URI 그대로, frontend만 새 digest
BE_TD=$(aws ecs describe-services --cluster bedrock-monitor --services backend --region $REGION \
  --query 'services[0].taskDefinition' --output text)
BE_URI=$(aws ecs describe-task-definition --task-definition "$BE_TD" --region $REGION \
  --query 'taskDefinition.containerDefinitions[0].image' --output text)
FE_DIGEST=$(aws ecr describe-images --repository-name bedrock-monitor-frontend --image-ids imageTag=$TAG \
  --region $REGION --query 'imageDetails[0].imageDigest' --output text)
FE_URI="$ACCOUNT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-frontend:$TAG@$FE_DIGEST"

# 3. GPT 6.3 Astra를 대기하는 동안은 v2.46.1의 cdk/(커밋 0592668)에서 실행한다(§5-21)
npx cdk diff --exclusively BedrockMonitor-AppServices BedrockMonitor-Scheduler --no-change-set \
  -c backendImage="$BE_URI" -c frontendImage="$FE_URI"
# 기댓값: AppServices는 Frontend/TaskDef의 Image 한 줄, Scheduler는 "There were no differences".
#   먼저 frontend도 운영 URI로 넣어 두 스택 모두 차이가 없는지 기준을 확인한다.
npx cdk deploy --exclusively BedrockMonitor-AppServices --require-approval never \
  -c backendImage="$BE_URI" -c frontendImage="$FE_URI"

# 4. 확인: frontend 작업 정의의 리비전이 하나 올라가고 backend와 스케줄 7개의 이미지는 그대로다
aws ecs describe-services --cluster bedrock-monitor --services backend frontend --region $REGION \
  --query 'services[].[serviceName,taskDefinition,deployments[0].rolloutState]' --output text
```

- 2026-12-19 결과: `cdk diff`는 `Frontend/TaskDef` 이미지 교체 한 건, 스택 142초, frontend `:109`에서 `:110`, backend `:104` 그대로,
  스케줄 7개의 이미지 그대로. CloudFront `/*`를 무효화했다.
- 화면 확인(헤드리스 Chromium): 헤더 `v2.48.1`. 대시보드 `?hours=24&models=all`에서 TTFT, 응답속도, TPS 그래프의 선 개수와 끊긴 채널 수가
  같다(2026-12-19에는 세 그래프 모두 선 54개가 61개로 나뉘었고 끊긴 채널은 호출 실패가 있던 4개였다). `.recharts-line-curve`의 `d` 속성에서
  `M`의 수가 선이 나뉜 개수다. 그래프 아래 문구는 "출력 한도를 추론에 모두 써서 본문 없이 끝난 응답은…"으로 시작한다.
- 이 배포 뒤 운영은 frontend와 backend의 이미지 태그가 다르다. 다음 CDK 배포에서는 §3 경고 블록의 확인 명령으로 두 URI를 서비스에서 읽는다.
- 롤백은 배포 직전 frontend digest(`v64a9bee`, `sha256:5c52cc1d…8758d`)를 같은 명령으로 다시 배포하는 것이다(`rollback.md` "v2.48.1을 되돌릴 때").

### 5-23. v2.49.0 배포 경로와 확인 (Claude Opus 5.6, Claude Sonnet 5.6)

**2026-12-22에 첫째 경로로 배포했다(UTC 02:16:30부터 02:20:00까지, 이미지 `v882cb10`).** 병합 전 브랜치 `feat/claude-sonnet-opus-5-6`에서 배포했다.
아래 1, 2, 3, 4, 6번은 운영 결과가 기댓값과 같았다. 5번(FeaturesVerify)과 7번(ParityRun)은 배포 기록을 쓸 때 새 리비전의 런이 아직 없었다.
기댓값은 코드와 테스트, 2026-12-21의 개발 호스트 스모크에서 읽은 값이다. 배포 기록은 `docs/reviews/2026-12-22-v249-deployment.md`에 있다.

**v2.49.0의 변경**: 채널 6개를 더한다(ADR-045). `global.anthropic.claude-opus-5-6`, `us.anthropic.claude-opus-5-6`, `anthropic:claude-opus-5-6`,
`global.anthropic.claude-sonnet-5-6`, `us.anthropic.claude-sonnet-5-6`, `anthropic:claude-sonnet-5-6`이다. 새 env가 없고 IAM도 바뀌지 않는다
(backend와 스케줄 태스크 역할 모두 `foundation-model/*`과 `inference-profile/*`을 허용한다). CDK 리소스와 DB 스키마 변경도 없다.
backend와 frontend 이미지가 둘 다 바뀌므로 §5-22의 frontend 전용 경로는 쓰지 않는다. backend 기동 seed가 6채널의 단가 행을 추가한다.
Claude Platform on AWS 2채널은 `/v1/models` 탐색으로 등록되므로 backend가 새 이미지로 기동한 뒤에 `/api/models`에 나온다.

**GPT 6.3 Astra는 계속 대기한다**: 2026-12-21 21:42 UTC에 §5-20의 0번을 다시 확인했다. 적용 할당량 `L-490FC1B8`(us-east-1)과 `L-1A0A5807`(서울)이
0이고 증가 요청 이력이 없다. Global, US, Mantle us-east-1 단건 호출은 모두 429였고 같은 방법의 GPT 6.2 Astra 세 채널은 200이었다.
그래서 v2.49.0도 §5-21의 셋째 경로로 배포한다.

| 경로 | 방법 | 배포 뒤 활성 채널 |
|---|---|---|
| v2.46.1 `cdk/`로 CDK 배포 (권고) | v2.49.0 이미지 두 개를 §2대로 immutable tag로 push하고 digest를 고정해 `BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`를 배포한다. `cdk/`는 v2.46.1의 것(커밋 `0592668`)을 쓴다. `cdk diff`의 기댓값은 task def 9개(backend, frontend, 스케줄 태스크 7개)의 이미지 교체뿐이다 | 60 (Bedrock 24, CP 9, OpenAI 27) |
| 함께 배포 | §5-20의 0번 조건이 맞은 뒤 현재 `cdk/`로 같은 두 스택을 배포한다. GPT 6.3 Astra 3채널이 함께 등록되고 §5-20의 확인도 한다 | 63 (Bedrock 24, CP 9, OpenAI 30) |

아래 기댓값은 첫째 경로의 값이다. 함께 배포하면 1번 63, 2번 n 63과 `"openai": 30`, 3번 `74 active channels`, 4번 families 22와 models 63,
references 25(`agreement_offer` 20), 6번 models 63과 examples 109, 7번 2,720셀로 읽는다.

```bash
REGION=ap-northeast-2
CF_DOMAIN=$(aws cloudformation describe-stacks --region $REGION --stack-name BedrockMonitor-Edge \
  --query "Stacks[0].Outputs[?OutputKey=='CloudFrontDomain'].OutputValue" --output text)
NEW='(opus|sonnet)-5-6'

# 0. 배포 전 확인
# 0-1. 추론 프로파일 네 개가 ACTIVE인지 (global.은 서울, us.는 us-east-1에서 호출한다)
aws bedrock list-inference-profiles --region $REGION \
  --query "inferenceProfileSummaries[?contains(inferenceProfileId, '5-6')].[inferenceProfileId,status]" --output text
aws bedrock list-inference-profiles --region us-east-1 \
  --query "inferenceProfileSummaries[?contains(inferenceProfileId, '5-6')].[inferenceProfileId,status]" --output text
# 기댓값: 서울에 global.anthropic.claude-opus-5-6과 global.anthropic.claude-sonnet-5-6, us-east-1에 그 둘과 us. 두 개. 모두 ACTIVE.

# 0-2. converse_stream 단건 호출이 200인지 (boto3가 설치된 Python, 호스트 IAM 자격. temperature는 보내지 않는다)
python3 - <<'PY'
import boto3
from botocore.exceptions import ClientError

for region, model in (("ap-northeast-2", "global.anthropic.claude-opus-5-6"), ("ap-northeast-2", "global.anthropic.claude-sonnet-5-6"),
                      ("us-east-1", "us.anthropic.claude-opus-5-6"), ("us-east-1", "us.anthropic.claude-sonnet-5-6")):
    rt = boto3.client("bedrock-runtime", region_name=region)
    try:
        r = rt.converse_stream(modelId=model, inferenceConfig={"maxTokens": 64},
                               messages=[{"role": "user", "content": [{"text": "Reply with the single word: pong"}]}])
        text = "".join(e["contentBlockDelta"]["delta"].get("text", "") for e in r["stream"] if "contentBlockDelta" in e)
        print(model, 200, repr(text[:40]))
    except ClientError as exc:
        print(model, exc.response["ResponseMetadata"]["HTTPStatusCode"], exc.response["Error"]["Message"][:160])
PY
# 기댓값: 네 줄 모두 200. 2026-12-21에는 모두 200이었고 첫 토큰까지 0.91초에서 1.27초였다(각 한 번 호출한 값).
#   200이 아닌 채널이 있으면 배포하지 않는다. 그 채널은 회차마다 오류 행만 남긴다.

# 0-3. backend 이미지를 빌드한 뒤 ECR에 push하기 전에 이미지 안에서 전체 pytest를 실행한다(Python 3.11).
#   캐시 없는 빌드는 그날의 최신 SDK를 설치한다. 2026-12-19에는 anthropic SDK의 오류 문자열 변경을 이 단계에서 찾았다
#   (docs/reviews/2026-12-19-v248-deployment.md). 개발 호스트의 2,057건 통과는 Python 3.12와 호스트에 설치된 SDK의 결과다.

# 0-4. GPT 6.3 Astra를 대기하는 동안은 v2.46.1의 cdk/(커밋 0592668)에서 diff와 deploy를 실행한다(§5-21).
#   $ACCOUNT, $TAG, $BE_DIGEST, $FE_DIGEST는 §2-(b)와 §2-(c)의 값이다.
BE_URI="$ACCOUNT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-backend-v2:$TAG@$BE_DIGEST"
FE_URI="$ACCOUNT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-frontend:$TAG@$FE_DIGEST"
npx cdk diff --exclusively BedrockMonitor-AppServices BedrockMonitor-Scheduler --no-change-set \
  -c backendImage="$BE_URI" -c frontendImage="$FE_URI"
# 기댓값: task def 9개의 Image 줄만 바뀐다. env나 IAM 변경이 보이면 cdk/가 0592668의 것이 아니다.
npx cdk deploy --exclusively BedrockMonitor-AppServices BedrockMonitor-Scheduler --require-approval never \
  -c backendImage="$BE_URI" -c frontendImage="$FE_URI"

# --- 여기부터는 이미지를 배포한 다음에 본다 ---

# 1. 카탈로그
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq '{expected_model_count, channel_intervals}'
curl -s "https://$CF_DOMAIN/api/models" | jq --arg re "$NEW" '[length, ([.[] | select(.id | test($re))] | length)]'
# 기댓값: expected_model_count 60, channel_intervals {"anthropic": 300}, [60, 6]. 결정 시점의 운영은 54, [54, 0]이었다.
#   [58, 4]이면 Claude Platform on AWS 탐색이 두 id를 등록하지 못한 것이다(/v1/models 응답과 backend 기동 로그를 본다).

# 2. 다음 AutoProber 회차(5분) 뒤. Scheduler 스택을 갱신한 직후 회차는 빠질 수 있으니 그다음 회차로 본다(§3 경고)
curl -s "https://$CF_DOMAIN/api/auto-probe/latest" | jq --arg re "$NEW" '{n: length,
  new: [.[] | select(.model_id | test($re)) | {model_id, model_name, status}],
  groups: (group_by(.model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end)
    | map({(.[0].model_id | split(":")[0] | if . == "anthropic" or . == "openai" then . else "bedrock" end): length}) | add)}'
# 기댓값: n 60, new 6행 모두 status "success", groups {"anthropic": 9, "bedrock": 24, "openai": 27}
#   global.anthropic.claude-opus-5-6     "Bedrock Claude Opus 5.6 (Global)"
#   us.anthropic.claude-opus-5-6         "Bedrock Claude Opus 5.6 (US)"
#   anthropic:claude-opus-5-6            "Anthropic Claude Opus 5.6 (US)"
#   global.anthropic.claude-sonnet-5-6   "Bedrock Claude Sonnet 5.6 (Global)"
#   us.anthropic.claude-sonnet-5-6       "Bedrock Claude Sonnet 5.6 (US)"
#   anthropic:claude-sonnet-5-6          "Anthropic Claude Sonnet 5.6 (US)"
#   5.6 id가 5.5나 5 라벨로 등록되면 안 된다(substring 순서, prober._ANTHROPIC_TARGETS).
#   bedrock 24 = Global 10 + US 11 + 서울 in-region 3. 추론과 코드 생성 워크로드 회차에는 본문 없이 끝난 성공 행이 있을 수 있다(v2.48.1).

# 3. 단가. 기동 seed 6행을 다음 PricingSync(12시간 주기, 또는 §5-5의 2번 수동 1회)가 확인한다
aws logs tail /ecs/pricingsync --since 15m --region $REGION | grep -E 'pricing_sync_runner:'
# 기댓값: "pricing_sync_runner: 70 active channels"(60 + OpenAI 공식 가격 10), "ensure_seed inserted 0 rows"(backend 기동 seed가 먼저
#   6행을 추가했다. PricingSync가 backend 기동보다 먼저 실행됐으면 6이다), pending=0, errors=0.
#   오퍼는 Opus 5.6이 offer-c24yh67zxp4hm, Sonnet 5.6이 offer-fzx3gfvft66rs이고 둘 다 리전 접두가 없는 14개 항목이다(배치 4개는 읽지 않는다).

# 4. /api/pricing. 60초 캐시가 있으니 런 뒤 1분 지나 확인한다
curl -s "https://$CF_DOMAIN/api/pricing" | jq '{last_sync: .last_sync.status, pending_review,
  families: (.families | length), models: (.models | length), references: (.references | length),
  kinds: ([.references[].kind] | group_by(.) | map({(.[0]): length}) | add), order: [.families[0:8][].family],
  new: [.families[] | select(.family_key == "claude-opus-5-6" or .family_key == "claude-sonnet-5-6")
    | {family, cp: (.tiers.cp | {input, output, cache_read}),
       global: (.tiers.global | {input, output, cache_read, cache_write, cache_write_1h}),
       us: (.tiers.us | {input, output, cache_read, cache_write, cache_write_1h})}],
  new_channels: ([.changes.items[] | select(.kind == "channel")] | length)}'
# 기댓값: last_sync "completed", pending_review 0, families 21, models 60, references 24,
#   kinds {"agreement_offer": 19, "anthropic_doc": 1, "openai_doc": 1, "price_list": 3},
#   order ["Claude Fable 5.2", "Claude Fable 5.1", "Claude Opus 5.6", "Claude Opus 5.5", "Claude Opus 5",
#          "Claude Sonnet 5.6", "Claude Sonnet 5.5", "Claude Sonnet 5"],
#   Claude Opus 5.6   cp {4, 20, 0.2},  global {4, 20, 0.2, 5, 8},    us {4.4, 22, 0.22, 5.5, 8.8}
#   Claude Sonnet 5.6 cp {2, 10, 0.1},  global {2, 10, 0.1, 2.5, 4},  us {2.2, 11, 0.11, 2.75, 4.4}
#   new_channels 6(배포 뒤 첫 비교에 한 번만 나온다). 결정 시점의 운영은 families 19, models 54, references 22였다.

# 5. FeaturesVerify. 다음 스케줄 런(17:30 UTC) 또는 §5-1과 같은 run-task 수동 1회 뒤. 수동 런은 Claude Platform on AWS 사용량을 쓴다
curl -s "https://$CF_DOMAIN/api/features/latest" | jq '{cv: .run.catalog_version, n: (.results | length), totals: .run.totals,
  per_model: ([.results[] | select(.model_key == "opus-5-6" or .model_key == "sonnet-5-6")] | group_by(.model_key)
    | map({(.[0].model_key): (group_by(.status) | map({(.[0].status): length}) | add)}) | add),
  mantle: ([.results[] | select((.model_key == "opus-5-6" or .model_key == "sonnet-5-6") and .surface == "mantle") | .status] | unique),
  inconclusive: [.results[] | select((.model_key == "opus-5-6" or .model_key == "sonnet-5-6") and .status == "inconclusive")
    | "\(.model_key) \(.feature) \(.surface)"],
  catalog_changes: ([.changes[] | select(.kind == "catalog")] | length)}'
# 기댓값: cv "2026-12-21", n 1755(프로브 1,308 + 사전판정 447),
#   per_model 두 모델 모두 {"inconclusive": 2, "not_applicable": 62, "skipped": 3, "supported": 99, "unsupported": 29}(195셀),
#   mantle ["not_applicable"], inconclusive 4건(두 모델의 effort와 extended_thinking, surface는 bedrock_converse),
#   첫 런의 changes에 두 모델의 390셀이 한 번 나온다(직전 런에 없던 셀이라 정상이다).
#   inconclusive 4건은 Converse가 모델 쪽 거부 사유를 적지 않아서다("The model returned the following errors: The provided request is
#   not valid", ADR-045). 이 4건이 broken이나 unsupported로 나오면 Converse 문구가 바뀐 것이니 셀의 증거를 본다.
#   결정 시점의 운영 런 112는 cv "2026-11-10", 1,365셀, inconclusive 1이었다.

# 6. ExplorerVerify. 다음 스케줄 런(18:00 UTC) 또는 §5-12의 2번 수동 1회 뒤
curl -s "https://$CF_DOMAIN/api/explorer/latest" | jq --arg re "$NEW" '{models: (.models | length),
  examples: ([.models[].examples[]] | length),
  new: [.models | to_entries[] | select(.key | test($re)) | {m: .key, r: [.value.examples[] | .result.status]}]}'
# 기댓값: models 60, examples 106, new 6채널. Bedrock 4채널은 ["passed","passed","passed"], Claude Platform on AWS 2채널은 ["passed"].
#   2026-12-21 개발 호스트 스모크에서 14건 모두 통과했다. 결정 시점의 운영은 models 54, examples 92였다.

# 7. ParityRun. 다음 12시간 런 뒤
curl -s "https://$CF_DOMAIN/api/parity/latest" | jq --arg re "$NEW" '{run: .run.id, n: (.results | length),
  new: ([.results[] | select(.model_id | test($re))] | group_by(.model_id)
    | map({(.[0].model_id): (group_by(.status) | map({(.[0].status): length}) | add)}) | add)}'
# 기댓값: n 2600(프로브 1,627). 새 6채널은 280셀이다(Bedrock 채널마다 60셀, Claude Platform on AWS 채널마다 20셀).
#   2026-12-21 스모크의 합계는 supported 105, unsupported 103, skipped 72, broken 0이었다.
#   Opus 5.6 Bedrock 두 채널의 messages_mantle 10셀씩은 unsupported다(Mantle이 404, Opus 5.5는 같은 셀이 supported). 장애가 아니다.
#   결정 시점의 운영 런 342는 2,320셀이었다.
```

- 화면 확인(Playwright, KO/EN, 390px): 대시보드 카드 60장, Claude Opus 5.6 묶음이 Opus 5.5 앞, Claude Sonnet 5.6 묶음이 Sonnet 5.5 앞.
  추세 차트의 새 선 6개(Opus 5.6: Global `#f8a000` 실선, US `#f8e0d8` 파선, Claude Platform on AWS `#c05000` 점선. Sonnet 5.6: Global
  `#c8c8f8` 실선, US `#f808f8` 파선, Claude Platform on AWS `#901898` 점선)와 기본 선택 선 22개. `/pricing` Claude 표의 두 행,
  `/claude-features` 모델 칩 9개와 두 모델의 Mantle 열 사유(404, 2026-12-21), `/models`의 새 카드 6장, `/prompts` 최적화 대상 21개
  (각 모델의 Global과 US), Comparison Lab의 새 모델 배지. `/gpt-on-aws`는 v2.48.0과 같다.
- 호출이 는다. AutoProber 한 사이클에 6회, Claude Platform on AWS는 시간당 84회에서 108회(9채널 × 12)다. FeaturesVerify는 하루 390셀,
  ParityRun은 12시간마다 프로브 208셀, ExplorerVerify는 하루 14건이 는다. Claude Platform on AWS의 월간 사용량 상한에 다시 걸리면
  `ANTHROPIC_CP_PROBE_INTERVAL_S=600`으로 주기를 늘린다(§5-2). `/claude-features`에서 두 모델을 빼려면 `claude_features.catalog.MODELS`의
  두 항목을 지우고 `CATALOG_VERSION`을 되돌린다(ADR-045 결정 6).
- 오등록 확인(선택): `SELECT DISTINCT model_id, model_name FROM probe_results WHERE model_id LIKE 'anthropic:claude-%-5-6'`의 두 id가 각자
  자기 라벨이면 정상이다.
- 롤백은 배포 직전 이미지 digest를 다시 배포하는 것이다. 결정 시점의 운영은 backend `v64a9bee`(작업 정의 `:104`), frontend `v47c4256`(`:110`)이고
  v2.46.1의 `cdk/`로 배포한다(`rollback.md` "배포 전 롤백 포인트 기록"대로 배포 직전에 digest를 다시 적는다). 되돌리면 6채널은 등록되지 않고
  저장된 행과 `price_history` 행은 남는다. 다음 FeaturesVerify 런은 7모델 1,365셀로 돌아간다.

### 5-24. v2.50.0 배포 경로와 확인 (관리자 화면, 조회 개선, 로그인 제한)

**2026-12-26에 배포했다(UTC 14:11:56부터 14:14:51까지, 이미지 `v254b680`).** 병합 전 브랜치 `feat/admin-page-sql-trends-login-limits`에서 배포했다.
아래 1, 2, 3번과 비회원 화면은 확인했다. `admin`으로 로그인한 `/admin` 화면은 관리자 비밀번호가 필요해 운영에서 확인하지 않았다. 배포 기록은 `docs/reviews/2026-12-26-v250-deployment.md`에 있다.

**v2.50.0의 변경**(ADR-046): 새 env, IAM, DB 스키마, CDK 리소스, 채널은 없다. backend와 frontend 이미지가 둘 다 바뀐다. 배포 방법은 §5-23의
첫째 경로와 같다. GPT 6.3 Astra를 대기하는 동안은 `cdk/`를 v2.46.1의 것(커밋 `0592668`)으로 쓴다. `cdk diff`의 기댓값은 task def 9개의 이미지
교체뿐이다. 예약 태스크의 동작은 그대로이고 backend 이미지를 함께 쓰므로 같이 갱신한다.

```bash
REGION=ap-northeast-2
CF_DOMAIN=$(aws cloudformation describe-stacks --region $REGION --stack-name BedrockMonitor-Edge \
  --query "Stacks[0].Outputs[?OutputKey=='CloudFrontDomain'].OutputValue" --output text)

# 1. 조회 시간. 배포 직전과 배포 뒤에 같은 명령으로 잰다. CloudFront가 30초 동안 캐시하므로 `_` 값을 바꿔 캐시를 피한다
for u in "auto-probe/trend?hours=24" "auto-probe/trend?hours=168" "gptbench/trend?hours=168" "results/latest?v=1"; do
  curl -s -o /dev/null -w "%{http_code} %{time_total}s $u\n" "https://$CF_DOMAIN/api/$u&_=$RANDOM"
done
# 2026-12-26 중앙값: 3.8초, 10.0초, 3.8초, 1.5초(배포 전 6.6초, 14.5초, 6.3초, 6.9초)

# 2. 로그인 제한. 없는 아이디로 확인한다(이 주소의 20회 상한 중 5회를 쓴다)
for i in 1 2 3 4 5 6; do
  curl -s -o /dev/null -w "%{http_code} " -X POST "https://$CF_DOMAIN/api/auth/login" -H 'Content-Type: application/json' \
    -d '{"username":"limit-check@example.com","password":"wrong-password"}'
done; echo
# 기댓값: 401 401 401 401 401 429. 백엔드 태스크가 둘 이상이면 429가 더 늦게 나온다

# 3. 채널 수는 그대로다
curl -s "https://$CF_DOMAIN/api/auto-probe/status" | jq .expected_model_count   # 60
```

- 화면 확인(KO, EN, 390px): `admin`으로 로그인하면 실행 묶음에 "사용자 관리"가 나오고 `/admin`에 승인 대기가 먼저 나온다. 다른 계정과 비회원에게는
  메뉴가 없고 주소로 열면 안내만 나온다. 가입 비밀번호는 8자부터 받는다.
- 롤백: backend와 frontend 이미지를 배포 직전 digest(v2.49.0, `v882cb10`)로 되돌린다. 스키마가 그대로라 데이터는 손댈 것이 없다.

## 6. 후속 배포 (코드만 변경 시)

⚠️ **신규 env가 추가된 릴리스(예: v2.20.0 `OPENAI_GLOBAL_BASE_URL`, v2.25.0 `OPENAI_US_BASE_URL` + `BEDROCK_OPENAI_GPT_6_ASTRA_MODEL_ID`, v2.27.0 `BEDROCK_OPENAI_GPT_6_{SOL,LUNA}_MODEL_ID`, v2.32.0 `BEDROCK_OPENAI_GPT_61_SOL_MODEL_ID`, v2.38.0 `BEDROCK_OPENAI_GPT_61_TERRA_MODEL_ID`, v2.44.0 `BEDROCK_OPENAI_GPT_62_ASTRA_MODEL_ID`와 `BEDROCK_OPENAI_GPT_62_SOL_MODEL_ID`, v2.45.0에 되살린 `BEDROCK_OPENAI_GPT_56_{SOL,TERRA,LUNA}_MODEL_ID`, v2.46.1의 secret `ERGO_AWS_ACCESS_KEY_ID`와 `ERGO_AWS_SECRET_ACCESS_KEY` — SSM 파라미터를 먼저 만든다, §4-0.7, v2.47.0 `BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID` — 할당량 조건이 맞은 뒤에만 배포한다, §5-20. v2.48.0은 새 env가 없지만 v2.47.0 위에 있어 현재 `cdk/`로 CDK를 배포하면 이 env도 함께 설정된다. 2026-12-19에는 v2.46.1의 `cdk/`로 배포해 설정하지 않았다, §5-21)에는 이미지-only
경로(§2-1 기존 task-def 복사 재등록)를 쓰지 말 것** — 기존 task definition의 env가
그대로 복사돼 신규 env가 누락되고, prober는 base_url env가 없으면 해당 채널을 **조용히
skip**한다 (에러 없음, 해당 채널만 카탈로그에서 사라짐). 반드시 CDK 배포
(`BedrockMonitor-AppServices` + `BedrockMonitor-Scheduler`, digest 고정 `-c backendImage/-c frontendImage`)로
backend 서비스와 스케줄 태스크(autoprober/insights/parityrun/gptbench/featuresverify/pricingsync) **양쪽** task def를 갱신할 것.

```bash
make build   # 로컬 확인 전용 — :dev 태그, --platform linux/arm64와 RUM build arg가 없어 운영 push 금지
# 운영 이미지: §2-(b) 빌드·push(v<epoch> 태그, arm64, RUM build arg) → §2-(c) digest 확인
# → §3 경고 블록의 digest 고정 CDK 배포(--exclusively BedrockMonitor-AppServices BedrockMonitor-Scheduler)
```

`aws ecs update-service --force-new-deployment`는 **새 코드를 내보내지 않는다** — 서비스의 task def가 digest로 고정돼
있어 같은 이미지로 task만 재기동한다(SSM 값 재로딩 용도, §4-1). 인프라 변경이 없어도 새 이미지는 digest 고정 CDK 배포로
내보낸다(신규 env가 없는 릴리스에 한해 §2-1 수동 경로도 가능).

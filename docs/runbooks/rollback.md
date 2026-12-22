# Runbook — 롤백 절차

## 시나리오별 롤백

### A. 코드 회귀 — 컨테이너 이미지만 되돌리기

운영 task def는 CDK context로 주입한 digest 고정 URI(`<repo>:<tag>@sha256:<digest>`, `cdk/lib/constructs/pinned-image.ts`)를
쓴다. 롤백은 직전 정상 이미지의 tag@digest로 AppServices + Scheduler를 다시 배포하는 것이다. backend 저장소
`bedrock-monitor-backend-v2`는 CDK 밖에서 만든 IMMUTABLE 저장소라 push된 tag가 다른 이미지로 바뀌지 않는다. CDK가 관리하는
`bedrock-monitor-frontend`(와 옛 `bedrock-monitor-backend`)는 MUTABLE이라 tag가 아니라 digest가 기준이고, lifecycle이 이미지를
최근 10개만 남기므로 오래된 frontend 이미지는 없을 수 있다. 릴리스마다 backend와 frontend는 같은 `v<epoch>` tag로 push된다.

**A-1. 직전 정상 이미지 찾기**

```bash
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGION=ap-northeast-2
# 지금 운영 중인 image (backend, frontend 순서)
for s in backend frontend; do
  TD=$(aws ecs describe-services --cluster bedrock-monitor --services $s --region $REGION \
    --query 'services[0].taskDefinition' --output text)
  aws ecs describe-task-definition --task-definition "$TD" --region $REGION \
    --query 'taskDefinition.containerDefinitions[0].image' --output text
done
# 최근 push 순 이미지 (tag, digest, push 시각) — 운영 중인 tag 바로 앞의 정상 tag를 고른다
for r in bedrock-monitor-backend-v2 bedrock-monitor-frontend; do
  aws ecr describe-images --repository-name $r --region $REGION \
    --query 'reverse(sort_by(imageDetails,&imagePushedAt))[:5].[imageTags[0],imageDigest,imagePushedAt]' --output text
done
```

**A-2. 권장 — digest 고정 CDK 재배포** (backend·frontend 서비스와 스케줄 태스크 6개가 함께 돌아간다)

```bash
PREV_TAG="v<epoch>"   # ← A-1에서 고른 직전 정상 tag로 바꾼다
BE_PREV=$(aws ecr describe-images --repository-name bedrock-monitor-backend-v2 --image-ids imageTag=$PREV_TAG \
  --region $REGION --query 'imageDetails[0].imageDigest' --output text)
FE_PREV=$(aws ecr describe-images --repository-name bedrock-monitor-frontend --image-ids imageTag=$PREV_TAG \
  --region $REGION --query 'imageDetails[0].imageDigest' --output text)
cd cdk
npx cdk deploy --exclusively BedrockMonitor-AppServices BedrockMonitor-Scheduler --require-approval never \
  -c backendImage="$ACCOUNT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-backend-v2:$PREV_TAG@$BE_PREV" \
  -c frontendImage="$ACCOUNT.dkr.ecr.$REGION.amazonaws.com/bedrock-monitor-frontend:$PREV_TAG@$FE_PREV"
```

되돌리는 릴리스가 CDK(env, 스케줄, IAM)도 바꿨다면 직전 릴리스 git tag의 `cdk/`에서 실행한다
(예: `git worktree add /tmp/rb vX.Y.Z && cd /tmp/rb/cdk && npm ci`). 현재 CDK로 배포하면 image만 돌아가고 env·스케줄은 새 값 그대로다.

**v2.44.0에서 v2.43.1로 되돌릴 때 (과도 상태, 예상)**. v2.44.0은 CDK env(`BEDROCK_OPENAI_GPT_62_ASTRA_MODEL_ID`, `BEDROCK_OPENAI_GPT_62_SOL_MODEL_ID`)를 더한 릴리스라 위 규칙대로
v2.43.1 tag의 `cdk/`로 v2.43.1 이미지 digest(`v4038207`, 값은 `docs/reviews/2026-11-11-v243-deployment.md`)를 배포한다. DB는 그대로 둔다. v2.43.1은 GPT 6.2 Astra,
GPT 6.2 Sol 6채널을 등록하지 않아 프로브와 벤치가 멈춘다(활성 39채널, 벤치 15채널 `cris=10 mantle-us-east-1=5`). 그 채널의 `price_history` 행(6채널과
`openai-list:gpt-6.2-astra`, `openai-list:gpt-6.2-sol`)은 남지만 v2.43.1 `price_identity`가 분류하지 않아 `/api/pricing`에 나오지 않는다.
v2.43.1의 기본 숨김 패턴(`GPT 5.6`, `GPT 5.5` 등)은 GPT 6.2 라벨에 걸리지 않으므로 다음이 잠시 보인다. 아래는 v2.38.0 → v2.37.1과 같은 동작에서 추정한 것이고 해 보지는 않았다.
1. `/gpt-on-aws`: v2.43.1 `FAMILY_GROUPS`에 GPT 6.2 Astra, GPT 6.2 Sol이 없어 남은 카드는 "기타" 열로 간다(다음 완료 사이클부터 사라진다). 7일 추세에는 지난 선이 남는다.
2. 대시보드와 `/reliability`(7일), `/cost`(30일): 조회 창이 지날 때까지 GPT 6.2 행이 남는다. v2.43.1 `FAMILY_ORDER`에 두 패밀리가 없어 그 묶음은 아는 패밀리 뒤에 놓이고,
   추세 차트는 색 표에 없는 라벨을 회색으로 그린다.
데이터를 지울 필요는 없다. 다시 v2.44.0 이상으로 올리면 그대로 이어진다.

**v2.45.0에서 v2.44.2로 되돌릴 때 (예상)**. v2.45.0은 CDK env(`BEDROCK_OPENAI_GPT_56_SOL_MODEL_ID`, `BEDROCK_OPENAI_GPT_56_TERRA_MODEL_ID`,
`BEDROCK_OPENAI_GPT_56_LUNA_MODEL_ID`)를 되살린 릴리스라 위 규칙대로 v2.44.2 tag의 `cdk/`로 v2.44.2 이미지 digest(`v4db0ea2`, 값은
`docs/reviews/2026-11-21-v2442-deployment.md`)를 배포한다. DB는 그대로 둔다. v2.44.2는 GPT 5.6 Sol, Terra, Luna 6채널을 등록하지 않아 프로브와
GPT 5.6 Terra 벤치가 멈춘다(활성 45채널, 벤치 21채널 `cris=14 mantle-us-east-1=7`). v2.44.2의 기본 숨김 패턴에는 `GPT 5.6`이 있어 그 사이 쌓인
GPT 5.6 행이 모든 조회에서 바로 가려지고, 프런트 `EXCLUDED_FAMILIES`도 같다. 그래서 v2.44.0 롤백과 달리 남은 카드나 회색 선이 보이지 않는다
(v2.43.0 배포 때와 같은 동작에서 추정한 것이고 해 보지는 않았다). `price_history` 행은 남지만 v2.44.2 `price_identity`가 분류하지 않아
`/api/pricing`에 나오지 않고, 다음 PricingSync의 변경 목록에 채널 제외 9건이 한 번 나온다. 다시 v2.45.0 이상으로 올리면 그대로 이어진다.

**v2.46.0에서 v2.45.0으로 되돌릴 때 (예상)**. v2.46.0은 CDK(env, 스케줄, IAM)를 바꾸지 않은 릴리스라 현재 `cdk/`로 v2.45.0 이미지 digest
(`vc9e956b`, 값은 `docs/reviews/2026-11-25-v245-deployment.md`)를 배포한다. DB는 그대로 둔다. v2.45.0은 Amazon Ergo 1.0 2채널
(`global.amazon.ergo-1.0`, `us.amazon.ergo-1.0`)을 등록하지 않아 그 프로브가 멈춘다(활성 51채널). 아래는 v2.44.0 롤백과 같은 동작에서
추정한 것이고 해 보지는 않았다. v2.45.0의 기본 숨김 패턴은 `Bedrock Ergo 1.0` 라벨에 걸리지 않으므로, 그 사이 쌓인 Ergo 행은 조회 창이
지날 때까지 대시보드와 `/reliability`(7일) 같은 조회 화면에 남는다. v2.45.0 `FAMILY_ORDER`에 Ergo 1.0이 없어 그 묶음은 아는 패밀리 뒤에
놓이고, 추세 차트는 색 표에 없는 라벨을 회색으로 그린다. Ergo의 `price_history` 행은 남지만 v2.45.0 `price_identity`가 분류하지 않아
`/api/pricing`에 나오지 않고, 다음 PricingSync의 변경 목록에 채널 제외 2건이 한 번 나온다. `/pricing` 표 이름은 Amazon Nova로, Nova의 비용
채널 이름은 "Bedrock Nova"로 돌아간다. 데이터를 지울 필요는 없다. 다시 v2.46.0 이상으로 올리면 그대로 이어진다.

**v2.46.1에서 v2.46.0으로 되돌릴 때 (예상)**. v2.46.1은 CDK에 secret 두 개(`ERGO_AWS_ACCESS_KEY_ID`, `ERGO_AWS_SECRET_ACCESS_KEY`)를 더한
릴리스다. 현재 `cdk/`로 v2.46.0 이미지 digest(`v0d09fbc`, 값은 `docs/reviews/2026-12-02-v246-deployment.md`)를 배포한다. secret은 계속
주입되지만 v2.46.0 코드는 읽지 않으므로 Ergo 2채널의 호출이 태스크 역할(운영 계정)로 돌아가고 OpenAI 호환 경로는 운영 `OPENAI_API_KEY`를
다시 쓴다. 채널, 화면, DB는 그대로다. **SSM 파라미터 두 개는 지우지 않는다** — 현재 `cdk/`의 task def가 참조하므로 지우면 새 태스크가
뜨지 않는다. v2.46.0 tag의 `cdk/`로 되돌리는 경우에만 지울 수 있다. 이미지를 되돌리지 않고 전용 키만 끄려면 `deploy.md` §4-0.7의
"전용 키 끄기"를 쓴다. 해 보지는 않았다.

**v2.47.0에서 v2.46.1로 되돌릴 때 (예상, v2.47.0의 GPT 6.3 Astra env는 아직 배포하지 않았다)**. 2026-12-19 현재 운영은 v2.48.0 이미지이고
(v2.47.0 코드가 들어 있다) env `BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID`는 GPT 6.3 Astra
할당량이 0 TPM이라 배포하지 않았다(`deploy.md` §5-20). 이 항목은 그 env를 배포한 뒤에 되돌릴 때 쓴다. env만 되돌리려면 v2.46.1 tag의
`cdk/`로 그때 운영 중인 이미지 digest를 배포한다. 2026-12-19 배포가 이 조합이었고(v2.48.0 이미지와 v2.46.1의 `cdk/`) GPT 6.3 Astra
3채널이 등록되지 않았다(`deploy.md` §5-21). 아래는 이미지까지 v2.46.1로 되돌리는 경우다. v2.47.0은 CDK env
(`BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID`)를 더한 릴리스라 위 규칙대로 v2.46.1 tag의 `cdk/`로 v2.46.1 이미지 digest를 배포한다.
v2.46.1 이미지는 `v0592668`이다(digest는 아래 v2.48.0 항목). 직전 이미지의 태그와 digest는 env를 배포하기 전에 아래 "배포 전 롤백 포인트 기록"대로 적어 둔다. DB와 SSM 파라미터는 그대로 둔다.
v2.46.1은 GPT 6.3 Astra 3채널을 등록하지 않아 프로브와 벤치가 멈춘다(활성 53채널, 벤치 23채널 `cris=15 mantle-us-east-1=8`).
그 채널의 `price_history` 행(3채널과 `openai-list:gpt-6.3-astra`)은 남지만 v2.46.1 `price_identity`가 분류하지 않아 `/api/pricing`에
나오지 않고 다음 PricingSync의 변경 목록에 채널 제외 4건이 한 번 나온다. v2.46.1의 기본 숨김 패턴은 GPT 6.3 라벨에 걸리지 않으므로
다음이 잠시 보인다. 아래는 v2.44.0 롤백 항목과 같은 동작에서 추정한 것이고 해 보지는 않았다.
1. `/gpt-on-aws`: v2.46.1 `FAMILY_GROUPS`에 GPT 6.3 Astra가 없어 남은 카드는 "기타" 열로 간다(다음 완료 사이클부터 사라진다). 7일 추세에는 지난 선이 남는다.
2. 대시보드와 `/reliability`(7일), `/cost`(30일): 조회 창이 지날 때까지 GPT 6.3 Astra 행이 남는다. v2.46.1 `FAMILY_ORDER`에 이 패밀리가 없어
   그 묶음은 아는 패밀리 뒤에 놓이고 추세 차트는 색 표에 없는 라벨을 회색으로 그린다.
할당량이 없는 상태로 배포해 세 채널이 429 오류 행만 남기는 경우에도 이 항목으로 되돌린다(`troubleshooting.md` "GPT 6.3 Astra 세 채널 429: 할당량 0").
데이터를 지울 필요는 없다. 다시 v2.47.0 이상으로 올리면 그대로 이어진다.

**v2.49.0을 되돌릴 때 (예상, v2.49.0은 2026-12-21 기준으로 배포하지 않았다)**. v2.49.0은 Claude Opus 5.6과 Claude Sonnet 5.6의 여섯 채널
(`global.anthropic.claude-opus-5-6`, `us.anthropic.claude-opus-5-6`, `anthropic:claude-opus-5-6`, `global.anthropic.claude-sonnet-5-6`,
`us.anthropic.claude-sonnet-5-6`, `anthropic:claude-sonnet-5-6`)을 더한 릴리스이고 CDK env, IAM, DB 스키마를 바꾸지 않았다(`deploy.md` §5-23).
그래서 되돌릴 때는 배포 직전의 backend, frontend 이미지 digest를 다시 배포한다. 직전 태그와 digest는 배포하기 전에 아래
"배포 전 롤백 포인트 기록"대로 적어 둔다. `cdk/`는 v2.49.0을 배포할 때 쓴 것을 그대로 쓴다. GPT 6.3 Astra env 없이 배포했다면
v2.46.1의 `cdk/`(커밋 `0592668`)다. DB는 그대로 둔다.
직전 이미지는 여섯 채널을 등록하지 않으므로 그 프로브가 멈추고 채널이 `/api/models`에 나오지 않는다. 2026-12-21 현재 운영 이미지
(backend v2.48.0, frontend v2.48.1)로 되돌리면 활성 채널은 54개로 돌아가고, 패리티 런, 모델 탐색 예제 검증,
Claude API Features(대표 7모델, 1,365셀)는 다음 런부터 두 모델 없이 실행된다. 여섯 채널의 `probe_results` 행과 `price_history` 행은 DB에 남는다. 아래는 위 롤백 항목들과 같은 동작에서 추정한 것이고
해 보지는 않았다. v2.48.0의 기본 숨김 패턴은 Claude Opus 5.6, Claude Sonnet 5.6 라벨에 해당하지 않으므로 그 사이 쌓인 행은 조회 창이
지날 때까지 대시보드와 `/reliability`(7일), `/cost`(30일)에 남는다. v2.48.x의 `FAMILY_ORDER`에는 두 패밀리가 없고 패밀리 매칭이
substring 방식이라 `Claude Opus 5.6` 라벨은 `Claude Opus 5` 항목에, `Claude Sonnet 5.6` 라벨은 `Claude Sonnet 5` 항목에 해당한다.
그 행이 화면에서 어느 묶음에 놓이는지는 확인하지 않았다. 추세 차트의 `FAMILY_FALLBACK`도 substring 방식이라 두 패밀리의 선은
회색이 아니고 `Opus 5`와 `Sonnet 5`의 대체 색(`#f43f5e`, `#4f46e5`)으로 표시된다.
v2.48.0의 `price_identity`는 여섯 채널을 분류하지 않으므로 `/api/pricing`에 나오지 않고 다음 PricingSync의 변경 목록에 채널 제외 6건이
한 번 나온다. `/api/features/latest`는 카탈로그에 없는 두 모델의 셀을 빼고 돌려준다(v2.42.0). 데이터를 지울 필요는 없다.
다시 v2.49.0 이상으로 올리면 그대로 이어진다.

**v2.48.1을 되돌릴 때 (v2.48.1은 2026-12-19에 배포했다. 롤백은 해 보지 않았다)**. v2.48.1은 추이 그래프의 표시만 바꾼 릴리스이고
frontend 이미지만 배포했다(`deploy.md` §5-22). backend, 예약 태스크, CDK env, IAM, DB는 바뀌지 않았다. 되돌릴 때는 배포 직전의 frontend
이미지 `v64a9bee`(`sha256:5c52cc1d…8758d`, task def `:109`. 전체 digest는 ECR의 `v64a9bee` 태그에서 확인한다)를 §5-22의 명령으로 다시 배포한다.
backend URI는 서비스의 현재 작업 정의에서 읽어 그대로 넘기고 `cdk/`는 v2.46.1의 것(커밋 `0592668`)을 쓴다. 되돌리면 TTFT, TPS 추이 선이
본문 없이 끝난 응답에서 다시 끊기고 안내 문구가 이전 문구로 돌아간다. 데이터에는 영향이 없다.

**v2.48.0을 되돌릴 때 (v2.48.0은 2026-12-19에 배포했다. 롤백은 해 보지 않았다)**. v2.48.0은 서울 in-region Claude Opus 5.5 채널
(`bedrock:ap-northeast-2:anthropic.claude-opus-5-5`) 한 개를 더한 릴리스이고 CDK env, IAM, DB 스키마를 바꾸지 않았다(`deploy.md` §5-21).
그래서 되돌릴 때는 배포 직전의 backend, frontend 이미지 digest를 다시 배포한다. 2026-12-19 배포의 롤백 포인트는 v2.46.1 이미지
`v0592668`이다(backend `sha256:cd60003c…7a1c5`와 task def `:103`, frontend `sha256:fc87ffce…3e31a`와 task def `:108`. 전체 digest는 ECR의
`v0592668` 태그에서 확인한다). 이후 배포의 직전 태그와 digest는 배포하기 전에 아래
"배포 전 롤백 포인트 기록"대로 적어 둔다. v2.46.1 이미지로 되돌릴 때는 v2.46.1 tag의 `cdk/`로 배포한다. 현재 `cdk/`에는 v2.47.0이 더한 env가
있기 때문이다. 2026-12-19 배포도 v2.46.1의 `cdk/`(커밋 `0592668`)로 했으므로 되돌릴 때 템플릿에서 달라지는 것은 이미지뿐이다.
GPT 6.3 Astra env를 배포한 뒤에 되돌리는 경우에는 위 v2.47.0 항목도 같이 적용되어 GPT 6.3 Astra 3채널도 등록되지 않는다. DB는 그대로 둔다.
직전 이미지는 이 채널을 등록하지 않으므로 프로브가 멈추고 채널이 `/api/models`에 나오지 않는다. 이 채널의 `probe_results` 행과
`price_history` 행은 DB에 남는다. 아래는 위 롤백 항목들과 같은 동작에서 추정한 것이고 해 보지는 않았다. v2.46.1의 기본 숨김 패턴은
`Bedrock Claude Opus 5.5 (ap-northeast-2)` 라벨에 해당하지 않으므로 그 사이 쌓인 행은 조회 창이 지날 때까지 대시보드와
`/reliability`(7일), `/cost`(30일)에 남는다. `/api/pricing`에는 이 채널이 나오지 않고 다음 PricingSync의 변경 목록에 채널 제외 1건이
한 번 나온다. 데이터를 지울 필요는 없다. 다시 v2.48.0 이상으로 올리면 그대로 이어진다.

**v2.39.0에서 v2.38.0으로 되돌릴 때 (과도 상태)**. v2.39.0은 CDK env(`BEDROCK_OPENAI_GPT_54_MODEL_ID`, 휴면 1P의
`OPENAI_1P_GPT_54_MODEL_ID`)를 뺀 릴리스라 위 규칙대로 v2.38.0 tag의 `cdk/`로 v2.38.0 이미지 digest(`v2d64a44`, 값은
`docs/reviews/2026-10-27-v238-deployment.md`)를 배포한다. 현재 `cdk/`로 v2.38.0 이미지만 넣으면 GPT 5.4 env가 없어 그 채널은 계속 빠진다.
DB는 그대로 둔다. v2.38.0은 Claude Opus 4.7, Opus 4.6, Sonnet 4.6, Haiku 4.5(Global, US, CP 타깃)와 GPT 5.4 us-east-1을 다시 등록하고
(활성 61채널, 벤치 19채널 `cris=11 mantle-us-east-1=8`), 그 채널의 `price_history` 행은 지운 적이 없으므로 비용도 바로 이어진다.
v2.38.0의 기본 숨김 패턴은 `(1P)`뿐이라 v2.39.0 동안 가려졌던 지난 행이 모든 화면에 다시 보이고, 제외 기간에는 측정이 없어
추세 선이 그 구간에서 끊긴다. 데이터를 지울 필요는 없다. 다시 v2.39.0 이상으로 올리면 다섯 패밀리는 다시 숨는다.

**v2.38.0에서 v2.37.1로 되돌릴 때 (과도 상태)**. v2.38.0은 CDK env(`BEDROCK_OPENAI_GPT_61_TERRA_MODEL_ID`)를 더한 릴리스라 위 규칙대로
v2.37.1 tag의 `cdk/`로 v2.37.1 이미지 digest(`v705c6ea`)를 배포한다. DB는 그대로 둔다. v2.37.1은 OpenAI Mantle us-east-2, us-west-2 채널 8개와
GPT 6 Astra (us-west-2)를 다시 등록하고, 그 채널의 `price_history` 행은 지운 적이 없으므로 비용도 바로 이어진다. GPT 6.1 Terra 3채널과
GPT 6 Astra (us-east-1)는 등록되지 않아 프로브가 멈춘다. 그 채널의 `price_history` 행(Terra 3, `openai-list:gpt-6.1-terra`, Astra us-east-1)은
v2.37.1 `price_identity`가 분류는 해도 활성 채널이 아니라 `/api/pricing`에 나오지 않는다. 다만 다음이 잠시 보인다.
1. `/gpt-on-aws`: v2.37.1 `FAMILY_GROUPS`에 GPT 6.1 Terra가 없어 남은 Terra 카드는 "기타" 열로 간다(다음 완료 사이클부터 사라진다).
   벤치는 다시 네 갈래 21채널이다.
2. 대시보드와 `/reliability`: 조회 창이 지날 때까지 GPT 6.1 Terra, GPT 6 Astra (us-east-1) 행이 남는다. v2.37.1 `FAMILY_ORDER`에 GPT 6.1 Terra가
   없어 그 묶음은 아는 패밀리 뒤에 놓인다.
데이터를 지울 필요는 없다. 다시 v2.38.0 이상으로 올리면 그대로 이어진다.

**v2.33.0에서 v2.32.2로 되돌릴 때 (과도 상태)**. v2.33.0은 env, 스케줄, IAM을 바꾸지 않았다(CDK 변경은 FeaturesVerify 스케줄 설명
"7 models"뿐). 그래서 현재 `cdk/`로 v2.32.2 이미지 digest(`v37b0280`)를 주입해 AppServices, Scheduler를 배포하면 된다. 설명 문자열이 남는 것은 무해하다.
DB는 그대로 둔다. v2.32.2는 Haiku 5.5와 Sonnet 5.5 US를 카탈로그에 두지 않아 프로브를 멈춘다. 그 4채널의 `price_history` 행은
`price_identity`가 분류하지 않아 무시된다. Sonnet 5.5 Global 캐시 읽기 0.1 행은 맞는 값이라 그대로 쓰인다. CP Sonnet 5.5의
"문서 불일치" 메모는 v2.32.2 `PRICE_NOTES`에 없어 사라진다. 다만 다음이 잠시 보인다.
1. `/claude-features`: 다음 17:30 UTC 런까지 v2.33.0 런(7모델, 1365셀, Haiku 5.5 포함)이 최신 런이다. v2.32.2 런은 6모델이라
   직전 런 대비 변경 배너에 Haiku 5.5 셀이 빠진 것으로 잡힌다.
2. 대시보드 카드와 `/reliability`: 조회 창이 지날 때까지 Haiku 5.5, Sonnet 5.5 US 행이 남는다. v2.32.2 `FAMILY_ORDER`에
   Claude Haiku 5.5가 없어 그 묶음은 아는 패밀리 뒤에 놓인다.
데이터를 지울 필요는 없다. 다시 v2.33.0 이상으로 올리면 그대로 이어진다.

**v2.32.0에서 v2.31.2로 되돌릴 때 (과도 상태)**. v2.32.0은 CDK env(`BEDROCK_OPENAI_GPT_61_SOL_MODEL_ID`)를 더한 릴리스라 위 규칙대로
v2.31.2 tag의 `cdk/`로 되돌린다. DB는 그대로 둔다 — v2.32.0이 남긴 `price_history` 8행(Sonnet 5.5 Global, CP Sonnet 5.5, 서울 in-region 2,
GPT 6.1 Sol 3, `openai-list:gpt-6.1-sol`)과 새 model_id의 프로브, 벤치, 피처 행은 v2.31.2가 무시하거나 단가 조회에만 쓰고, v2.31.2의
`/api/pricing`도 정상이다(오프라인 확인: 71행 DB에서 families 19, models 55, references 21). 다만 조회 창이 지날 때까지 화면에 다음이 보인다.
1. `/reliability`: v2.31.2는 괄호가 리전 코드인 Bedrock 라벨을 모르므로 `Bedrock Claude Opus 5 (ap-northeast-2)`,
   `Bedrock Claude Sonnet 5 (ap-northeast-2)` 행이 Claude Opus 5와 Sonnet 5의 "Bedrock US" 채널에 섞인다(기본 24시간, 고른 창만큼).
   그 기간의 US 성공률과 지연 수치는 서울 in-region 측정을 포함한다.
2. `/cost` channel-compare: `bedrock:ap-northeast-2:*` 키가 "Other" 채널로 잡힌다.
3. `/claude-features`: 다음 17:30 UTC 런까지 v2.32.0 런(6모델, 1170셀, Sonnet 5.5 포함)이 최신 런으로 보인다.
4. 대시보드 카드: v2.31.2 `latest_results`의 조회 범위가 짧아 새 채널 카드는 곧 사라진다.
데이터를 지울 필요는 없다. 다시 v2.32.0 이상으로 올리면 그대로 이어진다.

**v2.30.0을 되돌린 뒤 다시 배포할 때 (PricingSync 로그 그룹)**. v2.30.0은 CDK를 바꾼 릴리스라 위 규칙대로 v2.29.1 tag의 `cdk/`로
되돌린다. 그러면 PricingSync 스케줄, 태스크 정의, 역할은 지워지지만 로그 그룹 `/ecs/pricingsync`는 이름을 고정했고
`RemovalPolicy.RETAIN`(`cdk/lib/stacks/scheduler-stack.ts` `buildTaskDef`)이라 계정에 남는다. 이 상태로 v2.30.0 이상을 다시 배포하면
CloudFormation이 같은 이름의 로그 그룹을 새로 만들려다 `Resource of type 'AWS::Logs::LogGroup' with identifier '/ecs/pricingsync'
already exists`로 Scheduler 스택 업데이트가 실패하고 롤백된다. 두 스택은 서로 의존하지 않아 `cdk deploy`가 선언
순서(기본 동시성 1)대로 AppServices를 먼저 끝내므로, 서비스 2개만 새 이미지로 가고 스케줄 태스크 5개는 옛 이미지에 남는 혼합 상태가 된다. 재배포 전에 둘 중
하나를 한다.

```bash
# 남아 있는지 확인 — 빈 결과면 아무것도 하지 않아도 된다
aws logs describe-log-groups --log-group-name-prefix /ecs/pricingsync --region $REGION --query 'logGroups[].logGroupName'
# (1) 삭제 후 평소대로 배포 — 로그를 보존해야 하면 먼저 S3로 내보낸다(aws logs create-export-task)
aws logs delete-log-group --log-group-name /ecs/pricingsync --region $REGION
# (2) 또는 남은 로그 그룹을 스택으로 가져오며 배포 — 이름이 고정되고 DeletionPolicy가 Retain인 리소스만 가져온다
#     (CloudFormation 자동 가져오기, CDK CLI 2.1122.0에서 플래그 확인). 가져온 뒤 Scheduler 스택 drift detection을 권장한다.
npx cdk deploy --exclusively BedrockMonitor-AppServices BedrockMonitor-Scheduler --require-approval never \
  --import-existing-resources -c backendImage=<v2.30.0 backend URI> -c frontendImage=<v2.30.0 frontend URI>
```

**v2.40.0을 되돌린 뒤 다시 배포할 때, 또는 첫 Scheduler 배포가 롤백됐을 때 (ExplorerVerify 로그 그룹)**. v2.40.0도 CDK를 바꾼 릴리스라
v2.39.0 tag의 `cdk/`로 되돌리면 ExplorerVerify 스케줄, 태스크 정의는 지워지지만 로그 그룹 `/ecs/explorer`는 이름을 고정했고
`RemovalPolicy.RETAIN`이라 남는다. CloudFormation이 첫 Scheduler 배포를 롤백한 경우도 같다. 이 상태로 v2.40.0 이상을 배포하면
`Resource of type 'AWS::Logs::LogGroup' with identifier '/ecs/explorer' already exists`로 Scheduler 스택 업데이트가 실패하고,
위 PricingSync 경우처럼 서비스만 새 이미지로 가는 혼합 상태가 된다. 재배포 전에 둘 중 하나를 한다.

```bash
# 남아 있는지 확인 — 빈 결과면 아무것도 하지 않아도 된다
aws logs describe-log-groups --log-group-name-prefix /ecs/explorer --region $REGION --query 'logGroups[].logGroupName'
# (1) 삭제 후 평소대로 배포 — 로그를 보존해야 하면 먼저 S3로 내보낸다(aws logs create-export-task)
aws logs delete-log-group --log-group-name /ecs/explorer --region $REGION
# (2) 또는 남은 로그 그룹을 스택으로 가져오며 배포 (위 PricingSync 절차의 --import-existing-resources 명령과 같고 이미지는 v2.40.0 URI)
```

**A-3. 빠른 경로 — 서비스만 이전 revision으로** (스케줄 태스크 6개는 되돌아가지 않는다)

CloudFormation은 task def를 교체할 때 자신이 만든 옛 revision을 INACTIVE로 등록 해제하고(수동 등록한 revision은 ACTIVE로
남는다), INACTIVE revision으로는 `update-service`를 할 수 없다. 그래서 ACTIVE 목록에서 고르고, 직전 image의 revision이 없으면 A-2를 쓴다.

```bash
TD=$(aws ecs describe-services --cluster bedrock-monitor --services backend --region $REGION \
  --query 'services[0].taskDefinition' --output text)
FAMILY=$(echo "$TD" | sed 's#.*/##; s#:[0-9]*$##')   # 예: BedrockMonitorAppServicesBackendTaskDef81C53F03
aws ecs list-task-definitions --family-prefix "$FAMILY" --status ACTIVE --sort DESC --max-items 5 \
  --region $REGION --query 'taskDefinitionArns'
REV=<previous revision>   # ← 위 목록에서 고른 revision 번호
aws ecs describe-task-definition --task-definition "$FAMILY:$REV" --region $REGION \
  --query 'taskDefinition.containerDefinitions[0].image' --output text   # 직전 정상 image인지 확인
aws ecs update-service --cluster bedrock-monitor --service backend --region $REGION \
  --task-definition "$FAMILY:$REV"
# frontend도 같은 방식 (--services frontend / --service frontend)
```

이 경로는 CDK 상태와 어긋나므로 다음 CDK 배포가 context 이미지로 덮어쓴다. 스케줄 태스크만 되돌려야 하면
[deploy.md §2-1](./deploy.md)의 절차(image 교체 revision 등록 → `get-schedule` → `TaskDefinitionArn` 교체 → `update-schedule`)를
직전 image로 6개 스케줄에 적용한다(v2.30.0 PricingSync 포함).

**되돌릴 image가 v2.30.0 이전이면 PricingSync는 그 image로 바꾸지 않는다.** `pricing_sync_runner` 모듈은 v2.30.0에 생겼으므로
v2.29.1 이하 image로 바꾸면 PricingSync 태스크가 12시간마다 `No module named pricing_sync_runner`로 exit 1이 된다. 둘 중 하나를 한다.

1. 나머지 스케줄 5개만 위 절차로 직전 image에 맞추고, PricingSync 스케줄은 DISABLED로 바꾼다(아래 명령). v2.30.0 이상으로 다시
   올린 뒤 같은 명령에서 `'DISABLED'` → `'ENABLED'`로 재개한다.
2. 직전 릴리스 git tag의 `cdk/`로 A-2를 실행한다. 그 CDK에는 PricingSync가 없어 스케줄, 태스크 정의, 역할이 함께 지워진다
   (로그 그룹 `/ecs/pricingsync`는 남는다. 다시 올릴 때는 A-2의 v2.30.0 재배포 절차를 따른다. v2.40.0에서 되돌리면 `/ecs/explorer`도 남는다.
   절차는 A-2의 "v2.40.0을 되돌린 뒤 다시 배포할 때"를 따른다).

```bash
SCHED=$(aws cloudformation describe-stacks --stack-name BedrockMonitor-Scheduler --region $REGION \
  --query "Stacks[0].Outputs[?OutputKey=='PricingSyncScheduleName'].OutputValue" --output text)
aws scheduler get-schedule --name "$SCHED" --region $REGION --output json | python3 -c "
import json, sys
d = json.load(sys.stdin)
d['State'] = 'DISABLED'
for k in ('Arn', 'CreationDate', 'LastModificationDate'): d.pop(k, None)
print(json.dumps(d))" > /tmp/sched-state.json
aws scheduler update-schedule --region $REGION --cli-input-json file:///tmp/sched-state.json
aws scheduler get-schedule --name "$SCHED" --region $REGION --query State --output text   # 기댓값: DISABLED
```

**ECS circuit breaker**(`circuitBreaker: { rollback: true }`)는 새 task가 기동이나 헬스체크에 계속 실패할 때만 직전 안정
배포로 자동 복귀한다. task가 정상 기동하는 코드 회귀(기능 버그, 잘못된 값)는 위 절차로 직접 되돌린다.

### B. 인프라 회귀 — CDK 롤백

CloudFormation은 실패한 update를 기본으로 자동 롤백한다. 명령이 필요한 경우는 두 가지다:

```bash
REGION=ap-northeast-2
aws cloudformation describe-stacks --stack-name BedrockMonitor-AppServices --region $REGION \
  --query 'Stacks[0].StackStatus' --output text
# UPDATE_IN_PROGRESS인 update를 중단하고 되돌릴 때
aws cloudformation cancel-update-stack --stack-name BedrockMonitor-AppServices --region $REGION
# UPDATE_ROLLBACK_FAILED에 멈췄을 때만 (다른 상태에서는 오류)
aws cloudformation continue-update-rollback --stack-name BedrockMonitor-AppServices --region $REGION
```

또는 git에서 직전 커밋 checkout 후 되돌릴 스택만 배포한다. 이미지 context는 **현재 운영** URI(A-1 첫 루프 출력)를 넘긴다 —
빠뜨리면 AppServices/Scheduler가 `:latest`로 synth되어 서비스가 옛 이미지로 돌아간다.

```bash
git checkout <prev-commit>
cd cdk
npx cdk deploy --exclusively <되돌릴 스택…> --require-approval never \
  -c backendImage=<현재 운영 backend URI> -c frontendImage=<현재 운영 frontend URI>
# BedrockMonitor-Observability를 포함하면 -c alarmEmail=…도 넘긴다 (빼면 SNS 이메일 구독이 삭제된다)
```

CDK가 desired vs current 상태 diff를 계산해 변경분만 되돌림 — 같은 인자로 `npx cdk diff`를 먼저 확인한다.

### C. DB 데이터 손상

RDS 자동 백업 (7일 보존)으로 point-in-time restore.

```bash
aws rds restore-db-instance-to-point-in-time \
  --source-db-instance-identifier <current> \
  --target-db-instance-identifier <restored> \
  --restore-time 2026-05-16T08:00:00Z
```

복구 후 `restored` 인스턴스에 backend가 가리키도록 Secrets Manager의 host 필드 갱신 → ECS service force-redeploy.

### D. AgentCore Memory 초기화

대화 컨텍스트 오염 시:

```bash
MEMORY_ID=$(aws ssm get-parameter --region ap-northeast-2 \
  --name /bedrock-monitor/agentcore-memory-id \
  --query "Parameter.Value" --output text)

# 특정 actor의 모든 event 삭제 — boto3 스크립트 권장. list-sessions는 --actor-id가 필수다.
aws bedrock-agentcore list-actors --memory-id $MEMORY_ID --region ap-northeast-2
aws bedrock-agentcore list-sessions --memory-id $MEMORY_ID --actor-id <actor-id> --region ap-northeast-2
# 그 후 각 session의 events를 delete_event로 정리.
```

영구 DELETE는 30일 자동 만료(`eventExpiryDuration=30`)에 의해 자연 해결되기도 함.

### E. 전체 롤백 (긴급)

`backend` / `frontend` ECS service desiredCount=0으로 즉시 중단:

```bash
REGION=ap-northeast-2
aws ecs update-service --cluster bedrock-monitor --service backend  --desired-count 0 --region $REGION
aws ecs update-service --cluster bedrock-monitor --service frontend --desired-count 0 --region $REGION
```

서비스를 멈춰도 스케줄 태스크 6개(autoprober, insights, parityrun, gptbench, featuresverify, pricingsync)는 계속 돈다(pricingsync를 뺀 5개는 모델 호출 비용 발생 — pricingsync는 공식 단가 읽기만 한다).
함께 멈추려면 스케줄을 DISABLED로 바꾼다 (재개는 같은 명령에서 `'DISABLED'` → `'ENABLED'`):

```bash
for n in $(aws scheduler list-schedules --name-prefix BedrockMonitor-Scheduler- --region $REGION \
    --query 'Schedules[].Name' --output text); do
  aws scheduler get-schedule --name "$n" --region $REGION --output json | python3 -c "
import json, sys
d = json.load(sys.stdin)
d['State'] = 'DISABLED'
for k in ('Arn', 'CreationDate', 'LastModificationDate'): d.pop(k, None)
print(json.dumps(d))" > /tmp/sched-state.json
  aws scheduler update-schedule --region $REGION --cli-input-json file:///tmp/sched-state.json
done
```

CloudFront 단에서 `Disabled` 토글로 전체 차단 가능 (사용자에게 503 반환).

## 배포 전 롤백 포인트 기록

배포 직전에 서비스 2개와 스케줄 태스크 6개가 쓰는 task def와 image를 기록해 둔다. 롤백 기준은 image(tag@digest)다 —
task def revision은 다음 CDK 배포에서 INACTIVE가 되면 `update-service`에 쓸 수 없다(A-3). 기록한 image로 A-2를 실행한다.

```bash
REGION=ap-northeast-2
# 서비스 (backend, frontend)
for s in backend frontend; do
  TD=$(aws ecs describe-services --cluster bedrock-monitor --services $s --region $REGION \
    --query 'services[0].taskDefinition' --output text)
  echo "$s $TD $(aws ecs describe-task-definition --task-definition "$TD" --region $REGION \
    --query 'taskDefinition.containerDefinitions[0].image' --output text)"
done
# 스케줄 태스크 6개 (autoprober, insights, parityrun, gptbench, featuresverify, pricingsync) — 스케줄이 가리키는 revision 기준
for n in $(aws scheduler list-schedules --name-prefix BedrockMonitor-Scheduler- --region $REGION \
    --query 'Schedules[].Name' --output text); do
  TD=$(aws scheduler get-schedule --name "$n" --region $REGION \
    --query 'Target.EcsParameters.TaskDefinitionArn' --output text)
  echo "$n $TD $(aws ecs describe-task-definition --task-definition "$TD" --region $REGION \
    --query 'taskDefinition.containerDefinitions[0].image' --output text)"
done
```

### 기록 보관 (역사 — 롤백에 쓰지 말 것)

아래 두 항목은 2026-07-09 당시 기록이다. 적힌 revision 중 일부(예: `BedrockMonitorAppServicesBackendTaskDef81C53F03:36`)는 이후
CDK 배포로 INACTIVE가 되어 `update-service`에 쓸 수 없고, ACTIVE로 남은 것도 v2.7.0 이전 코드와 env다. 스케줄 태스크도 당시
2개(autoprober, insights)만 있었고, 끝의 `cdk deploy BedrockMonitor-Edge`는 이미지 context가 없는 옛 형태다(§B 참고).
롤백은 위 절차를 쓴다.

#### v2.7.0 배포 전 상태 (2026-07-09 기록)

```bash
REGION=ap-northeast-2
aws ecs update-service --cluster bedrock-monitor --service backend --region $REGION \
  --task-definition BedrockMonitorAppServicesBackendTaskDef81C53F03:36
aws ecs update-service --cluster bedrock-monitor --service frontend --region $REGION \
  --task-definition BedrockMonitorAppServicesFrontendTaskDefB3083787:22
# autoprober 스케줄: BedrockMonitorSchedulerAutoProberTaskDefF8B95086:24
# insights 스케줄:   BedrockMonitorSchedulerInsightsTaskDef9396CE7C:17
# v2.6.2 이미지: backend-v2@sha256:8ec3ff6d… / frontend@sha256:41383b05…
# 주의: v2.7.0의 probe_results_hourly 테이블·집계 데이터는 롤백 시에도 무해 (읽는 곳 없음)
```


#### v2.6.2 배포 전 상태 (2026-07-09 기록, v2.6.1)

문제 시 아래 task definition revision으로 즉시 복귀:

```bash
REGION=ap-northeast-2
aws ecs update-service --cluster bedrock-monitor --service backend --region $REGION \
  --task-definition BedrockMonitorAppServicesBackendTaskDef81C53F03:33
aws ecs update-service --cluster bedrock-monitor --service frontend --region $REGION \
  --task-definition BedrockMonitorAppServicesFrontendTaskDefB3083787:21
# autoprober 스케줄: BedrockMonitorSchedulerAutoProberTaskDefF8B95086:23
# insights 스케줄:   BedrockMonitorSchedulerInsightsTaskDef9396CE7C:16
```

| 항목 | v2.6.1 (배포 전) |
|------|------------------|
| backend image | `bedrock-monitor-backend-v2@sha256:ad07f0238d4db5a57bc611488e3fb18ee29e2e3eeaac048f7d6ca4103272dfa6` |
| frontend image | `bedrock-monitor-frontend@sha256:e0faa1b1c7a78a61cec5524c552d28b547173d03f1f58da180dd54613661aa62` |

주의: v2.6.2가 생성한 DB 인덱스 3종(`ix_probe_runs_auto_status_created`, `ix_probe_results_run_id`,
`ix_probe_results_timestamp`)은 롤백 시에도 무해하므로 DROP 불필요. CloudFront `/api/auto-probe/*`
behavior 롤백은 `git revert` 후 `cdk deploy BedrockMonitor-Edge`.

## 알람 응답

각 알람의 대응 방안:

| 알람 | 1차 조치 |
|------|----------|
| Alb5xxRatioAlarm | ECS task logs `/ecs/backend` 확인, 최근 deploy 회귀 확인 |
| AlbLatencyAlarm | RDS Performance Insights, ECS task CPU/Memory 확인 |
| BackendDownAlarm / FrontendDownAlarm | ECS service event log, task stopped reason 확인 |
| RdsCpuAlarm | RDS Performance Insights → top SQL 확인, 쿼리 최적화 또는 인스턴스 업그레이드 |
| RdsStorageAlarm | `aws rds modify-db-instance --allocated-storage <NEW>` 즉시 확장 |
| RdsConnectionsAlarm | backend AS max 줄이거나 connection pool 축소 |

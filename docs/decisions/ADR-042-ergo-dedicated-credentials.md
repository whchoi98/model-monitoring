# ADR-042: Amazon Ergo 1.0 전용 AWS access key

- **Status**: Accepted
- **Date**: 2026-12-03
- **Related**: ADR-019 (OpenAI 호환 경로와 Bedrock bearer), ADR-031 (Bedrock 채널 키와 리전), ADR-035 (모델 탐색 일일 검증 런), ADR-041 (Amazon Ergo 1.0), v2.46.1(예정)

## Context

사용자 요청(2026-12-03): Ergo만 따로 준 AWS access key와 secret key로 모니터링한다. 키 값은 대화로 받았고 저장소, 로그, 문서에
적지 않는다.

받은 키를 읽기 전용 호출로 확인했다(2026-12-03).

| 확인 | 결과 |
|------|------|
| `sts get-caller-identity` | 운영 계정과 다른 AWS 계정의 IAM 사용자 |
| 그 사용자의 정책 | `AdministratorAccess` (관리자 키) |
| Converse (`global.amazon.ergo-1.0` 서울, `us.amazon.ergo-1.0` us-east-1) | 둘 다 200 |
| 그 키로 서명한 단기 Bedrock bearer로 `/openai/v1` Responses, Chat Completions | 두 리전 모두 200 |
| OptimizePrompt (us-east-1, `amazon.ergo-1.0`) | `ValidationException: Invalid model ID`. 운영 계정에서도 같은 날 같은 오류였다(Nova 2.0 Lite는 두 계정 모두 200) |

v2.46.0까지 Ergo 호출은 두 자격을 썼다. Converse와 InvokeModel은 태스크 역할(IAM), OpenAI 호환 경로(`/openai/v1`)는 운영
Bedrock 장기 키(`OPENAI_API_KEY`)다. 둘 다 운영 계정의 자격이다.

풀어야 할 것은 네 가지였다.

1. **Ergo만 다른 자격으로 부른다.** 같은 프로세스가 나머지 52채널은 태스크 역할로 부른다. 프로세스 환경에 `AWS_ACCESS_KEY_ID`를
   넣으면 Bedrock 호출 전체와 DB 외 AWS 호출(SES, AgentCore, Price List)까지 그 키로 바뀐다.
2. **OpenAI 호환 경로의 주소가 GPT 채널과 같다.** Ergo의 `/openai/v1` 주소는 GPT Global CRIS, US CRIS와 같은
   `bedrock-runtime.<region>.amazonaws.com/openai/v1`이고, 패리티의 OpenAI 클라이언트는 주소 하나에 하나씩 캐시된다.
3. **모델 탐색 예제는 자식 프로세스다.** 예제 코드가 스스로 boto3 클라이언트를 만들고 `OPENAI_API_KEY`를 읽는다. 예제 텍스트를
   바꾸면 `code_sha`가 바뀌어 화면에 "예제 변경"이 뜬다.
4. **받은 키는 관리자 키다.** 운영 태스크 일곱 개와 backend 서비스가 다른 계정의 관리자 권한을 갖게 된다.

## Decision

사용자 결정 세 가지(2026-12-03, 모두 권장안 선택):

| 질문 | 결정 |
|------|------|
| 저장할 키 | 받은 관리자 키는 저장하지 않는다. 같은 계정에 Ergo만 호출할 수 있는 IAM 사용자를 만들고 그 키를 저장한다 |
| 적용 범위 | 모든 Ergo 호출 — 자동 프로브, 수동 프로브와 Comparison Lab, 패리티 세 surface, 모델 탐색 예제 셋 |
| 진행 범위 | PR 생성까지. IAM 사용자 생성, 키 저장, 배포는 PR 확인 뒤 별도 지시 |

1. **env 두 개와 한 모듈** — `ERGO_AWS_ACCESS_KEY_ID`, `ERGO_AWS_SECRET_ACCESS_KEY`. 이름이 `AWS_`로 시작하지 않는다. boto3가
   스스로 읽지 않고, 모델 탐색 자식의 허용 목록(`AWS_*`)도 넘기지 않는다. 어느 모델이 전용 키를 쓰는지는
   `backend/bedrock_credentials.py`의 `_DEDICATED` 표 한 곳에만 있다(표지 `"amazon.ergo"`, 채널 키의 부분 문자열 —
   `prober._REASONING_FIRST_MODEL_PATTERNS`와 같은 규칙).
2. **규칙**
   - 두 env가 모두 있으면 Ergo 호출은 그 키로 서명한다. 다른 모델은 태스크 역할 그대로다.
   - env가 없으면(로컬 실행, 테스트) Ergo도 기본 자격을 쓴다.
   - **기본 자격으로 되돌아가지 않는다.** 주입된 키로 호출이 실패하면 그 Ergo 호출이 오류다. 지워지거나 교체된 키가 조용히
     운영 계정 호출로 바뀌지 않고 Ergo 오류 행으로 드러난다.
   - 둘 중 하나만 있으면 키가 없는 것으로 본다. 프로세스당 한 번 WARNING을 남기고 기본 자격을 쓴다.
   - 공백만 있는 값과 `disabled`(대소문자 무관)는 없는 값이다. 두 변수 모두 `disabled`면 WARNING 없이 기본 자격을 쓴다.
     SSM 파라미터는 태스크가 뜨려면 있어야 하므로, 키는 파라미터를 지워서가 아니라 값으로 끈다.
   - secret은 로그에 남기지 않고 `DedicatedKey`의 repr에도 없다. 로그는 access key id의 끝 네 글자만 적는다.
3. **호출 경로별 적용**

   | 경로 | 호출하는 곳 | 전용 키 적용 |
   |------|-------------|--------------|
   | Converse 스트림 | 자동 프로브(`auto_prober`), 수동 프로브, Comparison Lab | `prober._get_bedrock_client(region, model_id)` — 키가 있으면 `aws_access_key_id`, `aws_secret_access_key`를 넘긴 클라이언트. 캐시 키는 `<region>#<키 이름>`이라 같은 리전의 기본 클라이언트와 섞이지 않는다 |
   | Converse (패리티) | `parity.runner._execute` | 같은 함수 |
   | Chat Completions, Responses (패리티) | `parity.runner._execute` | 전용 키로 서명한 단기 Bedrock bearer(`aws_bedrock_token_generator`, 12시간 유효)를 쓴 OpenAI 클라이언트. 캐시는 (주소, 키 이름)이고 30분마다 새 토큰으로 다시 만든다. 같은 주소의 GPT 채널은 운영 `OPENAI_API_KEY` 클라이언트 그대로다 |
   | 모델 탐색 예제 Converse, InvokeModel | 자식 프로세스 | 자식 env의 `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`를 전용 키로 넣고 부모의 세션 토큰, 프로파일, 컨테이너 자격 주소(`AWS_CONTAINER_*`)를 뺀다 |
   | 모델 탐색 예제 Responses | 자식 프로세스 | 자식 env의 `OPENAI_API_KEY`를 전용 키의 단기 bearer로 넣는다 |

   bearer는 서명만 하는 로컬 계산이라 요청이 나가지 않는다. 예제 텍스트는 바꾸지 않았다(`code_sha` 유지). 자식 출력의 키 값과
   bearer는 기존 `execute.mask`가 가린다.
4. **CDK** — SSM SecureString `/bedrock-monitor/ergo-aws-access-key-id`, `/bedrock-monitor/ergo-aws-secret-access-key`를
   backend 서비스와 스케줄 태스크 일곱 개의 secret으로 주입한다(`app-services-stack.ts` `backendSecrets`,
   `scheduler-stack.ts` `buildTaskDef`). 스케줄 태스크는 공용 secrets 블록이라 Ergo를 부르지 않는 태스크(Insights, GptBench,
   FeaturesVerify, PricingSync)도 받는다. 기존 `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`와 같은 방식이다.
5. **Ergo 전용 IAM 사용자의 정책** — 계정 id는 `<ERGO_ACCOUNT_ID>`로 적는다.

   ```json
   {"Version": "2012-10-17", "Statement": [
     {"Sid": "InvokeErgo", "Effect": "Allow",
      "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream", "bedrock:CountTokens"],
      "Resource": ["arn:aws:bedrock:ap-northeast-2:<ERGO_ACCOUNT_ID>:inference-profile/global.amazon.ergo-1.0",
                   "arn:aws:bedrock:us-east-1:<ERGO_ACCOUNT_ID>:inference-profile/us.amazon.ergo-1.0",
                   "arn:aws:bedrock:*::foundation-model/amazon.ergo-1.0"]},
     {"Sid": "ResponsesApiDefaultProject", "Effect": "Allow",
      "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
      "Resource": ["arn:aws:bedrock:ap-northeast-2:<ERGO_ACCOUNT_ID>:project/default",
                   "arn:aws:bedrock:us-east-1:<ERGO_ACCOUNT_ID>:project/default"]},
     {"Sid": "BedrockBearerToken", "Effect": "Allow", "Action": "bedrock:CallWithBearerToken", "Resource": "*"},
     {"Sid": "WebSearchTool", "Effect": "Allow",
      "Action": ["bedrock-websearch:InvokeSearch", "bedrock-websearch:InvokeFetch", "bedrock-websearch:ExternalWebAccess"],
      "Resource": "*"}]}
   ```

   문장마다 빼면 생기는 일(2026-12-03, 관리자 키에 이 정책을 세션 정책으로 건 임시 자격으로 확인 — IAM 리소스는 만들지 않았다):

   | 문장 | 없을 때 |
   |------|---------|
   | `InvokeErgo`의 `bedrock:CountTokens` | 패리티 `converse/count_tokens`가 모델의 "doesn't support counting tokens"(미지원) 대신 AccessDenied(broken)가 된다 |
   | `ResponsesApiDefaultProject` | Responses 11셀이 401 "not authorized to perform: bedrock:InvokeModel on resource: …:project/default" |
   | `BedrockBearerToken` | OpenAI 호환 경로 전체가 거부된다 |
   | `WebSearchTool` | US 채널 `responses/web_search`가 403 "You don't have access to the model with the specified model ID". 세 동작 중 `ExternalWebAccess`가 빠져도 같다. `bedrock:*`를 줘도 풀리지 않는다(서비스 접두사가 다르다) |

6. **OptimizePrompt는 범위 밖** — `/prompts`의 Ergo 대상은 태스크 역할로 호출한다. 2026-12-03에는 두 계정 모두 Ergo를
   `Invalid model ID`로 거부해 계정과 무관한 문제다.
7. **단가는 그대로** — PricingSync는 자기 역할로 AWS Price List를 읽는다. 공개 단가라 계정과 무관하다.

## Consequences

- **Ergo 호출 비용은 전용 키의 계정에 청구된다.** `/cost` 화면은 토큰 수와 공개 단가로 계산하므로 값이 달라지지 않는다.
  운영 계정의 Ergo 사용량은 배포 뒤 0이 된다.
- **할당량과 모델 액세스도 그 계정 기준이다.** 스로틀링이나 액세스 거부가 운영 계정과 다르게 나올 수 있다.
- **배포 순서가 생겼다.** SSM 파라미터 두 개가 CDK 배포보다 먼저 있어야 한다. 없으면 ECS가 secret을 풀지 못해 backend 새 태스크와
  스케줄 태스크 일곱 개가 뜨지 않는다(`deploy.md` §4-0.7, §5-19).
- **키를 끄는 방법.** 파라미터를 지우면 태스크가 뜨지 않으므로 지우지 않는다. 두 값을 `disabled`로 덮어쓰면 코드가 키 없음으로
  읽어 Ergo가 태스크 역할로 돌아간다. backend 서비스는 새 태스크가 떠야 반영되고 스케줄 태스크는 다음 실행부터다. 전용 키 없이
  이 저장소를 배포하는 계정도 두 파라미터를 `disabled`로 만들어 둔다.
- **키 교체.** 새 키를 만들어 두 파라미터를 덮어쓰고 backend 서비스를 다시 배포한다. 스케줄 태스크는 다음 실행부터 새 키를 쓴다.
  secret은 태스크가 뜰 때 한 번 주입되고 Bedrock 클라이언트는 프로세스 안에 캐시된다.
- **오류 문구에 전용 키 계정의 ARN이 나올 수 있다.** IAM 거부 메시지는 호출자의 ARN을 담는다. 프로브 오류 행과 패리티 증거는
  오류 문구를 그대로 저장하고 공개 화면에 보여 준다(태스크 역할의 거부도 지금 같은 방식으로 보인다). 모델 탐색 결과는 ARN의
  계정 id를 가린다.
- 실제 코드 경로 확인(2026-12-03, 받은 키를 `ERGO_AWS_*`로 넣고 `OPENAI_API_KEY`는 일부러 틀린 값으로 둔 실행):
  클라이언트의 access key가 전용 키와 같고 프로브 경로가 성공했다. 패리티는 Global 32셀 지원 29, 미지원 3, US 지원 30, 미지원 2,
  broken 0으로 2026-12-02 운영 계정 스모크와 판정이 같다. 모델 탐색은 호스트 기본 자격을 막은 상태에서 6건 모두 첫 시도에
  통과했고, 같은 조건에서 전용 키를 빼면 3건 모두 실패했다.
- 위 정책을 세션 정책으로 건 임시 자격의 패리티: Global은 관리자 키와 32셀 판정이 같다. US는 `responses/system_instructions`
  하나가 broken이었는데, 같은 셀을 네 번 더 돌리면 세 번 지원이라 권한이 아니라 모델 응답의 흔들림이다(응답에 지시한 표지가 빠진다).
- 운영 `OPENAI_API_KEY`는 Ergo 호출에 더는 쓰이지 않는다. ADR-041의 "운영 키 권한" 확인 항목은 전용 키가 주입된 환경에서는
  해당하지 않는다.

## 확인이 남은 것

- **실제 IAM 사용자의 키.** 정책은 세션 정책으로만 검증했다. IAM 사용자를 만들고 그 키를 주입한 뒤 첫 AutoProber 회차의 Ergo 두 행,
  로그의 `dedicated ergo access key ending in`, 수동 ParityRun과 ExplorerVerify 런을 본다(`deploy.md` §5-19).
- **받은 관리자 키.** 대화로 전달된 키이므로 IAM 사용자를 만든 뒤 교체(rotate)를 권한다.
- **OptimizePrompt.** v2.46.0 문서는 2026-12-02에 us-east-1 OptimizePrompt가 `amazon.ergo-1.0`을 받았다고 적었다. 2026-12-03에는
  두 계정 모두 `Invalid model ID`다. 운영 `/prompts`의 Ergo 대상이 지금 실패하는지는 확인하지 않았다.

## Alternatives

- **받은 관리자 키를 그대로 저장한다** — 코드 변경은 같지만 운영 태스크가 다른 계정의 관리자 권한을 갖는다. 사용자가 전용 키 생성을
  골랐다.
- **프로세스 환경의 `AWS_ACCESS_KEY_ID`로 넣는다** — boto3가 모든 호출에 그 키를 쓴다. Bedrock의 다른 52채널, SES,
  AgentCore Memory, Price List까지 계정이 바뀐다.
- **교차 계정 역할(`sts:AssumeRole`)** — 장기 키가 없어 더 안전하다. 다만 요청은 access key로 모니터링하는 것이었고, 상대 계정에
  신뢰 정책을 만들어야 한다. 나중에 바꾸더라도 고칠 곳은 `bedrock_credentials.py` 하나다.
- **OpenAI 호환 경로에는 그 계정의 Bedrock 장기 API 키를 따로 둔다** — 자격이 둘이 되어 교체할 것이 늘어난다. 같은 access key에서
  단기 bearer를 만들면 자격이 하나다.
- **키 호출이 실패하면 태스크 역할로 다시 부른다** — 지표는 끊기지 않지만 어느 계정에서 잰 값인지 알 수 없게 된다. 실패를 오류 행으로
  남기는 쪽을 골랐다.

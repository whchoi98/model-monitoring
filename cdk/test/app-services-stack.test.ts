// Phase 6 — AppServicesStack 단위 테스트.
import * as cdk from "aws-cdk-lib";
import { Match, Template } from "aws-cdk-lib/assertions";
import { NetworkStack } from "../lib/stacks/network-stack";
import { DataStack } from "../lib/stacks/data-stack";
import { ClusterStack } from "../lib/stacks/cluster-stack";
import { AgentCoreStack } from "../lib/stacks/agentcore-stack";
import { AppServicesStack } from "../lib/stacks/app-services-stack";

const env: cdk.Environment = { account: "111111111111", region: "us-east-1" };

describe("AppServicesStack", () => {
  let template: Template;

  beforeAll(() => {
    const app = new cdk.App();
    const network = new NetworkStack(app, "Network", { env });
    const data = new DataStack(app, "Data", {
      env,
      vpc: network.vpc,
      dataSubnets: network.dataSubnets,
    });
    const cluster = new ClusterStack(app, "Cluster", { env, vpc: network.vpc });
    const agentCore = new AgentCoreStack(app, "AgentCore", { env });
    const app_ = new AppServicesStack(app, "AppServices", {
      env,
      vpc: network.vpc,
      appSubnets: network.appSubnets,
      cluster: cluster.cluster,
      backendRepo: cluster.backendRepo,
      frontendRepo: cluster.frontendRepo,
      dbSecret: data.dbSecret,
      dbSecurityGroup: data.dbSecurityGroup,
      jwtSecretParam: data.jwtSecretParam,
      agentCoreMemoryAccessPolicy: agentCore.memoryAccessPolicy,
      agentCoreMemoryIdParam: agentCore.memoryIdParam,
    });
    template = Template.fromStack(app_);
  });

  it("ECS Service가 정확히 2개 생성된다", () => {
    template.resourceCountIs("AWS::ECS::Service", 2);
  });

  it("backend receives the public origin required for visitor heartbeats", () => {
    template.hasResourceProperties("AWS::ECS::TaskDefinition", Match.objectLike({
      ContainerDefinitions: Match.arrayWith([Match.objectLike({
        Name: "backend",
        Environment: Match.arrayWith([{
          Name: "PRESENCE_ALLOWED_ORIGINS", Value: "https://llm-monitor.whchoi.net",
        }]),
      })]),
    }));
  });

  it("backend Service는 헬스체크 유예 300s (기동 마이그레이션 ~130s 실측, 2026-09-06 롤백 재발 방지)", () => {
    template.hasResourceProperties("AWS::ECS::Service", Match.objectLike({
      ServiceName: "backend",
      HealthCheckGracePeriodSeconds: 300,
    }));
  });

  it("Task Definition이 2개 생성되고 awsvpc 모드를 사용한다", () => {
    template.resourceCountIs("AWS::ECS::TaskDefinition", 2);
    template.hasResourceProperties("AWS::ECS::TaskDefinition", Match.objectLike({
      NetworkMode: "awsvpc",
      RequiresCompatibilities: ["FARGATE"],
      Cpu: "512",
      Memory: "1024",
    }));
  });

  it("Target Group이 2개 생성되고 ip 타겟 타입을 사용한다", () => {
    template.resourceCountIs("AWS::ElasticLoadBalancingV2::TargetGroup", 2);
    template.hasResourceProperties("AWS::ElasticLoadBalancingV2::TargetGroup", Match.objectLike({
      TargetType: "ip",
      Protocol: "HTTP",
    }));
  });

  it("backend Service 컨테이너는 8000 포트, frontend는 3000 포트를 노출한다", () => {
    template.hasResourceProperties("AWS::ECS::TaskDefinition", Match.objectLike({
      ContainerDefinitions: Match.arrayWith([
        Match.objectLike({
          Name: "backend",
          PortMappings: Match.arrayWith([
            Match.objectLike({ ContainerPort: 8000 }),
          ]),
        }),
      ]),
    }));
    template.hasResourceProperties("AWS::ECS::TaskDefinition", Match.objectLike({
      ContainerDefinitions: Match.arrayWith([
        Match.objectLike({
          Name: "frontend",
          PortMappings: Match.arrayWith([
            Match.objectLike({ ContainerPort: 3000 }),
          ]),
        }),
      ]),
    }));
  });

  it("IAM Role: ExecRole × 2 + TaskRole × 2 = 4개", () => {
    // SG ingress 등 추가 Role이 있을 수 있어 최소 4개 이상.
    const roles = template.findResources("AWS::IAM::Role");
    expect(Object.keys(roles).length).toBeGreaterThanOrEqual(4);
  });

  it("backend TaskRole에 Bedrock InvokeModel 권한이 부여된다", () => {
    template.hasResourceProperties("AWS::IAM::Policy", Match.objectLike({
      PolicyDocument: Match.objectLike({
        Statement: Match.arrayWith([
          Match.objectLike({
            Sid: "BedrockInvokeModel",
            Action: Match.arrayWith([
              "bedrock:InvokeModel",
              "bedrock:InvokeModelWithResponseStream",
            ]),
          }),
        ]),
      }),
    }));
  });

  it("backend SG → RDS SG 5432 ingress 규칙이 추가된다", () => {
    template.hasResourceProperties("AWS::EC2::SecurityGroupIngress", Match.objectLike({
      IpProtocol: "tcp",
      FromPort: 5432,
      ToPort: 5432,
    }));
  });

  it("Auto Scaling Target이 2개 (frontend / backend)", () => {
    template.resourceCountIs("AWS::ApplicationAutoScaling::ScalableTarget", 2);
  });

  it("Internal ALB가 1개 생성된다 (Scheme=internal)", () => {
    template.resourceCountIs("AWS::ElasticLoadBalancingV2::LoadBalancer", 1);
    template.hasResourceProperties("AWS::ElasticLoadBalancingV2::LoadBalancer", Match.objectLike({
      Scheme: "internal",
    }));
  });

  it("HTTPS:443 + HTTP:80 listener 둘 다 존재 (cert 정착 전 임시)", () => {
    template.resourceCountIs("AWS::ElasticLoadBalancingV2::Listener", 2);
    template.hasResourceProperties("AWS::ElasticLoadBalancingV2::Listener", Match.objectLike({
      Port: 443,
      Protocol: "HTTPS",
    }));
    template.hasResourceProperties("AWS::ElasticLoadBalancingV2::Listener", Match.objectLike({
      Port: 80,
      Protocol: "HTTP",
    }));
  });

  it("Listener Rule /api/* → priority 10 (backend TG forward)", () => {
    template.hasResourceProperties("AWS::ElasticLoadBalancingV2::ListenerRule", Match.objectLike({
      Priority: 10,
      Conditions: Match.arrayWith([
        Match.objectLike({
          Field: "path-pattern",
          PathPatternConfig: Match.objectLike({ Values: ["/api/*"] }),
        }),
      ]),
    }));
  });

  it("ALB drop_invalid_header_fields가 활성화된다", () => {
    template.hasResourceProperties("AWS::ElasticLoadBalancingV2::LoadBalancer", Match.objectLike({
      LoadBalancerAttributes: Match.arrayWith([
        Match.objectLike({ Key: "routing.http.drop_invalid_header_fields.enabled", Value: "true" }),
      ]),
    }));
  });

  it("backend env에 OpenAI US CRIS 라우팅 + GPT-6 Astra model id가 주입된다 (v2.25.0)", () => {
    template.hasResourceProperties("AWS::ECS::TaskDefinition", Match.objectLike({
      ContainerDefinitions: Match.arrayWith([Match.objectLike({
        Name: "backend",
        Environment: Match.arrayWith([
          Match.objectLike({ Name: "OPENAI_US_BASE_URL", Value: "https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1" }),
          Match.objectLike({ Name: "BEDROCK_OPENAI_GPT_6_ASTRA_MODEL_ID", Value: "openai.gpt-6-astra" }),
        ]),
      })]),
    }));
  });

  it("backend env에 GPT-6 Sol/Luna model id가 주입된다 (v2.27.0)", () => {
    template.hasResourceProperties("AWS::ECS::TaskDefinition", Match.objectLike({
      ContainerDefinitions: Match.arrayWith([Match.objectLike({
        Name: "backend",
        Environment: Match.arrayWith([
          Match.objectLike({ Name: "BEDROCK_OPENAI_GPT_6_SOL_MODEL_ID", Value: "openai.gpt-6-sol" }),
          Match.objectLike({ Name: "BEDROCK_OPENAI_GPT_6_LUNA_MODEL_ID", Value: "openai.gpt-6-luna" }),
        ]),
      })]),
    }));
  });

  it("backend env에 GPT-6.1 Sol model id가 주입된다 (v2.32.0)", () => {
    template.hasResourceProperties("AWS::ECS::TaskDefinition", Match.objectLike({
      ContainerDefinitions: Match.arrayWith([Match.objectLike({ Name: "backend",
        Environment: Match.arrayWith([Match.objectLike({ Name: "BEDROCK_OPENAI_GPT_61_SOL_MODEL_ID", Value: "openai.gpt-6.1-sol" })]) })]) }));
  });

  it("backend env에 GPT-6.1 Terra model id가 주입된다 (v2.38.0)", () => {
    template.hasResourceProperties("AWS::ECS::TaskDefinition", Match.objectLike({
      ContainerDefinitions: Match.arrayWith([Match.objectLike({ Name: "backend",
        Environment: Match.arrayWith([Match.objectLike({ Name: "BEDROCK_OPENAI_GPT_61_TERRA_MODEL_ID", Value: "openai.gpt-6.1-terra" })]) })]) }));
  });

  it.each([
    ["BEDROCK_OPENAI_GPT_62_ASTRA_MODEL_ID", "openai.gpt-6.2-astra"],
    ["BEDROCK_OPENAI_GPT_62_SOL_MODEL_ID", "openai.gpt-6.2-sol"],
  ])("backend env에 GPT-6.2 model id %s가 주입된다 (v2.44.0)", (name, value) => {
    template.hasResourceProperties("AWS::ECS::TaskDefinition", Match.objectLike({
      ContainerDefinitions: Match.arrayWith([Match.objectLike({ Name: "backend",
        Environment: Match.arrayWith([Match.objectLike({ Name: name, Value: value })]) })]) }));
  });

  it("backend env에 GPT-6.3 Astra model id가 주입된다 (v2.47.0)", () => {
    template.hasResourceProperties("AWS::ECS::TaskDefinition", Match.objectLike({
      ContainerDefinitions: Match.arrayWith([Match.objectLike({ Name: "backend",
        Environment: Match.arrayWith([Match.objectLike({ Name: "BEDROCK_OPENAI_GPT_63_ASTRA_MODEL_ID", Value: "openai.gpt-6.3-astra" })]) })]) }));
  });

  it("backend env에 GPT 5.4 model id가 없다 (v2.39.0 — 모니터링에서 뺐다)", () => {
    const backend = Object.values(template.findResources("AWS::ECS::TaskDefinition"))
      .flatMap((r: any) => r.Properties.ContainerDefinitions).filter((c: any) => c.Name === "backend");
    expect(backend).toHaveLength(1);
    const names = backend[0].Environment.map((e: any) => e.Name);
    expect(names).not.toContain("BEDROCK_OPENAI_GPT_54_MODEL_ID");
    expect(names).not.toContain("OPENAI_1P_GPT_54_MODEL_ID");
  });

  it.each([
    ["BEDROCK_OPENAI_GPT_56_SOL_MODEL_ID", "openai.gpt-5.6-sol"],
    ["BEDROCK_OPENAI_GPT_56_TERRA_MODEL_ID", "openai.gpt-5.6-terra"],
    ["BEDROCK_OPENAI_GPT_56_LUNA_MODEL_ID", "openai.gpt-5.6-luna"],
  ])("backend env에 GPT-5.6 model id %s가 다시 주입된다 (v2.45.0 — v2.43.0에 뺐다가 되살렸다)", (name, value) => {
    template.hasResourceProperties("AWS::ECS::TaskDefinition", Match.objectLike({
      ContainerDefinitions: Match.arrayWith([Match.objectLike({ Name: "backend",
        Environment: Match.arrayWith([Match.objectLike({ Name: name, Value: value })]) })]) }));
  });

  it("backend env에 GPT 5.5 model id와 1P model id가 없다 (v2.43.0에 뺐고 v2.45.0에도 되살리지 않았다)", () => {
    const backend = Object.values(template.findResources("AWS::ECS::TaskDefinition"))
      .flatMap((r: any) => r.Properties.ContainerDefinitions).filter((c: any) => c.Name === "backend");
    expect(backend).toHaveLength(1);
    const names = backend[0].Environment.map((e: any) => e.Name);
    for (const retired of ["BEDROCK_OPENAI_GPT_55_MODEL_ID",
      "OPENAI_1P_GPT_55_MODEL_ID", "OPENAI_1P_GPT_56_SOL_MODEL_ID", "OPENAI_1P_GPT_56_TERRA_MODEL_ID", "OPENAI_1P_GPT_56_LUNA_MODEL_ID"]) {
      expect(names).not.toContain(retired);
    }
    expect(names.filter((n: string) => n.startsWith("OPENAI_1P_GPT_"))).toEqual([]);
    expect(names.filter((n: string) => n.startsWith("BEDROCK_OPENAI_GPT_5")).sort()).toEqual(
      ["BEDROCK_OPENAI_GPT_56_LUNA_MODEL_ID", "BEDROCK_OPENAI_GPT_56_SOL_MODEL_ID", "BEDROCK_OPENAI_GPT_56_TERRA_MODEL_ID"]);
  });

  it("backend는 Ergo 전용 access key 두 값을 SSM SecureString secret으로 받는다 — 평문 env에는 없다 (v2.46.1, ADR-042)", () => {
    const backend = Object.values(template.findResources("AWS::ECS::TaskDefinition"))
      .flatMap((r: any) => r.Properties.ContainerDefinitions).filter((c: any) => c.Name === "backend");
    expect(backend).toHaveLength(1);
    const secrets = Object.fromEntries((backend[0].Secrets ?? []).map((s: any) => [s.Name, JSON.stringify(s.ValueFrom)]));
    expect(secrets.ERGO_AWS_ACCESS_KEY_ID).toContain(":parameter/bedrock-monitor/ergo-aws-access-key-id");
    expect(secrets.ERGO_AWS_SECRET_ACCESS_KEY).toContain(":parameter/bedrock-monitor/ergo-aws-secret-access-key");
    const envNames = backend[0].Environment.map((e: any) => e.Name);
    expect(envNames.filter((n: string) => n.startsWith("ERGO_"))).toEqual([]);
  });

  it("frontend 컨테이너는 Ergo 전용 access key를 받지 않는다 (v2.46.1)", () => {
    const frontend = Object.values(template.findResources("AWS::ECS::TaskDefinition"))
      .flatMap((r: any) => r.Properties.ContainerDefinitions).filter((c: any) => c.Name !== "backend");
    expect(frontend).toHaveLength(1);
    expect((frontend[0].Secrets ?? []).map((s: any) => s.Name).filter((n: string) => n.startsWith("ERGO_"))).toEqual([]);
  });
});

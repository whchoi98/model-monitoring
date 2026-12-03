"""v2.46.1 (2026-12-03) — Amazon Ergo 1.0 is called with a dedicated AWS access key (ADR-042).

User request 2026-12-03: Ergo alone is monitored with an access key of another AWS account. Decisions the same day:
the key stored for the tasks is a new one that may only call Ergo (not the administrator key that was pasted), every
Ergo model call uses it (automatic probe, manual probe, Comparison Lab, the three parity surfaces, the three Model
Explorer examples), and the work stops at a pull request.

Live checks behind these pins (2026-12-03): with an access key of that account `global.amazon.ergo-1.0` (Seoul) and
`us.amazon.ergo-1.0` (us-east-1) answered Converse with 200, and a short-term bearer made from the same key answered
Responses and Chat Completions on both regions' bedrock-runtime `/openai/v1`.

The key reaches the code as `ERGO_AWS_ACCESS_KEY_ID` and `ERGO_AWS_SECRET_ACCESS_KEY`. Without them every model,
Ergo included, keeps the default credentials. The values below are made up.
"""

import base64
import logging
import sys
import types
from queue import Queue
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import auto_prober as worker
import bedrock_credentials
import models
import prober
from model_explorer import execute as executor
from model_explorer import runner as explorer_runner
from model_explorer.execute import Outcome

E_G = "global.amazon.ergo-1.0"
E_US = "us.amazon.ergo-1.0"
NOVA = "us.amazon.nova-2-lite-v1:0"
OPUS_G = "global.anthropic.claude-opus-5"
GPT_SOL_G = "openai:global:global.openai.gpt-6-sol"
SEOUL_URL = "https://bedrock-runtime.ap-northeast-2.amazonaws.com/openai/v1"

ACCESS_KEY = "TESTDEDICATEDKEYID0042"
SECRET_KEY = "made-up-secret-for-tests-only-000000000042"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    """No dedicated key and no cached client unless a test sets one."""
    monkeypatch.delenv(bedrock_credentials.ERGO_ACCESS_KEY_ENV, raising=False)
    monkeypatch.delenv(bedrock_credentials.ERGO_SECRET_KEY_ENV, raising=False)
    monkeypatch.setattr(prober, "_client_cache", {})
    monkeypatch.setattr(bedrock_credentials, "_warned", set())


@pytest.fixture()
def dedicated(monkeypatch):
    monkeypatch.setenv(bedrock_credentials.ERGO_ACCESS_KEY_ENV, ACCESS_KEY)
    monkeypatch.setenv(bedrock_credentials.ERGO_SECRET_KEY_ENV, SECRET_KEY)


def _signed_query(token: str) -> dict[str, list[str]]:
    """The presigned request inside a Bedrock bearer token."""
    assert token.startswith("bedrock-api-key-")
    url = base64.b64decode(token.removeprefix("bedrock-api-key-")).decode()
    return parse_qs(urlsplit("https://" + url).query)


# ---------------------------------------------------------------- which model gets the key

def test_the_two_env_names_do_not_start_with_aws():
    # boto3 and the Model Explorer child (allow-list: AWS_*) must never pick the dedicated key up by themselves
    assert bedrock_credentials.ERGO_ACCESS_KEY_ENV == "ERGO_AWS_ACCESS_KEY_ID"
    assert bedrock_credentials.ERGO_SECRET_KEY_ENV == "ERGO_AWS_SECRET_ACCESS_KEY"


@pytest.mark.parametrize("model_id", [E_G, E_US])
def test_without_the_env_ergo_has_no_dedicated_key(model_id):
    assert bedrock_credentials.dedicated_key(model_id) is None


@pytest.mark.parametrize("model_id", [E_G, E_US])
def test_ergo_gets_the_dedicated_key(dedicated, model_id):
    key = bedrock_credentials.dedicated_key(model_id)
    assert (key.name, key.access_key_id, key.secret_access_key) == ("ergo", ACCESS_KEY, SECRET_KEY)


@pytest.mark.parametrize("model_id", [
    NOVA, OPUS_G, GPT_SOL_G, "anthropic:claude-opus-5", "bedrock:ap-northeast-2:anthropic.claude-opus-5", "", None,
])
def test_no_other_model_gets_it(dedicated, model_id):
    assert bedrock_credentials.dedicated_key(model_id) is None


def test_in_the_catalog_only_the_two_ergo_channels_get_it(dedicated):
    keyed = [mid for mid in prober.AVAILABLE_MODELS if bedrock_credentials.dedicated_key(mid) is not None]
    assert keyed == [E_G, E_US]


@pytest.mark.parametrize("present", [bedrock_credentials.ERGO_ACCESS_KEY_ENV, bedrock_credentials.ERGO_SECRET_KEY_ENV])
def test_half_a_key_is_no_key_and_is_reported_once(monkeypatch, caplog, present):
    monkeypatch.setenv(present, SECRET_KEY)
    with caplog.at_level(logging.WARNING, logger="bedrock_credentials"):
        assert bedrock_credentials.dedicated_key(E_G) is None
        assert bedrock_credentials.dedicated_key(E_US) is None
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "ERGO_AWS_ACCESS_KEY_ID" in warnings[0] and "ERGO_AWS_SECRET_ACCESS_KEY" in warnings[0]
    assert SECRET_KEY not in warnings[0]


def test_a_blank_value_counts_as_missing(monkeypatch):
    monkeypatch.setenv(bedrock_credentials.ERGO_ACCESS_KEY_ENV, ACCESS_KEY)
    monkeypatch.setenv(bedrock_credentials.ERGO_SECRET_KEY_ENV, "  ")
    assert bedrock_credentials.dedicated_key(E_G) is None


@pytest.mark.parametrize("value", ["disabled", "DISABLED", "  Disabled  "])
def test_the_word_disabled_in_both_variables_switches_the_key_off_without_a_warning(monkeypatch, caplog, value):
    """The two SSM parameters must exist for the tasks to start, so the key is switched off by value, not by deletion."""
    monkeypatch.setenv(bedrock_credentials.ERGO_ACCESS_KEY_ENV, value)
    monkeypatch.setenv(bedrock_credentials.ERGO_SECRET_KEY_ENV, value)
    with caplog.at_level(logging.WARNING, logger="bedrock_credentials"):
        assert bedrock_credentials.dedicated_key(E_G) is None
        assert bedrock_credentials.dedicated_key(E_US) is None
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []
    assert prober._get_bedrock_client("us-east-1", E_US) is prober._get_bedrock_client("us-east-1", NOVA)


def test_disabled_in_one_variable_only_is_half_a_key(monkeypatch, caplog):
    monkeypatch.setenv(bedrock_credentials.ERGO_ACCESS_KEY_ENV, ACCESS_KEY)
    monkeypatch.setenv(bedrock_credentials.ERGO_SECRET_KEY_ENV, "disabled")
    with caplog.at_level(logging.WARNING, logger="bedrock_credentials"):
        assert bedrock_credentials.dedicated_key(E_G) is None
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


def test_the_secret_never_shows_in_the_repr(dedicated):
    key = bedrock_credentials.dedicated_key(E_G)
    assert SECRET_KEY not in repr(key) and SECRET_KEY not in str(key)
    assert key.tail == "0042"


@pytest.mark.parametrize("region", ["ap-northeast-2", "us-east-1"])
def test_the_bearer_is_signed_with_the_dedicated_key_for_the_region(dedicated, region):
    key = bedrock_credentials.dedicated_key(E_G)
    token = bedrock_credentials.bearer_token(key, region)
    query = _signed_query(token)
    assert query["X-Amz-Credential"] == [f"{ACCESS_KEY}/{query['X-Amz-Date'][0][:8]}/{region}/bedrock/aws4_request"]
    assert query["Action"] == ["CallWithBearerToken"]
    assert "X-Amz-Security-Token" not in query  # a long-term key: no session token
    assert SECRET_KEY not in token


# ---------------------------------------------------------------- the Bedrock client of a probe

def test_the_ergo_client_signs_with_the_dedicated_key(dedicated):
    client = prober._get_bedrock_client("ap-northeast-2", E_G)
    credentials = client._get_credentials()
    assert (credentials.access_key, credentials.secret_key, credentials.token) == (ACCESS_KEY, SECRET_KEY, None)
    assert client.meta.region_name == "ap-northeast-2"
    assert client.meta.service_model.service_name == "bedrock-runtime"
    assert prober._get_bedrock_client("ap-northeast-2", E_G) is client  # cached


def test_other_models_keep_the_default_client_of_the_same_region(dedicated):
    ergo = prober._get_bedrock_client("us-east-1", E_US)
    default = prober._get_bedrock_client("us-east-1")
    assert prober._get_bedrock_client("us-east-1", NOVA) is default
    assert prober._get_bedrock_client("us-east-1", "us.anthropic.claude-opus-5") is default
    assert ergo is not default
    credentials = default._get_credentials()
    assert credentials is None or credentials.access_key != ACCESS_KEY


def test_without_the_env_ergo_uses_the_default_client():
    assert prober._get_bedrock_client("us-east-1", E_US) is prober._get_bedrock_client("us-east-1")


def test_the_log_names_the_key_by_its_last_four_characters_only(dedicated, caplog):
    with caplog.at_level(logging.INFO, logger="prober"):
        prober._get_bedrock_client("ap-northeast-2", E_G)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "0042" in text and "ap-northeast-2" in text
    assert ACCESS_KEY not in text and SECRET_KEY not in text


# ---------------------------------------------------------------- every caller hands the model id over

class _Stream:
    """A Converse stream of one text delta."""

    def __init__(self):
        self.calls: list[dict] = []

    def converse_stream(self, **kwargs):
        self.calls.append(kwargs)
        return {"stream": iter([
            {"contentBlockDelta": {"delta": {"text": "pong"}}},
            {"messageStop": {"stopReason": "end_turn"}},
            {"metadata": {"usage": {"inputTokens": 5, "outputTokens": 2}, "metrics": {"latencyMs": 10}}},
        ])}


def test_the_automatic_cycle_asks_for_the_client_with_the_model_id(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'cycle.db'}", connect_args={"check_same_thread": False})
    models.Base.metadata.create_all(engine)
    monkeypatch.setattr(worker, "SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(worker, "_CYCLE_POLL_SECONDS", 0.02)
    monkeypatch.setattr(worker.auto_prober, "current_cycle_running", False)
    monkeypatch.setenv("RETENTION_DAYS", "0")
    monkeypatch.setattr(worker, "AVAILABLE_MODELS", {E_G: "Bedrock Ergo 1.0 (Global)", NOVA: "Bedrock Nova 2.0 Lite (US)"})
    asked: list[tuple] = []
    monkeypatch.setattr(worker, "_get_bedrock_client", lambda region, model_id=None: asked.append((region, model_id)))
    monkeypatch.setattr(worker, "_probe_single_model", lambda *args, **kwargs: None)

    worker.run_cycle()
    engine.dispose()

    assert sorted(asked) == [("ap-northeast-2", E_G), ("us-east-1", NOVA)]


def test_the_manual_probe_asks_for_the_client_with_the_model_id(monkeypatch):
    import database

    class _Db:
        def query(self, *args):
            return self

        def filter(self, *args):
            return self

        def first(self):
            return None

        def close(self):
            pass

    asked: list[tuple] = []
    monkeypatch.setattr(database, "SessionLocal", _Db)
    monkeypatch.setattr(prober, "_get_bedrock_client", lambda region, model_id=None: asked.append((region, model_id)))
    monkeypatch.setattr(prober, "_probe_single_model", lambda *args, **kwargs: None)

    list(prober.stream_probe_events([E_US], "hi", 0.1, 64, 1, 1, _Db(), 1))

    assert asked == [("us-east-1", E_US)]


def test_comparison_lab_asks_for_the_client_with_the_model_id(monkeypatch):
    client = _Stream()
    asked: list[tuple] = []
    monkeypatch.setattr(prober, "_get_bedrock_client",
                        lambda region, model_id=None: asked.append((region, model_id)) or client)

    prober._compare_single_model(E_G, "hi", 64, 0.1, Queue())

    assert asked == [("ap-northeast-2", E_G)]
    assert client.calls[0]["modelId"] == E_G


def test_parity_converse_asks_for_the_client_with_the_model_id(monkeypatch):
    from parity import runner
    from parity.probes import ProbeOutcome

    asked: list[tuple] = []
    monkeypatch.setattr(prober, "_get_bedrock_client",
                        lambda region, model_id=None: asked.append((region, model_id)) or "bedrock")
    monkeypatch.setattr(runner, "probe_converse", lambda client, mid, feature: ProbeOutcome("supported"))

    runner._execute(E_US, "converse", "basic")

    assert asked == [("us-east-1", E_US)]


# ---------------------------------------------------------------- parity: the OpenAI-compatible surfaces
#
# Ergo's /openai/v1 address is the one the GPT Global and US CRIS channels use, and the parity run caches one client
# per address. With a dedicated key Ergo needs its own client there, made with a bearer signed by that key.

@pytest.fixture()
def openai_clients(monkeypatch):
    from parity import runner

    created = []

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            created.append(self)

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(OpenAI=FakeOpenAI, Timeout=lambda *a, **k: (a, k)))
    monkeypatch.setattr(runner, "_openai_client_cache", {})
    monkeypatch.setattr(runner, "_dedicated_openai_cache", {})
    monkeypatch.setenv("OPENAI_API_KEY", "ABSK-fake")
    monkeypatch.setenv("OPENAI_GLOBAL_BASE_URL", SEOUL_URL)
    return created


@pytest.mark.parametrize("surface, probe_attr", [("chat_completions", "probe_chat_completions"), ("responses", "probe_responses")])
def test_parity_openai_surfaces_of_ergo_use_a_bearer_of_the_dedicated_key(dedicated, openai_clients, monkeypatch,
                                                                         surface, probe_attr):
    from parity import runner
    from parity.probes import ProbeOutcome

    used: list[tuple] = []
    monkeypatch.setattr(runner, probe_attr, lambda client, mid, feature: used.append((client, mid)) or ProbeOutcome("supported"))

    assert runner._execute(E_G, surface, "basic").status == "supported"

    (client, model_id), = used
    assert model_id == E_G
    assert set(client.kwargs) == {"api_key", "base_url"}  # SDK defaults, like every parity OpenAI client
    assert client.kwargs["base_url"] == SEOUL_URL
    assert _signed_query(client.kwargs["api_key"])["X-Amz-Credential"][0].startswith(f"{ACCESS_KEY}/")
    assert "/ap-northeast-2/bedrock/" in _signed_query(client.kwargs["api_key"])["X-Amz-Credential"][0]


def test_a_gpt_channel_on_the_same_address_keeps_the_bedrock_api_key(dedicated, openai_clients, monkeypatch):
    from parity import runner
    from parity.probes import ProbeOutcome

    used: list = []
    monkeypatch.setattr(runner, "probe_responses", lambda client, mid, feature: used.append(client) or ProbeOutcome("supported"))

    runner._execute(E_G, "responses", "basic")
    runner._execute(GPT_SOL_G, "responses", "basic")
    runner._execute(E_G, "responses", "basic")

    ergo, gpt, ergo_again = used
    assert gpt.kwargs == {"api_key": "ABSK-fake", "base_url": SEOUL_URL}
    assert ergo is not gpt and ergo.kwargs["api_key"] != "ABSK-fake"
    assert ergo_again is ergo  # one client per address and key while its bearer is fresh


def test_without_the_env_ergo_shares_the_bedrock_api_key_client(openai_clients, monkeypatch):
    from parity import runner
    from parity.probes import ProbeOutcome

    used: list = []
    monkeypatch.setattr(runner, "probe_responses", lambda client, mid, feature: used.append(client) or ProbeOutcome("supported"))

    runner._execute(E_G, "responses", "basic")
    runner._execute(GPT_SOL_G, "responses", "basic")

    assert used[0] is used[1] and used[0].kwargs == {"api_key": "ABSK-fake", "base_url": SEOUL_URL}


def test_the_dedicated_client_is_rebuilt_before_its_bearer_expires(dedicated, openai_clients, monkeypatch):
    from parity import runner

    now = [1000.0]
    monkeypatch.setattr(runner.time, "monotonic", lambda: now[0])
    key = bedrock_credentials.dedicated_key(E_G)

    first = runner._dedicated_openai_client(SEOUL_URL, key, "ap-northeast-2")
    now[0] += runner.DEDICATED_BEARER_REUSE_S - 1
    assert runner._dedicated_openai_client(SEOUL_URL, key, "ap-northeast-2") is first
    now[0] += 2
    assert runner._dedicated_openai_client(SEOUL_URL, key, "ap-northeast-2") is not first
    # the bearer is valid for 12 hours; a client is reused for a small part of that
    assert runner.DEDICATED_BEARER_REUSE_S <= 3600


# ---------------------------------------------------------------- Model Explorer: the child's environment
#
# The example text is run as shown (code_sha unchanged): boto3 reads AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY before
# the task role, and the Responses example reads its bearer from OPENAI_API_KEY.

def _parent_env():
    return {
        "PATH": "/usr/bin", "AWS_REGION": "ap-northeast-2", "OPENAI_API_KEY": "ABSK-production-key",
        "AWS_ACCESS_KEY_ID": "PARENTKEYID", "AWS_SECRET_ACCESS_KEY": "parent-secret-000000",
        "AWS_SESSION_TOKEN": "parent-session-token", "AWS_PROFILE": "someone",
        "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI": "/v2/credentials/abc",
        "AWS_CONTAINER_AUTHORIZATION_TOKEN": "container-token-000000",
        bedrock_credentials.ERGO_ACCESS_KEY_ENV: ACCESS_KEY, bedrock_credentials.ERGO_SECRET_KEY_ENV: SECRET_KEY,
    }


@pytest.mark.parametrize("model_id, region", [(E_G, "ap-northeast-2"), (E_US, "us-east-1")])
def test_an_ergo_example_runs_with_the_dedicated_key_and_its_bearer(dedicated, model_id, region):
    env = explorer_runner.job_env(model_id, _parent_env())

    assert env["AWS_ACCESS_KEY_ID"] == ACCESS_KEY and env["AWS_SECRET_ACCESS_KEY"] == SECRET_KEY
    credential = _signed_query(env["OPENAI_API_KEY"])["X-Amz-Credential"][0]
    assert credential.startswith(f"{ACCESS_KEY}/") and f"/{region}/bedrock/" in credential
    # nothing of the parent's own credentials is left for boto3 to fall back to
    for name in ("AWS_SESSION_TOKEN", "AWS_PROFILE", "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
                 "AWS_CONTAINER_AUTHORIZATION_TOKEN"):
        assert name not in env
    assert env["PATH"] == "/usr/bin" and env["AWS_REGION"] == "ap-northeast-2"


def test_other_examples_keep_the_process_environment(dedicated):
    assert explorer_runner.job_env(NOVA, _parent_env()) is None
    assert explorer_runner.job_env(GPT_SOL_G, _parent_env()) is None


def test_without_the_env_an_ergo_example_keeps_the_process_environment():
    assert explorer_runner.job_env(E_G, {"PATH": "/usr/bin"}) is None


def test_the_sweep_hands_the_environment_to_ergo_examples_only(dedicated):
    seen: dict[str, object] = {}

    def fake(code, env="not passed"):
        seen[code] = env
        return Outcome("passed", 1.0, 1, "ok", None)

    jobs = [{"model_id": E_G, "code": "ergo"}, {"model_id": NOVA, "code": "nova"}]
    explorer_runner._sweep(jobs, fake, 60.0)

    assert seen["nova"] == "not passed"  # called as before, with the code alone
    assert seen["ergo"]["AWS_ACCESS_KEY_ID"] == ACCESS_KEY


def test_the_child_sees_the_dedicated_key_and_its_output_is_masked(dedicated):
    env = explorer_runner.job_env(E_G, _parent_env())
    code = (
        'import os\n'
        'print("id", os.environ["AWS_ACCESS_KEY_ID"][-4:], "session", os.environ.get("AWS_SESSION_TOKEN"), '
        '"ergo-env", os.environ.get("ERGO_AWS_SECRET_ACCESS_KEY"))\n'
        'print("secret", os.environ["AWS_SECRET_ACCESS_KEY"])\n'
        'print("bearer", os.environ["OPENAI_API_KEY"])\n'
    )

    outcome = executor.execute(code, env=env)

    assert outcome.status == "passed"
    assert outcome.output_excerpt.splitlines() == ["id 0042 session None ergo-env None", "secret ***", "bearer ***"]

"""Dedicated AWS access keys for some Bedrock models (v2.46.1, ADR-042).

Every Bedrock model is called with the task role, except the models listed in `_DEDICATED`: when both of a model's
environment variables are set, its calls are signed with that access key instead. Amazon Ergo 1.0 is the only entry
(user request 2026-12-03 — Ergo is measured from another AWS account): `ERGO_AWS_ACCESS_KEY_ID` and
`ERGO_AWS_SECRET_ACCESS_KEY`. The names do not start with `AWS_` on purpose: boto3 never reads them by itself, and
the Model Explorer child's allow-list (`AWS_*`) does not pass them on.

Rules:
- No key in the environment (local runs, tests) → `dedicated_key` is None and the model keeps the default credentials.
- A key in the environment is used as it is. A call it cannot make is an error for that model; nothing falls back to
  the task role, so a deleted or rotated key shows up as Ergo error rows instead of a silent switch of accounts.
- Only one of the two variables set is no key: a WARNING once per process, then the default credentials.
- A blank value, or the word `disabled`, is an unset variable. The tasks do not start without the two SSM parameters
  behind the variables, so the key is switched off by storing `disabled` in both, never by deleting them.
- The secret is never logged and is left out of the dataclass repr; logs name a key by its last four characters.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import Mapping

logger = logging.getLogger(__name__)

ERGO_ACCESS_KEY_ENV = "ERGO_AWS_ACCESS_KEY_ID"
ERGO_SECRET_KEY_ENV = "ERGO_AWS_SECRET_ACCESS_KEY"

# (model id marker, key name, access key variable, secret key variable). The marker is a substring of the channel key,
# like prober._REASONING_FIRST_MODEL_PATTERNS: "amazon.ergo" is in global.amazon.ergo-1.0 and us.amazon.ergo-1.0 only.
_DEDICATED: tuple[tuple[str, str, str, str], ...] = (
    ("amazon.ergo", "ergo", ERGO_ACCESS_KEY_ENV, ERGO_SECRET_KEY_ENV),
)

# What a child process must not inherit when it runs with a dedicated key: the parent's own key, its session token,
# and every pointer boto3 could use to reach other credentials (AWS_CONTAINER_* is dropped by prefix).
_PARENT_CREDENTIAL_ENV = frozenset({
    "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_SECURITY_TOKEN",
    "AWS_PROFILE", "AWS_DEFAULT_PROFILE", "AWS_ROLE_ARN", "AWS_WEB_IDENTITY_TOKEN_FILE",
})
_PARENT_CREDENTIAL_PREFIX = "AWS_CONTAINER_"

# What an operator stores in a variable to switch the key off (compared case-insensitively, after strip()).
DISABLED_VALUE = "disabled"

_warned: set[str] = set()


def _value(env: Mapping[str, str], name: str) -> str:
    """The variable's value, or "" when it is unset, blank or `disabled`."""
    value = (env.get(name) or "").strip()
    return "" if value.lower() == DISABLED_VALUE else value


@dataclass(frozen=True)
class DedicatedKey:
    name: str
    access_key_id: str
    secret_access_key: str = field(repr=False)

    @property
    def tail(self) -> str:
        """The last four characters of the access key id — what a log may show."""
        return self.access_key_id[-4:]


def dedicated_key(model_id: str | None, env: Mapping[str, str] | None = None) -> DedicatedKey | None:
    """The access key this model is called with, or None for the default credentials."""
    if not model_id:
        return None
    env = os.environ if env is None else env
    for marker, name, access_env, secret_env in _DEDICATED:
        if marker not in model_id:
            continue
        access = _value(env, access_env)
        secret = _value(env, secret_env)
        if access and secret:
            return DedicatedKey(name, access, secret)
        if (access or secret) and name not in _warned:
            _warned.add(name)
            logger.warning("%s and %s must be set together — the %s models use the default credentials",
                           access_env, secret_env, name)
        return None
    return None


def bearer_token(key: DedicatedKey, region: str) -> str:
    """A short-term Bedrock bearer (valid 12 hours) signed with the key, for the region's `/openai/v1` endpoint.

    Signing is local: no request is made, so a fresh token per client costs nothing.
    """
    from aws_bedrock_token_generator import BedrockTokenGenerator
    from botocore.credentials import Credentials

    return BedrockTokenGenerator().get_token(Credentials(key.access_key_id, key.secret_access_key), region)


def example_env(key: DedicatedKey, region: str, env: Mapping[str, str]) -> dict[str, str]:
    """`env` for a child process that must call AWS with the key: boto3 reads the two AWS_* variables first, the
    OpenAI-compatible examples read their bearer from OPENAI_API_KEY, and nothing of the parent's credentials stays."""
    child = {k: v for k, v in env.items()
             if k not in _PARENT_CREDENTIAL_ENV and not k.startswith(_PARENT_CREDENTIAL_PREFIX)}
    child["AWS_ACCESS_KEY_ID"] = key.access_key_id
    child["AWS_SECRET_ACCESS_KEY"] = key.secret_access_key
    child["OPENAI_API_KEY"] = bearer_token(key, region)
    return child

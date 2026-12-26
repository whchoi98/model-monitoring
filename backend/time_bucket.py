"""epoch 정수 시간 버킷 — PostgreSQL(운영)과 SQLite(테스트)에서 같은 값을 내는 SQL 식.

date_trunc는 SQLite에 없고 세션 시간대를 따른다. epoch 초를 버킷 길이로 나눈 몫은 두 DB에서 같고 시간대와 무관하다.
추이 조회가 행을 Python으로 모두 가져와 묶던 것을 GROUP BY로 바꾸면서 만들었다(ADR-046).
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import BigInteger, literal_column
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.functions import FunctionElement


class _EpochBucket(FunctionElement):
    name = "epoch_bucket"
    type = BigInteger()
    inherit_cache = True


@compiles(_EpochBucket, "postgresql")
def _pg(element, compiler, **kw):
    column, seconds = (compiler.process(c, **kw) for c in element.clauses)
    return f"(floor(extract(epoch FROM {column}) / {seconds})::bigint * {seconds})"


@compiles(_EpochBucket, "sqlite")
def _sqlite(element, compiler, **kw):
    column, seconds = (compiler.process(c, **kw) for c in element.clauses)
    # 문자열에서 초까지만 쓴다 — strftime은 밀리초로 반올림해 59.9995초 이상을 다음 초로 올린다.
    return f"(CAST(strftime('%s', substr({column}, 1, 19)) AS INTEGER) / {seconds} * {seconds})"


def epoch_bucket(column, seconds: int):
    """column의 시각이 속한 버킷의 시작(epoch 초). seconds는 SQL에 상수로 들어간다 — GROUP BY와 SELECT의 식이 같아야 한다."""
    return _EpochBucket(column, literal_column(str(int(seconds))))


def bucket_start(epoch: int) -> datetime:
    return datetime.fromtimestamp(int(epoch), tz=timezone.utc)

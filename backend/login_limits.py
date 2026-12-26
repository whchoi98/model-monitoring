"""로그인과 회원가입 시도 제한 (ADR-046).

프로세스 메모리에만 두는 이동 구간 카운터다. 백엔드 태스크가 여럿이면 태스크마다 따로 세므로 실제 허용량은 태스크 수만큼
늘고, 재시작하면 비워진다. 비밀번호를 대량으로 대입하는 요청을 막는 용도로는 충분하다.

아이디만으로 세는 상한은 두지 않는다 — 두면 누구나 admin 아이디로 실패를 쌓아 관리자를 잠글 수 있다.
"""

from __future__ import annotations

import ipaddress
from collections import OrderedDict, deque
from collections.abc import Iterator
from contextlib import contextmanager
from math import ceil
from threading import Lock
from time import monotonic

from fastapi import HTTPException, Request

_MAX_KEYS = 10_000  # 키 수 상한 — 주소를 바꿔 가며 보내는 요청이 메모리를 늘리지 못하게 오래된 키부터 버린다


def client_ip(request: Request) -> str:
    """접속자 주소. CloudFront가 접속자 주소를, ALB가 CloudFront 쪽 주소를 X-Forwarded-For 오른쪽에 덧붙인다.

    그래서 오른쪽에서 두 번째가 CloudFront가 본 접속자다. 그보다 왼쪽 값은 요청자가 직접 써 보낼 수 있으므로 믿지 않는다.
    IPv6는 한 사용자가 /64 전체를 쓸 수 있어 /64로 묶는다.
    """
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    raw = hops[-2] if len(hops) >= 2 else hops[0] if hops else (request.client.host if request.client else "")
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        return "unknown"
    if address.version == 6:
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


class AttemptLimiter:
    """키마다 최근 window_s초 동안 limit번까지만 받는다."""

    def __init__(self, limit: int, window_s: float) -> None:
        self.limit, self.window_s = limit, window_s
        self._attempts: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = Lock()

    def take(self, key: str) -> int:
        """시도 하나를 센다. 받아들이면 0, 상한에 걸리면 다시 시도할 수 있을 때까지의 초(1 이상).

        결과를 알기 전에 먼저 센다 — 실패한 뒤에 세면 동시에 보낸 요청이 모두 상한을 지나간다.
        거절한 시도는 세지 않으므로 계속 보내도 잠금이 늘어나지 않는다.
        """
        now = monotonic()
        with self._lock:
            attempts = self._attempts.setdefault(key, deque())
            self._attempts.move_to_end(key)
            while attempts and attempts[0] <= now - self.window_s:
                attempts.popleft()
            if len(attempts) >= self.limit:
                return max(1, ceil(attempts[0] + self.window_s - now))
            attempts.append(now)
            while len(self._attempts) > _MAX_KEYS:
                self._attempts.popitem(last=False)
            return 0

    def give_back(self, key: str) -> None:
        """시도 하나를 되돌린다. 비면 키도 지운다 — 남겨 두면 빈 키가 상한을 채워 다른 주소의 기록을 밀어낸다."""
        with self._lock:
            attempts = self._attempts.get(key)
            if attempts:
                attempts.pop()
            if not attempts:
                self._attempts.pop(key, None)

    def clear(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._attempts.clear()


_WINDOW_S = 15 * 60
login_per_account = AttemptLimiter(limit=5, window_s=_WINDOW_S)  # 주소 × 아이디
login_per_address = AttemptLimiter(limit=20, window_s=_WINDOW_S)
register_per_address = AttemptLimiter(limit=5, window_s=60 * 60)
register_total = AttemptLimiter(limit=30, window_s=60 * 60)  # 승인 대기 행이 끝없이 쌓이지 않게


def _reject(retry_after: int, what: str) -> None:
    minutes = ceil(retry_after / 60)
    raise HTTPException(
        status_code=429,
        detail=f"{what} 시도가 많습니다. {minutes}분 뒤에 다시 시도해 주세요.",
        headers={"Retry-After": str(retry_after), "Cache-Control": "no-store"},
    )


Taken = tuple[tuple[AttemptLimiter, str], ...]  # 센 시도 — 되돌릴 때 쓴다


def _take_all(what: str, *attempts: tuple[AttemptLimiter, str]) -> Taken:
    """차례로 세고, 하나라도 상한에 걸리면 앞서 센 것을 되돌리고 429를 낸다."""
    for i, (limiter, key) in enumerate(attempts):
        if wait := limiter.take(key):
            give_back(attempts[:i])
            _reject(wait, what)
    return attempts


def give_back(taken: Taken) -> None:
    for limiter, key in taken:
        limiter.give_back(key)


@contextmanager
def refund_on_failure(taken: Taken) -> Iterator[None]:
    """DB 장애처럼 서버가 답하지 못한 시도는 세지 않는다 — 복구된 뒤에도 맞는 비밀번호가 429를 받지 않게. 401과 409는 답이다."""
    try:
        yield
    except HTTPException:
        raise
    except Exception:
        give_back(taken)
        raise


def admit_login(request: Request, username: str) -> Taken:
    """로그인 시도를 센다. 주소를 먼저 본다 — 차단된 주소가 아이디를 바꿔 가며 새 키를 만들지 못하게."""
    address = client_ip(request)
    return _take_all("로그인", (login_per_address, address), (login_per_account, f"{address}\0{username.lower()}"))


def login_succeeded(taken: Taken) -> None:
    give_back(taken)
    limiter, key = taken[-1]
    limiter.clear(key)


def admit_registration(request: Request) -> Taken:
    return _take_all("회원가입", (register_per_address, client_ip(request)))


def admit_new_account(taken: Taken) -> Taken:
    """계정 행을 만들기 직전에 전체 상한을 센다 — 이미 있는 이메일을 되풀이해 보내는 요청이 모두의 가입을 막지 못하게."""
    if wait := register_total.take("all"):
        give_back(taken)
        _reject(wait, "회원가입")
    return (*taken, (register_total, "all"))

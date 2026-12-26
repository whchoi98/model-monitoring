"""로그인과 회원가입 시도 제한(login_limits.py), 승인 링크 주소, 관리자 사용자 목록."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import auth
import login_limits
import models
from database import get_db
from routers import admin as admin_router
from routers import auth as auth_router

PASSWORD = "correct-horse"
_LIMITERS = (login_limits.login_per_account, login_limits.login_per_address,
             login_limits.register_per_address, login_limits.register_total)


@pytest.fixture()
def clock(monkeypatch):
    now = SimpleNamespace(t=1000.0)
    monkeypatch.setattr(login_limits, "monotonic", lambda: now.t)
    for limiter in _LIMITERS:
        limiter.reset()
    yield now
    for limiter in _LIMITERS:
        limiter.reset()


@pytest.fixture()
def client(clock, monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    models.Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    # bcrypt 12라운드는 한 번에 0.2초가 넘는다 — 여기서 볼 것은 제한이지 해시가 아니다.
    monkeypatch.setattr(auth_router, "hash_password", lambda p: f"h:{p}")
    monkeypatch.setattr(auth_router, "verify_password", lambda p, h: h == f"h:{p}")
    with Session() as s:
        s.add_all([models.User(username="admin", password_hash=f"h:{PASSWORD}", approved=1),
                   models.User(username="old@example.com", password_hash="h:1234", approved=1),
                   models.User(username="wait@example.com", password_hash=f"h:{PASSWORD}", approved=0)])
        s.commit()
    app = FastAPI()
    app.include_router(auth_router.router)
    app.include_router(admin_router.router)

    def override():
        with Session() as db:
            yield db

    app.dependency_overrides[get_db] = override
    client = TestClient(app)
    client.Session = Session
    yield client
    engine.dispose()


def _via(ip, spoofed=""):
    """CloudFront와 ALB를 지난 헤더 — 앞은 요청자가 써 보낸 값, 그다음이 접속자, 끝이 CloudFront 쪽 주소."""
    return {"X-Forwarded-For": f"{spoofed + ', ' if spoofed else ''}{ip}, 10.0.1.5"}


def _login(client, ip="203.0.113.7", username="admin", password="wrong-one", spoofed=""):
    return client.post("/api/auth/login", json={"username": username, "password": password}, headers=_via(ip, spoofed))


def test_sixth_failure_is_429_even_with_the_right_password(client, clock):
    assert [_login(client).status_code for _ in range(5)] == [401] * 5
    blocked = _login(client, password=PASSWORD)
    assert blocked.status_code == 429
    assert blocked.headers["retry-after"] == "900"
    assert blocked.json()["detail"] == "로그인 시도가 많습니다. 15분 뒤에 다시 시도해 주세요."
    clock.t += 15 * 60 + 1
    assert _login(client, password=PASSWORD).status_code == 200


def test_rejected_attempts_do_not_extend_the_lock(client, clock):
    for _ in range(5):
        _login(client)
    clock.t += 14 * 60
    assert [_login(client).status_code for _ in range(10)] == [429] * 10
    clock.t += 61
    assert _login(client, password=PASSWORD).status_code == 200


def test_a_forged_header_does_not_reset_the_count(client):
    codes = [_login(client, spoofed=f"198.51.100.{i}").status_code for i in range(7)]
    assert codes == [401] * 5 + [429] * 2


def test_an_attacker_cannot_lock_the_admin_out_from_elsewhere(client):
    for i in range(30):
        _login(client, ip=f"198.51.100.{i}")
        _login(client, ip="192.0.2.9")
    assert _login(client, ip="203.0.113.7", password=PASSWORD).status_code == 200


def test_one_address_trying_many_accounts_is_stopped_at_twenty(client):
    codes = [_login(client, username=f"user{i}@example.com").status_code for i in range(22)]
    assert codes == [401] * 20 + [429] * 2


def test_successful_logins_do_not_use_up_a_shared_address(client):
    assert {_login(client, password=PASSWORD).status_code for _ in range(40)} == {200}


def test_success_clears_the_earlier_failures(client):
    for _ in range(3):
        assert [_login(client).status_code for _ in range(4)] == [401] * 4
        assert _login(client, password=PASSWORD).status_code == 200


def test_pending_account_with_the_right_password_is_not_a_failed_attempt(client):
    codes = [_login(client, username="wait@example.com", password=PASSWORD).status_code for _ in range(8)]
    assert codes == [403] * 8


def test_ipv6_is_counted_per_64_prefix(client):
    codes = [_login(client, ip=f"2001:db8:1:2::{i + 1:x}").status_code for i in range(6)]
    assert codes == [401] * 5 + [429]
    assert _login(client, ip="2001:db8:1:3::1").status_code == 401


@pytest.mark.parametrize(("header", "expected"), [
    ("203.0.113.7, 10.0.1.5", "203.0.113.7"),
    ("1.1.1.1, 2.2.2.2, 203.0.113.7, 10.0.1.5", "203.0.113.7"),
    ("10.0.1.5", "10.0.1.5"),          # VPC 안에서 ALB를 바로 부른 경우
    (None, "127.0.0.1"),                # 로컬 개발
    ("not-an-address, 10.0.1.5", "unknown"),
])
def test_client_ip_reads_the_hop_cloudfront_wrote(header, expected):
    request = SimpleNamespace(headers={"x-forwarded-for": header} if header else {}, client=SimpleNamespace(host="127.0.0.1"))
    assert login_limits.client_ip(request) == expected


def test_the_number_of_tracked_keys_is_bounded(clock, monkeypatch):
    monkeypatch.setattr(login_limits, "_MAX_KEYS", 50)
    limiter = login_limits.AttemptLimiter(limit=2, window_s=60)
    for i in range(500):
        assert limiter.take(f"k{i}") == 0
    assert len(limiter._attempts) == 50


def test_another_address_cannot_push_the_count_out(client, clock, monkeypatch):
    monkeypatch.setattr(login_limits, "_MAX_KEYS", 50)
    for _ in range(5):
        _login(client)
    for i in range(200):  # 차단된 뒤에도 아이디를 바꿔 가며 보낸다
        _login(client, ip="192.0.2.9", username=f"user{i}@example.com")
    assert len(login_limits.login_per_account._attempts) == 1 + 20
    assert _login(client).status_code == 429


def test_nothing_is_left_behind_by_returned_attempts(client):
    assert _login(client, password=PASSWORD).status_code == 200
    assert all(not limiter._attempts for limiter in _LIMITERS)


def test_a_database_failure_is_not_a_failed_attempt(client, monkeypatch):
    broken = TestClient(client.app, raise_server_exceptions=False)
    with monkeypatch.context() as patch:
        patch.setattr(auth_router, "verify_password", lambda *a: 1 / 0)
        assert [_login(broken, password=PASSWORD).status_code for _ in range(25)] == [500] * 25
        patch.setattr(auth_router, "hash_password", lambda *a: 1 / 0)
        assert [_register(broken, "later").status_code for _ in range(35)] == [500] * 35
    assert _login(client, password=PASSWORD).status_code == 200
    assert _register(client, "later").status_code == 201


def _register(client, name, ip="203.0.113.7", password="long-enough"):
    return client.post("/api/auth/register", json={"username": f"{name}@example.com", "password": password}, headers=_via(ip))


def test_registration_is_limited_per_address_and_in_total(client, monkeypatch):
    monkeypatch.setattr(auth_router, "_send_approval_email", lambda *a: None)
    assert [_register(client, f"a{i}").status_code for i in range(6)] == [201] * 5 + [429]
    assert [_register(client, f"b{i}", ip=f"198.51.100.{i}").status_code for i in range(26)] == [201] * 25 + [429]


def test_requests_that_create_no_account_do_not_use_up_the_total(client, monkeypatch):
    monkeypatch.setattr(auth_router, "_send_approval_email", lambda *a: None)
    for i in range(35):
        assert _register(client, "old", ip=f"198.51.100.{i}").status_code == 409
    assert _register(client, "new").status_code == 201
    # 전체 상한에 걸린 요청은 그 주소의 횟수로 남지 않는다
    monkeypatch.setattr(login_limits.register_total, "limit", 1)
    assert [_register(client, f"c{i}").status_code for i in range(8)] == [429] * 8
    monkeypatch.setattr(login_limits.register_total, "limit", 30)
    assert [_register(client, f"d{i}").status_code for i in range(5)] == [201] * 4 + [429]


def test_new_passwords_need_eight_characters_and_old_short_ones_still_work(client):
    assert _register(client, "short", password="1234567").status_code == 422
    assert _login(client, username="old@example.com", password="1234").status_code == 200


@pytest.mark.parametrize(("env", "expected"), [
    ({"PUBLIC_BASE_URL": "https://a.example/"}, "https://a.example"),
    ({"PRESENCE_ALLOWED_ORIGINS": "https://b.example, https://c.example"}, "https://b.example"),
    ({"PUBLIC_BASE_URL": "https://a.example", "PRESENCE_ALLOWED_ORIGINS": "https://b.example"}, "https://a.example"),
    ({}, None),
])
def test_approval_link_uses_the_deployed_address(client, monkeypatch, env, expected):
    for name in ("PUBLIC_BASE_URL", "PRESENCE_ALLOWED_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    sent = []
    monkeypatch.setattr(auth_router, "_send_approval_email", lambda *a: sent.append(a))
    assert auth.public_base_url() == expected
    assert _register(client, "new").status_code == 201
    if expected is None:
        assert sent == []  # 갈 곳 없는 링크를 보내지 않는다
        return
    ((username, url),) = sent
    assert username == "new@example.com" and url.startswith(f"{expected}/api/auth/approve?token=")
    assert client.get(url.removeprefix(expected)).status_code == 200  # 링크가 실제로 승인한다
    assert _login(client, username="new@example.com", password="long-enough").status_code == 200


def test_admin_lists_approves_and_deletes_users(client):
    admin = {"Authorization": f"Bearer {auth.create_access_token('admin')}"}
    member = {"Authorization": f"Bearer {auth.create_access_token('old@example.com')}"}
    users = client.get("/api/admin/users", headers=admin).json()["users"]
    assert [(u["username"], u["approved"]) for u in users] == [("admin", 1), ("old@example.com", 1), ("wait@example.com", 0)]
    assert all(u["created_at"].endswith("Z") for u in users) and "password_hash" not in users[0]
    assert client.get("/api/admin/users").status_code == 401
    for call in (lambda h: client.get("/api/admin/users", headers=h),
                 lambda h: client.post("/api/admin/users/wait@example.com/approve", headers=h),
                 lambda h: client.delete("/api/admin/users/wait@example.com", headers=h)):
        assert call(member).status_code == 403
    assert client.post("/api/admin/users/wait@example.com/approve", headers=admin).json()["ok"] is True
    assert _login(client, username="wait@example.com", password=PASSWORD).status_code == 200
    assert client.delete("/api/admin/users/wait@example.com", headers=admin).status_code == 200
    assert client.delete("/api/admin/users/admin", headers=admin).status_code == 400
    assert client.delete("/api/admin/users/wait@example.com", headers=admin).status_code == 404


def test_admin_can_manage_an_address_with_a_slash(client, monkeypatch):
    monkeypatch.setattr(auth_router, "_send_approval_email", lambda *a: None)
    admin = {"Authorization": f"Bearer {auth.create_access_token('admin')}"}
    assert _register(client, "a/b").status_code == 201
    url = "/api/admin/users/a%2Fb%40example.com"  # 화면이 encodeURIComponent로 만드는 주소
    assert client.post(f"{url}/approve", headers=admin).status_code == 200
    assert _login(client, username="a/b@example.com", password="long-enough").status_code == 200
    assert client.delete(url, headers=admin).status_code == 200
    assert len(client.get("/api/admin/users", headers=admin).json()["users"]) == 3

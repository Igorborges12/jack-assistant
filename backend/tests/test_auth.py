import logging
from unittest.mock import patch

import pytest

from app.core.rate_limit import SlidingWindowLimiter
from app.models.user import User
from tests.conftest import make_user

PASSWORD = "senha-segura-123"


def register(client, **overrides):
    body = {"name": "Nova Pessoa", "email": "nova@example.com", "password": PASSWORD}
    body.update(overrides)
    return client.post("/api/users", json=body)


@pytest.fixture()
def registration_on(monkeypatch):
    monkeypatch.setenv("REGISTRATION_ENABLED", "true")
    monkeypatch.delenv("REGISTRATION_TOKEN", raising=False)


# ---------------------------------------------------------------- cadastro


def test_registration_disabled_by_default(client, db, monkeypatch):
    monkeypatch.delenv("REGISTRATION_ENABLED", raising=False)
    r = register(client)
    assert r.status_code == 403
    assert "desabilitado" in r.json()["detail"]
    assert db.query(User).count() == 0


@pytest.mark.parametrize("value", ["false", "0", "", "talvez"])
def test_registration_disabled_values(client, db, monkeypatch, value):
    monkeypatch.setenv("REGISTRATION_ENABLED", value)
    assert register(client).status_code == 403


def test_registration_enabled_creates_user_with_hashed_password(client, db, registration_on):
    r = register(client)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["email"] == "nova@example.com"
    assert "password" not in body and "hashed_password" not in body

    user = db.query(User).one()
    assert user.hashed_password != PASSWORD
    assert PASSWORD not in user.hashed_password
    assert user.hashed_password.startswith("$argon2")


def test_registration_token_required_when_configured(client, db, monkeypatch, registration_on):
    monkeypatch.setenv("REGISTRATION_TOKEN", "convite-secreto")

    assert register(client).status_code == 403
    assert register(client, registration_token="errado").status_code == 403
    assert db.query(User).count() == 0

    r = register(client, registration_token="convite-secreto")
    assert r.status_code == 201


@pytest.mark.parametrize("password,ok", [
    ("a" * 7, False),
    ("a" * 8, True),
    ("a" * 128, True),
    ("a" * 129, False),
])
def test_password_policy(client, db, registration_on, password, ok):
    r = register(client, password=password)
    assert (r.status_code == 201) is ok, r.text


def test_validation_error_never_echoes_password(client, db, registration_on):
    secret = "curta77"  # 7 caracteres: reprovada pela política
    r = register(client, password=secret)
    assert r.status_code == 422
    assert secret not in r.text


def test_validation_error_whole_body_masks_password(client, db, registration_on):
    secret = "senha-que-nao-pode-vazar"
    r = client.post("/api/users", json={"password": secret, "email": "x@example.com"})
    assert r.status_code == 422
    assert secret not in r.text


def test_duplicate_email_does_not_reveal_existence(client, db, registration_on):
    make_user(db, email="existe@example.com")
    r = register(client, email="existe@example.com")
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert "existe" not in detail.lower() and "registered" not in detail.lower()
    assert db.query(User).count() == 1


def test_register_rate_limit_3_per_hour_per_ip(client, db, registration_on):
    for i in range(3):
        assert register(client, email=f"p{i}@example.com").status_code == 201
    r = register(client, email="p4@example.com")
    assert r.status_code == 429
    assert r.headers.get("Retry-After") == "3600"
    assert db.query(User).count() == 3


def test_name_is_validated(client, db, registration_on):
    assert register(client, name="   ").status_code == 422
    assert register(client, name="x" * 101).status_code == 422


# ---------------------------------------------------------------- login


def login(client, email="user@example.com", password=PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_login_success_and_me(client, db):
    make_user(db)
    r = login(client)
    assert r.status_code == 200
    token = r.json()["access_token"]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200 and me.json()["email"] == "user@example.com"


def test_login_same_message_for_unknown_email_and_wrong_password(client, db):
    make_user(db)
    wrong_pw = login(client, password="errada-123")
    unknown = login(client, email="ninguem@example.com")
    assert wrong_pw.status_code == unknown.status_code == 401
    assert wrong_pw.json() == unknown.json()


def test_login_unknown_email_still_runs_password_hash(client, db):
    with patch("app.api.auth.verify_password_dummy") as dummy:
        assert login(client, email="ninguem@example.com").status_code == 401
    dummy.assert_called_once()


def test_existing_short_password_account_can_still_login(client, db):
    """Compatibilidade: a política vale para cadastro, não bloqueia login antigo."""
    make_user(db, email="antigo@example.com", password="123")
    assert login(client, email="antigo@example.com", password="123").status_code == 200


def test_login_rate_limit_5_per_minute_per_ip_and_email(client, db):
    make_user(db)
    for _ in range(5):
        assert login(client, password="errada-123").status_code == 401
    r = login(client, password=PASSWORD)  # mesmo a senha certa é recusada agora
    assert r.status_code == 429
    assert r.headers.get("Retry-After") == "60"
    # Outro e-mail do mesmo IP ainda pode tentar
    assert login(client, email="outro@example.com").status_code == 401


def test_login_rate_limit_20_per_minute_per_ip(client, db):
    for i in range(20):
        assert login(client, email=f"u{i}@example.com").status_code == 401
    assert login(client, email="novo@example.com").status_code == 429


def test_login_never_logs_password(client, db, caplog):
    make_user(db)
    secret = "senha-errada-unica-987"
    with caplog.at_level(logging.DEBUG):
        login(client, password=secret)
        login(client, email="naoexiste@example.com", password=secret)
    assert secret not in caplog.text


# ---------------------------------------------------------------- limitador


def test_sliding_window_expires():
    now = [1000.0]
    limiter = SlidingWindowLimiter(clock=lambda: now[0])
    for _ in range(3):
        assert limiter.hit("k", 3, 60)
    assert not limiter.hit("k", 3, 60)
    now[0] += 60.01
    assert limiter.hit("k", 3, 60)


def test_check_all_does_not_consume_when_refused():
    limiter = SlidingWindowLimiter(clock=lambda: 0.0)
    assert limiter.hit("b", 1, 60)
    # "a" não é consumido porque "b" recusa
    assert not limiter.check_all((("a", 1, 60), ("b", 1, 60)))
    assert limiter.hit("a", 1, 60)


# ---------------------------------------------------------------- 422 sem eco


SECRET = "SEGREDO-XYZ-123"


@pytest.mark.parametrize("path,body", [
    ("/api/auth/login", '{"email":"a@b.com","password":"%s"' % SECRET),           # JSON quebrado
    ("/api/users", '{"name":"x","email":"a@b.com","password":"%s"' % SECRET),
    ("/api/auth/login", '[{"password": "%s"}]' % SECRET),                         # corpo lista
    ("/api/auth/login", '"%s"' % SECRET),                                          # corpo string
    ("/api/users", '[{"password": "%s"}]' % SECRET),
    ("/api/users", '"%s"' % SECRET),
    ("/api/auth/login", '{"email": "a@b.com", "password": ["%s"]}' % SECRET),     # tipo errado
    ("/api/users", '{"name": "x", "email": "a@b.com", "password": "12345678", "registration_token": "%s"}' % (SECRET * 30)),
])
def test_validation_errors_on_credential_routes_never_echo(client, db, registration_on, path, body):
    r = client.post(path, content=body, headers={"Content-Type": "application/json"})
    assert r.status_code == 422
    assert SECRET not in r.text
    for error in r.json()["detail"]:
        assert "input" not in error and "ctx" not in error
        assert "loc" in error and "msg" in error and "type" in error   # formato preservado


def test_validation_errors_elsewhere_keep_fastapi_format(client, db):
    """Fora das rotas de credenciais, o 422 continua no formato do FastAPI."""
    user = make_user(db)
    from tests.conftest import auth_header

    r = client.post("/api/jobs", json={"title": "", "company": "X"}, headers=auth_header(user))
    assert r.status_code == 422
    error = r.json()["detail"][0]
    assert error["loc"] == ["body", "title"] and "input" in error


# ---------------------------------------------------------------- memória do limitador


def test_limiter_drops_expired_keys():
    now = [0.0]
    limiter = SlidingWindowLimiter(clock=lambda: now[0], sweep_interval=60)
    for i in range(300):
        assert limiter.check_all(((("ip-email", "1.2.3.4", f"x{i}"), 5, 60), (("ip", f"10.0.{i}"), 20, 60)))
    assert limiter.key_count() == 600

    now[0] = 61.0
    limiter.hit("novo", 5, 60)            # dispara a varredura
    assert limiter.key_count() == 1


def test_limiter_removes_key_when_it_empties():
    now = [0.0]
    limiter = SlidingWindowLimiter(clock=lambda: now[0], sweep_interval=10_000)
    limiter.hit("a", 5, 60)
    now[0] = 61.0
    assert limiter.hit("a", 5, 60)        # a chave expirada é limpa e recontada
    assert limiter.key_count() == 1


def test_limiter_keeps_active_keys_and_limits_through_sweep():
    now = [0.0]
    limiter = SlidingWindowLimiter(clock=lambda: now[0], sweep_interval=1)
    for _ in range(3):
        assert limiter.hit("reg", 3, 3600)
    now[0] = 1800.0                        # varredura acontece, janela de 1 h ainda ativa
    assert not limiter.hit("reg", 3, 3600)
    assert limiter.key_count() == 1
    now[0] = 3600.01
    assert limiter.hit("reg", 3, 3600)


def test_refused_attempts_do_not_create_keys(client, db):
    """Depois do limite por IP, tentativas recusadas não criam chaves novas:
    um único IP não consegue inflar o limitador variando o e-mail."""
    from app.core.rate_limit import login_limiter

    for i in range(50):
        client.post("/api/auth/login", json={"email": f"x{i}@example.com", "password": "p"})
    assert login_limiter.key_count() == 21   # 20 IP+e-mail aceitas + 1 chave do IP


# ---------------------------------------------------------------- 422 atrás de proxy (root_path)


@pytest.mark.parametrize("root_path", ["/backend", "/backend/", "/api", "/a/b"])
@pytest.mark.parametrize("route", ["/api/auth/login", "/api/users"])
def test_422_hides_input_behind_root_path(session_factory, monkeypatch, root_path, route):
    from fastapi.testclient import TestClient

    from app.db.database import get_db
    from app.main import app

    monkeypatch.setenv("REGISTRATION_ENABLED", "true")

    def _get_db():
        s = session_factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _get_db
    try:
        with TestClient(app, root_path=root_path.rstrip("/"), raise_server_exceptions=False) as c:
            url = root_path.rstrip("/") + route
            for body in ('[{"password": "%s"}]' % SECRET, '"%s"' % SECRET):
                r = c.post(url, content=body, headers={"Content-Type": "application/json"})
                assert r.status_code == 422, (url, r.status_code)
                assert SECRET not in r.text
                assert all("input" not in e and "ctx" not in e for e in r.json()["detail"])
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("path,root,expected", [
    ("/api/auth/login", "", True),
    ("/api/users", "", True),
    ("/api/usersx", "", False),
    ("/api/jobs", "", False),
    ("/backend/api/auth/login", "/backend", True),
    ("/backend/api/jobs", "/backend", False),
    ("/api/api/users", "/api", True),
    ("/api/auth/login", "/api", True),      # Starlette sem o prefixo em scope["path"]
    ("/backendx/api/users", "/backend", False),
])
def test_is_credential_path(path, root, expected):
    from app.main import _is_credential_path

    assert _is_credential_path(path, root) is expected

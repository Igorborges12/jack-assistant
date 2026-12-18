"""
Proteção do modo de teste (JACK_ENV=test) em app/db/database.py.

Nenhum teste aqui conecta a banco: as funções de validação são puras, e o
módulo é reexecutado com create_engine e load_dotenv substituídos (o .env real
não é lido e nenhum engine verdadeiro é criado).
"""

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy.engine import URL

from app.db.database import (
    UnsafeDatabaseConfigError,
    is_test_env,
    validate_test_database_url,
)

DATABASE_MODULE = Path(__file__).resolve().parents[1] / "app" / "db" / "database.py"

USER = "usuario_secreto"
PASSWORD = "S3nh4-Mu1t0-Secreta"
VALID = f"mysql+pymysql://{USER}:{PASSWORD}@localhost:3306/jack_test?charset=utf8mb4"


def assert_no_credentials(exc: Exception):
    text = str(exc)
    assert USER not in text and PASSWORD not in text
    assert "Nenhuma conexão foi aberta" in text


# ------------------------------------------------------------- validação pura


@pytest.mark.parametrize("raw", [
    VALID,
    "mysql+pymysql://u:p@localhost/jack_test",
    "mysql+pymysql://u:p@127.0.0.1:3306/jack_test",
    "mysql://u:p@localhost/jack_test",
    "  mysql+pymysql://u:p@localhost/jack_test?charset=utf8mb4&connect_timeout=10  ",
])
def test_accepts_mysql_url_for_jack_test(raw):
    url = validate_test_database_url(raw)
    assert url.database == "jack_test"
    assert url.get_backend_name() == "mysql"


@pytest.mark.parametrize("raw", [
    f"mysql+pymysql://{USER}:{PASSWORD}@localhost:3306/jack_db",
    f"mysql+pymysql://{USER}:{PASSWORD}@localhost:3306/JACK_DB",
    f"mysql+pymysql://{USER}:{PASSWORD}@localhost:3306/jack_test?db=jack_db",
    f"mysql+pymysql://{USER}:{PASSWORD}@localhost:3306/jack_test?init_command=USE%20jack_db",
])
def test_rejects_jack_db(raw):
    with pytest.raises(UnsafeDatabaseConfigError) as info:
        validate_test_database_url(raw)
    assert "jack_db" in str(info.value)
    assert_no_credentials(info.value)


@pytest.mark.parametrize("raw", [
    f"mysql+pymysql://{USER}:{PASSWORD}@localhost:3306/jack",
    f"mysql+pymysql://{USER}:{PASSWORD}@localhost:3306/jack_restore_check",
    f"mysql+pymysql://{USER}:{PASSWORD}@localhost:3306/jack_test2",
    f"mysql+pymysql://{USER}:{PASSWORD}@localhost:3306/Jack_Test",
    f"mysql+pymysql://{USER}:{PASSWORD}@localhost:3306/mysql",
    f"mysql+pymysql://{USER}:{PASSWORD}@localhost:3306/",
    f"mysql+pymysql://{USER}:{PASSWORD}@localhost:3306",
])
def test_rejects_any_other_database(raw):
    with pytest.raises(UnsafeDatabaseConfigError) as info:
        validate_test_database_url(raw)
    assert "jack_test" in str(info.value)
    assert_no_credentials(info.value)


@pytest.mark.parametrize("raw", [
    "sqlite:///jack_test",
    "sqlite://",
    f"postgresql://{USER}:{PASSWORD}@localhost/jack_test",
])
def test_rejects_non_mysql(raw):
    with pytest.raises(UnsafeDatabaseConfigError) as info:
        validate_test_database_url(raw)
    assert_no_credentials(info.value)


@pytest.mark.parametrize("query", ["db=outro", "database=outro", "init_command=SELECT%201", "unix_socket=/tmp/x"])
def test_rejects_query_params_that_could_change_the_database(query):
    raw = f"mysql+pymysql://{USER}:{PASSWORD}@localhost:3306/jack_test?{query}"
    with pytest.raises(UnsafeDatabaseConfigError) as info:
        validate_test_database_url(raw)
    assert query.split("=")[0] in str(info.value)
    assert_no_credentials(info.value)


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_rejects_missing_database_url(raw):
    with pytest.raises(UnsafeDatabaseConfigError) as info:
        validate_test_database_url(raw)
    assert "obrigatória" in str(info.value)


def test_rejects_malformed_url_without_echoing_it():
    raw = f"isto nao e url {PASSWORD}"
    with pytest.raises(UnsafeDatabaseConfigError) as info:
        validate_test_database_url(raw)
    assert_no_credentials(info.value)


# ------------------------------------------------------------- host: só MySQL local


@pytest.mark.parametrize("hostport,expected_host", [
    ("localhost", "localhost"),
    ("localhost:3306", "localhost"),
    ("127.0.0.1", "127.0.0.1"),
    ("127.0.0.1:3307", "127.0.0.1"),
    ("[::1]", "::1"),
    ("[::1]:3306", "::1"),
])
def test_accepts_local_hosts(hostport, expected_host):
    url = validate_test_database_url(f"mysql+pymysql://{USER}:{PASSWORD}@{hostport}/jack_test?charset=utf8mb4")
    assert url.host == expected_host
    assert url.database == "jack_test"


@pytest.mark.parametrize("hostport", [
    "db.example.com",                  # servidor remoto
    "db.example.com:3306",
    "192.168.0.10",                    # rede local
    "10.0.0.5:3306",
    "0.0.0.0",
    "127.0.0.2",                       # outro endereço de loopback: só 127.0.0.1
    "127.1",                           # forma abreviada de 127.0.0.1
    "2130706433",                      # 127.0.0.1 em decimal
    "0x7f000001",                      # 127.0.0.1 em hexadecimal
    "LOCALHOST",                       # comparação exata
    "Localhost",
    "localhost.",                      # FQDN com ponto final
    "localhost.localdomain",
    "localhost.example.com",
    "%6Cocalhost",                     # percent-encoded (não é decodificado)
    "local%20host",
    "[0:0:0:0:0:0:0:1]",               # ::1 por extenso: só a forma ::1
    "[::ffff:127.0.0.1]",              # IPv4 mapeado em IPv6
    "[::]",
    "[fe80::1]",
    "evil.com@localhost",              # '@' extra: o host vira "evil.com@localhost"
    "",                                # sem host (o driver usaria o padrão)
])
def test_rejects_non_local_hosts(hostport):
    raw = f"mysql+pymysql://{USER}:{PASSWORD}@{hostport}/jack_test"
    with pytest.raises(UnsafeDatabaseConfigError) as info:
        validate_test_database_url(raw)
    text = str(info.value)
    assert "host" in text and "localhost, 127.0.0.1 ou [::1]" in text
    # Mensagem fixa: nunca repete o host recebido
    with pytest.raises(UnsafeDatabaseConfigError) as other:
        validate_test_database_url(f"mysql+pymysql://{USER}:{PASSWORD}@outro-host-qualquer/jack_test")
    assert text == str(other.value)
    assert_no_credentials(info.value)


def test_unbracketed_ipv6_is_refused_as_invalid_url():
    """::1 sem colchetes não é uma URL válida para o SQLAlchemy: recusada."""
    with pytest.raises(UnsafeDatabaseConfigError) as info:
        validate_test_database_url(f"mysql+pymysql://{USER}:{PASSWORD}@::1/jack_test")
    assert_no_credentials(info.value)


def test_host_cannot_be_changed_through_query():
    raw = f"mysql+pymysql://{USER}:{PASSWORD}@localhost/jack_test?host=db.example.com"
    with pytest.raises(UnsafeDatabaseConfigError) as info:
        validate_test_database_url(raw)
    assert "host" in str(info.value)
    assert_no_credentials(info.value)


def test_remote_host_fails_before_create_engine(monkeypatch):
    env = {"JACK_ENV": "test", "DATABASE_URL": f"mysql+pymysql://{USER}:{PASSWORD}@db.example.com/jack_test"}
    module, spec, calls = load_database_module(monkeypatch, env)
    with pytest.raises(RuntimeError) as info:
        spec.loader.exec_module(module)
    assert type(info.value).__name__ == "UnsafeDatabaseConfigError"
    assert calls == []
    assert_no_credentials(info.value)


@pytest.mark.parametrize("value,expected", [
    ("test", True), ("TEST", True), (" test ", True),
    ("", False), ("prod", False), ("testing", False), (None, False),
])
def test_is_test_env(value, expected):
    env = {} if value is None else {"JACK_ENV": value}
    assert is_test_env(env) is expected


# ------------------------------------------- ordem: validação antes do engine


def load_database_module(monkeypatch, env):
    """Executa database.py de novo, isolado: sem ler o .env real e com
    create_engine substituído (registra as chamadas, não cria engine)."""
    for key in ("JACK_ENV", "DATABASE_URL", "DB_HOST", "DB_PORT", "DB_USER", "DB_PASSWORD", "DB_NAME"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    calls = []

    def fake_create_engine(url, **kwargs):
        calls.append(url)
        return object()

    monkeypatch.setattr("sqlalchemy.create_engine", fake_create_engine)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)

    spec = importlib.util.spec_from_file_location("jack_database_under_test", DATABASE_MODULE)
    module = importlib.util.module_from_spec(spec)
    return module, spec, calls


@pytest.mark.parametrize("env", [
    {"JACK_ENV": "test", "DATABASE_URL": f"mysql+pymysql://{USER}:{PASSWORD}@localhost/jack_db"},
    {"JACK_ENV": "test", "DATABASE_URL": f"mysql+pymysql://{USER}:{PASSWORD}@localhost/outro"},
    {"JACK_ENV": "test"},  # sem DATABASE_URL
    # DB_* apontando para jack_test não basta: o modo de teste exige DATABASE_URL
    {"JACK_ENV": "test", "DB_HOST": "localhost", "DB_USER": USER, "DB_PASSWORD": PASSWORD, "DB_NAME": "jack_test"},
])
def test_invalid_config_fails_before_create_engine(monkeypatch, env):
    module, spec, calls = load_database_module(monkeypatch, env)
    # O módulo reexecutado define a própria cópia da classe de erro: compara pelo nome
    with pytest.raises(RuntimeError) as info:
        spec.loader.exec_module(module)
    assert type(info.value).__name__ == "UnsafeDatabaseConfigError"
    assert calls == [], "create_engine não pode ser chamado com configuração recusada"
    assert_no_credentials(info.value)


@pytest.mark.parametrize("database", ["jack_db", "outro"])
def test_invalid_config_never_reaches_the_driver(monkeypatch, database):
    """Com o create_engine REAL do SQLAlchemy: a recusa acontece antes, e o
    driver (pymysql.connect) nunca é chamado."""
    import pymysql
    import sqlalchemy

    for key in ("JACK_ENV", "DATABASE_URL", "DB_HOST", "DB_USER", "DB_PASSWORD", "DB_NAME"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("JACK_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"mysql+pymysql://u:p@localhost/{database}")
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)

    connects = []
    monkeypatch.setattr(pymysql, "connect", lambda *a, **k: connects.append(1))
    real_create_engine = sqlalchemy.create_engine
    engines = []

    def tracking_create_engine(*a, **k):
        engines.append(1)
        return real_create_engine(*a, **k)

    monkeypatch.setattr("sqlalchemy.create_engine", tracking_create_engine)

    spec = importlib.util.spec_from_file_location("jack_database_driver_check", DATABASE_MODULE)
    module = importlib.util.module_from_spec(spec)
    with pytest.raises(RuntimeError) as info:
        spec.loader.exec_module(module)
    assert type(info.value).__name__ == "UnsafeDatabaseConfigError"
    assert engines == [] and connects == []


def test_valid_test_config_creates_engine_for_jack_test(monkeypatch):
    module, spec, calls = load_database_module(monkeypatch, {"JACK_ENV": "test", "DATABASE_URL": VALID})
    spec.loader.exec_module(module)
    assert len(calls) == 1
    assert isinstance(calls[0], URL) and calls[0].database == "jack_test"


# ---------------------------------------- sem JACK_ENV=test: comportamento atual


def test_without_test_env_database_url_is_used_unchanged(monkeypatch):
    """GitHub Actions: DATABASE_URL vem do secret e é repassada como está."""
    raw = "mysql+pymysql://u:p@db.example.com:3306/jack_db?charset=utf8mb4"
    module, spec, calls = load_database_module(monkeypatch, {"DATABASE_URL": raw})
    spec.loader.exec_module(module)
    assert calls == [raw]


@pytest.mark.parametrize("jack_env", [None, "development", "production"])
@pytest.mark.parametrize("raw", [
    "mysql+pymysql://u:p@db.example.com:3306/jack_db?charset=utf8mb4",
    "mysql+pymysql://u:p@192.168.0.10/jack_db",
    "mysql+pymysql://u:p@LOCALHOST/jack_db",
])
def test_host_restriction_does_not_apply_outside_test_mode(monkeypatch, jack_env, raw):
    env = {"DATABASE_URL": raw}
    if jack_env:
        env["JACK_ENV"] = jack_env
    module, spec, calls = load_database_module(monkeypatch, env)
    spec.loader.exec_module(module)
    assert calls == [raw]


def test_host_restriction_does_not_apply_to_local_db_vars(monkeypatch):
    env = {"JACK_ENV": "production", "DB_HOST": "db.example.com", "DB_USER": "u", "DB_PASSWORD": "p", "DB_NAME": "jack_db"}
    module, spec, calls = load_database_module(monkeypatch, env)
    spec.loader.exec_module(module)
    assert len(calls) == 1 and calls[0].host == "db.example.com"


def test_without_test_env_db_vars_are_used_unchanged(monkeypatch):
    """Configuração local: DB_* do .env, incluindo o banco real."""
    env = {"DB_HOST": "localhost", "DB_PORT": "3307", "DB_USER": "u", "DB_PASSWORD": "p", "DB_NAME": "jack_db"}
    module, spec, calls = load_database_module(monkeypatch, env)
    spec.loader.exec_module(module)
    assert len(calls) == 1
    url = calls[0]
    assert (url.drivername, url.host, url.port, url.username, url.database) == (
        "mysql+pymysql", "localhost", 3307, "u", "jack_db"
    )


@pytest.mark.parametrize("value", ["", "   ", "production", "development", "PRODUCTION"])
def test_known_non_test_jack_env_values_keep_current_behavior(monkeypatch, value):
    raw = "mysql+pymysql://u:p@localhost/jack_db"
    module, spec, calls = load_database_module(monkeypatch, {"JACK_ENV": value, "DATABASE_URL": raw})
    spec.loader.exec_module(module)
    assert calls == [raw]


UNKNOWN_JACK_ENVS = ["teste", "tests", "testing", "prod", "dev", "tést", "test\u200b", "test1", "jack_test"]


@pytest.mark.parametrize("value", UNKNOWN_JACK_ENVS)
def test_unknown_jack_env_is_rejected(value):
    from app.db.database import check_jack_env

    with pytest.raises(UnsafeDatabaseConfigError) as info:
        check_jack_env({"JACK_ENV": value})
    text = str(info.value)
    assert "desconhecido" in text and "Nenhuma conexão foi aberta" in text
    # Mensagem idêntica para qualquer valor inválido: nunca repete o recebido
    with pytest.raises(UnsafeDatabaseConfigError) as other:
        check_jack_env({"JACK_ENV": "valor-qualquer-xyz"})
    assert text == str(other.value)


@pytest.mark.parametrize("value", [None, "", "  ", "test", " TEST ", "production", "development"])
def test_known_or_empty_jack_env_is_accepted(value):
    from app.db.database import check_jack_env

    check_jack_env({} if value is None else {"JACK_ENV": value})


@pytest.mark.parametrize("value", UNKNOWN_JACK_ENVS)
def test_unknown_jack_env_fails_before_create_engine(monkeypatch, value):
    """Mesmo com DATABASE_URL apontando para jack_test (ou para o banco real),
    um JACK_ENV desconhecido impede a criação do engine."""
    for url in (VALID, "mysql+pymysql://u:p@localhost/jack_db"):
        module, spec, calls = load_database_module(monkeypatch, {"JACK_ENV": value, "DATABASE_URL": url})
        with pytest.raises(RuntimeError) as info:
            spec.loader.exec_module(module)
        assert type(info.value).__name__ == "UnsafeDatabaseConfigError"
        assert calls == []


def test_test_suite_itself_runs_outside_test_mode():
    """A suíte nunca roda em modo JACK_ENV=test (conftest remove a variável)."""
    import os

    from app.db import database

    assert not is_test_env()
    assert database.engine.dialect.name == "sqlite"
    assert "TEST_DATABASE_URL" not in os.environ

"""
Infraestrutura de testes: SQLite em memória, nunca o MySQL real.

As variáveis abaixo são definidas ANTES de importar `app`. O load_dotenv()
do projeto não sobrescreve variáveis já presentes no ambiente, então o .env
(com o MySQL real) não tem efeito aqui. Além disso, os testes abortam se o
engine do projeto não for SQLite.
"""

import os

os.environ["DATABASE_URL"] = "sqlite://"
# Os testes automatizados usam sempre SQLite: mesmo que o terminal tenha o
# .env.test carregado (JACK_ENV=test, banco jack_test), a suíte não usa MySQL.
os.environ.pop("JACK_ENV", None)
os.environ.pop("TEST_DATABASE_URL", None)
os.environ["JWT_SECRET_KEY"] = "test-secret-key-only-for-pytest-0123456789"
os.environ["JWT_ALGORITHM"] = "HS256"
# Cadastro: desabilitado por padrão; cada teste habilita quando precisa.
os.environ.pop("REGISTRATION_ENABLED", None)
os.environ.pop("REGISTRATION_TOKEN", None)

from datetime import date  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.db import database  # noqa: E402

if database.engine.dialect.name != "sqlite":
    raise RuntimeError(
        "Testes abortados: o engine do projeto não é SQLite "
        f"({database.engine.dialect.name}). Nada foi executado."
    )

from app.core.rate_limit import login_limiter, register_limiter  # noqa: E402
from app.core.security import create_access_token, hash_password  # noqa: E402
from app.db.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models.application import Application  # noqa: E402
from app.models.job import Job  # noqa: E402
from app.models.user import User  # noqa: E402


@pytest.fixture()
def engine():
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    # Faz o SQLite respeitar as chaves estrangeiras, como o MySQL
    @event.listens_for(eng, "connect")
    def _fk_on(dbapi_connection, _record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(bind=eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def session_factory(engine):
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture()
def db(session_factory):
    s = session_factory()
    yield s
    s.close()


@pytest.fixture()
def client(session_factory):
    def _get_db():
        s = session_factory()
        try:
            yield s
        finally:
            s.close()

    login_limiter.reset()
    register_limiter.reset()
    app.dependency_overrides[get_db] = _get_db
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    app.dependency_overrides.clear()
    login_limiter.reset()
    register_limiter.reset()


def make_user(db, email="user@example.com", password="senha-segura-123"):
    user = User(name="Teste", email=email, hashed_password=hash_password(password))
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def make_job(db, user, title="Vaga", url=None):
    job = Job(
        user_id=user.id,
        title=title,
        company="Empresa",
        location="Remoto",
        modality="Remoto",
        source="Manual",
        date=date(2026, 12, 1),
        status="new",
        favorite=False,
        description="",
        application_url=url,
        origin="manual",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def make_application(db, user, job, stage="applied"):
    application = Application(user_id=user.id, job_id=job.id, stage=stage)
    db.add(application)
    db.commit()
    db.refresh(application)
    return application


def auth_header(user):
    return {"Authorization": f"Bearer {create_access_token(user.id)}"}

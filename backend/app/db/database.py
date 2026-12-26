
import os
from typing import Mapping, Optional

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import declarative_base, sessionmaker

from app.core.env_mode import dotenv_allowed


# ---------------------------------------------------------------------------
# Proteção do ambiente de teste
#
# Com JACK_ENV=test, a aplicação só inicia se DATABASE_URL apontar para o
# MySQL LOCAL no banco "jack_test". A validação acontece ANTES de create_engine(),
# portanto antes de qualquer conexão e antes do create_all() de app.main.
# Sem JACK_ENV=test, nada muda (configuração local e GitHub Actions).
# As mensagens nunca incluem a URL, o usuário ou a senha.
# ---------------------------------------------------------------------------

TEST_ENV_VALUE = "test"
# Valores aceitos em JACK_ENV. Ausente ou vazio = comportamento atual (local e
# GitHub Actions). Qualquer outro valor é recusado: um erro de digitação
# ("teste", "tests", caractere invisível) desligaria a proteção sem aviso.
KNOWN_JACK_ENVS = {TEST_ENV_VALUE, "development", "production"}
REQUIRED_TEST_DATABASE = "jack_test"
FORBIDDEN_DATABASE = "jack_db"
# Hosts aceitos no modo de teste (MySQL local). Comparação exata com o host já
# analisado pelo SQLAlchemy: IPv6 é escrito com colchetes na URL ([::1]) e
# chega aqui como "::1". Variantes como LOCALHOST, "localhost.", 127.1,
# 127.0.0.2, ::ffff:127.0.0.1, host vazio ou percent-encoded são recusadas.
ALLOWED_TEST_HOSTS = ("localhost", "127.0.0.1", "::1")

# O dialeto MySQL do SQLAlchemy repassa a query da URL ao driver: "?db=..." ou
# "?database=..." trocariam o banco, e "?init_command=USE ..." também. No modo
# de teste só estes parâmetros (sem efeito sobre o banco escolhido) são aceitos.
ALLOWED_TEST_QUERY_KEYS = {
    "charset",
    "connect_timeout",
    "read_timeout",
    "write_timeout",
    "ssl_ca",
    "ssl_cert",
    "ssl_key",
    "ssl_verify_cert",
    "ssl_verify_identity",
    "ssl_disabled",
}


class UnsafeDatabaseConfigError(RuntimeError):
    """Configuração de banco recusada no modo de teste (nada foi conectado)."""


def check_jack_env(environ: Optional[Mapping[str, str]] = None) -> None:
    """Recusa valores desconhecidos de JACK_ENV (antes de qualquer conexão).
    A mensagem não repete o valor recebido, só os aceitos."""
    env = os.environ if environ is None else environ
    raw = env.get("JACK_ENV")
    if raw is None or not raw.strip():
        return
    if raw.strip().lower() not in KNOWN_JACK_ENVS:
        raise UnsafeDatabaseConfigError(
            "JACK_ENV tem um valor desconhecido. Use um destes: "
            + ", ".join(sorted(KNOWN_JACK_ENVS))
            + " (ou remova a variável). Nenhuma conexão foi aberta."
        )


def is_test_env(environ: Optional[Mapping[str, str]] = None) -> bool:
    env = os.environ if environ is None else environ
    return (env.get("JACK_ENV") or "").strip().lower() == TEST_ENV_VALUE


def validate_test_database_url(raw_url: Optional[str]) -> URL:
    """Valida a DATABASE_URL do modo de teste e devolve a URL já analisada.

    Lança UnsafeDatabaseConfigError sem expor credenciais."""
    prefix = "JACK_ENV=test: "
    suffix = " Nenhuma conexão foi aberta."

    if not raw_url or not raw_url.strip():
        raise UnsafeDatabaseConfigError(
            prefix
            + "DATABASE_URL é obrigatória no modo de teste (as variáveis DB_* "
            "do .env não são usadas)." + suffix
        )

    # Defesa extra: qualquer menção ao banco real recusa, mesmo fora do caminho
    if FORBIDDEN_DATABASE in raw_url.lower():
        raise UnsafeDatabaseConfigError(
            prefix + f"DATABASE_URL faz referência a '{FORBIDDEN_DATABASE}', "
            "o banco real." + suffix
        )

    try:
        url = make_url(raw_url.strip())
    except Exception:
        raise UnsafeDatabaseConfigError(
            prefix + "DATABASE_URL não é uma URL de banco válida." + suffix
        ) from None

    if url.get_backend_name() != "mysql":
        raise UnsafeDatabaseConfigError(
            prefix + "DATABASE_URL precisa usar MySQL (mysql+pymysql://...)." + suffix
        )

    if url.database != REQUIRED_TEST_DATABASE:
        raise UnsafeDatabaseConfigError(
            prefix + f"o banco em DATABASE_URL precisa ser exatamente "
            f"'{REQUIRED_TEST_DATABASE}'." + suffix
        )

    if url.host not in ALLOWED_TEST_HOSTS:
        raise UnsafeDatabaseConfigError(
            prefix + "o host em DATABASE_URL precisa ser o MySQL local: "
            "localhost, 127.0.0.1 ou [::1] (escrito exatamente assim)." + suffix
        )

    unexpected = sorted(set(url.query) - ALLOWED_TEST_QUERY_KEYS)
    if unexpected:
        raise UnsafeDatabaseConfigError(
            prefix + "parâmetros não permitidos na query de DATABASE_URL: "
            + ", ".join(unexpected) + "." + suffix
        )

    return url


# Com JACK_ENV=test (ambiente do processo) nenhum .env e procurado nem lido.
if dotenv_allowed():
    load_dotenv()

# Prioriza a URL completa quando estiver configurada.
# Utilizada futuramente no GitHub Actions e na nuvem.
DATABASE_URL = os.getenv("DATABASE_URL")

check_jack_env()

if is_test_env():
    # Modo de teste: exige DATABASE_URL apontando para jack_test (antes do engine)
    DATABASE_URL = validate_test_database_url(DATABASE_URL)

# Se nao existir DATABASE_URL, utiliza a configuracao local.
elif not DATABASE_URL:
    DB_HOST = os.getenv("DB_HOST")
    DB_PORT = os.getenv("DB_PORT", "3306")
    DB_USER = os.getenv("DB_USER")
    DB_PASSWORD = os.getenv("DB_PASSWORD")
    DB_NAME = os.getenv("DB_NAME")

    DATABASE_URL = URL.create(
        drivername="mysql+pymysql",
        username=DB_USER,
        password=DB_PASSWORD,
        host=DB_HOST,
        port=int(DB_PORT),
        database=DB_NAME,
    )


engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)

Base = declarative_base()


def get_db():
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()


from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.db.database import Base, engine

# Modelos do banco de dados
from app.models.user import User
from app.models.job import Job
from app.models.application import Application
from app.models.crawler_preference import CrawlerPreference

# Rotas da API
from app.api.users import router as users_router
from app.api.auth import router as auth_router
from app.api.jobs import router as jobs_router
from app.api.applications import router as applications_router
from app.api.crawler import router as crawler_router
from app.api.crawler_preferences import router as crawler_preferences_router


# Cria as tabelas que ainda não existem no banco de dados
Base.metadata.create_all(bind=engine)


app = FastAPI(
    title="Jack API",
    description="Backend do assistente pessoal Jack",
    version="0.1.0",
)


# CORS - Permite comunicação com o frontend React
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8081",
        "http://127.0.0.1:8081",
    ],
    allow_credentials=True,
    allow_methods=[
        "GET",
        "POST",
        "PUT",
        "PATCH",
        "DELETE",
        "OPTIONS",
    ],
    allow_headers=[
        "Authorization",
        "Content-Type",
    ],
)


# Erros de validação (422): mesmo formato do FastAPI, mas sem devolver o
# valor recebido em campos sensíveis (senhas e token de cadastro nunca
# aparecem em respostas nem em logs de proxy).
SENSITIVE_FIELDS = {"password", "registration_token"}

# Rotas que recebem credenciais: nenhum erro devolve o valor recebido
# (o corpo pode chegar como lista, string ou JSON quebrado contendo a senha).
CREDENTIAL_PATH_PREFIXES = ("/api/auth", "/api/users")


def _matches_credential_prefix(path: str) -> bool:
    return any(
        path == prefix or path.startswith(prefix + "/")
        for prefix in CREDENTIAL_PATH_PREFIXES
    )


def _is_credential_path(path: str, root_path: str = "") -> bool:
    # Atrás de proxy (uvicorn --root-path /prefixo) o caminho pode chegar com
    # o prefixo. Testa o caminho como veio e também sem o root_path, para não
    # depender de a versão do Starlette incluí-lo ou não em scope["path"].
    candidates = [path]
    root = (root_path or "").rstrip("/")
    if root and (path == root or path.startswith(root + "/")):
        candidates.append(path[len(root):] or "/")
    return any(_matches_credential_prefix(p) for p in candidates)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    hide_all_inputs = _is_credential_path(
        request.url.path,
        request.scope.get("root_path", ""),
    )
    errors = []
    for error in exc.errors():
        error = dict(error)
        loc = error.get("loc") or ()
        if (
            hide_all_inputs
            or any(part in SENSITIVE_FIELDS for part in loc)
            or error.get("type") == "json_invalid"
        ):
            error.pop("input", None)
            error.pop("ctx", None)
        elif isinstance(error.get("input"), dict):
            # Erro no corpo inteiro (ex.: campo obrigatório ausente): o input
            # é o corpo, que pode conter a senha.
            error["input"] = {
                k: ("***" if k in SENSITIVE_FIELDS else v)
                for k, v in error["input"].items()
            }
        errors.append(error)
    return JSONResponse(
        status_code=422,
        content=jsonable_encoder({"detail": errors}),
    )


# Rotas da aplicação
app.include_router(users_router)
app.include_router(auth_router)
app.include_router(jobs_router)
app.include_router(applications_router)
app.include_router(crawler_router)
app.include_router(crawler_preferences_router)


@app.get("/api/health")
def health_check():
    return {
        "status": "ok",
        "service": "jack-backend",
    }


@app.get("/api/health/database")
def database_health_check():
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))

    return {
        "status": "ok",
        "database": "connected",
    }

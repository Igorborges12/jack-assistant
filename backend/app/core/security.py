from pwdlib import PasswordHash


password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    return password_hash.verify(password, hashed_password)


# Hash de uma senha aleatória, gerado uma vez por processo. Usado para gastar o
# mesmo tempo de verificação quando o e-mail não existe.
_DUMMY_HASH = None


def verify_password_dummy(password: str) -> None:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        import secrets

        _DUMMY_HASH = password_hash.hash(secrets.token_urlsafe(32))
    password_hash.verify(password, _DUMMY_HASH)

import os
from datetime import datetime, timedelta, timezone

import jwt
from dotenv import load_dotenv

from app.core.env_mode import dotenv_allowed

# Com JACK_ENV=test (ambiente do processo) nenhum .env e procurado nem lido.
if dotenv_allowed():
    load_dotenv()

JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
JWT_EXPIRE_MINUTES = int(
    os.getenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "30")
)

if not JWT_SECRET_KEY:
    raise RuntimeError("JWT_SECRET_KEY não configurada no .env")


def create_access_token(user_id: int) -> str:
    expires_at = datetime.now(timezone.utc) + timedelta(
        minutes=JWT_EXPIRE_MINUTES
    )

    payload = {
        "sub": str(user_id),
        "exp": expires_at,
        "type": "access",
    }

    return jwt.encode(
        payload,
        JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )
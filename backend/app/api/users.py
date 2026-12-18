from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.rate_limit import REGISTER_PER_IP, register_limiter
from app.core.registration import registration_enabled, registration_token_ok
from app.core.security import hash_password
from app.db.database import get_db
from app.models.user import User
from app.schemas.user import UserCreate, UserResponse


router = APIRouter(
    prefix="/api/users",
    tags=["Users"],
)

# Mesma resposta para e-mail já cadastrado e para corrida no INSERT: não
# confirma se um e-mail existe.
REGISTRATION_FAILED = "Não foi possível concluir o cadastro com os dados informados."


def client_ip(request: Request) -> str:
    # Sem confiar em X-Forwarded-For (pode ser forjado pelo cliente).
    return request.client.host if request.client else "desconhecido"


@router.post(
    "",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_user(
    user_data: UserCreate,
    request: Request,
    db: Session = Depends(get_db),
):
    if not registration_enabled():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="O cadastro de novos usuários está desabilitado.",
        )

    # 3 tentativas por hora por IP (em memória; ver app/core/rate_limit.py)
    if not register_limiter.hit(("register", client_ip(request)), REGISTER_PER_IP, 3600):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Muitas tentativas de cadastro. Tente novamente mais tarde.",
            headers={"Retry-After": "3600"},
        )

    if not registration_token_ok(user_data.registration_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token de cadastro inválido.",
        )

    email = user_data.email.strip().lower()

    existing_user = (
        db.query(User)
        .filter(User.email == email)
        .first()
    )

    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=REGISTRATION_FAILED,
        )

    user = User(
        name=user_data.name,
        email=email,
        hashed_password=hash_password(user_data.password),
    )

    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=REGISTRATION_FAILED,
        )
    db.refresh(user)

    return user

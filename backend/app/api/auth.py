from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.rate_limit import LOGIN_PER_IP, LOGIN_PER_IP_EMAIL, login_limiter
from app.core.security import (
    create_access_token,
    verify_password,
    verify_password_dummy,
)
from app.core.dependencies import get_current_user
from app.db.database import get_db
from app.models.user import User
from app.schemas.auth import LoginRequest, LoginResponse
from app.schemas.user import UserResponse


router = APIRouter(
    prefix="/api/auth",
    tags=["Auth"],
)


# LOGIN - Gera o token JWT
@router.post("/login", response_model=LoginResponse)
def login(
    credentials: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    # Limites em memória (por processo; ver app/core/rate_limit.py):
    # 5/min por IP + e-mail e 20/min por IP. X-Forwarded-For não é usado.
    ip = request.client.host if request.client else "desconhecido"
    email_key = credentials.email.strip().lower()
    allowed = login_limiter.check_all((
        (("login-ip-email", ip, email_key), LOGIN_PER_IP_EMAIL, 60),
        (("login-ip", ip), LOGIN_PER_IP, 60),
    ))
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Muitas tentativas de login. Aguarde um minuto e tente novamente.",
            headers={"Retry-After": "60"},
        )

    user = (
        db.query(User)
        .filter(User.email == credentials.email)
        .first()
    )

    if user is None:
        # Mesmo custo de hash de quando o e-mail existe: o tempo de resposta
        # não revela se a conta existe.
        verify_password_dummy(credentials.password)

    if not user or not verify_password(
        credentials.password,
        user.hashed_password,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is inactive",
        )

    token = create_access_token(user.id)

    return {
        "access_token": token,
        "token_type": "bearer",
    }


# ME - Retorna os dados do usuário autenticado
@router.get("/me", response_model=UserResponse)
def get_me(
    current_user: User = Depends(get_current_user),
):
    return current_user
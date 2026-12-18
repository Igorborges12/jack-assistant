from pydantic import BaseModel, EmailStr, Field


class LoginRequest(BaseModel):
    email: EmailStr
    # Sem mínimo no login (contas antigas continuam entrando); o teto evita
    # que um corpo enorme seja processado pelo hash de senha.
    password: str = Field(max_length=1024)


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"

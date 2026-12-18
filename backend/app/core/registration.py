"""
Configuração do cadastro de usuários (lida a cada requisição, sem reiniciar
cache, para permitir ajuste por variável de ambiente).

- REGISTRATION_ENABLED: "true"/"1"/"yes"/"on" habilita. Padrão: desabilitado.
- REGISTRATION_TOKEN: se definido (não vazio), o cadastro exige o mesmo valor
  no campo `registration_token` do corpo. Comparação em tempo constante.
"""

import hmac
import os
from typing import Optional

_TRUE = {"1", "true", "yes", "on", "sim"}


def registration_enabled() -> bool:
    return os.getenv("REGISTRATION_ENABLED", "").strip().lower() in _TRUE


def registration_token_ok(provided: Optional[str]) -> bool:
    expected = os.getenv("REGISTRATION_TOKEN", "").strip()
    if not expected:
        return True
    if not provided:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))

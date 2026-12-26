"""Decide se o backend pode carregar arquivos .env.

Com JACK_ENV=test no ambiente do PROCESSO (definido pelo
scripts/start-test-backend.ps1 a partir do .env.test), nenhum modulo procura
nem le .env/.env.local: a configuracao vem so das variaveis ja definidas.
A decisao usa apenas o ambiente do processo, antes de qualquer leitura de
arquivo. Fora do modo de teste nada muda.
"""
import os
from typing import Mapping, Optional


def dotenv_allowed(environ: Optional[Mapping[str, str]] = None) -> bool:
    env = os.environ if environ is None else environ
    return (env.get("JACK_ENV") or "").strip().lower() != "test"

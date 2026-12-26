"""
Isolamento do modo de teste: com JACK_ENV=test nenhum modulo procura ou le .env.

Cada caso roda num processo Python separado (-I -B) que, ANTES de importar o
backend, troca dotenv.load_dotenv/find_dotenv por versoes que so registram a
chamada (nunca leem arquivo) e instala um audit hook que recusa abrir arquivos
.env* e qualquer socket.connect. Nenhum .env real e lido e nada conecta.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core.env_mode import dotenv_allowed

BACKEND = Path(__file__).resolve().parents[1]
JWT = "jwt-de-teste-isolamento-0123456789abcdef"

PROBE = r'''
import json, os, sys
calls, blocked = [], []
def hook(event, args):
    if event == "open" and args:
        try:
            name = os.path.basename(os.fspath(args[0]))
        except TypeError:
            return
        if isinstance(name, bytes):
            name = name.decode("utf-8", "replace")
        name = name.lower()
        if name == ".env" or name.startswith(".env."):
            blocked.append(name); raise PermissionError("bloqueado")
    elif event == "socket.connect":
        blocked.append("socket"); raise PermissionError("bloqueado")
sys.addaudithook(hook)
import dotenv, dotenv.main
def fake_load(*a, **k):
    calls.append("load_dotenv"); return False
def fake_find(*a, **k):
    calls.append("find_dotenv"); return ""
for m in (dotenv, dotenv.main):
    m.load_dotenv = fake_load; m.find_dotenv = fake_find
sys.path.insert(0, sys.argv[1])
from app.db import database
from app.core import security, dependencies
print(json.dumps({
    "calls": calls, "blocked": blocked,
    "jwt_ok": security.JWT_SECRET_KEY == os.environ["JWT_SECRET_KEY"] == dependencies.JWT_SECRET_KEY,
    "database": database.engine.url.database, "test_env": database.is_test_env(),
}))
'''


def run_probe(extra):
    env = {k: v for k, v in os.environ.items()
           if k.upper() not in ("JACK_ENV", "DATABASE_URL", "JWT_SECRET_KEY", "PYTHONPATH", "PYTHONHOME")}
    env.update(extra)
    r = subprocess.run([sys.executable, "-I", "-B", "-c", PROBE, str(BACKEND)],
                       capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("value,allowed", [
    (None, True), ("", True), ("development", True), ("production", True),
    ("test", False), (" TEST ", False), ("Test", False),
])
def test_dotenv_allowed(value, allowed):
    assert dotenv_allowed({} if value is None else {"JACK_ENV": value}) is allowed


def test_test_mode_never_searches_or_reads_dotenv():
    out = run_probe({"JACK_ENV": "test", "JWT_SECRET_KEY": JWT,
                     "DATABASE_URL": "mysql+pymysql://u:p@127.0.0.1:1/jack_test"})
    assert out["calls"] == [], "modo de teste nao pode chamar load_dotenv/find_dotenv"
    assert out["blocked"] == [], "nenhuma abertura de .env nem conexao pode ser tentada"
    assert out["jwt_ok"] and out["test_env"] and out["database"] == "jack_test"


def test_normal_mode_still_loads_dotenv_in_every_module():
    out = run_probe({"JWT_SECRET_KEY": JWT, "DATABASE_URL": "sqlite://"})
    assert out["calls"].count("load_dotenv") == 3, "fora do modo de teste nada muda"
    assert out["blocked"] == [] and out["jwt_ok"] and not out["test_env"]

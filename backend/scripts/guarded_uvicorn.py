"""Inicia o backend de TESTE com a protecao do modo de teste ja instalada.

Usado por start-test-backend.ps1 -NoRealEnv:
    python -I -B scripts\\guarded_uvicorn.py --port N

Ordem: (1) instala scripts/env_guard.py, antes de importar uvicorn ou o
backend; (2) exige JACK_ENV=test no ambiente do processo; (3) importa o
uvicorn e entrega "app.main:app" a ele, que so entao importa o backend. Host
fixo em 127.0.0.1, um unico processo (reload=False, workers=1) e nenhum
arquivo de ambiente (env_file=None). Qualquer tentativa proibida encerra o
processo na hora com o codigo 78.
"""
import os
import sys

_SCRIPTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _SCRIPTS)
import env_guard  # noqa: E402

sys.path.remove(_SCRIPTS)
env_guard.install(block_network=False, fail_fast=True)

USAGE_EXIT_CODE = 2


def _port(argv):
    if len(argv) != 3 or argv[1] != "--port" or not argv[2].isdigit():
        sys.stderr.write("uso: guarded_uvicorn.py --port N\n")
        sys.exit(USAGE_EXIT_CODE)
    port = int(argv[2])
    if not 1 <= port <= 65535:
        sys.stderr.write("porta fora do intervalo 1-65535\n")
        sys.exit(USAGE_EXIT_CODE)
    return port


def main():
    if (os.environ.get("JACK_ENV") or "").strip().lower() != "test":
        sys.stderr.write("guarded_uvicorn.py so roda com JACK_ENV=test no ambiente do processo.\n")
        sys.exit(USAGE_EXIT_CODE)
    port = _port(sys.argv)
    sys.path.insert(0, os.path.dirname(_SCRIPTS))
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=port, reload=False, workers=1, env_file=None)


if __name__ == "__main__":
    main()

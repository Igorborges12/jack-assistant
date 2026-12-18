"""
scripts/start-test-backend.ps1 — sempre com -CheckOnly (nunca inicia o backend).

O script importa só app.db.database num processo filho (valida a URL antes do
create_engine; create_engine não conecta). As URLs usam 127.0.0.1:1, porta
onde nada escuta: nem uma conexão acidental chegaria a um MySQL.
Só roda no Windows (PowerShell 5.1), como o próprio script.
"""

import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or shutil.which("powershell.exe") is None,
    reason="script PowerShell do Windows",
)

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "start-test-backend.ps1"
SECRET = "SenhaSecreta99"
JWT = "SegredoJwtTeste77-0123456789abcdefXYZ"   # >= 32 caracteres
BASE = f"mysql+pymysql://jack_test_app:{SECRET}@127.0.0.1:1"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


REAL_JWT = "SegredoDoAmbienteReal55-0123456789abcdef"


CLEARED_VARS = ("JACK_ENV", "DATABASE_URL", "JWT_SECRET_KEY", "PYTHONPATH", "PYTHONHOME")


def child_environment(extra=None):
    """Ambiente do processo filho sem as variáveis que o script verifica
    (o próprio pytest pode estar rodando com PYTHONPATH), mais `extra`."""
    env = {k: v for k, v in os.environ.items() if k.upper() not in CLEARED_VARS}
    env.update(extra or {})
    return env


def run_check(tmp_path, content, port=None, name=".env.test", real_env=None, inherited_jwt=None, extra_env=None):
    """Executa o script com -CheckOnly e devolve (código, saída).

    Comparação do JWT: -RealEnvFile aponta para um arquivo falso em tmp_path
    (padrão: JWT diferente do de teste), então essa etapa não lê nenhum .env
    real.

    Validação do banco: o script importa app.db.database num processo filho, e
    o load_dotenv() desse módulo PODE LER o backend/.env real (só leitura; as
    variáveis que o script já definiu não são sobrescritas). Nada é escrito
    nesse arquivo e nenhuma conexão com o MySQL é aberta: create_engine não
    conecta e a URL aponta para 127.0.0.1:1.

    O ambiente do filho não herda JACK_ENV/DATABASE_URL/JWT_SECRET_KEY/
    PYTHONPATH/PYTHONHOME do pytest."""
    env_file = tmp_path / name
    if content is not None:
        env_file.write_text(content, encoding="utf-8")
    real_file = tmp_path / "real.env"
    real_file.write_text(real_env if real_env is not None else f"JWT_SECRET_KEY={REAL_JWT}\n", encoding="utf-8")
    child_env = child_environment(extra_env)
    if inherited_jwt is not None:
        child_env["JWT_SECRET_KEY"] = inherited_jwt
    result = subprocess.run(
        [
            "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(SCRIPT),
            "-EnvFile", str(env_file),
            "-RealEnvFile", str(real_file),
            "-Port", str(port or free_port()),
            "-CheckOnly",
        ],
        capture_output=True,
        text=True,
        timeout=120,
        env=child_env,
    )
    output = result.stdout + result.stderr
    for secret in (SECRET, JWT, REAL_JWT, *(extra_env or {}).values()):
        assert secret not in output, "o script exibiu um valor secreto"
    return result.returncode, output


def test_script_is_ascii_for_powershell_51():
    assert all(b < 128 for b in SCRIPT.read_bytes())


def test_valid_config_passes_without_starting(tmp_path):
    code, out = run_check(
        tmp_path,
        f"JACK_ENV=test\nDATABASE_URL={BASE}/jack_test?charset=utf8mb4\nJWT_SECRET_KEY={JWT}\n",
    )
    assert code == 0, out
    assert "Banco de destino: jack_test" in out
    assert "NAO foi iniciado" in out


@pytest.mark.parametrize("content,expected", [
    (None, "arquivo de ambiente nao encontrado"),
    (f"DATABASE_URL={BASE}/jack_test\n", "JACK_ENV=test"),
    (f"JACK_ENV=teste\nDATABASE_URL={BASE}/jack_test\n", "JACK_ENV=test"),
    ("JACK_ENV=test\n", "DATABASE_URL"),
    (f"JACK_ENV=test\nDATABASE_URL={BASE}/jack_db\nJWT_SECRET_KEY={JWT}\n", "jack_db"),
    (f"JACK_ENV=test\nDATABASE_URL={BASE}/outro\nJWT_SECRET_KEY={JWT}\n", "exatamente 'jack_test'"),
    (f"JACK_ENV=test\nDATABASE_URL={BASE}/jack_test?db=x\nJWT_SECRET_KEY={JWT}\n", "parametros nao permitidos"),
    ("JACK_ENV=test\nlinha sem formato\n", "formato NOME=valor"),
])
def test_invalid_config_is_refused(tmp_path, content, expected):
    code, out = run_check(tmp_path, content)
    assert code == 1, out
    assert "RECUSADO" in out and expected in out


def test_port_in_use_is_refused(tmp_path):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        code, out = run_check(
            tmp_path, f"JACK_ENV=test\nDATABASE_URL={BASE}/jack_test\nJWT_SECRET_KEY={JWT}\n", port=port
        )
    assert code == 1, out
    assert f"porta {port} ja esta em uso" in out


# ---------------------------------------- chaves permitidas, valor vazio, comentário

VALID_HEAD = f"JACK_ENV=test\nDATABASE_URL={BASE}/jack_test\nJWT_SECRET_KEY={JWT}\n"


@pytest.mark.parametrize("key", ["PYTHONPATH", "PATH", "PYTHONHOME", "DB_NAME", "DB_PASSWORD", "jack_env", "Database_Url"])
def test_unknown_keys_are_refused(tmp_path, key):
    code, out = run_check(tmp_path, VALID_HEAD + f"{key}=C:\\qualquer\n")
    assert code == 1, out
    assert f"a variavel {key} nao e permitida" in out
    assert "Banco de destino" not in out


@pytest.mark.parametrize("line", ["JWT_SECRET_KEY=", "JWT_SECRET_KEY=   ", 'JWT_SECRET_KEY=""', "JWT_SECRET_KEY=''", "DATABASE_URL="])
def test_empty_values_are_refused(tmp_path, line):
    # Sem a linha que vai ser testada vazia (senão seria "repetida")
    head = "JACK_ENV=test\n" + ("" if line.startswith("DATABASE_URL") else f"DATABASE_URL={BASE}/jack_test\n")
    code, out = run_check(tmp_path, head + line + "\n")
    assert code == 1, out
    assert "esta vazia" in out


@pytest.mark.parametrize("line", [
    f"DATABASE_URL={BASE}/jack_test # banco de teste",
    f"DATABASE_URL={BASE}/jack_test\t# banco de teste",
    f"JWT_SECRET_KEY={JWT} #segredo",
])
def test_inline_comments_are_refused_without_echoing_value(tmp_path, line):
    code, out = run_check(tmp_path, "JACK_ENV=test\n" + (f"DATABASE_URL={BASE}/jack_test\n" if "JWT" in line else "") + line + "\n")
    assert code == 1, out
    assert "comentario no fim da linha" in out
    # run_check já garante que senha e segredo JWT não aparecem na saída


def test_full_valid_file_with_comments_and_quotes_passes(tmp_path):
    content = (
        "# Ambiente de teste do Jack\n"
        "\n"
        "JACK_ENV=test\n"
        f"DATABASE_URL={BASE}/jack_test?charset=utf8mb4\n"
        "# segredo proprio do teste\n"
        f"JWT_SECRET_KEY={JWT}\n"
        "JWT_ALGORITHM=HS256\n"
        "JWT_ACCESS_TOKEN_EXPIRE_MINUTES=60\n"
        "REGISTRATION_ENABLED=true\n"
        'REGISTRATION_TOKEN="convite #1 do teste"\n'   # '#' entre aspas é literal
    )
    code, out = run_check(tmp_path, content)
    assert code == 0, out
    assert "Banco de destino: jack_test" in out
    for key in ["DATABASE_URL", "JACK_ENV", "JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "JWT_ALGORITHM",
                "JWT_SECRET_KEY", "REGISTRATION_ENABLED", "REGISTRATION_TOKEN"]:
        assert key in out
    assert "convite" not in out


def test_hash_without_preceding_space_is_not_treated_as_comment(tmp_path):
    """'#' colado (sem espaço antes) não é comentário: segue para a validação
    do banco, que recusa o fragmento na URL."""
    code, out = run_check(tmp_path, f"JACK_ENV=test\nDATABASE_URL={BASE}/jack_test#x\nJWT_SECRET_KEY={JWT}\n")
    assert code == 1, out
    assert "comentario" not in out and "exatamente 'jack_test'" in out


# ---------------------------------------- JWT próprio, aspa sem par, variável repetida

HEAD_NO_JWT = f"JACK_ENV=test\nDATABASE_URL={BASE}/jack_test\n"


def test_missing_jwt_secret_is_refused(tmp_path):
    code, out = run_check(tmp_path, HEAD_NO_JWT)
    assert code == 1, out
    assert "precisa conter JWT_SECRET_KEY" in out
    assert "Banco de destino" not in out


@pytest.mark.parametrize("real_line", [
    f"JWT_SECRET_KEY={JWT}",
    f'JWT_SECRET_KEY="{JWT}"',
    f"JWT_SECRET_KEY='{JWT}'",
    f"  JWT_SECRET_KEY = {JWT}  ",
    f"export JWT_SECRET_KEY={JWT}",
    f"JWT_SECRET_KEY={JWT} # segredo real",
])
def test_jwt_equal_to_real_env_is_refused(tmp_path, real_line):
    real = f"DB_HOST=localhost\n{real_line}\nDB_NAME=jack_db\n"
    code, out = run_check(tmp_path, HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n", real_env=real)
    assert code == 1, out
    assert "igual a do ambiente real" in out
    assert "Banco de destino" not in out


@pytest.mark.parametrize("real_env", [
    "",                                            # .env real sem JWT
    f"JWT_SECRET_KEY={JWT}x\n",                    # parecido, mas diferente
    f"JWT_SECRET_KEY={JWT.lower()}\n",             # comparação diferencia maiúsculas
    f"# JWT_SECRET_KEY={JWT}\n",                   # linha comentada não conta
])
def test_jwt_different_from_real_env_passes(tmp_path, real_env):
    code, out = run_check(tmp_path, HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n", real_env=real_env)
    assert code == 0, out


def test_missing_real_env_file_is_not_an_error(tmp_path):
    """Sem .env real (ex.: máquina só de teste) não há com o que comparar."""
    env_file = tmp_path / ".env.test"
    env_file.write_text(HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n", encoding="utf-8")
    child_env = child_environment()
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
         "-EnvFile", str(env_file), "-RealEnvFile", str(tmp_path / "nao_existe.env"),
         "-Port", str(free_port()), "-CheckOnly"],
        capture_output=True, text=True, timeout=120, env=child_env,
    )
    out = result.stdout + result.stderr
    assert result.returncode == 0, out
    assert JWT not in out


def test_jwt_equal_to_inherited_terminal_value_is_refused(tmp_path):
    code, out = run_check(tmp_path, HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n", inherited_jwt=JWT)
    assert code == 1, out
    assert "igual a ja definida neste terminal" in out


def test_jwt_different_from_inherited_terminal_value_passes(tmp_path):
    code, out = run_check(tmp_path, HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n", inherited_jwt="OutroSegredo123")
    assert code == 0, out


@pytest.mark.parametrize("line", [
    'REGISTRATION_TOKEN="abc',
    "REGISTRATION_TOKEN='abc",
    'REGISTRATION_TOKEN=abc"',
    "REGISTRATION_TOKEN=abc'",
    'REGISTRATION_TOKEN="abc\'',
    'REGISTRATION_TOKEN="',
    f'DATABASE_URL="{BASE}/jack_test',
])
def test_unpaired_quote_is_refused(tmp_path, line):
    head = "JACK_ENV=test\n" + ("" if line.startswith("DATABASE_URL") else f"DATABASE_URL={BASE}/jack_test\n")
    code, out = run_check(tmp_path, head + f"JWT_SECRET_KEY={JWT}\n" + line + "\n")
    assert code == 1, out
    assert "aspa sem par" in out
    assert "abc" not in out


@pytest.mark.parametrize("line", [
    'REGISTRATION_TOKEN=ab"c',        # aspa no meio é literal
    "REGISTRATION_TOKEN='ab\"c'",     # aspa dupla dentro de simples
    'REGISTRATION_TOKEN="ab\'c"',     # aspa simples dentro de dupla
])
def test_inner_quotes_are_accepted(tmp_path, line):
    code, out = run_check(tmp_path, VALID_HEAD + line + "\n")
    assert code == 0, out


@pytest.mark.parametrize("key,first,second", [
    ("JWT_SECRET_KEY", JWT, JWT + "b"),
    ("DATABASE_URL", f"{BASE}/jack_test", f"{BASE}/jack_test"),   # até valor idêntico
    ("JACK_ENV", "test", "test"),
])
def test_duplicate_key_is_refused_with_line_numbers(tmp_path, key, first, second):
    base = {"JACK_ENV": "test", "DATABASE_URL": f"{BASE}/jack_test", "JWT_SECRET_KEY": JWT}
    lines = [f"{k}={v}" for k, v in base.items() if k != key]
    content = f"{key}={first}\n" + "\n".join(lines) + "\n# comentario\n" + f"{key}={second}\n"
    code, out = run_check(tmp_path, content)
    assert code == 1, out
    assert f"linha 5 de .env.test: {key} ja foi definida na linha 1" in out
    assert "Banco de destino" not in out


# ---------------------------------------- comparação via python-dotenv, tamanho mínimo

@pytest.mark.parametrize("real_line", [
    f'JWT_SECRET_KEY="{JWT}" # segredo real',          # aspas + comentário
    f"JWT_SECRET_KEY='{JWT}'\t# c",                   # aspas simples + TAB + comentário
    f'export JWT_SECRET_KEY = "{JWT}"',                # export + espaços + aspas
])
def test_real_env_formats_read_like_the_backend(tmp_path, real_line):
    code, out = run_check(tmp_path, HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n", real_env=real_line + "\n")
    assert code == 1, out
    assert "igual a do ambiente real" in out


def test_real_env_escape_is_decoded_like_the_backend(tmp_path):
    secret = 'Segredo"ComAspa-0123456789abcdefghij'
    real = 'JWT_SECRET_KEY="' + secret.replace('"', '\\"') + '"\n'   # "Segredo\"ComAspa..."
    code, out = run_check(tmp_path, HEAD_NO_JWT + f"JWT_SECRET_KEY='{secret}'\n", real_env=real)
    assert code == 1, out
    assert "igual a do ambiente real" in out
    assert "ComAspa" not in out


def test_real_env_interpolation_is_resolved_like_the_backend(tmp_path):
    real = f"BASE_SECRET={JWT}\nJWT_SECRET_KEY=${{BASE_SECRET}}\n"
    code, out = run_check(tmp_path, HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n", real_env=real)
    assert code == 1, out
    assert "igual a do ambiente real" in out


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16"])
def test_real_env_with_bom_is_compared(tmp_path, encoding):
    (tmp_path / "bom.env").write_text(f"JWT_SECRET_KEY={JWT}\n", encoding=encoding)
    env_file = tmp_path / ".env.test"
    env_file.write_text(HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n", encoding="utf-8")
    child_env = child_environment()
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
         "-EnvFile", str(env_file), "-RealEnvFile", str(tmp_path / "bom.env"),
         "-Port", str(free_port()), "-CheckOnly"],
        capture_output=True, text=True, timeout=120, env=child_env,
    )
    out = result.stdout + result.stderr
    assert result.returncode == 1, out
    assert "igual a do ambiente real" in out and JWT not in out


def test_real_env_unreadable_lines_do_not_break_comparison(tmp_path):
    real = f"linha quebrada sem igual\nJWT_SECRET_KEY={JWT}\n"
    code, out = run_check(tmp_path, HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n", real_env=real)
    assert code == 1, out
    assert "igual a do ambiente real" in out


@pytest.mark.parametrize("length,ok", [(1, False), (31, False), (32, True), (64, True)])
def test_jwt_minimum_length(tmp_path, length, ok):
    secret = ("k" * length)
    code, out = run_check(tmp_path, HEAD_NO_JWT + f"JWT_SECRET_KEY={secret}\n")
    assert (code == 0) is ok, out
    if not ok:
        assert "pelo menos 32 caracteres" in out and f"tem {length})" in out
        assert "Banco de destino" not in out


def test_quoted_jwt_length_counts_inner_value(tmp_path):
    secret = "k" * 31
    code, out = run_check(tmp_path, HEAD_NO_JWT + f'JWT_SECRET_KEY="{secret} "\n')   # 32 com o espaço
    assert code == 0, out
    code, out = run_check(tmp_path, HEAD_NO_JWT + f'JWT_SECRET_KEY="{secret}"\n')
    assert code == 1 and "pelo menos 32" in out


def test_comparison_helpers_do_not_leak_into_environment():
    """As variáveis temporárias da comparação não chegam ao processo do backend
    (aqui: o processo de validação do banco)."""
    script = SCRIPT.read_text(encoding="ascii")
    assert "Remove-Item env:JACK_CHECK_REAL_ENV, env:JACK_CHECK_DOTENV_CALLERS, env:JACK_CHECK_TEST_JWT" in script
    assert script.index("Remove-Item env:JACK_CHECK_REAL_ENV") < script.index("from app.db import database")


# ---------------------------------------- ${VAR} como o backend, aviso, PYTHONPATH

OTHER = "OutroValorQualquer-0123456789abcdefghij"


@pytest.mark.parametrize("real_env,terminal,refused", [
    # terminal prevalece (load_dotenv override=False): o backend usaria o segredo de teste
    (f"BASE={OTHER}\nJWT_SECRET_KEY=${{BASE}}\n", {"BASE": JWT}, True),
    # variável só no terminal, ausente no arquivo
    ("JWT_SECRET_KEY=${BASE}\n", {"BASE": JWT}, True),
    # composição parcial resolvida pelo terminal
    (f"JWT_SECRET_KEY=${{P1}}-0123456789abcdefXYZ\n", {"P1": "SegredoJwtTeste77"}, True),
    # arquivo igual, terminal diferente: recusado (outro terminal usaria o do arquivo)
    (f"BASE={JWT}\nJWT_SECRET_KEY=${{BASE}}\n", {"BASE": OTHER}, True),
    # valor padrão ${VAR:-padrao} sem a variável
    (f"JWT_SECRET_KEY=${{NAO_DEFINIDA:-{JWT}}}\n", {}, True),
    # tudo diferente
    (f"BASE={OTHER}\nJWT_SECRET_KEY=${{BASE}}\n", {"BASE": OTHER + "2"}, False),
    # variável indefinida vira vazio
    ("JWT_SECRET_KEY=${NAO_DEFINIDA}\n", {}, False),
])
def test_interpolation_matches_backend(tmp_path, real_env, terminal, refused):
    code, out = run_check(tmp_path, HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n", real_env=real_env, extra_env=terminal)
    if refused:
        assert code == 1, out
        assert "igual a do ambiente real" in out
    else:
        assert code == 0, out


def test_interpolation_reference_value_is_what_load_dotenv_produces(tmp_path, monkeypatch):
    """Confere, com o próprio load_dotenv(override=False), que o primeiro caso
    acima é de fato o valor que o backend carregaria (sem ler o .env real)."""
    from dotenv import load_dotenv

    real = tmp_path / "real.env"
    real.write_text(f"BASE={OTHER}\nJWT_SECRET_KEY=${{BASE}}\n", encoding="utf-8")
    monkeypatch.setenv("BASE", JWT)
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    load_dotenv(real, override=False)
    # monkeypatch restaura JWT_SECRET_KEY (e BASE) ao fim do teste
    assert os.environ["JWT_SECRET_KEY"] == JWT


def test_helper_variables_are_not_visible_to_interpolation(tmp_path):
    """${JACK_CHECK_TEST_JWT} não pode resolver para o segredo de teste."""
    code, out = run_check(tmp_path, HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n",
                          real_env="JWT_SECRET_KEY=${JACK_CHECK_TEST_JWT}\n")
    assert code == 0, out


def run_with_real_path(tmp_path, real_path):
    env_file = tmp_path / ".env.test"
    env_file.write_text(HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n", encoding="utf-8")
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
         "-EnvFile", str(env_file), "-RealEnvFile", str(real_path),
         "-Port", str(free_port()), "-CheckOnly"],
        capture_output=True, text=True, timeout=120, env=child_environment(),
    )
    return result.returncode, result.stdout + result.stderr


@pytest.mark.parametrize("kind", ["missing", "directory"])
def test_warning_when_real_env_is_absent(tmp_path, kind):
    real = tmp_path / ("nao_existe.env" if kind == "missing" else "pasta.env")
    if kind == "directory":
        real.mkdir()
    code, out = run_with_real_path(tmp_path, real)
    assert code == 0, out
    assert "AVISO" in out and "NAO foi comparado" in out and str(real) in out
    assert JWT not in out


def test_no_warning_when_real_env_exists(tmp_path):
    code, out = run_check(tmp_path, HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n")
    assert code == 0, out
    assert "AVISO" not in out


@pytest.mark.parametrize("name", ["PYTHONPATH", "PYTHONHOME"])
def test_inherited_python_path_vars_are_refused(tmp_path, name):
    value = str(tmp_path / "CaminhoSecreto42")
    code, out = run_check(tmp_path, HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n", extra_env={name: value})
    assert code == 1, out
    assert f"a variavel {name} esta definida neste terminal" in out
    assert "CaminhoSecreto42" not in out
    # recusado antes da comparação do JWT e da validação do banco
    assert "Banco de destino" not in out and "ambiente real" not in out


def test_python_path_check_happens_before_any_python_process():
    script = SCRIPT.read_text(encoding="ascii")
    check = script.index("foreach ($name in @('PYTHONPATH', 'PYTHONHOME'))")
    assert check < script.index("$jwtCheck | & $Python")
    assert check < script.index("$check | & $Python")
    assert check < script.index("-m uvicorn")


# ------------------------------- busca do .env real igual ao load_dotenv() do backend
#
# Árvores falsas em tmp_path (nunca os arquivos reais): o script recebe os
# módulos falsos em -DotenvCallers, sem -RealEnvFile, e localiza o .env pela
# mesma busca do backend (find_dotenv a partir da pasta de cada módulo).

CALLER_RELATIVE = ("app/db/database.py", "app/core/security.py", "app/core/dependencies.py")


def make_tree(tmp_path):
    """tmp_path/raiz/projeto/backend/app/{db,core}/*.py (módulos vazios)."""
    root = tmp_path / "raiz"
    backend = root / "projeto" / "backend"
    callers = []
    for rel in CALLER_RELATIVE:
        module = backend / rel
        module.parent.mkdir(parents=True, exist_ok=True)
        module.write_text("", encoding="utf-8")
        callers.append(module)
    return root, backend, callers


def ancestor_env_files(path):
    return [p / ".env" for p in [path, *path.parents] if (p / ".env").is_file()]


def run_search(tmp_path, callers, extra_env=None):
    env_file = tmp_path / ".env.test"
    env_file.write_text(HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n", encoding="utf-8")
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
         "-EnvFile", str(env_file), "-DotenvCallers", ";".join(str(c) for c in callers),
         "-Port", str(free_port()), "-CheckOnly"],
        capture_output=True, text=True, timeout=120, env=child_environment(extra_env),
    )
    out = result.stdout + result.stderr
    for secret in (SECRET, JWT, REAL_JWT, OTHER):
        assert secret not in out, "o script exibiu um valor secreto"
    return result.returncode, out


def test_search_uses_parent_env_when_backend_env_is_missing(tmp_path):
    root, backend, callers = make_tree(tmp_path)
    (root / ".env").write_text(f"JWT_SECRET_KEY={JWT}\n", encoding="utf-8")
    assert not (backend / ".env").exists()
    code, out = run_search(tmp_path, callers)
    assert code == 1, out
    assert "igual a do ambiente real" in out and str(root / ".env") in out
    assert "Banco de destino" not in out


def test_search_parent_env_with_different_jwt_passes(tmp_path):
    root, _, callers = make_tree(tmp_path)
    (root / ".env").write_text(f"JWT_SECRET_KEY={OTHER}\n", encoding="utf-8")
    code, out = run_search(tmp_path, callers)
    assert code == 0, out
    assert f"JWT_SECRET_KEY comparado com: {root / '.env'}" in out
    assert "AVISO" not in out


def test_search_stops_at_backend_env_like_load_dotenv(tmp_path):
    """Com backend/.env presente, o load_dotenv() não chega ao .env de cima."""
    root, backend, callers = make_tree(tmp_path)
    (backend / ".env").write_text(f"JWT_SECRET_KEY={OTHER}\n", encoding="utf-8")
    (root / ".env").write_text(f"JWT_SECRET_KEY={JWT}\n", encoding="utf-8")
    code, out = run_search(tmp_path, callers)
    assert code == 0, out
    assert f"JWT_SECRET_KEY comparado com: {backend / '.env'}" in out
    assert str(root / ".env") not in out


def test_search_backend_env_equal_is_refused(tmp_path):
    _, backend, callers = make_tree(tmp_path)
    (backend / ".env").write_text(f"DB_NAME=jack_db\nJWT_SECRET_KEY={JWT}\n", encoding="utf-8")
    code, out = run_search(tmp_path, callers)
    assert code == 1, out
    assert "igual a do ambiente real" in out and str(backend / ".env") in out


def test_search_skips_env_directory_like_load_dotenv(tmp_path):
    """find_dotenv só aceita arquivo: uma PASTA backend/.env não interrompe a busca."""
    root, backend, callers = make_tree(tmp_path)
    (backend / ".env").mkdir()
    (root / ".env").write_text(f"JWT_SECRET_KEY={JWT}\n", encoding="utf-8")
    code, out = run_search(tmp_path, callers)
    assert code == 1, out
    assert str(root / ".env") in out


def test_search_compares_every_file_found_by_each_module(tmp_path):
    """app/core/.env é encontrado por security.py e dependencies.py, mas não
    por database.py (que chega a backend/.env): os dois são comparados."""
    _, backend, callers = make_tree(tmp_path)
    (backend / ".env").write_text(f"JWT_SECRET_KEY={OTHER}\n", encoding="utf-8")
    (backend / "app" / "core" / ".env").write_text(f"JWT_SECRET_KEY={JWT}\n", encoding="utf-8")
    code, out = run_search(tmp_path, callers)
    assert code == 1, out
    assert str(backend / ".env") in out and str(backend / "app" / "core" / ".env") in out


def test_search_interpolation_across_files_loaded_in_sequence(tmp_path):
    """Um load_dotenv() posterior vê as variáveis definidas pelo anterior:
    ${BASE} em app/core/.env resolve com o valor de backend/.env."""
    _, backend, callers = make_tree(tmp_path)
    (backend / ".env").write_text(f"BASE={JWT}\n", encoding="utf-8")
    (backend / "app" / "core" / ".env").write_text("JWT_SECRET_KEY=${BASE}\n", encoding="utf-8")
    code, out = run_search(tmp_path, callers)
    assert code == 1, out
    assert "igual a do ambiente real" in out


def test_search_interpolation_uses_terminal_first(tmp_path):
    root, _, callers = make_tree(tmp_path)
    (root / ".env").write_text(f"BASE={OTHER}\nJWT_SECRET_KEY=${{BASE}}\n", encoding="utf-8")
    code, out = run_search(tmp_path, callers, extra_env={"BASE": JWT})
    assert code == 1, out


def test_search_without_any_env_warns(tmp_path):
    _, _, callers = make_tree(tmp_path)
    found = ancestor_env_files(callers[0].parent)
    if found:
        pytest.skip("existe um .env numa pasta acima de tmp_path; o cenário não é reproduzível aqui")
    code, out = run_search(tmp_path, callers)
    assert code == 0, out
    assert "AVISO: nenhum .env encontrado pela mesma busca do load_dotenv() do backend" in out
    assert "NAO foi comparado" in out
    assert str(callers[0].parent) in out and str(callers[1].parent) in out
    assert "comparado com:" not in out


def test_search_refuses_missing_module(tmp_path):
    root, _, callers = make_tree(tmp_path)
    (root / ".env").write_text(f"JWT_SECRET_KEY={OTHER}\n", encoding="utf-8")
    missing = callers[0].parent / "nao_existe.py"
    code, out = run_search(tmp_path, [missing, *callers[1:]])
    assert code == 1, out
    assert "modulo do backend nao encontrado" in out and str(missing) in out


@pytest.mark.parametrize("layout", [
    ("backend",),
    ("raiz",),
    ("projeto", "raiz"),
    ("app/db", "backend", "raiz"),
    ("backend-dir", "raiz"),
])
def test_search_finds_the_same_file_as_real_load_dotenv(tmp_path, layout):
    """Referência: um módulo falso em app/db chama o load_dotenv() de verdade
    (python -I, processo separado) e diz qual .env foi carregado. O script
    precisa apontar o mesmo arquivo."""
    root, backend, callers = make_tree(tmp_path)
    places = {
        "raiz": root, "projeto": root / "projeto", "backend": backend,
        "app/db": backend / "app" / "db",
    }
    for name in layout:
        if name == "backend-dir":
            (backend / ".env").mkdir()
        else:
            (places[name] / ".env").write_text(f"MARK={name}\nJWT_SECRET_KEY={OTHER}\n", encoding="utf-8")
    database = callers[0]
    database.write_text(
        "import os\n"
        "os.environ.pop('MARK', None)\n"
        "from dotenv import load_dotenv\n"
        "load_dotenv()\n"
        "print('MARK:' + os.environ.get('MARK', ''))\n",
        encoding="utf-8",
    )
    ref = subprocess.run([sys.executable, "-I", str(database)], capture_output=True, text=True,
                         timeout=60, env=child_environment(), cwd=str(tmp_path))
    assert ref.returncode == 0, ref.stderr
    mark = ref.stdout.strip().split("MARK:")[-1]
    expected = places[mark] / ".env"

    code, out = run_search(tmp_path, [database])
    assert code == 0, out
    assert f"JWT_SECRET_KEY comparado com: {expected}" in out


def test_default_callers_match_modules_that_call_load_dotenv():
    """A lista padrão do script acompanha o código: todo módulo do backend
    que chama load_dotenv() está nela, e nenhum a mais."""
    import re

    backend = SCRIPT.parents[1]
    script = SCRIPT.read_text(encoding="ascii")
    listed = re.search(r"if \(-not \$DotenvCallers\) \{\s*\$DotenvCallers = \(@\(([^)]*)\)", script)
    assert listed, "lista padrão de -DotenvCallers não encontrada"
    defaults = {p.strip().strip("'").replace("\\", "/") for p in listed.group(1).split(",")}

    calling = set()
    for path in [*backend.joinpath("app").rglob("*.py"), *backend.glob("*.py")]:
        if re.search(r"^\s*load_dotenv\(", path.read_text(encoding="utf-8"), re.MULTILINE):
            calling.add(path.relative_to(backend).as_posix())
    assert calling, "nenhum módulo com load_dotenv() encontrado"
    assert defaults == calling


def test_real_env_file_parameter_skips_the_search(tmp_path):
    """-RealEnvFile informado: compara só esse arquivo, sem buscar."""
    root, _, callers = make_tree(tmp_path)
    (root / ".env").write_text(f"JWT_SECRET_KEY={JWT}\n", encoding="utf-8")
    real = tmp_path / "real.env"
    real.write_text(f"JWT_SECRET_KEY={OTHER}\n", encoding="utf-8")
    env_file = tmp_path / ".env.test"
    env_file.write_text(HEAD_NO_JWT + f"JWT_SECRET_KEY={JWT}\n", encoding="utf-8")
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
         "-EnvFile", str(env_file), "-RealEnvFile", str(real),
         "-DotenvCallers", ";".join(str(c) for c in callers),
         "-Port", str(free_port()), "-CheckOnly"],
        capture_output=True, text=True, timeout=120, env=child_environment(),
    )
    out = result.stdout + result.stderr
    assert result.returncode == 0, out
    assert f"JWT_SECRET_KEY comparado com: {real}" in out


# ------------------------------------------------- host do MySQL no launcher


@pytest.mark.parametrize("host", ["localhost:1", "127.0.0.1:1", "[::1]:1"])
def test_launcher_accepts_local_hosts(tmp_path, host):
    url = f"mysql+pymysql://jack_test_app:{SECRET}@{host}/jack_test"
    code, out = run_check(tmp_path, f"JACK_ENV=test\nDATABASE_URL={url}\nJWT_SECRET_KEY={JWT}\n")
    assert code == 0, out
    assert "Banco de destino: jack_test" in out


@pytest.mark.parametrize("host", ["db.example.com:1", "192.168.0.10:1", "LOCALHOST:1", "localhost.:1", "127.0.0.2:1", "[::ffff:127.0.0.1]:1"])
def test_launcher_refuses_non_local_hosts(tmp_path, host):
    url = f"mysql+pymysql://jack_test_app:{SECRET}@{host}/jack_test"
    code, out = run_check(tmp_path, f"JACK_ENV=test\nDATABASE_URL={url}\nJWT_SECRET_KEY={JWT}\n")
    assert code == 1, out
    assert "precisa ser o MySQL local" in out
    assert "Banco de destino" not in out

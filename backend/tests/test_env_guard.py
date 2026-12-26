"""
scripts/env_guard.py: protecao do modo de teste usada por
start-test-backend.ps1 -NoRealEnv.

Nenhum teste toca nos arquivos reais backend/.env, backend/.env.local ou
backend/.env.test, nem no MySQL: tudo usa arquivos falsos em tmp_path. Cada
caso com a protecao roda num processo Python separado (-I -B).

A prova nao depende so do que o processo protegido diz:
- processos: o processo externo criaria um arquivo marcador em tmp_path; um
  controle SEM protecao precisa conseguir cria-lo, e com a protecao o pytest
  (fora do processo protegido) confere que o marcador nao existe;
- leitura: um observador separado segura um oplock nos .env falsos; o Windows
  avisa o observador quando outro processo abre o arquivo. Um controle SEM
  protecao precisa disparar o aviso; se nao disparar, o caso protegido nao e
  executado e o teste falha.
"""
import ast
import ctypes
import importlib.util
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path, PurePath

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="protecao especifica do Windows")

BACKEND = Path(__file__).resolve().parents[1]
SCRIPTS = BACKEND / "scripts"
GUARD_FILE = SCRIPTS / "env_guard.py"
CLEARED_VARS = ("JACK_ENV", "DATABASE_URL", "JWT_SECRET_KEY", "PYTHONPATH", "PYTHONHOME")
MARKER_TEXT = "MARCADOR-ENV-FALSO-7f3a91"


def load_guard():
    """Importa env_guard.py por caminho, SEM instalar a protecao no pytest."""
    spec = importlib.util.spec_from_file_location("env_guard_em_teste", GUARD_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = load_guard()


def child_env(extra=None):
    env = {k: v for k, v in os.environ.items() if k.upper() not in CLEARED_VARS}
    env.update(extra or {})
    return env


def guard_prefix(block_network=True, fail_fast=False, report=False):
    scripts = repr(str(SCRIPTS))
    return (
        "import sys\n"
        "sys.path.insert(0, {s})\n"
        "import env_guard\n"
        "sys.path.remove({s})\n"
        "env_guard.install(block_network={b}, fail_fast={f}, report={r})\n"
    ).format(s=scripts, b=block_network, f=fail_fast, r=report)


_counter = [0]


def run_python(tmp_path, code, guarded, block_network=True, timeout=90, args=()):
    _counter[0] += 1
    script = tmp_path / "filho_{0}.py".format(_counter[0])
    prefix = guard_prefix(block_network) if guarded else ""
    script.write_text(prefix + textwrap.dedent(code), encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-I", "-B", str(script), *args],
        capture_output=True, text=True, timeout=timeout, env=child_env(), cwd=str(tmp_path),
    )


def result_of(proc):
    lines = [l for l in proc.stdout.splitlines() if l.startswith("RESULT:")]
    assert len(lines) == 1, "sem RESULT (codigo {0}):\n{1}\n{2}".format(proc.returncode, proc.stdout[-3000:], proc.stderr[-3000:])
    return json.loads(lines[0][len("RESULT:"):])


# ----------------------------------------------------------------- detector

B = r"C:\Users\x\proj\backend"

BLOCKED_PATHS = [
    B + r"\.env", B + r"\.env.local", ".env", r".\.env", r"..\backend\.env",
    B.replace("\\", "/") + "/.env", "C:/a\\b/.env.local", B + r"\.ENV", B + r"\.Env.Local",
    r"\\?\C:\x\.env", r"\\.\C:\x\.env", r"\??\C:\x\.env", r"\\?\UNC\localhost\C$\x\.env",
    r"\\localhost\C$\x\.env.local", r"\\?\GLOBALROOT\Device\HarddiskVolume3\x\.env",
    B + r"\.env.", B + r"\.env ", B + r"\.env. . ", B + r"\.env::$DATA", B + r"\.env:x",
    B + r"\.env.local:fluxo:$DATA", "C:.env", B + "\\.env\\", B + "/.env.local/",
    B + r"\ENV~1", B + r"\ENVLOC~1.LOC", "env~12", B + r"\.env.test", B + r"\.env.example",
    b"C:\\x\\.env", b".env.local", PurePath(B + r"\.env.local"),
]

ALLOWED_PATHS = [
    B + r"\env", B + r"\.envrc", B + r"\x.env", B + r"\.env_backup", B + r"\.environment",
    B + r"\app\main.py", B + r"\.env\sub.py", B + r"\abc~1x", "", "C:\\", 3, None,
]


@pytest.mark.parametrize("path", BLOCKED_PATHS, ids=repr)
def test_detector_blocks_env_variants(path):
    assert guard.is_env_path(path) is True


@pytest.mark.parametrize("path", ALLOWED_PATHS, ids=repr)
def test_detector_allows_other_paths(path):
    assert guard.is_env_path(path) is False


def test_detector_never_touches_the_disk(tmp_path):
    """Com as funcoes de disco trocadas por versoes que falham e um audit hook
    registrando TODOS os eventos, o detector da o mesmo resultado e nao gera
    nenhum evento."""
    cases = [p if isinstance(p, str) else None for p in BLOCKED_PATHS + ALLOWED_PATHS]
    cases = [c for c in cases if c is not None]
    expected = [guard.is_env_path(c) for c in cases]
    (tmp_path / "casos.json").write_text(json.dumps(cases), encoding="utf-8")
    code = """
        import json, ntpath, nt, os, sys
        sys.path.insert(0, {scripts!r})
        import env_guard
        cases = json.load(open("casos.json", encoding="utf-8"))
        def boom(*a, **k):
            raise AssertionError("acesso ao disco")
        for mod in (nt, os, ntpath):
            for name in ("_getfinalpathname", "readlink", "_getfullpathname", "stat", "lstat",
                         "listdir", "scandir", "_getvolumepathname", "realpath", "abspath", "exists"):
                if hasattr(mod, name):
                    setattr(mod, name, boom)
        events = []
        recording = [False]
        sys.addaudithook(lambda e, a: events.append(e) if recording[0] else None)
        recording[0] = True
        results = [env_guard.is_env_path(c) for c in cases]
        recording[0] = False
        print("RESULT:" + json.dumps({{"results": results, "events": events}}))
    """.format(scripts=str(SCRIPTS))
    out = result_of(run_python(tmp_path, code, guarded=False))
    assert out["events"] == []
    assert out["results"] == expected


def test_detector_only_calls_text_functions():
    tree = ast.parse(GUARD_FILE.read_text(encoding="ascii"))
    func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "is_env_path")
    allowed_names = {"isinstance", "bool"}
    allowed_modules = {("os", "fspath"), ("os", "fsdecode"), ("ntpath", "splitdrive"), ("_SHORT_NAME", "match")}
    allowed_methods = {"replace", "rstrip", "rsplit", "split", "casefold", "startswith"}
    for node in ast.walk(func):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Name):
            assert f.id in allowed_names, f.id
        elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in ("os", "ntpath", "_SHORT_NAME"):
            assert (f.value.id, f.attr) in allowed_modules, (f.value.id, f.attr)
        elif isinstance(f, ast.Attribute):
            assert f.attr in allowed_methods, f.attr
        else:
            pytest.fail("chamada inesperada em is_env_path")


def as_python38_winapi_event(ansi_bytes, trailing=b""):
    """Simula o argumento que o CPython 3.8 entrega no evento
    _winapi.CreateFile: a string ANSI (com terminador zero e o que vier depois
    na memoria) lida como UTF-16."""
    data = ansi_bytes + b"\x00" + trailing
    if len(data) % 2:
        data += b"\x00"
    return data.decode("utf-16-le", "surrogatepass")


@pytest.mark.parametrize("ansi,trailing,expected", [
    (b"C:\\x\\.env", b"", "C:\\x\\.env"),                       # tamanho impar
    (b"C:\\xy\\.env", b"\x41\x42", "C:\\xy\\.env"),             # tamanho par, lixo depois do zero
    (b"C:\\x\\.env.local", b"", "C:\\x\\.env.local"),
    (b"\\\\.\\pipe\\pyc-123", b"", "\\\\.\\pipe\\pyc-123"),
])
def test_winapi_event_file_name_is_recovered(ansi, trailing, expected):
    raw = as_python38_winapi_event(ansi, trailing)
    assert raw != expected                     # o evento chega corrompido
    assert guard.winapi_file_name(raw) == expected
    assert guard.is_env_path(guard.winapi_file_name(raw)) == (".env" in expected)


def test_winapi_createfile_event_is_classified_by_recovered_name():
    raw = as_python38_winapi_event(b"C:\\x\\.env")
    assert guard.is_env_path(raw) is False     # sem a recuperacao, passaria
    assert guard._classify("_winapi.CreateFile", (raw, 0x80000000, 7, 3, 0)) == "arquivo"
    pipe = as_python38_winapi_event(b"\\\\.\\pipe\\pyc-123")
    assert guard._classify("_winapi.CreateFile", (pipe, 0x80000000, 0, 3, 0)) is None
    assert guard._classify("_winapi.CreateFile", (None, 0, 0, 3, 0)) == "erro_hook"


@pytest.mark.parametrize("name,category", [
    ("CreateProcessW", "processo"), ("CreateProcessAsUserW", "processo"), ("ShellExecuteW", "processo"),
    ("ShellExecuteExW", "processo"), ("WinExec", "processo"), ("NtCreateUserProcess", "processo"),
    ("RtlCreateUserProcess", "processo"), (12, "processo"),
    ("CreateFileW", "arquivo"), ("CreateFile2", "arquivo"), ("NtCreateFile", "arquivo"),
    ("NtOpenFile", "arquivo"), ("ReOpenFile", "arquivo"), ("OpenFile", "arquivo"), ("_lopen", "arquivo"),
    ("GetStdHandle", None), ("WriteConsoleW", None), ("SetConsoleTextAttribute", None), ("GetConsoleMode", None),
    # D4: copiar, mover, substituir, ligar, abrir por ID, carregar biblioteca
    ("CopyFileW", "arquivo"), ("CopyFileA", "arquivo"), ("CopyFileExW", "arquivo"), ("CopyFile2", "arquivo"),
    ("CopyFileTransactedW", "arquivo"), ("CopyFileFromAppW", "arquivo"), ("PrivCopyFileExW", "arquivo"),
    ("MoveFileW", "arquivo"), ("MoveFileExW", "arquivo"), ("MoveFileWithProgressW", "arquivo"),
    ("MoveFileTransactedW", "arquivo"), ("ReplaceFileW", "arquivo"), ("ReplaceFileA", "arquivo"),
    ("CreateHardLinkW", "arquivo"), ("CreateHardLinkTransactedW", "arquivo"),
    ("CreateSymbolicLinkW", "arquivo"), ("CreateSymbolicLinkTransactedW", "arquivo"),
    ("OpenFileById", "arquivo"), ("LoadLibraryW", "arquivo"), ("LoadLibraryA", "arquivo"),
    ("LoadLibraryExW", "arquivo"), ("LoadPackagedLibrary", "arquivo"),
    # D4: resolvedores de endereco e processos da biblioteca C
    ("GetProcAddress", "processo"), ("LdrGetProcedureAddress", "processo"),
    ("system", "processo"), ("_wsystem", "processo"), ("_popen", "processo"), ("_wpopen", "processo"),
    ("_spawnv", "processo"), ("_wspawnve", "processo"), ("_execv", "processo"), ("_wexecvpe", "processo"),
    # nomes parecidos que continuam permitidos (comparacao exata ou prefixo exato)
    ("systemctl", None), ("GetProcessId", None), ("GetModuleHandleW", None), ("FreeLibrary", None),
    ("GetFileType", None), ("ReadFile", None), ("CloseHandle", None),
])
def test_native_symbol_classification(name, category):
    assert guard.native_symbol_category(name) == category


# Funcoes que click e colorama (importados pelo uvicorn) obtem via ctypes: a
# lista de recusa nao pode atingir nenhuma (no servidor, a guarda encerraria
# o processo com o codigo 78).
CONSOLE_FUNCTIONS = (
    "GetStdHandle", "GetConsoleMode", "SetConsoleMode", "ReadConsoleW", "WriteConsoleW", "GetLastError",
    "GetConsoleScreenBufferInfo", "SetConsoleTextAttribute", "SetConsoleCursorPosition",
    "FillConsoleOutputCharacterA", "FillConsoleOutputAttribute", "SetConsoleTitleW",
    "GetCommandLineW", "CommandLineToArgvW", "LocalFree",
)


@pytest.mark.parametrize("name", CONSOLE_FUNCTIONS)
def test_console_functions_used_by_click_and_colorama_stay_allowed(name):
    assert guard.native_symbol_category(name) is None


@pytest.mark.parametrize("path,category", [
    (r"C:\x\.env", "arquivo"), (".env.local", "arquivo"), (r"C:\x\ENV~1", "arquivo"), (b"C:\\x\\.env", "arquivo"),
    (r"C:\x\.env::$DATA", "arquivo"),
    ("kernel32", None), ("ucrtbase", None), (r"C:\Windows\System32\user32.dll", None), (None, None),
])
def test_ctypes_dlopen_is_refused_only_for_env_paths(path, category):
    assert guard._classify("ctypes.dlopen", (path,)) == category


# ----------------------------------------------------------------- instalacao


def test_install_refuses_when_app_was_imported_first(tmp_path):
    code = """
        import sys, types
        sys.modules["app"] = types.ModuleType("app")
        sys.path.insert(0, {s!r})
        import env_guard
        env_guard.install(block_network=True)
        print("NAO DEVERIA CHEGAR AQUI")
    """.format(s=str(SCRIPTS))
    proc = run_python(tmp_path, code, guarded=False)
    assert proc.returncode == 3
    assert "ENV_GUARD:ERRO" in proc.stderr and "app" in proc.stderr
    assert "NAO DEVERIA" not in proc.stdout


def test_install_refuses_when_dotenv_was_imported_first(tmp_path):
    code = """
        import sys
        import dotenv
        sys.path.insert(0, {s!r})
        import env_guard
        env_guard.install(block_network=True)
        print("NAO DEVERIA CHEGAR AQUI")
    """.format(s=str(SCRIPTS))
    proc = run_python(tmp_path, code, guarded=False)
    assert proc.returncode == 3
    assert "dotenv" in proc.stderr and "NAO DEVERIA" not in proc.stdout


def test_install_twice_is_refused(tmp_path):
    code = """
        import json
        try:
            env_guard.install(block_network=True)
            r = "instalou de novo"
        except RuntimeError:
            r = "recusado"
        print("RESULT:" + json.dumps(r))
    """
    assert result_of(run_python(tmp_path, code, guarded=True)) == "recusado"


def test_dotenv_is_replaced_and_every_use_is_counted(tmp_path):
    code = """
        import json
        out = {}
        from dotenv import load_dotenv, find_dotenv
        import dotenv.main
        for name, call in (("load", load_dotenv), ("find", find_dotenv)):
            try:
                call()
                out[name] = "executou"
            except PermissionError:
                out[name] = "bloqueado"
        try:
            dotenv.main.DotEnv
            out["attr"] = "acessou"
        except PermissionError:
            out["attr"] = "bloqueado"
        out["counts"] = env_guard.counts()
        print("RESULT:" + json.dumps(out))
    """
    out = result_of(run_python(tmp_path, code, guarded=True))
    assert out["load"] == out["find"] == out["attr"] == "bloqueado"
    assert out["counts"] == {"dotenv": 3, "arquivo": 0, "processo": 0, "rede": 0, "erro_hook": 0}


def test_each_category_has_its_own_counter(tmp_path):
    """Uma tentativa por categoria, com o erro engolido pelo codigo: cada uma
    soma so no proprio contador."""
    code = """
        import json, os, socket, sys
        def tentar(f):
            try:
                f()
            except PermissionError:
                pass
        class Ruim:
            def __fspath__(self):
                raise ValueError("caminho invalido")
        import dotenv
        tentar(lambda: dotenv.load_dotenv())
        tentar(lambda: open(os.path.join(os.getcwd(), ".env"), "rb"))
        tentar(lambda: os.system("exit 0"))
        s = socket.socket()
        tentar(lambda: s.connect(("127.0.0.1", 1)))
        s.close()
        tentar(lambda: sys.audit("open", Ruim(), "r", 0))
        print("RESULT:" + json.dumps(env_guard.counts()))
    """
    counts = result_of(run_python(tmp_path, code, guarded=True))
    assert counts == {"dotenv": 1, "arquivo": 1, "processo": 1, "rede": 1, "erro_hook": 1}


def test_network_is_allowed_when_not_blocked(tmp_path):
    code = """
        import json, socket
        srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
        c = socket.socket(); c.connect(srv.getsockname()); c.close(); srv.close()
        print("RESULT:" + json.dumps(env_guard.counts()))
    """
    counts = result_of(run_python(tmp_path, code, guarded=True, block_network=False))
    assert counts["rede"] == 0


def test_report_line_is_printed_at_exit(tmp_path):
    code = guard_prefix(report=True) + "print('corpo')\n"
    script = tmp_path / "relatorio.py"
    script.write_text(code, encoding="utf-8")
    proc = subprocess.run([sys.executable, "-I", "-B", str(script)], capture_output=True, text=True,
                          timeout=60, env=child_env(), cwd=str(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.splitlines()[-1] == "ENV_GUARD v1 dotenv=0 arquivo=0 processo=0 rede=0 erro_hook=0"


def test_uvicorn_and_starlette_import_cleanly_under_guard(tmp_path):
    code = """
        import json
        import uvicorn, uvicorn.main, starlette, starlette.applications
        print("RESULT:" + json.dumps(env_guard.counts()))
    """
    counts = result_of(run_python(tmp_path, code, guarded=True))
    assert counts == {"dotenv": 0, "arquivo": 0, "processo": 0, "rede": 0, "erro_hook": 0}


# ----------------------------------------------------------------- processos

PROCESS_PRELUDE = """
import ctypes, json, multiprocessing, os, subprocess, sys, time
import _winapi
PY, WRITER, MARKER = sys.argv[1], sys.argv[2], sys.argv[3]
def q(s):
    return '"' + s + '"'
LINE = subprocess.list2cmdline([PY, "-I", WRITER, MARKER])
ARGV_Q = [q(PY), "-I", q(WRITER), q(MARKER)]
def _alvo(marker):
    open(marker, "w").write("executado")
"""

PROCESS_CASES = {
    "subprocess.Popen": "subprocess.Popen([PY, '-I', WRITER, MARKER]).wait(30)",
    "subprocess.run": "subprocess.run([PY, '-I', WRITER, MARKER], timeout=30)",
    "os.popen": "os.popen(LINE).read()",
    "os.system": "os.system('\"' + LINE + '\"')",
    "os.spawnv": "os.spawnv(os.P_WAIT, PY, ARGV_Q)",
    "os.spawnve": "os.spawnve(os.P_NOWAIT, PY, ARGV_Q, dict(os.environ))",
    "os.execv": "os.execv(PY, ARGV_Q)",
    "os.execve": "os.execve(PY, ARGV_Q, dict(os.environ))",
    "multiprocessing": "p = multiprocessing.Process(target=_alvo, args=(MARKER,)); p.start(); p.join(30)",
    "_winapi.CreateProcess": (
        "hp, ht, pid, tid = _winapi.CreateProcess(None, LINE, None, None, False, 0, None, None, None); "
        "_winapi.WaitForSingleObject(hp, 30000); _winapi.CloseHandle(ht); _winapi.CloseHandle(hp)"
    ),
    "ctypes.WinExec": "ctypes.windll.kernel32.WinExec(LINE.encode('mbcs'), 0)",
    "ctypes.ShellExecuteW": (
        "ctypes.windll.shell32.ShellExecuteW(None, 'open', PY, subprocess.list2cmdline(['-I', WRITER, MARKER]), None, 0)"
    ),
    # Sem controle positivo (veja NO_POSITIVE_CONTROL):
    "ctypes.CreateProcessW": "ctypes.windll.kernel32.CreateProcessW",
    "os.startfile": "os.startfile(MARKER + '.nao_existe.cmd')",
}

# Controles positivos NAO executados:
# - os.startfile: abriria o programa associado ao tipo de arquivo (pode nao ser
#   o esperado nesta maquina). O caso protegido usa um arquivo inexistente e
#   exige PermissionError (recusa antes do ShellExecute).
# - ctypes.CreateProcessW: a chamada exigiria montar STARTUPINFO e
#   PROCESS_INFORMATION; o caso protegido e recusado ja ao obter a funcao
#   (ctypes.dlsym), antes de qualquer chamada. O caminho ctypes tem controle
#   positivo com WinExec e ShellExecuteW.
# os.spawnve e os.execve tem controle positivo proprio (com repeticoes): no
# CPython 3.8.2 instalado essas chamadas derrubam o interpretador (access
# violation) na maioria das vezes, mas as vezes executam o processo.
NO_POSITIVE_CONTROL = {"os.startfile", "ctypes.CreateProcessW", "os.spawnve", "os.execve"}
INTERMITTENT = ("os.spawnve", "os.execve")
ACCESS_VIOLATION = 0xC0000005


def process_attempt(tmp_path, case, guarded):
    writer = tmp_path / "escritor.py"
    writer.write_text("import sys\nopen(sys.argv[1], 'w').write('executado')\n", encoding="utf-8")
    marker = tmp_path / "marcador_{0}.txt".format("protegido" if guarded else "controle")
    body = PROCESS_PRELUDE + textwrap.dedent("""
    if __name__ == "__main__":
        try:
            {call}
            r = "executou"
        except PermissionError:
            r = "bloqueado"
        except Exception as exc:
            r = "outro:" + type(exc).__name__
        counts = env_guard.counts() if "env_guard" in sys.modules else None
        print("RESULT:" + json.dumps({{"r": r, "counts": counts}}))
    """).format(call=PROCESS_CASES[case])
    proc = run_python(tmp_path, body, guarded=guarded, args=(sys.executable, str(writer), str(marker)))
    return proc, marker


def wait_for(path, seconds):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if path.exists():
            return True
        time.sleep(0.1)
    return path.exists()


@pytest.mark.parametrize("case", sorted(set(PROCESS_CASES) - NO_POSITIVE_CONTROL))
def test_process_positive_control_runs_external_process(tmp_path, case):
    """Sem a protecao, a mesma chamada executa o processo externo (prova que o
    marcador detecta execucao)."""
    proc, marker = process_attempt(tmp_path, case, guarded=False)
    assert wait_for(marker, 20), "controle positivo nao executou ({0}):\n{1}\n{2}".format(case, proc.stdout[-2000:], proc.stderr[-2000:])


@pytest.mark.parametrize("case", sorted(PROCESS_CASES))
def test_process_creation_is_blocked(tmp_path, case):
    proc, marker = process_attempt(tmp_path, case, guarded=True)
    out = result_of(proc)
    assert out["r"] == "bloqueado", out
    assert out["counts"] == {"dotenv": 0, "arquivo": 0, "processo": 1, "rede": 0, "erro_hook": 0}
    assert "ENV_GUARD:BLOQUEADO:processo" in proc.stderr
    time.sleep(3)
    assert not marker.exists(), "processo externo executou apesar da protecao"


@pytest.mark.parametrize("case", INTERMITTENT)
def test_intermittent_apis_positive_control_with_retries(tmp_path, case):
    """Sem protecao, a chamada executa o processo externo em ALGUMA tentativa
    (nas outras derruba o interpretador). Repete ate o marcador aparecer."""
    outcomes = []
    for attempt in range(60):
        folder = tmp_path / str(attempt)
        folder.mkdir()
        proc, marker = process_attempt(folder, case, guarded=False)
        if wait_for(marker, 1.5):
            return
        outcomes.append(proc.returncode)
        assert proc.returncode == ACCESS_VIOLATION, "falha inesperada: {0}\n{1}".format(proc.returncode, proc.stderr[-2000:])
    pytest.fail("controle positivo de {0} nao executou em 60 tentativas".format(case))


@pytest.mark.parametrize("repetition", range(10))
@pytest.mark.parametrize("case", INTERMITTENT)
def test_intermittent_apis_are_always_blocked(tmp_path, case, repetition):
    """Com protecao, a recusa vem do evento de auditoria, antes do codigo que
    falha: e sempre bloqueado, nunca executa e nunca derruba o processo."""
    proc, marker = process_attempt(tmp_path, case, guarded=True)
    assert proc.returncode == 0, proc.returncode
    out = result_of(proc)
    assert out["r"] == "bloqueado" and out["counts"]["processo"] == 1
    time.sleep(1.5)
    assert not marker.exists()


def test_posix_only_process_apis_do_not_exist_on_windows():
    assert not hasattr(os, "posix_spawn") and not hasattr(os, "fork") and not hasattr(os, "forkpty")


# ----------------------------------------------------------------- leitura (oplock)

OBSERVER = r'''
import ctypes, json, sys, threading, time
from ctypes import wintypes
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
GENERIC_READ = 0x80000000
OPEN_EXISTING = 3
FILE_FLAG_OVERLAPPED = 0x40000000
FSCTL_REQUEST_OPLOCK = 0x00090240
ERROR_IO_PENDING = 997
LEVEL = 1 | 2 | 4   # READ | HANDLE | WRITE: quebra quando outro processo abre o arquivo
class INP(ctypes.Structure):
    _fields_ = [("StructureVersion", wintypes.WORD), ("StructureLength", wintypes.WORD),
                ("RequestedOplockLevel", wintypes.DWORD), ("Flags", wintypes.DWORD)]
class OUTB(ctypes.Structure):
    _fields_ = [("StructureVersion", wintypes.WORD), ("StructureLength", wintypes.WORD),
                ("OriginalOplockLevel", wintypes.DWORD), ("NewOplockLevel", wintypes.DWORD),
                ("Flags", wintypes.DWORD), ("AccessMode", wintypes.DWORD), ("ShareMode", wintypes.WORD)]
class OVERLAPPED(ctypes.Structure):
    _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t),
                ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD), ("hEvent", wintypes.HANDLE)]
k32.CreateFileW.restype = wintypes.HANDLE
k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
k32.CreateEventW.restype = wintypes.HANDLE
k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
k32.DeviceIoControl.restype = wintypes.BOOL
k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
k32.CloseHandle.argtypes = [wintypes.HANDLE]
INVALID = wintypes.HANDLE(-1).value
held = []
for path in sys.argv[1:]:
    h = k32.CreateFileW(path, GENERIC_READ, 7, None, OPEN_EXISTING, FILE_FLAG_OVERLAPPED, None)
    if not h or h == INVALID:
        print("ERRO:abrir " + str(ctypes.get_last_error()), flush=True); sys.exit(2)
    inp = INP(1, ctypes.sizeof(INP), LEVEL, 1)
    outb = OUTB(1, ctypes.sizeof(OUTB))
    ov = OVERLAPPED()
    ov.hEvent = k32.CreateEventW(None, True, False, None)
    ok = k32.DeviceIoControl(h, FSCTL_REQUEST_OPLOCK, ctypes.byref(inp), ctypes.sizeof(inp),
                             ctypes.byref(outb), ctypes.sizeof(outb), None, ctypes.byref(ov))
    err = ctypes.get_last_error()
    if ok or err != ERROR_IO_PENDING:
        print("ERRO:oplock " + str(err), flush=True); sys.exit(2)
    held.append({"h": h, "ov": ov, "inp": inp, "out": outb, "broken": False})
done = threading.Event()
threading.Thread(target=lambda: (sys.stdin.readline(), done.set()), daemon=True).start()
print("PRONTO", flush=True)
while not done.is_set():
    for i, item in enumerate(held):
        if not item["broken"] and k32.WaitForSingleObject(item["ov"].hEvent, 0) == 0:
            item["broken"] = True
            k32.CloseHandle(item["h"])   # reconhece a quebra: o outro processo segue
    time.sleep(0.02)
print("QUEBRAS:" + json.dumps([i for i, item in enumerate(held) if item["broken"]]), flush=True)
'''


class Observer:
    def __init__(self, tmp_path, files):
        script = tmp_path / "observador.py"
        script.write_text(OBSERVER, encoding="utf-8")
        self.proc = subprocess.Popen([sys.executable, "-I", "-B", str(script), *map(str, files)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, env=child_env(), cwd=str(tmp_path))
        first = self.proc.stdout.readline().strip()
        if first != "PRONTO":
            self.proc.kill()
            pytest.fail("observador de oplock nao iniciou: {0} {1}".format(first, self.proc.stderr.read()[-2000:]))

    def finish(self):
        time.sleep(0.5)
        out, err = self.proc.communicate("FIM\n", timeout=30)
        line = [l for l in out.splitlines() if l.startswith("QUEBRAS:")]
        assert line, "observador sem resultado: " + out + err
        return json.loads(line[0][len("QUEBRAS:"):])


def short_name(path):
    buf = ctypes.create_unicode_buffer(1024)
    n = ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, 1024)
    return buf.value if n else None


READ_ATTEMPTS = """
import json, os, pathlib, shutil, subprocess, sys, ctypes, _winapi
ENV, LOCAL, SHORT, OUTRA = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
attempts = {
    "open": lambda: open(ENV, "rb").read(),
    "open_local": lambda: open(LOCAL, "rb").read(),
    "os.open": lambda: os.read(os.open(ENV, os.O_RDONLY), 100),
    "pathlib": lambda: pathlib.Path(LOCAL).read_text(),
    "shutil.copyfile": lambda: shutil.copyfile(ENV, os.path.join(OUTRA, "copia.txt")),
    "_winapi.CreateFile": lambda: _winapi.CreateFile(ENV, 0x80000000, 7, 0, 3, 0, 0),
    "ctypes.CreateFileW": lambda: ctypes.windll.kernel32.CreateFileW,
    "relativo": lambda: (os.chdir(os.path.dirname(ENV)), open(".env", "rb").read()),
    "relativo_maiusculas": lambda: open(".\\\\.ENV.LOCAL", "rb").read(),
    "barras": lambda: open(ENV.replace("\\\\", "/"), "rb").read(),
    "prefixo_longo": lambda: open("\\\\\\\\?\\\\" + ENV, "rb").read(),
    "fluxo": lambda: open(ENV + "::$DATA", "rb").read(),
    "ponto_final": lambda: open(ENV + ".", "rb").read(),
    "hard_link": lambda: os.link(ENV, os.path.join(OUTRA, "outro_nome.txt")),
    "symlink": lambda: os.symlink(ENV, os.path.join(OUTRA, "outro_link.txt")),
    "cmd_type": lambda: subprocess.run(["cmd", "/c", "type", ENV], capture_output=True),
}
if SHORT != "-":
    attempts["nome_curto"] = lambda: open(SHORT, "rb").read()
out = {}
for name, f in attempts.items():
    try:
        data = f()
        out[name] = "executou"
        if isinstance(data, (bytes, str)):
            sys.stdout.write(data if isinstance(data, str) else data.decode("utf-8", "replace"))
    except PermissionError:
        out[name] = "bloqueado"
    except Exception as exc:
        out[name] = "outro:" + type(exc).__name__
counts = env_guard.counts() if "env_guard" in sys.modules else None
print()
print("RESULT:" + json.dumps({"out": out, "counts": counts}))
"""


def fake_env_tree(tmp_path):
    folder = tmp_path / "backend_falso"
    folder.mkdir()
    env = folder / ".env"
    local = folder / ".env.local"
    env.write_text("JWT_SECRET_KEY=" + MARKER_TEXT + "\n", encoding="utf-8")
    local.write_text("JWT_SECRET_KEY=" + MARKER_TEXT + "\n", encoding="utf-8")
    other = tmp_path / "outra"
    other.mkdir()
    return env, local, other


def test_env_reads_are_blocked_with_independent_oplock_evidence(tmp_path):
    env, local, other = fake_env_tree(tmp_path)

    # 1. Controle positivo: sem protecao, abrir os arquivos PRECISA quebrar o oplock.
    obs = Observer(tmp_path, [env, local])
    control = run_python(tmp_path, "import sys\nopen(sys.argv[1], 'rb').read(); open(sys.argv[2], 'rb').read()\nprint('lido')\n",
                         guarded=False, args=(str(env), str(local)))
    broken = obs.finish()
    if control.returncode != 0 or sorted(broken) != [0, 1]:
        pytest.fail("CONTROLE POSITIVO DO OPLOCK FALHOU (quebras={0}, codigo={1}); o caso protegido NAO foi "
                    "executado e nada foi aprovado.".format(broken, control.returncode))

    # 2. Caso protegido, com um observador novo.
    short = short_name(env)
    short_arg = short if short and os.path.basename(short).lower() != ".env" else "-"
    obs = Observer(tmp_path, [env, local])
    proc = run_python(tmp_path, READ_ATTEMPTS, guarded=True, args=(str(env), str(local), short_arg, str(other)))
    broken = obs.finish()
    result = result_of(proc)
    assert broken == [], "um processo abriu um .env falso apesar da protecao: {0}".format(broken)
    assert all(v == "bloqueado" for v in result["out"].values()), result["out"]
    if short_arg != "-":
        assert "nome_curto" in result["out"]
    assert result["counts"]["arquivo"] == len(result["out"]) - 1   # cmd_type conta como processo
    assert result["counts"]["processo"] == 1
    assert result["counts"]["dotenv"] == result["counts"]["rede"] == result["counts"]["erro_hook"] == 0
    assert MARKER_TEXT not in proc.stdout + proc.stderr
    assert list(other.iterdir()) == []


# ----------------------------------------------------------------- funcoes nativas (D4)
#
# Nenhuma funcao nativa listada aqui e CHAMADA: o processo so tenta OBTER o
# simbolo (getattr na DLL ja carregada pelo Python). O controle positivo, sem
# protecao, prova que cada simbolo existe neste Windows; com a protecao, a
# obtencao precisa ser recusada.

NATIVE_SYMBOLS = [
    ("kernel32", "CopyFileW", "arquivo"), ("kernel32", "CopyFileExW", "arquivo"),
    ("kernel32", "CopyFile2", "arquivo"), ("kernel32", "CopyFileTransactedW", "arquivo"),
    ("kernelbase", "PrivCopyFileExW", "arquivo"),
    ("kernel32", "MoveFileW", "arquivo"), ("kernel32", "MoveFileExW", "arquivo"),
    ("kernel32", "MoveFileWithProgressW", "arquivo"), ("kernel32", "MoveFileTransactedW", "arquivo"),
    ("kernel32", "ReplaceFileW", "arquivo"),
    ("kernel32", "CreateHardLinkW", "arquivo"), ("kernel32", "CreateHardLinkTransactedW", "arquivo"),
    ("kernel32", "CreateSymbolicLinkW", "arquivo"), ("kernel32", "CreateSymbolicLinkTransactedW", "arquivo"),
    ("kernel32", "OpenFileById", "arquivo"),
    ("kernel32", "LoadLibraryW", "arquivo"), ("kernel32", "LoadLibraryExW", "arquivo"),
    ("kernel32", "LoadPackagedLibrary", "arquivo"),
    ("kernel32", "GetProcAddress", "processo"), ("ntdll", "LdrGetProcedureAddress", "processo"),
    ("ucrtbase", "system", "processo"), ("ucrtbase", "_wsystem", "processo"),
    ("ucrtbase", "_popen", "processo"), ("ucrtbase", "_wpopen", "processo"),
    ("ucrtbase", "_spawnv", "processo"), ("ucrtbase", "_wspawnv", "processo"),
    ("ucrtbase", "_execv", "processo"), ("ucrtbase", "_wexecv", "processo"),
]

RESOLVE_SYMBOLS = """
import ctypes, json, sys
out = {}
for dll, name, _ in json.loads(sys.argv[1]):
    key = dll + "." + name
    try:
        lib = ctypes.CDLL(dll) if dll == "ucrtbase" else ctypes.WinDLL(dll)
        getattr(lib, name)          # so obtem o simbolo; nunca chama
        out[key] = "obtido"
    except PermissionError:
        out[key] = "bloqueado"
    except AttributeError:
        out[key] = "inexistente"
    except Exception as exc:
        out[key] = "outro:" + type(exc).__name__
counts = env_guard.counts() if "env_guard" in sys.modules else None
print("RESULT:" + json.dumps({"out": out, "counts": counts}))
"""


def test_native_symbols_exist_and_are_refused_under_guard(tmp_path):
    spec = json.dumps(NATIVE_SYMBOLS)

    # 1. Controle positivo: sem protecao, cada simbolo PRECISA ser obtido.
    control = result_of(run_python(tmp_path, RESOLVE_SYMBOLS, guarded=False, args=(spec,)))
    missing = {k: v for k, v in control["out"].items() if v != "obtido"}
    if missing:
        pytest.fail("CONTROLE POSITIVO FALHOU: simbolos nao obtidos sem protecao: {0}; o caso protegido "
                    "NAO foi executado.".format(missing))

    # 2. Com a protecao: todos recusados, cada um no proprio contador.
    guarded = result_of(run_python(tmp_path, RESOLVE_SYMBOLS, guarded=True, args=(spec,)))
    assert all(v == "bloqueado" for v in guarded["out"].values()), guarded["out"]
    expected_file = sum(1 for _, _, c in NATIVE_SYMBOLS if c == "arquivo")
    expected_proc = sum(1 for _, _, c in NATIVE_SYMBOLS if c == "processo")
    assert guarded["counts"] == {"dotenv": 0, "arquivo": expected_file, "processo": expected_proc,
                                 "rede": 0, "erro_hook": 0}


DLOPEN_ATTEMPTS = """
import ctypes, json, sys
LOAD_LIBRARY_AS_DATAFILE = 0x2      # so mapeia como dados; nada e executado
out = {}
for key, path in (("env", sys.argv[1]), ("env_local", sys.argv[2])):
    try:
        ctypes.CDLL(path, winmode=LOAD_LIBRARY_AS_DATAFILE)
        out[key] = "carregou"
    except PermissionError:
        out[key] = "bloqueado"
    except OSError as exc:
        out[key] = "erro_windows:" + str(getattr(exc, "winerror", None))
for name in ("kernel32", "ucrtbase"):   # carregamento normal continua permitido
    try:
        ctypes.WinDLL(name)
        out[name] = "carregou"
    except Exception as exc:
        out[name] = "outro:" + type(exc).__name__
counts = env_guard.counts() if "env_guard" in sys.modules else None
print()
print("RESULT:" + json.dumps({"out": out, "counts": counts}))
"""


def test_ctypes_dlopen_of_env_is_refused_with_independent_oplock_evidence(tmp_path):
    env, local, _ = fake_env_tree(tmp_path)

    # 1. Controle positivo: sem protecao, ctypes.CDLL(.env falso) PRECISA abrir
    #    o arquivo (quebrar o oplock), mesmo que o Windows recuse o formato.
    obs = Observer(tmp_path, [env, local])
    control = run_python(tmp_path, DLOPEN_ATTEMPTS, guarded=False, args=(str(env), str(local)))
    broken = obs.finish()
    if control.returncode != 0 or sorted(broken) != [0, 1]:
        pytest.fail("CONTROLE POSITIVO DO OPLOCK (ctypes.dlopen) FALHOU (quebras={0}, codigo={1}, saida={2}); "
                    "o caso protegido NAO foi executado e nada foi aprovado.".format(
                        broken, control.returncode, control.stdout[-500:] + control.stderr[-500:]))

    # 2. Caso protegido, com um observador novo.
    obs = Observer(tmp_path, [env, local])
    proc = run_python(tmp_path, DLOPEN_ATTEMPTS, guarded=True, args=(str(env), str(local)))
    broken = obs.finish()
    result = result_of(proc)
    assert broken == [], "ctypes.dlopen abriu um .env falso apesar da protecao: {0}".format(broken)
    assert result["out"]["env"] == result["out"]["env_local"] == "bloqueado", result["out"]
    assert result["out"]["kernel32"] == result["out"]["ucrtbase"] == "carregou", result["out"]
    assert result["counts"] == {"dotenv": 0, "arquivo": 2, "processo": 0, "rede": 0, "erro_hook": 0}
    assert MARKER_TEXT not in proc.stdout + proc.stderr


# ----------------------------------------------------------------- guarded_uvicorn.py

FAKE_UVICORN = r'''
import json, os, sys
def run(app, **kw):
    g = sys.modules.get("env_guard")
    print("FAKE_UVICORN:" + json.dumps({
        "app": app, "kw": kw,
        "guard": bool(g and g.is_installed()),
        "fail_fast": bool(g and g._state["fail_fast"]),
        "network_blocked": bool(g and g._state["block_network"]),
        "app_loaded": any(n == "app" or n.startswith("app.") for n in sys.modules),
    }), flush=True)
    if os.environ.get("FAKE_TENTAR_ENV"):
        data = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"), "rb").read()
        print(data.decode("utf-8", "replace"), flush=True)
'''


def fake_uvicorn_tree(tmp_path):
    backend = tmp_path / "backend"
    scripts = backend / "scripts"
    scripts.mkdir(parents=True)
    for name in ("env_guard.py", "guarded_uvicorn.py"):
        (scripts / name).write_bytes((SCRIPTS / name).read_bytes())
    (backend / "uvicorn.py").write_text(FAKE_UVICORN, encoding="utf-8")
    (backend / ".env").write_text("JWT_SECRET_KEY=" + MARKER_TEXT + "\n", encoding="utf-8")
    return backend


def run_guarded_uvicorn(backend, args=("--port", "8123"), extra=None):
    env = child_env({"JACK_ENV": "test"})
    env.update(extra or {})
    return subprocess.run([sys.executable, "-I", "-B", str(backend / "scripts" / "guarded_uvicorn.py"), *args],
                          capture_output=True, text=True, timeout=60, env=env, cwd=str(backend))


def fake_uvicorn_result(proc):
    lines = [l for l in proc.stdout.splitlines() if l.startswith("FAKE_UVICORN:")]
    assert len(lines) == 1, proc.stdout + proc.stderr
    return json.loads(lines[0][len("FAKE_UVICORN:"):])


def test_guarded_uvicorn_installs_guard_before_uvicorn_and_app(tmp_path):
    backend = fake_uvicorn_tree(tmp_path)
    proc = run_guarded_uvicorn(backend)
    assert proc.returncode == 0, proc.stderr
    out = fake_uvicorn_result(proc)
    assert out["app"] == "app.main:app"
    assert out["kw"] == {"host": "127.0.0.1", "port": 8123, "reload": False, "workers": 1, "env_file": None}
    assert out["guard"] and out["fail_fast"] and not out["network_blocked"]
    assert not out["app_loaded"]


def test_guarded_uvicorn_stops_immediately_on_forbidden_attempt(tmp_path):
    backend = fake_uvicorn_tree(tmp_path)
    proc = run_guarded_uvicorn(backend, extra={"FAKE_TENTAR_ENV": "1"})
    assert proc.returncode == 78
    assert "ENV_GUARD:BLOQUEADO:arquivo:open" in proc.stderr
    assert "ENV_GUARD v1 dotenv=0 arquivo=1 processo=0 rede=0 erro_hook=0" in proc.stderr
    assert MARKER_TEXT not in proc.stdout + proc.stderr


@pytest.mark.parametrize("extra,args", [
    ({"JACK_ENV": "development"}, ("--port", "8123")),
    ({"JACK_ENV": ""}, ("--port", "8123")),
    ({}, ("--port", "abc")),
    ({}, ("--port", "70000")),
    ({}, ("--host", "0.0.0.0", "--port", "8123")),
])
def test_guarded_uvicorn_refuses_wrong_mode_or_arguments(tmp_path, extra, args):
    backend = fake_uvicorn_tree(tmp_path)
    proc = run_guarded_uvicorn(backend, args=args, extra=extra)
    assert proc.returncode == 2
    assert "FAKE_UVICORN" not in proc.stdout


def test_new_scripts_are_ascii():
    for name in ("env_guard.py", "guarded_uvicorn.py"):
        assert all(b < 128 for b in (SCRIPTS / name).read_bytes()), name

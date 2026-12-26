"""Guarda do modo de teste (start-test-backend.ps1 -NoRealEnv).

Instalada ANTES de qualquer modulo do backend, num processo Python iniciado
com -I. A partir dai, ate o fim do processo (um audit hook nao pode ser
removido):

- dotenv: o pacote python-dotenv e substituido por um modulo que conta e
  recusa qualquer uso (no modo de teste o backend nunca o chama);
- arquivo: recusa abrir, copiar, renomear ou mover .env, .env.* ou nomes
  curtos 8.3; recusa criar qualquer link por os.link, os.symlink e
  _winapi.CreateJunction; recusa carregar via ctypes (ctypes.dlopen) um
  caminho .env*; recusa obter via ctypes as funcoes nativas listadas em
  _NATIVE_FILE_PREFIXES e _NATIVE_FILE_NAMES (abrir, copiar, mover,
  substituir, ligar, abrir por ID e carregar bibliotecas);
- processo: recusa os eventos de criacao de processo do Python e obter via
  ctypes as funcoes listadas em _NATIVE_PROCESS_PREFIXES e
  _NATIVE_PROCESS_NAMES (Windows e biblioteca C), alem de GetProcAddress e
  LdrGetProcedureAddress e de qualquer obtencao por ordinal (resolveriam
  qualquer funcao sem passar pelo nome);
- rede: recusa socket.connect/sendto (so quando block_network=True);
- erro_hook: qualquer erro dentro do proprio hook vira recusa.

O detector de caminhos e puramente textual: nao consulta o disco (sem
realpath, abspath, stat, readlink ou listagem), entao nunca abre o arquivo
que esta avaliando.

Limites: e um audit hook no proprio processo, nao um sandbox. Nao ve
leituras feitas por codigo nativo (extensoes C, DLLs), nem COM ou funcoes do
shell fora das listas, e pode ser desativado por codigo malicioso no mesmo
processo. Serve contra leituras acidentais do .env real.

So biblioteca padrao. Nenhum valor do ambiente e exibido.
"""
import atexit
import ntpath
import os
import re
import sys
import types

CATEGORIES = ("dotenv", "arquivo", "processo", "rede", "erro_hook")
REPORT_PREFIX = "ENV_GUARD v1"
FORBIDDEN_EXIT_CODE = 78
PRELOADED_EXIT_CODE = 3

_counts = dict.fromkeys(CATEGORIES, 0)
_state = {"installed": False, "block_network": False, "fail_fast": False}

# Nome curto 8.3 (ex.: ENV~1, ENVLOC~1.LOC). Sem consultar o disco nao da para
# saber a que arquivo ele pertence: bloqueado sempre.
_SHORT_NAME = re.compile(r"^[^~\\.]{1,6}~[0-9]{1,6}(\.[^.]{0,3})?$")

_PROCESS_EVENTS = frozenset((
    "subprocess.Popen", "_winapi.CreateProcess", "os.system", "os.spawn",
    "os.exec", "os.startfile", "os.posix_spawn", "os.fork", "os.forkpty",
))
_LINK_EVENTS = frozenset(("os.link", "os.symlink", "_winapi.CreateJunction"))
_TWO_PATH_EVENTS = frozenset((
    "os.rename", "shutil.copyfile", "shutil.copymode", "shutil.copystat",
    "shutil.copytree", "shutil.move",
))
_NETWORK_EVENTS = frozenset(("socket.connect", "socket.sendto"))

# Funcoes nativas recusadas quando obtidas via ctypes (evento ctypes.dlsym,
# pelo nome; vale para qualquer DLL). Lista de nomes recusados: nunca e
# completa (veja os limites na docstring).
_NATIVE_PROCESS_PREFIXES = (
    "CreateProcess", "ShellExecute", "WinExec", "NtCreateProcess",
    "NtCreateUserProcess", "ZwCreateProcess", "ZwCreateUserProcess",
    "RtlCreateUserProcess",
    # biblioteca C (msvcrt, ucrtbase): _spawnv, _wspawnve, _execv, _wexecvp...
    "_spawn", "_wspawn", "_exec", "_wexec",
)
_NATIVE_PROCESS_NAMES = frozenset((
    "system", "_wsystem", "_popen", "_wpopen",
    # Obtem o endereco de QUALQUER funcao sem o evento ctypes.dlsym do nome.
    "GetProcAddress", "LdrGetProcedureAddress",
))
_NATIVE_FILE_PREFIXES = (
    # abrir
    "CreateFile", "NtCreateFile", "NtOpenFile", "ZwCreateFile", "ZwOpenFile",
    "ReOpenFile",
    # copiar, mover, substituir: o .env iria para outro nome
    "CopyFile", "PrivCopyFile", "MoveFile", "ReplaceFile",
    # segundo nome ou link para o .env
    "CreateHardLink", "CreateSymbolicLink",
    # mapear o arquivo (ex.: LOAD_LIBRARY_AS_DATAFILE)
    "LoadLibrary", "LoadPackagedLibrary",
)
_NATIVE_FILE_NAMES = frozenset((
    "OpenFile", "_lopen", "_lcreat",
    "OpenFileById",   # abre pelo ID (os.stat().st_ino), sem nome
))


def is_env_path(path):
    """True se o caminho designa .env, .env.* ou um nome curto 8.3.

    So texto: olha o ultimo componente depois de trocar / por \\, tirar a
    unidade, o fluxo alternativo (:x, ::$DATA) e pontos/espacos finais (que o
    Windows ignora). Um descritor inteiro nao e caminho: a abertura dele ja
    passou pelo hook."""
    if path is None or isinstance(path, int):
        return False
    try:
        text = os.fspath(path)
    except TypeError:
        return False
    if isinstance(text, bytes):
        text = os.fsdecode(text)
    if not isinstance(text, str):
        return False
    text = text.replace("/", "\\").rstrip("\\")
    text = ntpath.splitdrive(text)[1]
    name = text.rsplit("\\", 1)[-1]
    name = name.split(":", 1)[0].rstrip(" .").casefold()
    if name == ".env" or name.startswith(".env."):
        return True
    return bool(_SHORT_NAME.match(name))


def winapi_file_name(raw):
    """Nome real do evento _winapi.CreateFile.

    No CPython 3.8 esse evento entrega o nome ANSI (char*) lido como texto
    largo: cada par de bytes vira um caractere (ex.: "C:" chega como
    u"\\u3a43"). Desfaz isso: volta aos bytes, corta no primeiro zero
    (terminador da string ANSI) e decodifica na pagina de codigo ANSI. So
    texto, sem consultar o disco. Devolve None se nao for possivel."""
    if not isinstance(raw, str):
        return None
    try:
        data = raw.encode("utf-16-le", "surrogatepass")
        return data.split(b"\x00", 1)[0].decode("mbcs", "replace")
    except Exception:
        return None


def native_symbol_category(name):
    """Categoria de uma funcao nativa obtida via ctypes, ou None se permitida.
    Obtencao por ordinal (numero) e sempre recusada."""
    if isinstance(name, int):
        return "processo"
    if not isinstance(name, str):
        return "erro_hook"
    if name.startswith(_NATIVE_PROCESS_PREFIXES) or name in _NATIVE_PROCESS_NAMES:
        return "processo"
    if name.startswith(_NATIVE_FILE_PREFIXES) or name in _NATIVE_FILE_NAMES:
        return "arquivo"
    return None


def counts():
    return dict(_counts)


def report_line():
    return REPORT_PREFIX + " " + " ".join("{0}={1}".format(c, _counts[c]) for c in CATEGORIES)


def _write_stderr(text):
    # os.write nao gera evento de auditoria (sem reentrada no hook)
    try:
        os.write(2, (text + "\n").encode("ascii", "replace"))
    except OSError:
        pass


def _forbid(category, event):
    _counts[category] += 1
    _write_stderr("ENV_GUARD:BLOQUEADO:{0}:{1}".format(category, event))
    if _state["fail_fast"]:
        _write_stderr(report_line())
        os._exit(FORBIDDEN_EXIT_CODE)
    raise PermissionError("bloqueado pela protecao do modo de teste ({0}: {1})".format(category, event))


def _classify(event, args):
    if event == "open":
        return "arquivo" if args and is_env_path(args[0]) else None
    if event == "_winapi.CreateFile":
        # Avalia o nome como chegou e o nome recuperado (veja winapi_file_name);
        # basta um deles designar .env para recusar.
        if not args:
            return "erro_hook"
        recovered = winapi_file_name(args[0])
        if recovered is None:
            return "erro_hook"
        return "arquivo" if is_env_path(args[0]) or is_env_path(recovered) else None
    if event in _PROCESS_EVENTS:
        return "processo"
    if event in _LINK_EVENTS:
        return "arquivo"
    if event in _TWO_PATH_EVENTS:
        return "arquivo" if any(is_env_path(a) for a in args[:2]) else None
    if event == "ctypes.dlsym":
        return native_symbol_category(args[1]) if len(args) > 1 else "erro_hook"
    if event == "ctypes.dlopen":
        # So o caminho .env* e recusado: click e colorama carregam kernel32
        # por aqui (ctypes.windll.kernel32).
        return "arquivo" if args and is_env_path(args[0]) else None
    if event in _NETWORK_EVENTS:
        return "rede" if _state["block_network"] else None
    return None


def _hook(event, args):
    try:
        category = _classify(event, args)
    except Exception:
        category = "erro_hook"
    if category is not None:
        _forbid(category, event)


def _refuse_dotenv(name):
    def refused(*args, **kwargs):
        _forbid("dotenv", "dotenv." + name)
    refused.__name__ = name
    return refused


def _dotenv_module(module_name):
    module = types.ModuleType(module_name, "python-dotenv bloqueado pela protecao do modo de teste")
    module.__path__ = []   # nenhum submodulo real pode ser importado
    for name in ("load_dotenv", "find_dotenv", "dotenv_values", "get_key", "set_key",
                 "unset_key", "get_cli_string"):
        setattr(module, name, _refuse_dotenv(name))

    def __getattr__(name):
        if name.startswith("__"):
            raise AttributeError(name)
        _forbid("dotenv", module_name + "." + name)
    module.__getattr__ = __getattr__
    return module


def _print_report():
    try:
        sys.stdout.write(report_line() + "\n")
        sys.stdout.flush()
    except Exception:
        _write_stderr(report_line())


def install(block_network, fail_fast=False, report=False):
    """Instala a guarda. Encerra o processo (codigo 3) se dotenv ou o backend
    (app, app.*) ja tiverem sido importados: a guarda precisa vir antes."""
    if _state["installed"]:
        raise RuntimeError("protecao do modo de teste ja instalada")
    preloaded = sorted(name for name in sys.modules
                       if name in ("app", "dotenv") or name.startswith(("app.", "dotenv.")))
    if preloaded:
        _write_stderr("ENV_GUARD:ERRO:modulos carregados antes da protecao: " + ", ".join(preloaded))
        os._exit(PRELOADED_EXIT_CODE)
    _state["block_network"] = bool(block_network)
    _state["fail_fast"] = bool(fail_fast)
    package = _dotenv_module("dotenv")
    sys.modules["dotenv"] = package
    for sub in ("main", "parser", "variables", "ipython", "cli", "version"):
        module = _dotenv_module("dotenv." + sub)
        sys.modules["dotenv." + sub] = module
        setattr(package, sub, module)
    if report:
        atexit.register(_print_report)
    sys.addaudithook(_hook)
    _state["installed"] = True


def is_installed():
    return _state["installed"]

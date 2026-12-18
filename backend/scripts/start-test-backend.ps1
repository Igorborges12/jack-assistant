<#
.SYNOPSIS
    Inicia o backend do Jack no AMBIENTE DE TESTE (banco jack_test).

.DESCRIPTION
    Unico jeito recomendado de subir o backend para testes manuais. Em ordem:
      1. recusa se o arquivo de ambiente (padrao: backend\.env.test) nao existir;
      2. le o arquivo e exige JACK_ENV=test e DATABASE_URL (valores nunca exibidos);
      3. define as variaveis SO neste processo e as restaura ao terminar;
      4. confere o banco de destino SEM CONECTAR (importa apenas app.db.database,
         que valida a URL antes de criar o engine; nao importa app.main);
      5. recusa se a porta ja estiver em uso (ex.: o backend do ambiente real);
      6. inicia o uvicorn em 127.0.0.1.

    Com -CheckOnly executa os passos 1 a 5 e para, sem iniciar nada.

.PARAMETER EnvFile
    Arquivo de ambiente. Padrao: .env.test na pasta backend.

.PARAMETER Port
    Porta do backend. Padrao: 8000 (a do VITE_API_BASE_URL do frontend).

.PARAMETER RealEnvFile
    Opcional. Um arquivo .env especifico do ambiente real, usado SO para
    comparar JWT_SECRET_KEY (o segredo de teste precisa ser diferente). Nada
    dele e exibido nem carregado. Se informado, substitui a busca descrita em
    -DotenvCallers.
    Padrao: vazio = o .env e encontrado exatamente como o load_dotenv() do
    backend encontra (veja -DotenvCallers).

.PARAMETER DotenvCallers
    Modulos do backend que chamam load_dotenv() sem caminho, separados por ';'.
    Para cada um, o .env e localizado pelo proprio find_dotenv() do
    python-dotenv a partir da pasta do modulo, subindo ate a raiz do disco
    (se backend\.env nao existir, vale um .env de uma pasta acima). Todos os
    arquivos encontrados sao comparados.
    Padrao: app\db\database.py;app\core\security.py;app\core\dependencies.py.

.PARAMETER CheckOnly
    So valida (arquivo, banco e porta); nao inicia o backend.

.EXAMPLE
    cd backend
    .\scripts\start-test-backend.ps1 -CheckOnly
    .\scripts\start-test-backend.ps1
#>
[CmdletBinding()]
param(
    [string]$EnvFile = '',
    [ValidateRange(1, 65535)]
    [int]$Port = 8000,
    [string]$RealEnvFile = '',
    [string]$DotenvCallers = '',
    [switch]$CheckOnly
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'

$BackendDir = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (-not $EnvFile) { $EnvFile = Join-Path $BackendDir '.env.test' }
# Modulos do backend que chamam load_dotenv() sem caminho (cada um busca o
# .env a partir da propria pasta). tests\test_start_test_backend_script.py
# confere que esta lista acompanha o codigo.
if (-not $DotenvCallers) {
    $DotenvCallers = (@('app\db\database.py', 'app\core\security.py', 'app\core\dependencies.py') |
        ForEach-Object { Join-Path $BackendDir $_ }) -join ';'
}
$Python = Join-Path $BackendDir 'venv\Scripts\python.exe'

function Stop-WithError([string]$Message) {
    Write-Host ''
    Write-Host ('RECUSADO: ' + $Message) -ForegroundColor Red
    Write-Host 'Nada foi iniciado e nenhuma conexao com banco foi aberta.' -ForegroundColor Red
    exit 1
}

# Unicas variaveis aceitas no arquivo de teste. Qualquer outra (PATH,
# PYTHONPATH, DB_*, ...) e recusada: alteraria o processo ou o Python.
$AllowedKeys = @(
    'JACK_ENV', 'DATABASE_URL',
    'JWT_SECRET_KEY', 'JWT_ALGORITHM', 'JWT_ACCESS_TOKEN_EXPIRE_MINUTES',
    'REGISTRATION_ENABLED', 'REGISTRATION_TOKEN'
)

# Le NOME=valor; ignora linhas vazias e linhas de comentario (comecando com #);
# tira aspas externas. Recusa: nome nao permitido, valor vazio (no Windows,
# variavel vazia e APAGADA e o .env real preencheria o valor) e comentario no
# fim da linha, aspa sem par e variavel repetida. Nunca exibe valores: as
# mensagens citam so linha e nome.
function Read-EnvFile([string]$Path) {
    $vars = [ordered]@{}
    $seenAt = @{}
    $n = 0
    $file = Split-Path $Path -Leaf
    foreach ($line in [System.IO.File]::ReadAllLines($Path)) {
        $n++
        $t = $line.Trim()
        if ($t -eq '' -or $t.StartsWith('#')) { continue }
        if ($t -notmatch '^([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$') {
            Stop-WithError ("linha {0} de {1} nao esta no formato NOME=valor." -f $n, $file)
        }
        $key = $Matches[1]
        $value = $Matches[2].Trim()

        if ($AllowedKeys -cnotcontains $key) {
            Stop-WithError ("linha {0} de {1}: a variavel {2} nao e permitida no arquivo de teste. Permitidas: {3}." -f $n, $file, $key, ($AllowedKeys -join ', '))
        }
        if ($seenAt.ContainsKey($key)) {
            Stop-WithError ("linha {0} de {1}: {2} ja foi definida na linha {3}. Deixe uma unica linha para cada variavel." -f $n, $file, $key, $seenAt[$key])
        }
        $seenAt[$key] = $n

        $quoted = $value.Length -ge 2 -and (($value[0] -eq '"' -and $value[-1] -eq '"') -or ($value[0] -eq "'" -and $value[-1] -eq "'"))
        if ($quoted) {
            # Entre aspas, '#' e literal
            $value = $value.Substring(1, $value.Length - 2)
        }
        elseif ($value -match '\s#') {
            Stop-WithError ("linha {0} de {1}: comentario no fim da linha ({2}) nao e suportado. Coloque o comentario numa linha separada, comecando com #." -f $n, $file, $key)
        }
        elseif ($value.StartsWith('"') -or $value.StartsWith("'") -or $value.EndsWith('"') -or $value.EndsWith("'")) {
            Stop-WithError ("linha {0} de {1}: {2} tem aspa sem par no inicio ou no fim do valor. Use aspas dos dois lados ou nenhuma." -f $n, $file, $key)
        }

        if (-not $value.Trim()) {
            Stop-WithError ("linha {0} de {1}: {2} esta vazia. Remova a linha ou informe um valor (variavel vazia seria apagada e o .env real preencheria o valor)." -f $n, $file, $key)
        }
        $vars[$key] = $value
    }
    $vars
}

Write-Host '=== Jack: backend de TESTE (jack_test) ===' -ForegroundColor Cyan

# 1. Arquivo de ambiente
if (-not (Test-Path -LiteralPath $EnvFile -PathType Leaf)) {
    Stop-WithError ("arquivo de ambiente nao encontrado: {0}. Crie-o conforme o README (secao 'Ambiente de teste')." -f $EnvFile)
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    Stop-WithError ("Python do venv nao encontrado: {0}" -f $Python)
}

# Variaveis do terminal que mudam de onde o Python carrega codigo. Afetariam a
# validacao do banco e o uvicorn (que nao podem usar -I: precisam do pacote app).
# So o nome e exibido, nunca o valor.
foreach ($name in @('PYTHONPATH', 'PYTHONHOME')) {
    if ([Environment]::GetEnvironmentVariable($name, 'Process')) {
        Stop-WithError ("a variavel {0} esta definida neste terminal e mudaria o codigo Python carregado pelo backend. Abra um terminal sem ela ou remova-a so nesta sessao: Remove-Item env:{0}" -f $name)
    }
}

# 2. Variaveis obrigatorias
$vars = Read-EnvFile $EnvFile
if (-not $vars.Contains('JACK_ENV') -or $vars['JACK_ENV'].Trim().ToLowerInvariant() -ne 'test') {
    Stop-WithError 'o arquivo de ambiente precisa conter JACK_ENV=test.'
}
if (-not $vars.Contains('DATABASE_URL') -or -not $vars['DATABASE_URL'].Trim()) {
    Stop-WithError 'o arquivo de ambiente precisa conter DATABASE_URL (apontando para jack_test).'
}
if (-not $vars.Contains('JWT_SECRET_KEY')) {
    Stop-WithError 'o arquivo de ambiente precisa conter JWT_SECRET_KEY, com um segredo proprio do teste (sem ele o backend usaria o segredo do ambiente real).'
}

$testJwt = $vars['JWT_SECRET_KEY']
$MinJwtLength = 32
if ($testJwt.Length -lt $MinJwtLength) {
    Stop-WithError ('JWT_SECRET_KEY do arquivo de teste precisa ter pelo menos {0} caracteres (tem {1}). Gere um segredo novo e aleatorio.' -f $MinJwtLength, $testJwt.Length)
}

# O segredo de teste nao pode ser o do ambiente real (.env) nem o que ja esta
# definido no terminal. O .env real e LOCALIZADO e LIDO pelo proprio
# python-dotenv, como no backend: find_dotenv() a partir da pasta de cada
# modulo que chama load_dotenv() (subindo ate a raiz do disco) e o mesmo
# leitor (aspas, escapes, comentarios, ${VAR}). O Python responde so
# "igual"/"diferente"/"ausente" e os caminhos dos arquivos, nunca valores. O
# segredo de teste vai por variavel de ambiente temporaria (nao aparece na
# linha de comando).
$jwtCheck = @'
import io, itertools, os, sys
from dotenv.main import DotEnv, find_dotenv
from dotenv.parser import parse_stream
# Tira as variaveis auxiliares do ambiente: ${VAR} deve ver so o terminal.
# Valor vazio no PowerShell APAGA a variavel: ausente = vazio.
fixed = os.environ.pop("JACK_CHECK_REAL_ENV", "")
callers = [c for c in os.environ.pop("JACK_CHECK_DOTENV_CALLERS", "").split(";") if c]
test = os.environ.pop("JACK_CHECK_TEST_JWT")

def show(path):
    # So ASCII no console do Windows PowerShell 5.1
    return os.path.abspath(path).encode("ascii", "backslashreplace").decode("ascii")

# find_dotenv() so usa a pasta do chamador quando o __main__ tem __file__
# (como no uvicorn e no run_daily_crawler.py); sem isso usaria a pasta atual.
__file__ = "<jack-check>"

def found_by(caller):
    # Executa find_dotenv() num codigo cujo arquivo e o proprio modulo do
    # backend: a busca parte da pasta dele, exatamente como no load_dotenv().
    namespace = {"find_dotenv": find_dotenv}
    exec(compile("result = find_dotenv()\n", caller, "exec"), namespace)
    return namespace["result"]

if fixed:
    files = [fixed] if os.path.isfile(fixed) else []
else:
    files = []
    for caller in callers:
        if not os.path.isfile(caller):
            print("ERRO:modulo do backend nao encontrado: " + show(caller))
            sys.exit(3)
        found = found_by(caller)
        if found and os.path.abspath(found) not in [os.path.abspath(f) for f in files]:
            files.append(found)
for f in files:
    print("FILE:" + show(f))
if not files:
    print("RESULT:ausente")
    sys.exit(0)

def read(path):
    raw = open(path, "rb").read()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig", errors="replace")

texts = [read(f) for f in files]
# Candidatos (basta um ser igual para recusar):
# - texto de cada definicao, em cada arquivo, inclusive repetidas;
# - valor final de cada arquivo como o BACKEND resolve: load_dotenv(override=False),
#   em que ${VAR} usa primeiro o valor do terminal e depois o do arquivo;
# - valor final com o arquivo prevalecendo (override=True): o backend real pode
#   ser iniciado de outro terminal, sem a variavel; mais restritivo, nunca menos;
# - com mais de um arquivo, cada ordem de carga: um load_dotenv() posterior ve
#   no ambiente as variaveis definidas pelo anterior.
values = []
for text in texts:
    values += [m.value for m in parse_stream(io.StringIO(text)) if m.key == "JWT_SECRET_KEY"]
    for override in (False, True):
        values.append(DotEnv(None, stream=io.StringIO(text), interpolate=True, override=override).dict().get("JWT_SECRET_KEY"))
if len(texts) > 1:
    terminal = dict(os.environ)
    for order in itertools.permutations(texts):
        os.environ.clear()
        os.environ.update(terminal)
        for text in order:
            DotEnv(None, stream=io.StringIO(text), interpolate=True, override=False).set_as_environment_variables()
        values.append(os.environ.get("JWT_SECRET_KEY"))
    os.environ.clear()
    os.environ.update(terminal)
print("RESULT:" + ("igual" if test in values else "diferente"))
'@
$savedPreference = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$env:JACK_CHECK_REAL_ENV = $RealEnvFile
$env:JACK_CHECK_DOTENV_CALLERS = $DotenvCallers
$env:JACK_CHECK_TEST_JWT = $testJwt
try {
    $jwtOut = $jwtCheck | & $Python -I -W ignore - 2>&1 | ForEach-Object { "$_" }
    $jwtCode = $LASTEXITCODE
}
finally {
    Remove-Item env:JACK_CHECK_REAL_ENV, env:JACK_CHECK_DOTENV_CALLERS, env:JACK_CHECK_TEST_JWT -ErrorAction SilentlyContinue
    $ErrorActionPreference = $savedPreference
}
$jwtResult = @($jwtOut | Where-Object { $_ -like 'RESULT:*' }) | Select-Object -Last 1
$jwtError = @($jwtOut | Where-Object { $_ -like 'ERRO:*' }) | Select-Object -Last 1
$jwtFiles = @($jwtOut | Where-Object { $_ -like 'FILE:*' } | ForEach-Object { $_.Substring(5) })
if ($jwtError) {
    Stop-WithError ('nao foi possivel comparar JWT_SECRET_KEY com o ambiente real: {0}' -f $jwtError.Substring(5))
}
if ($jwtCode -ne 0 -or -not $jwtResult) {
    Stop-WithError ('nao foi possivel comparar JWT_SECRET_KEY com o ambiente real (codigo {0}).' -f $jwtCode)
}
if ($jwtResult -eq 'RESULT:ausente') {
    if ($RealEnvFile) {
        $where = 'arquivo do ambiente real nao encontrado ({0})' -f $RealEnvFile
    }
    else {
        $where = 'nenhum .env encontrado pela mesma busca do load_dotenv() do backend (a partir de {0}, subindo ate a raiz do disco)' -f
            ((@($DotenvCallers.Split(';') | Where-Object { $_ } | ForEach-Object { Split-Path $_ -Parent }) | Select-Object -Unique) -join ', ')
    }
    Write-Host ('AVISO: {0}. JWT_SECRET_KEY NAO foi comparado com o ambiente real; confira manualmente que o segredo de teste e diferente.' -f $where) -ForegroundColor Yellow
}
if ($jwtResult -eq 'RESULT:igual') {
    Stop-WithError ('JWT_SECRET_KEY do arquivo de teste e igual a do ambiente real ({0}). Use um segredo diferente.' -f ($jwtFiles -join ', '))
}
if ($jwtFiles.Count -gt 0) {
    Write-Host ('JWT_SECRET_KEY comparado com: {0}' -f ($jwtFiles -join ', '))
}
if ([Environment]::GetEnvironmentVariable('JWT_SECRET_KEY', 'Process') -ceq $testJwt) {
    Stop-WithError 'JWT_SECRET_KEY do arquivo de teste e igual a ja definida neste terminal (provavelmente a do ambiente real). Use um segredo diferente.'
}

Write-Host ('Arquivo: {0}' -f $EnvFile)
Write-Host ('Variaveis carregadas (valores ocultos): {0}' -f (($vars.Keys | Sort-Object) -join ', '))

# 3. Define as variaveis so neste processo; guarda as anteriores para restaurar
$previous = @{}
foreach ($key in $vars.Keys) {
    $previous[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
    [Environment]::SetEnvironmentVariable($key, $vars[$key], 'Process')
}

$exitCode = 0
Push-Location $BackendDir
try {
    # 4. Confere o destino SEM conectar: importa so app.db.database (valida a
    # URL antes do create_engine; create_engine nao conecta). Nao importa app.main.
    $check = @'
import sys, unicodedata
def ascii_text(text):
    # Console do Windows PowerShell 5.1: sem acentos para nao corromper o texto
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
try:
    from app.db import database
except RuntimeError as exc:
    print("ERRO:" + ascii_text(str(exc)))
    sys.exit(2)
url = database.engine.url
if not database.is_test_env() or url.database != database.REQUIRED_TEST_DATABASE:
    print("ERRO:o modo de teste nao foi ativado.")
    sys.exit(2)
print("OK:{0}|{1}|{2}|{3}".format(url.database, url.host or "localhost", url.port or 3306, url.username or "-"))
'@
    # stderr do Python nao pode virar erro terminal do PowerShell 5.1
    $savedPreference = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        # Codigo via stdin ("python -"): o PowerShell 5.1 remove aspas duplas
        # de argumentos passados a programas externos (python -c quebraria).
        $out = $check | & $Python -W ignore - 2>&1 | ForEach-Object { "$_" }
        $code = $LASTEXITCODE
    }
    finally { $ErrorActionPreference = $savedPreference }
    $line = @($out | Where-Object { $_ -like 'OK:*' -or $_ -like 'ERRO:*' }) | Select-Object -Last 1
    if ($code -ne 0 -or -not $line -or -not $line.StartsWith('OK:')) {
        $msg = if ($line) { $line.Substring(5) } else { 'falha ao validar a configuracao do banco (codigo ' + $code + ').' }
        Stop-WithError $msg
    }
    $parts = $line.Substring(3).Split('|')
    Write-Host ('Banco de destino: {0} em {1}:{2} (usuario {3}) - verificado sem conectar' -f $parts[0], $parts[1], $parts[2], $parts[3]) -ForegroundColor Green

    # 5. Porta livre (evita conflito com o backend do ambiente real)
    $listening = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
    if ($listening.Count -gt 0) {
        $procIds = ($listening | Select-Object -ExpandProperty OwningProcess -Unique) -join ', '
        Stop-WithError ("a porta {0} ja esta em uso (processo {1}). Encerre o outro backend antes." -f $Port, $procIds)
    }
    Write-Host ('Porta {0}: livre' -f $Port) -ForegroundColor Green

    if ($CheckOnly) {
        Write-Host ''
        Write-Host 'CheckOnly: validacao concluida. O backend NAO foi iniciado.' -ForegroundColor Cyan
        return
    }

    # 6. Inicia o backend (Ctrl+C encerra; as variaveis sao restauradas no finally)
    Write-Host ''
    Write-Host ('Iniciando o backend de TESTE em http://127.0.0.1:{0} (Ctrl+C para encerrar)...' -f $Port) -ForegroundColor Yellow
    $ErrorActionPreference = 'Continue'   # logs do uvicorn vao para stderr
    & $Python -m uvicorn app.main:app --host 127.0.0.1 --port $Port
    $exitCode = $LASTEXITCODE
}
finally {
    Pop-Location
    foreach ($key in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process')
    }
}
exit $exitCode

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

    Com -NoRealEnv o script nao le o .env real e os processos Python que ele
    inicia rodam com uma guarda (veja o parametro e os limites dela).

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

.PARAMETER NoRealEnv
    Modo de teste sem o .env real: este script nao abre, nao le e nao
    compara backend\.env nem backend\.env.local, e os processos Python que
    ele inicia rodam com uma guarda que recusa abri-los pelas APIs Python
    monitoradas.
      - JWT_SECRET_KEY NAO e comparado com o .env real (aviso); continua
        comparado com o valor ja definido no terminal;
      - -EnvFile precisa ser exatamente backend\.env.test (relativo ou
        absoluto, / ou \, qualquer caixa). Recusa outra pasta ou outro nome,
        ~, * ? " < > |, prefixos \\?\ \\.\ \??\, rede, raiz sem letra de
        unidade, : fora da letra da unidade (fluxo alternativo, C:relativo)
        e componente terminado em ponto ou espaco;
      - o arquivo e aberto duas vezes, sempre sem seguir links e so com
        compartilhamento de leitura: uma para conferir (e fechar) e outra
        para conferir de novo e ler. Em cada abertura o proprio handle
        precisa ser de arquivo em disco, sem atributo de pasta ou ponto de
        reparse, com um unico nome (NumberOfLinks = 1) e com caminho final
        igual a backend\.env.test (recusa juncao ou link nas pastas acima e
        unidade substituta). O conteudo e lido pelo mesmo handle conferido
        na segunda abertura. Recusa tambem se outro programa estiver com o
        arquivo aberto para escrita ou exclusao;
      - a validacao do banco e o uvicorn rodam com scripts\env_guard.py
        instalado antes de qualquer modulo do backend. Pelas APIs do
        Python, recusa abrir, copiar, renomear ou mover .env, .env.* e
        nomes curtos 8.3; criar link com os.link, os.symlink ou
        _winapi.CreateJunction (com qualquer nome); criar processo
        (subprocess, os.system, os.spawn*, os.exec*, os.startfile,
        multiprocessing, _winapi.CreateProcess); e carregar um .env* com
        ctypes.CDLL. Via ctypes, recusa obter as funcoes nativas de abrir,
        copiar, mover, substituir, ligar, abrir por ID e carregar arquivos
        e de criar processo listadas em scripts\env_guard.py (inclusive
        system/_spawn*/_exec* da biblioteca C), GetProcAddress,
        LdrGetProcedureAddress e obtencao por ordinal. Na validacao, recusa
        tambem connect/sendto de rede. A validacao so passa com todos os
        contadores da protecao em zero;
      - limites: a guarda e um audit hook no proprio processo Python, nao um
        sandbox. Nao ve leituras feitas por codigo nativo, nao cobre COM
        nem funcoes do shell ou outras funcoes nativas fora da lista, nao
        cobre DNS nem bind e pode ser desativada por codigo malicioso no
        mesmo processo. Serve contra leituras acidentais do .env real;
      - nao aceita -RealEnvFile nem -DotenvCallers.
    Sem este parametro o comportamento e o de sempre.

.EXAMPLE
    cd backend
    .\scripts\start-test-backend.ps1 -CheckOnly
    .\scripts\start-test-backend.ps1
    .\scripts\start-test-backend.ps1 -NoRealEnv -CheckOnly
#>
[CmdletBinding()]
param(
    [string]$EnvFile = '',
    [ValidateRange(1, 65535)]
    [int]$Port = 8000,
    [string]$RealEnvFile = '',
    [string]$DotenvCallers = '',
    [switch]$CheckOnly,
    [switch]$NoRealEnv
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
# mensagens citam so linha e nome. Com -Lines, analisa o texto ja lido (o
# arquivo nao e aberto de novo); as regras sao as mesmas.
function Read-EnvFile([string]$Path, [string[]]$Lines = $null) {
    $vars = [ordered]@{}
    $seenAt = @{}
    $n = 0
    $file = Split-Path $Path -Leaf
    if ($null -eq $Lines) { $Lines = [System.IO.File]::ReadAllLines($Path) }
    foreach ($line in $Lines) {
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

# -NoRealEnv: -EnvFile precisa ser exatamente backend\.env.test. A analise e so
# de texto (nada e consultado no disco antes da comparacao): recusa formas que
# o Windows trataria como outro arquivo (fluxo alternativo, ponto/espaco
# final, prefixos \\?\ \\.\ \??\, rede) e o ~ (o .NET expandiria nomes curtos
# consultando o disco). Devolve o caminho completo normalizado.
function Resolve-NoRealEnvFile([string]$Text, [string]$Backend) {
    $reason = $null
    $colon = -1
    $t = $Text.Replace('/', '\')
    if (-not $Text.Trim()) { $reason = 'caminho vazio' }
    elseif ($t.StartsWith('\')) {
        $reason = 'prefixo \\?\, \\.\ ou \??\, caminho de rede ou raiz sem letra de unidade'
    }
    elseif ($Text.IndexOfAny([char[]]@('~', '*', '?', '"', '<', '>', '|', [char]0)) -ge 0) {
        $reason = 'caracteres nao permitidos (~ * ? " < > | ou nulo)'
    }
    else {
        $colon = $t.IndexOf(':')
        if ($colon -ge 0 -and ($colon -ne 1 -or -not [char]::IsLetter($t[0]) -or $t.Length -lt 3 -or $t[2] -ne '\' -or $t.IndexOf(':', 2) -ge 0)) {
            $reason = 'dois-pontos fora da letra da unidade (fluxo alternativo ou caminho relativo a unidade)'
        }
        foreach ($part in $t.Split('\')) {
            if ($part -and $part -ne '.' -and $part -ne '..' -and ($part.EndsWith('.') -or $part.EndsWith(' '))) {
                $reason = 'componente do caminho terminado em ponto ou espaco'
            }
        }
    }
    if (-not $reason) {
        if ($colon -eq 1) { $combined = $t }
        else {
            $base = (Get-Location -PSProvider FileSystem).ProviderPath
            if ($base.Contains('~')) { $reason = 'a pasta atual usa nome curto (~); use um caminho absoluto' }
            $combined = [System.IO.Path]::Combine($base, $t)
        }
    }
    if (-not $reason -and $Backend.Contains('~')) {
        $reason = 'a pasta do backend esta escrita com nome curto (~); execute o script pelo caminho completo'
    }
    if ($reason) {
        Stop-WithError ('-NoRealEnv: -EnvFile recusado: {0}. Use o arquivo backend\.env.test.' -f $reason)
    }
    $full = [System.IO.Path]::GetFullPath($combined)
    $expected = [System.IO.Path]::GetFullPath([System.IO.Path]::Combine($Backend, '.env.test'))
    if (-not [string]::Equals($full, $expected, [System.StringComparison]::OrdinalIgnoreCase)) {
        Stop-WithError ('-NoRealEnv: -EnvFile precisa ser exatamente {0} (recebido: {1}).' -f $expected, $full)
    }
    $expected
}

# -NoRealEnv: funcoes do kernel32 declaradas em tempo de execucao com
# System.Reflection.Emit. Nao usa Add-Type (que executaria o csc.exe) nem
# nenhum outro processo. So e montado no modo -NoRealEnv.
$NoRealEnvNative = $null
function Add-NoRealEnvPInvoke($TypeBuilder, [string]$Name, [Type]$Return, [Type[]]$Params) {
    $dllImport = [System.Runtime.InteropServices.DllImportAttribute]
    $method = $TypeBuilder.DefineMethod($Name, 'Public, Static, PinvokeImpl, HideBySig', $Return, $Params)
    $fields = [System.Reflection.FieldInfo[]]@($dllImport.GetField('SetLastError'), $dllImport.GetField('CharSet'), $dllImport.GetField('ExactSpelling'))
    $values = [object[]]@($true, [System.Runtime.InteropServices.CharSet]::Unicode, $true)
    $attr = New-Object System.Reflection.Emit.CustomAttributeBuilder($dllImport.GetConstructor([Type[]]@([string])), [object[]]@('kernel32.dll'), $fields, $values)
    $method.SetCustomAttribute($attr)
}
function Get-NoRealEnvNative {
    if ($script:NoRealEnvNative) { return $script:NoRealEnvNative }
    $asmName = New-Object System.Reflection.AssemblyName('JackNoRealEnvNative')
    $asm = [AppDomain]::CurrentDomain.DefineDynamicAssembly($asmName, [System.Reflection.Emit.AssemblyBuilderAccess]::Run)
    $tb = $asm.DefineDynamicModule('JackNoRealEnvNative').DefineType('JackNoRealEnvNative.Kernel32', 'Public, Sealed, Abstract, Class')
    $h = [Microsoft.Win32.SafeHandles.SafeFileHandle]
    Add-NoRealEnvPInvoke $tb 'CreateFileW' $h @([string], [uint32], [uint32], [IntPtr], [uint32], [uint32], [IntPtr])
    Add-NoRealEnvPInvoke $tb 'GetFileType' ([uint32]) @($h)
    Add-NoRealEnvPInvoke $tb 'GetFileInformationByHandle' ([bool]) @($h, [byte[]])
    Add-NoRealEnvPInvoke $tb 'GetFinalPathNameByHandleW' ([uint32]) @($h, [byte[]], [uint32], [uint32])
    $script:NoRealEnvNative = $tb.CreateType()
    $script:NoRealEnvNative
}

# -NoRealEnv: abre o .env.test UMA vez pelo nome e decide tudo pelo handle
# aberto (sem janela entre conferir e abrir):
#   - CreateFileW com FILE_FLAG_OPEN_REPARSE_POINT (nao segue link simbolico
#     nem juncao; sem FILE_FLAG_BACKUP_SEMANTICS uma pasta nao abre) e
#     compartilhamento so de leitura (ninguem escreve, renomeia ou apaga o
#     arquivo enquanto ele esta aberto);
#   - GetFileType: precisa ser arquivo em disco;
#   - GetFileInformationByHandle: recusa pasta ou ponto de reparse e
#     NumberOfLinks diferente de 1 (hard link);
#   - GetFinalPathNameByHandleW: o caminho real precisa ser o esperado (recusa
#     juncao/link nas pastas acima, unidade substituta e nome curto).
# Devolve o SafeFileHandle aberto; quem chama fecha.
function Open-NoRealEnvFile([string]$Path) {
    $k32 = Get-NoRealEnvNative
    $genericRead = [uint32]2147483648        # GENERIC_READ (0x80000000)
    $shareRead = [uint32]1                   # FILE_SHARE_READ
    $openExisting = [uint32]3                # OPEN_EXISTING
    $flags = [uint32](2097152 + 134217728)   # FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_SEQUENTIAL_SCAN
    $handle = $k32::CreateFileW($Path, $genericRead, $shareRead, [IntPtr]::Zero, $openExisting, $flags, [IntPtr]::Zero)
    $err = [System.Runtime.InteropServices.Marshal]::GetLastWin32Error()
    if ($handle.IsInvalid) {
        $handle.Dispose()
        if ($err -eq 2 -or $err -eq 3) {
            Stop-WithError ("arquivo de ambiente nao encontrado: {0}. Crie-o conforme o README (secao 'Ambiente de teste')." -f $Path)
        }
        if ($err -eq 32) {
            Stop-WithError ('-NoRealEnv: {0} esta aberto por outro programa para escrita ou exclusao (erro 32); feche-o e tente de novo.' -f $Path)
        }
        if ($err -eq 5) {
            Stop-WithError ('-NoRealEnv: {0} nao pode ser aberto como arquivo comum (erro 5, acesso negado: pasta, juncao ou arquivo protegido).' -f $Path)
        }
        Stop-WithError ('-NoRealEnv: nao foi possivel abrir {0} (erro {1}).' -f $Path, $err)
    }
    # Daqui em diante o handle e valido: qualquer recusa ou excecao o fecha no
    # finally. So quando todas as verificacoes passam a posse vai para quem
    # chamou ($owned), e o finally nao o fecha.
    $reason = $null
    $owned = $false
    try {
        $info = New-Object byte[] 52             # BY_HANDLE_FILE_INFORMATION
        $pathBuf = New-Object byte[] 4096        # 2048 caracteres UTF-16
        if ($k32::GetFileType($handle) -ne 1) {  # FILE_TYPE_DISK
            $reason = '{0} nao e um arquivo em disco.' -f $Path
        }
        elseif (-not $k32::GetFileInformationByHandle($handle, $info)) {
            $reason = 'nao foi possivel conferir {0} pelo arquivo aberto (erro {1}).' -f $Path, [System.Runtime.InteropServices.Marshal]::GetLastWin32Error()
        }
        else {
            $attributes = [BitConverter]::ToUInt32($info, 0)    # dwFileAttributes
            $links = [BitConverter]::ToUInt32($info, 40)        # nNumberOfLinks
            if ($attributes -band (16 + 1024)) {                # DIRECTORY | REPARSE_POINT
                $reason = '{0} e um link, ponto de reparse ou pasta (conferido pelo arquivo aberto).' -f $Path
            }
            elseif ($links -ne 1) {
                $reason = '{0} tem {1} nomes (hard link); o arquivo de teste precisa ter um unico nome.' -f $Path, $links
            }
            else {
                $chars = $k32::GetFinalPathNameByHandleW($handle, $pathBuf, [uint32]($pathBuf.Length / 2), [uint32]0)
                if ($chars -eq 0 -or $chars -ge ($pathBuf.Length / 2)) {
                    $reason = 'nao foi possivel obter o caminho real de {0} pelo arquivo aberto.' -f $Path
                }
                else {
                    $final = [System.Text.Encoding]::Unicode.GetString($pathBuf, 0, [int]$chars * 2)
                    if ($final.StartsWith('\\?\') -and -not $final.StartsWith('\\?\UNC\')) { $final = $final.Substring(4) }
                    if (-not [string]::Equals($final, $Path, [System.StringComparison]::OrdinalIgnoreCase)) {
                        $reason = '{0} nao e o arquivo esperado: o caminho real e {1} (pasta acessada por juncao, link ou unidade substituta).' -f $Path, $final
                    }
                }
            }
        }
        if (-not $reason) { $owned = $true }
    }
    finally {
        if (-not $owned) { $handle.Dispose() }
    }
    if ($reason) { Stop-WithError ('-NoRealEnv: ' + $reason) }
    $handle
}

# -NoRealEnv: so confere (abre, confere pelo handle e fecha).
function Test-NoRealEnvFile([string]$Path) {
    $handle = Open-NoRealEnvFile $Path
    $handle.Dispose()
}

# -NoRealEnv: le o .env.test autorizado UMA vez, pelo MESMO handle em que foi
# conferido (UTF-8, BOM detectado). Devolve as linhas.
# Cada recurso fecha o de baixo uma unica vez: o StreamReader fecha o
# FileStream, e o FileStream fecha o handle. O finally descarta so o recurso
# mais externo que chegou a ser criado.
function Read-NoRealEnvFile([string]$Path) {
    $handle = Open-NoRealEnvFile $Path
    $stream = $null
    $reader = $null
    try {
        $stream = New-Object System.IO.FileStream($handle, [System.IO.FileAccess]::Read)
        $reader = New-Object System.IO.StreamReader($stream, (New-Object System.Text.UTF8Encoding($false)), $true)
        $text = $reader.ReadToEnd()
    }
    finally {
        if ($null -ne $reader) { $reader.Dispose() }      # fecha o stream e o handle
        elseif ($null -ne $stream) { $stream.Dispose() }  # fecha o handle
        else { $handle.Dispose() }                        # o FileStream nao chegou a existir
    }
    , [regex]::Split($text, "\r\n|\n|\r")
}

# -NoRealEnv: confere a linha de contadores que scripts\env_guard.py imprime ao
# fim da validacao. Exige exatamente uma linha, no formato exato, com todos os
# contadores em zero. Devolve $null se tudo certo, senao o motivo.
function Test-GuardReport([object[]]$Output) {
    $names = @('dotenv', 'arquivo', 'processo', 'rede', 'erro_hook')
    $lines = @($Output | Where-Object { $_ -like 'ENV_GUARD v*' })
    if ($lines.Count -ne 1) {
        return ('a protecao do modo de teste nao confirmou a validacao ({0} linhas de contadores; esperada 1).' -f $lines.Count)
    }
    $m = [regex]::Match($lines[0], '^ENV_GUARD v1 dotenv=(\d+) arquivo=(\d+) processo=(\d+) rede=(\d+) erro_hook=(\d+)$')
    if (-not $m.Success) {
        return 'a protecao do modo de teste devolveu uma linha de contadores invalida.'
    }
    $failed = @()
    for ($i = 0; $i -lt $names.Count; $i++) {
        if ($m.Groups[$i + 1].Value -ne '0') { $failed += ('{0}={1}' -f $names[$i], $m.Groups[$i + 1].Value) }
    }
    if ($failed.Count -gt 0) {
        return ('a protecao do modo de teste bloqueou tentativas proibidas durante a validacao: {0}.' -f ($failed -join ', '))
    }
    $null
}

Write-Host '=== Jack: backend de TESTE (jack_test) ===' -ForegroundColor Cyan

if ($NoRealEnv) {
    if ($PSBoundParameters.ContainsKey('RealEnvFile') -or $PSBoundParameters.ContainsKey('DotenvCallers')) {
        Stop-WithError '-NoRealEnv nao aceita -RealEnvFile nem -DotenvCallers (com -NoRealEnv o .env real nunca e lido).'
    }
    $EnvFile = Resolve-NoRealEnvFile $EnvFile $BackendDir
    Test-NoRealEnvFile $EnvFile
}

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
if ($NoRealEnv) { $vars = Read-EnvFile $EnvFile -Lines (Read-NoRealEnvFile $EnvFile) }
else { $vars = Read-EnvFile $EnvFile }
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
if ($NoRealEnv) {
    Write-Host 'AVISO: -NoRealEnv: JWT_SECRET_KEY NAO foi comparado com o .env real (que nao e lido neste modo); confira que o segredo de teste e proprio e aleatorio.' -ForegroundColor Yellow
}
else {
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
    # -NoRealEnv: primeiras linhas executadas na validacao. Instalam
    # scripts\env_guard.py (recusa .env*, processos e conexoes; imprime os
    # contadores ao terminar) ANTES de o backend entrar no sys.path.
    $GuardPrefix = @'
import os, sys
_scripts = os.environ.pop("JACK_GUARD_SCRIPTS")
_backend = os.environ.pop("JACK_GUARD_BACKEND")
sys.path.insert(0, _scripts)
import env_guard
sys.path.remove(_scripts)
env_guard.install(block_network=True, report=True)
sys.path.insert(0, _backend)

'@
    # stderr do Python nao pode virar erro terminal do PowerShell 5.1
    $savedPreference = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        # Codigo via stdin ("python -"): o PowerShell 5.1 remove aspas duplas
        # de argumentos passados a programas externos (python -c quebraria).
        if ($NoRealEnv) {
            # -I: sem PYTHONPATH, PYTHONSTARTUP, site do usuario nem pasta
            # atual; as primeiras linhas executadas instalam a protecao (que
            # encerra o processo se app ou dotenv ja estiverem carregados).
            $env:JACK_GUARD_SCRIPTS = $PSScriptRoot
            $env:JACK_GUARD_BACKEND = $BackendDir
            try {
                $out = ($GuardPrefix + $check) | & $Python -I -B -W ignore - 2>&1 | ForEach-Object { "$_" }
                $code = $LASTEXITCODE
            }
            finally { Remove-Item env:JACK_GUARD_SCRIPTS, env:JACK_GUARD_BACKEND -ErrorAction SilentlyContinue }
        }
        else {
            $out = $check | & $Python -W ignore - 2>&1 | ForEach-Object { "$_" }
            $code = $LASTEXITCODE
        }
    }
    finally { $ErrorActionPreference = $savedPreference }
    if ($NoRealEnv) {
        $guardProblem = Test-GuardReport $out
        if ($guardProblem) { Stop-WithError $guardProblem }
    }
    $line = @($out | Where-Object { $_ -like 'OK:*' -or $_ -like 'ERRO:*' }) | Select-Object -Last 1
    if ($code -ne 0 -or -not $line -or -not $line.StartsWith('OK:')) {
        $msg = if ($line) { $line.Substring(5) } else { 'falha ao validar a configuracao do banco (codigo ' + $code + ').' }
        Stop-WithError $msg
    }
    $parts = $line.Substring(3).Split('|')
    Write-Host ('Banco de destino: {0} em {1}:{2} (usuario {3}) - verificado sem conectar' -f $parts[0], $parts[1], $parts[2], $parts[3]) -ForegroundColor Green
    if ($NoRealEnv) {
        Write-Host 'Protecao do modo de teste: 0 chamadas ao dotenv, 0 aberturas de .env, 0 processos, 0 conexoes, 0 erros (validacao)' -ForegroundColor Green
    }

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
    if ($NoRealEnv) {
        # Protecao instalada antes de importar uvicorn e o backend; host,
        # reload, workers e env_file fixos dentro do script.
        & $Python -I -B (Join-Path $PSScriptRoot 'guarded_uvicorn.py') --port $Port
        $exitCode = $LASTEXITCODE
        if ($exitCode -eq 78) {
            Write-Host 'RECUSADO: a protecao do modo de teste bloqueou uma tentativa proibida e encerrou o backend.' -ForegroundColor Red
        }
    }
    else {
        & $Python -m uvicorn app.main:app --host 127.0.0.1 --port $Port
        $exitCode = $LASTEXITCODE
    }
}
finally {
    Pop-Location
    foreach ($key in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process')
    }
}
exit $exitCode

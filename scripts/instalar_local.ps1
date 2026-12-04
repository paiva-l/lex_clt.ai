<#
.SYNOPSIS
  Instala o LexIA para teste local numa máquina nova, a partir do clone do GitHub e do dump do banco (2026-12-04).

.DESCRIPTION
  Passos (cada um é pulado se já estiver feito, então o script pode ser rodado de novo):
    1. confere Docker, Ollama e Python 3.14;
    2. cria .env.pgvector.local (senha aleatória) e .env.servico.local (chave do DataJud), fora do Git;
    3. sobe o PostgreSQL com pgvector (compose.pgvector.yaml);
    4. restaura o dump do banco (legislação, jurisprudência, precedentes e visões lexicais) e confere as contagens;
    5. cria o .venv e instala as dependências do serviço (as mesmas versões da imagem Docker);
    6. baixa os modelos de busca (bge-m3 e reranker, nas revisões medidas) e a codificação do tiktoken;
    7. baixa os modelos do Ollama;
    8. com -Iniciar, sobe o serviço e abre http://127.0.0.1:8000.

  O dump (lex_clt.dump, cerca de 4 GB de banco) não vai para o Git: tem trechos de decisões. Copie-o à parte
  (HD externo, drive) e informe o caminho em -Dump. Ver docs/instalacao_local.md.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\instalar_local.ps1 -Dump D:\lexia_backup\lex_clt.dump -Iniciar
.EXAMPLE
  # modelo menor, para máquinas com menos memória de GPU (as respostas não são as da versão congelada)
  powershell -ExecutionPolicy Bypass -File scripts\instalar_local.ps1 -Dump D:\lex_clt.dump -Modelo qwen3:8b -Iniciar
#>
param(
    [string]$Dump,                          # caminho do lex_clt.dump; obrigatório se o banco ainda estiver vazio
    [string]$Modelo = 'qwen3:8b-q8_0',      # modelo principal (o da versão congelada)
    [string]$Fallback = 'llama3.1:8b',      # modelo de fallback; 'nenhum' desliga
    [string]$ChaveDataJud,                  # chave pública do DataJud; sem ela, a consulta processual fica desligada
    [switch]$RestaurarDeNovo,               # apaga o banco atual e restaura o dump outra vez
    [switch]$SemModelosOllama,              # não baixa os modelos do Ollama (ex.: vai usar uma API)
    [switch]$Iniciar                        # sobe o serviço no fim e abre o navegador
)

# 'Continue': no Windows PowerShell 5.1, um programa externo que escreve no stderr (docker, pg_restore) pararia o
# script com 'Stop'. As falhas são conferidas pelo código de saída (Executar) e pelas contagens do banco.
$ErrorActionPreference = 'Continue'
$Raiz = Split-Path -Parent $PSScriptRoot
Set-Location $Raiz
$Container = 'lex-clt-postgres-1'
# Contagens do banco em 2026-12-04 (dump de referência)
$Esperado = [ordered]@{
    'lex_clt.chunk_embeddings'      = 65086
    'lex_jurisprudencia.embeddings' = 303257
    'lex_precedentes.embeddings'    = 1268
    'lex_precedentes.registros'     = 1493
}

function Passo($texto) { Write-Host ''; Write-Host "==> $texto" -ForegroundColor Cyan }
function Ok($texto) { Write-Host "    $texto" -ForegroundColor Green }
function Aviso($texto) { Write-Host "    $texto" -ForegroundColor Yellow }
function Falhar($texto) { Write-Host ''; Write-Host "ERRO: $texto" -ForegroundColor Red; exit 1 }
function Tem($comando) { return [bool](Get-Command $comando -ErrorAction SilentlyContinue) }
function Executar {
    # Roda um programa externo e para o script se ele falhar.
    param([string]$Programa, [string[]]$Argumentos)
    & $Programa @Argumentos
    if ($LASTEXITCODE -ne 0) { Falhar "$Programa $($Argumentos -join ' ') terminou com código $LASTEXITCODE." }
}
function LerEnv($arquivo) {
    $vars = @{}
    if (Test-Path $arquivo) {
        foreach ($linha in Get-Content $arquivo -Encoding UTF8) {
            $l = $linha.Trim()
            if ($l -and -not $l.StartsWith('#') -and $l.Contains('=')) {
                $i = $l.IndexOf('=')
                $vars[$l.Substring(0, $i).Trim()] = $l.Substring($i + 1).Trim()
            }
        }
    }
    return $vars
}
function Sql($consulta) {
    $saida = & docker exec $Container psql -U $script:Usuario -d $script:Banco -tAc $consulta 2>$null
    if ($LASTEXITCODE -ne 0) { return $null }
    return ($saida | Out-String).Trim()
}
function Contagens {
    $r = [ordered]@{}
    foreach ($t in $Esperado.Keys) {
        $v = Sql "select count(*) from $t"
        $r[$t] = if ($v -match '^\d+$') { [int]$v } else { $null }
    }
    return $r
}

# ---------------------------------------------------------------------------------------------------------------
Passo '1/8 Programas necessários'
if (-not (Tem docker)) { Falhar 'Docker não encontrado. Instale o Docker Desktop (https://www.docker.com/products/docker-desktop/) e abra-o.' }
& docker info *> $null
if ($LASTEXITCODE -ne 0) {
    $dd = @("$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe", "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe") |
          Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $dd) { Falhar 'O Docker não está rodando. Abra o Docker Desktop e rode o script de novo.' }
    Aviso 'Abrindo o Docker Desktop...'
    Start-Process $dd
    for ($i = 0; $i -lt 60; $i++) { Start-Sleep 5; & docker info *> $null; if ($LASTEXITCODE -eq 0) { break } }
    if ($LASTEXITCODE -ne 0) { Falhar 'O Docker não ficou pronto em 5 minutos. Abra o Docker Desktop e rode o script de novo.' }
}
Ok 'Docker rodando'

if (-not $SemModelosOllama) {
    if (-not (Tem ollama)) { Falhar 'Ollama não encontrado. Instale em https://ollama.com/download e rode o script de novo.' }
    Ok 'Ollama encontrado'
}

$Python = $null
if (Test-Path '.venv\Scripts\python.exe') { $Python = (Resolve-Path '.venv\Scripts\python.exe').Path }
elseif (Tem py) {
    & py -3.14 --version *> $null
    if ($LASTEXITCODE -eq 0) { $Python = 'py314' }
}
if (-not $Python -and (Tem python)) {
    $versao = (& python --version 2>&1 | Out-String)
    if ($versao -match 'Python 3\.14') { $Python = 'python' }
}
if (-not $Python) { Falhar 'Python 3.14 não encontrado. Instale em https://www.python.org/downloads/ (marque "Add to PATH").' }
Ok 'Python 3.14 encontrado'

# ---------------------------------------------------------------------------------------------------------------
Passo '2/8 Arquivos de configuração local (fora do Git)'
if (-not (Test-Path '.env.pgvector.local')) {
    $senha = [guid]::NewGuid().ToString('N')
    @(
        '# Configuração privada local (criada por scripts/instalar_local.ps1). Não versionar nem compartilhar.',
        'POSTGRES_DB=lex_clt',
        'POSTGRES_USER=lex_clt',
        "POSTGRES_PASSWORD=$senha",
        'PGVECTOR_PORT=15432',
        "DATABASE_URL=postgresql://lex_clt:$senha@127.0.0.1:15432/lex_clt?sslmode=disable"
    ) | Set-Content '.env.pgvector.local' -Encoding ASCII
    Ok '.env.pgvector.local criado com senha aleatória'
} else { Ok '.env.pgvector.local já existe' }
$EnvBanco = LerEnv '.env.pgvector.local'
$script:Usuario = if ($EnvBanco['POSTGRES_USER']) { $EnvBanco['POSTGRES_USER'] } else { 'lex_clt' }
$script:Banco = if ($EnvBanco['POSTGRES_DB']) { $EnvBanco['POSTGRES_DB'] } else { 'lex_clt' }

if (-not (Test-Path '.env.servico.local')) {
    $linhas = @('# Configuração local do serviço (criada por scripts/instalar_local.ps1). Modelo: .env.servico.example',
                'LEXIA_LLM=ollama')
    if ($Modelo -ne 'qwen3:8b-q8_0') { $linhas += "LEXIA_MODELO=$Modelo" }
    if ($Fallback -ne 'llama3.1:8b') { $linhas += "LEXIA_MODELO_FALLBACK=$Fallback" }
    if ($ChaveDataJud) { $linhas += "DATAJUD_API_KEY=$ChaveDataJud" }
    else { $linhas += '# DATAJUD_API_KEY=   (chave pública: datajud-wiki.cnj.jus.br/api-publica/acesso)' }
    $linhas | Set-Content '.env.servico.local' -Encoding UTF8
    Ok '.env.servico.local criado'
} else { Ok '.env.servico.local já existe (não alterado)' }
if (-not (LerEnv '.env.servico.local')['DATAJUD_API_KEY']) {
    Aviso 'Sem DATAJUD_API_KEY: a consulta processual fica desligada. Para ligar, ponha a chave em .env.servico.local.'
}

# ---------------------------------------------------------------------------------------------------------------
Passo '3/8 Banco PostgreSQL com pgvector'
Executar docker @('compose', '-f', 'compose.pgvector.yaml', '--env-file', '.env.pgvector.local', 'up', '-d')
for ($i = 0; $i -lt 60; $i++) {
    $estado = (& docker inspect -f '{{.State.Health.Status}}' $Container 2>$null | Out-String).Trim()
    if ($estado -eq 'healthy') { break }
    Start-Sleep 2
}
if ($estado -ne 'healthy') { Falhar "O contêiner $Container não ficou pronto." }
Ok "Contêiner $Container pronto (porta 15432)"

# ---------------------------------------------------------------------------------------------------------------
Passo '4/8 Dados do banco'
$atual = Contagens
$completo = $true
foreach ($t in $Esperado.Keys) { if ($atual[$t] -ne $Esperado[$t]) { $completo = $false } }

if ($completo -and -not $RestaurarDeNovo) {
    Ok 'Banco já restaurado (contagens conferem); pulando'
} else {
    if (-not $Dump) { Falhar 'O banco está vazio ou incompleto. Rode de novo com -Dump <caminho do lex_clt.dump>.' }
    if (-not (Test-Path $Dump)) { Falhar "Dump não encontrado: $Dump" }
    $Dump = (Resolve-Path $Dump).Path
    $hashArquivo = "$Dump.sha256"
    if (Test-Path $hashArquivo) {
        Write-Host '    Conferindo o SHA-256 do dump (leva um minuto)...'
        $esperadoHash = ((Get-Content $hashArquivo -TotalCount 1) -split '\s+')[0].ToLower()
        $hash = (Get-FileHash $Dump -Algorithm SHA256).Hash.ToLower()
        if ($hash -ne $esperadoHash) { Falhar 'O SHA-256 do dump não confere: o arquivo está corrompido ou incompleto. Copie de novo.' }
        Ok 'SHA-256 do dump confere'
    } else { Aviso "Sem $hashArquivo; o dump não foi conferido." }

    $temDados = $false
    foreach ($t in $Esperado.Keys) { if ($atual[$t]) { $temDados = $true } }
    if ($temDados) {
        Aviso 'Apagando os dados atuais do banco para restaurar o dump...'
        $schemas = 'lex_clt', 'lex_jurisprudencia', 'lex_precedentes', 'lex_integracao'
        foreach ($s in $schemas) { Sql "drop schema if exists $s cascade" | Out-Null }
    }
    Write-Host '    Copiando o dump para o contêiner...'
    Executar docker @('cp', $Dump, "${Container}:/tmp/lex_clt.dump")
    Write-Host '    Restaurando (pode levar de 10 a 30 minutos: os índices vetoriais são recriados)...'
    # --no-owner/--no-privileges: o usuário do banco novo pode ter outro nome. Avisos como "schema public already
    # exists" não impedem a restauração; o resultado é conferido pelas contagens logo abaixo.
    & docker exec $Container pg_restore -U $script:Usuario -d $script:Banco --no-owner --no-privileges -j 4 /tmp/lex_clt.dump
    if ($LASTEXITCODE -ne 0) { Aviso "pg_restore terminou com avisos (código $LASTEXITCODE); conferindo o resultado..." }
    & docker exec $Container rm -f /tmp/lex_clt.dump | Out-Null

    $atual = Contagens
    $erros = @()
    foreach ($t in $Esperado.Keys) {
        if ($atual[$t] -ne $Esperado[$t]) { $erros += "$t = $($atual[$t]) (esperado $($Esperado[$t]))" }
        else { Ok "$t = $($atual[$t])" }
    }
    if ($erros) { Falhar ("A restauração não confere: " + ($erros -join '; ')) }
    $visoes = Sql "select count(*) from pg_matviews where schemaname = 'lex_integracao'"
    if ($visoes -ne '2') { Aviso "Visões lexicais em lex_integracao: $visoes (esperado 2)." } else { Ok 'Visões lexicais restauradas' }
}

# ---------------------------------------------------------------------------------------------------------------
Passo '5/8 Ambiente Python (.venv)'
if (-not (Test-Path '.venv\Scripts\python.exe')) {
    if ($Python -eq 'py314') { Executar py @('-3.14', '-m', 'venv', '.venv') }
    else { Executar $Python @('-m', 'venv', '.venv') }
    Ok '.venv criado'
}
$Py = (Resolve-Path '.venv\Scripts\python.exe').Path
& $Py -c "import fastapi, sentence_transformers, psycopg, mcp, torch" *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host '    Instalando dependências (torch só CPU: a busca roda na CPU; o LLM fica no Ollama)...'
    Executar $Py @('-m', 'pip', 'install', '--upgrade', 'pip')
    Executar $Py @('-m', 'pip', 'install', 'torch==2.15.0', '--index-url', 'https://download.pytorch.org/whl/cpu')
    Executar $Py @('-m', 'pip', 'install', '-r', 'requirements-docker.txt')
    Ok 'Dependências instaladas'
} else { Ok 'Dependências já instaladas' }

# ---------------------------------------------------------------------------------------------------------------
Passo '6/8 Modelos de busca (Hugging Face) e tiktoken'
# As mesmas revisões e arquivos do Dockerfile: o serviço carrega os modelos com local_files_only.
$baixar = @"
from huggingface_hub import snapshot_download as s
base = ['*.json', 'sentencepiece.bpe.model']
s('BAAI/bge-m3', revision='5617a9f61b028005a4858fdac845db406aefb181', allow_patterns=base + ['1_Pooling/*', 'pytorch_model.bin'])
s('BAAI/bge-reranker-v2-m3', revision='953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e', allow_patterns=base + ['model.safetensors'])
import tiktoken; tiktoken.get_encoding('cl100k_base')
print('modelos de busca prontos')
"@
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = '1'   # o Windows sem modo de desenvolvedor não cria symlinks; o cache funciona
Executar $Py @('-c', $baixar)

# ---------------------------------------------------------------------------------------------------------------
Passo '7/8 Modelos do Ollama'
if ($SemModelosOllama) { Aviso 'Pulado (-SemModelosOllama)' }
else {
    $modelos = @($Modelo)
    if ($Fallback -ne 'nenhum') { $modelos += $Fallback }
    $lista = (& ollama list 2>$null | Out-String)
    foreach ($m in $modelos) {
        if ($lista -match [regex]::Escape($m)) { Ok "$m já baixado" }
        else { Write-Host "    Baixando $m..."; Executar ollama @('pull', $m); Ok "$m baixado" }
    }
}

# ---------------------------------------------------------------------------------------------------------------
Passo '8/8 Pronto'
Ok 'Para subir o serviço depois:  .\.venv\Scripts\python.exe scripts\servir_lexia.py'
Ok 'Endereço: http://127.0.0.1:8000  (página anterior em /classico)'
if ($Iniciar) {
    Write-Host '    Subindo o serviço (carregar a busca leva cerca de 1 minuto)...'
    $proc = Start-Process -FilePath $Py -ArgumentList 'scripts\servir_lexia.py' -WorkingDirectory $Raiz -PassThru
    for ($i = 0; $i -lt 90; $i++) {
        Start-Sleep 2
        try { Invoke-WebRequest 'http://127.0.0.1:8000/saude' -UseBasicParsing -TimeoutSec 2 | Out-Null; break } catch { }
        if ($proc.HasExited) { Falhar 'O serviço fechou ao subir. Rode .\.venv\Scripts\python.exe scripts\servir_lexia.py para ver o erro.' }
    }
    Start-Process 'http://127.0.0.1:8000'
    Ok "Serviço no ar (processo $($proc.Id)). Feche a janela dele para parar."
}

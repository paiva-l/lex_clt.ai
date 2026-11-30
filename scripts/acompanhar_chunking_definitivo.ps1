param([Parameter(Mandatory=$true)][int]$ChunkProcessId)
$ErrorActionPreference = 'Stop'
$chunkRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $chunkRoot
$chunkPointer = Get-Content -LiteralPath 'reports/jurisprudencia/chunking_definitivo/ativa.json' -Raw | ConvertFrom-Json
Wait-Process -Id $ChunkProcessId -ErrorAction SilentlyContinue
$chunkReport = Join-Path $chunkRoot $chunkPointer.pasta_relatorios
$chunkComplete = Join-Path $chunkReport 'concluido.json'
if (-not (Test-Path -LiteralPath $chunkComplete)) {
    Write-Output 'Processo terminou antes da conclusão integral. Lotes preservados para retomada; verifique execucao.stderr.log.'
    exit 1
}
$chunkCurrent = Get-Content -LiteralPath 'reports/jurisprudencia/chunking_definitivo/ativa.json' -Raw | ConvertFrom-Json
if ($chunkCurrent.identidade -ne $chunkPointer.identidade) { throw 'A execução ativa mudou; não atualizar com versão diferente.' }
$env:PYTHONIOENCODING = 'utf-8'
& '.venv/Scripts/python.exe' 'scripts/run_notebook_05_jurisprudencia.py'
if ($LASTEXITCODE -ne 0) { throw 'Não foi possível atualizar o notebook 05.' }
& '.venv/Scripts/python.exe' 'scripts/validar_notebook_05_jurisprudencia.py'
if ($LASTEXITCODE -ne 0) { throw 'A verificação final do notebook 05 falhou.' }
Write-Output 'Corpus concluído e validado; notebook 05 atualizado com os resultados finais.'

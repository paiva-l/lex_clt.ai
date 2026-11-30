param([Parameter(Mandatory=$true)][int]$ChunkWatcherId)
$ErrorActionPreference='Stop'
$chunkRoot=Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $chunkRoot
Wait-Process -Id $ChunkWatcherId -ErrorAction SilentlyContinue
$env:PYTHONIOENCODING='utf-8'
& '.venv/Scripts/python.exe' -u 'scripts/encadear_notebook_06_jurisprudencia.py' '--aguardar-recurso'
if ($LASTEXITCODE -ne 0) { throw 'Encadeamento interrompido; consulte reports/jurisprudencia/embeddings/encadeamento.json.' }

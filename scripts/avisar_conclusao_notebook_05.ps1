param([Parameter(Mandatory=$true)][int]$ChunkWatcherId)
$ErrorActionPreference = 'Stop'
$chunkRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $chunkRoot
$chunkPointer = Get-Content -LiteralPath 'reports/jurisprudencia/chunking_definitivo/ativa.json' -Raw -Encoding UTF8 | ConvertFrom-Json
Wait-Process -Id $ChunkWatcherId -ErrorAction SilentlyContinue
$chunkReport = Join-Path $chunkRoot $chunkPointer.pasta_relatorios
$chunkCompletePath = Join-Path $chunkReport 'concluido.json'
$chunkVerifiedPath = Join-Path $chunkReport 'verificacao_notebook_05.json'
$chunkSuccess = $false
if ((Test-Path -LiteralPath $chunkCompletePath) -and (Test-Path -LiteralPath $chunkVerifiedPath)) {
    $chunkComplete = Get-Content -LiteralPath $chunkCompletePath -Raw -Encoding UTF8 | ConvertFrom-Json
    $chunkVerified = Get-Content -LiteralPath $chunkVerifiedPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $chunkSuccess = ($chunkComplete.status -eq 'chunking_validado') -and ($chunkVerified.status -eq 'aprovado') -and ($chunkVerified.corpus_completo -eq $true)
}
if ($chunkSuccess) {
    $chunkTitle = 'Notebook 05 concluido'
    $chunkBody = ('Chunking e auditoria global terminaram: {0:N0} documentos e {1:N0} chunks. O notebook 05 foi atualizado com os resultados finais.' -f $chunkComplete.documentos_processados,$chunkComplete.chunks)
} else {
    $chunkTitle = 'Notebook 05: verificar execucao'
    $chunkBody = 'O acompanhamento terminou sem confirmar a conclusao integral. Os lotes foram preservados. Consulte os logs em reports/jurisprudencia/chunking_definitivo.'
}
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$chunkNotice = New-Object System.Windows.Forms.NotifyIcon
try {
    $chunkNotice.Icon = [System.Drawing.SystemIcons]::Information
    $chunkNotice.Text = 'LexIA - notebook 05'
    $chunkNotice.BalloonTipTitle = $chunkTitle
    $chunkNotice.BalloonTipText = $chunkBody
    $chunkNotice.BalloonTipIcon = [System.Windows.Forms.ToolTipIcon]::Info
    $chunkNotice.Visible = $true
    $chunkNotice.ShowBalloonTip(15000)
    [System.Media.SystemSounds]::Asterisk.Play()
    @{estado='aviso_windows_solicitado';corpus_concluido=$chunkSuccess;titulo=$chunkTitle;mensagem=$chunkBody;data_utc=(Get-Date).ToUniversalTime().ToString('o')} |
        ConvertTo-Json | Set-Content -LiteralPath (Join-Path $chunkReport 'aviso_conclusao.json') -Encoding UTF8
    Start-Sleep -Seconds 30
} finally {
    $chunkNotice.Visible = $false
    $chunkNotice.Dispose()
}

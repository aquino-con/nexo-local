# Nexo Local — atalho para Windows PowerShell
# Uso:
#   .\run.ps1                  inicia com config.json
#   .\run.ps1 --demo           inicia sem modelo (motor de demonstração)
#   .\run.ps1 --port 8790      outra porta
#   .\run.ps1 doctor           diagnóstico

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$python = $null
foreach ($candidate in @("python", "py")) {
    try {
        $version = & $candidate --version 2>$null
        if ($LASTEXITCODE -eq 0 -and $version -match "3\.(1[0-9]|[89])") {
            $python = $candidate
            break
        }
    } catch { }
}

if (-not $python) {
    Write-Host "Python 3.10+ nao encontrado no PATH." -ForegroundColor Red
    Write-Host "Instale em https://www.python.org/downloads/ e marque 'Add python.exe to PATH'."
    exit 1
}

$env:PYTHONIOENCODING = "utf-8"
& $python -m app @args
exit $LASTEXITCODE

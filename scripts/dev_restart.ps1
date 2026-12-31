param([switch]$Wait)
$ErrorActionPreference = 'SilentlyContinue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'uvicorn backend\.main:app' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Start-Sleep -Milliseconds 800

$env:PYTHONIOENCODING = 'utf-8'
$env:DEEPSEEK_API_KEY = [Environment]::GetEnvironmentVariable('DEEPSEEK_API_KEY', 'User')
New-Item -ItemType Directory -Force logs | Out-Null
$out = Join-Path $root 'logs\server.out.log'
$err = Join-Path $root 'logs\server.err.log'
Remove-Item $out, $err -ErrorAction SilentlyContinue
$p = Start-Process -FilePath (Join-Path $root '.venv\Scripts\python.exe') -ArgumentList '-m', 'uvicorn', 'backend.main:app', '--host', '127.0.0.1', '--port', '8000' -WorkingDirectory $root -RedirectStandardOutput $out -RedirectStandardError $err -WindowStyle Hidden -PassThru
$p.Id | Set-Content (Join-Path $root 'logs\server.pid')

if ($Wait) {
    for ($i = 0; $i -lt 45; $i++) {
        try {
            $h = Invoke-RestMethod 'http://127.0.0.1:8000/api/health' -TimeoutSec 2
            if ($h.status -eq 'ok') { Write-Output ('server up pid=' + $p.Id); exit 0 }
        } catch { }
        Start-Sleep -Milliseconds 800
    }
    Write-Output 'server failed to start'
    exit 1
}
Write-Output ('server starting pid=' + $p.Id)

# Execucio setmanal del radar a Windows. La crida el Programador de tasques;
# tambe es pot executar a ma:  powershell -ExecutionPolicy Bypass -File scripts\windows\radar-setmanal.ps1
# (Fitxer nomes amb ASCII: Windows PowerShell 5.1 llegeix els .ps1 sense BOM com a ANSI.)
$ErrorActionPreference = "Continue"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $Root
New-Item -ItemType Directory -Force -Path "state\logs" | Out-Null
$Log = Join-Path $Root ("state\logs\setmanal-" + (Get-Date -Format "yyyy-MM-dd") + ".log")
function Write-Log($msg) { $msg | Out-File -Append -Encoding utf8 $Log }
Write-Log ("=== " + (Get-Date -Format "yyyy-MM-dd HH:mm:ss") + " inici")

# Sortida de Python en UTF-8 (accents i emojis del registre)
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

# Evita que l'ordinador s'adormi mentre dura l'execucio (ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
Add-Type -Namespace RadarWin -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint esFlags);'
[RadarWin.Power]::SetThreadExecutionState([uint32]"0x80000001") | Out-Null

function Test-Ollama {
    try { Invoke-RestMethod -Uri "http://localhost:11434/api/tags" -TimeoutSec 5 | Out-Null; return $true }
    catch { return $false }
}
# Si Ollama no respon, l'engega i espera fins a 2 minuts. Si no arrenca, el radar
# continua amb l'avaluacio heuristica i ho avisa al correu.
if (-not (Test-Ollama)) {
    Start-Process -WindowStyle Hidden -FilePath "ollama" -ArgumentList "serve" -ErrorAction SilentlyContinue
    for ($i = 0; $i -lt 24 -and -not (Test-Ollama); $i++) { Start-Sleep -Seconds 5 }
}

$Python = Join-Path $Root ".venv\Scripts\python.exe"
& $Python -m radar executar 2>&1 | Out-File -Append -Encoding utf8 $Log
$code = $LASTEXITCODE

[RadarWin.Power]::SetThreadExecutionState([uint32]"0x80000000") | Out-Null
Write-Log ("=== " + (Get-Date -Format "yyyy-MM-dd HH:mm:ss") + " fi (codi $code)")
exit $code

# Registra la tasca setmanal (dilluns 08:00) al Programador de tasques de l'usuari actual.
#   Instal-lar:     powershell -ExecutionPolicy Bypass -File scripts\windows\instal-tasca.ps1
#   Desinstal-lar:  powershell -ExecutionPolicy Bypass -File scripts\windows\instal-tasca.ps1 -Desinstalla
# (Fitxer nomes amb ASCII: Windows PowerShell 5.1 llegeix els .ps1 sense BOM com a ANSI.)
param([switch]$Desinstalla)
$TaskName = "Radar assaigs clinics"

if ($Desinstalla) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Output "Tasca eliminada."
    exit 0
}

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
if (-not (Test-Path (Join-Path $Root ".venv\Scripts\python.exe"))) {
    Write-Error "Falta l'entorn .venv (vegeu README)."
    exit 1
}
$Script = Join-Path $Root "scripts\windows\radar-setmanal.ps1"
$Action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$Script`"" `
    -WorkingDirectory $Root
$Trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At "08:00"
# StartWhenAvailable: si l'ordinador estava apagat a l'hora prevista, s'executa en encendre'l.
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 8)
Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings `
    -Description "Radar setmanal d'assaigs clinics (python -m radar executar)" -Force | Out-Null
Write-Output "Tasca '$TaskName' registrada: cada dilluns a les 08:00."
Write-Output "Per provar-la ara: Start-ScheduledTask -TaskName '$TaskName'"

# Starts the fork's Windows updater outside the Bambuddy service.
#
# Called by the web service (backend/app/business/deploy.py), which runs as
# LocalSystem under NSSM. The updater stops and replaces that service, so it
# cannot be a child of it: NSSM kills the service's process tree on stop. A
# scheduled task runs it under the Task Scheduler instead.
#
# Windows PowerShell 5.1 compatible. Keep this file ASCII-only.

param(
    [Parameter(Mandatory = $true)][string]$DeployDir,
    [Parameter(Mandatory = $true)][string]$AppDir,
    [Parameter(Mandatory = $true)][string]$DataDir,
    [Parameter(Mandatory = $true)][string]$Repo
)

$ErrorActionPreference = 'Stop'

if ($Repo -notmatch '^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$') {
    throw "Invalid repository name: $Repo"
}

# Run the copy under Program Files: only administrators can change it. The
# deploy directory sits under ProgramData, which every local user can write.
$script = Join-Path $PSScriptRoot 'update.ps1'
if (-not (Test-Path -LiteralPath $script)) {
    throw "Updater script not found: $script"
}

function Quote([string]$value) {
    # A trailing backslash would escape the closing quote.
    return '"' + $value.TrimEnd('\') + '"'
}

$arguments = @(
    '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
    '-File', (Quote $script),
    '-DeployDir', (Quote $DeployDir),
    '-AppDir', (Quote $AppDir),
    '-DataDir', (Quote $DataDir),
    '-Repo', (Quote $Repo)
) -join ' '

$powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$action = New-ScheduledTaskAction -Execute $powershell -Argument $arguments
$principal = New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName 'BambuddyForkUpdate' -Action $action -Principal $principal `
    -Settings $settings -Description 'Installs the latest Bambuddy fork release (started from the web UI).' `
    -Force | Out-Null
Start-ScheduledTask -TaskName 'BambuddyForkUpdate'

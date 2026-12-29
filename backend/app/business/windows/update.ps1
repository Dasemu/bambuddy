# Installs a release of the Bambuddy fork on Windows, with rollback.
#
# The Windows counterpart of deploy/fork/update.sh. Started by the
# BambuddyForkUpdate scheduled task (see start-update.ps1), as LocalSystem.
#
#   1. Reads and removes request.json from the deploy directory.
#   2. Finds the release on GitHub: the latest one for "main" or "latest",
#      otherwise the release with that tag.
#   3. Downloads its installer and checks it against the release's .sha256.
#   4. Makes sure the installer of the installed version is at hand, so it can
#      go back to it.
#   5. Stops the service, copies the SQLite database, runs the new installer
#      silently and waits for /health and the new version.
#   6. If any step after the service stopped fails: reinstalls the previous
#      version, puts the database copy back and starts the service again.
#
# Progress goes to last.log and status.json in the deploy directory, which the
# web UI reads. Installers and database copies go to a directory only SYSTEM
# and administrators can write, because everyone can write to ProgramData.
#
# Windows PowerShell 5.1 compatible. Keep this file ASCII-only.

param(
    [Parameter(Mandatory = $true)][string]$DeployDir,
    [Parameter(Mandatory = $true)][string]$AppDir,
    [Parameter(Mandatory = $true)][string]$DataDir,
    [Parameter(Mandatory = $true)][string]$Repo,
    [string]$ServiceName = 'Bambuddy',
    [string]$StateDir = '',
    [int]$HealthTimeoutSeconds = 180,
    [int]$KeepBackups = 5
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

if (-not $StateDir) { $StateDir = Join-Path $env:ProgramData 'BambuddyFork' }

$RequestFile = Join-Path $DeployDir 'request.json'
$StatusFile = Join-Path $DeployDir 'status.json'
$LogFile = Join-Path $DeployDir 'last.log'
$BuildInfoFile = Join-Path $AppDir 'backend\app\business\build_info.json'
$InstallerDir = Join-Path $StateDir 'installers'
$BackupDir = Join-Path $StateDir 'backups'
$InstalledExe = Join-Path $InstallerDir 'installed.exe'
$InstalledTagFile = Join-Path $InstallerDir 'installed.tag'
$DatabaseFiles = @('bambuddy.db', 'bambuddy.db-wal', 'bambuddy.db-shm')
$Utf8 = New-Object System.Text.UTF8Encoding $false
$GitHubHeaders = @{ 'User-Agent' = 'bambuddy-fork-updater'; 'Accept' = 'application/vnd.github+json' }

$script:Ref = ''
$script:RequestedBy = $null
$script:StartedAt = $null
$script:CurrentTag = $null

function Get-UtcStamp {
    return (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss.fffffffZ')
}

function Write-Log([string]$Message) {
    $line = '{0} {1}' -f (Get-Date).ToUniversalTime().ToString('yyyy-MM-dd HH:mm:ss'), $Message
    [System.IO.File]::AppendAllText($LogFile, $line + "`r`n", $Utf8)
    # Write-Host, not Write-Output: output would end up in function results.
    Write-Host $line
}

function Write-Status([string]$State, [string]$Message) {
    $finished = $null
    if ($State -ne 'running') { $finished = Get-UtcStamp }
    $status = [ordered]@{
        state        = $State
        message      = $Message
        ref          = $script:Ref
        requested_by = $script:RequestedBy
        started_at   = $script:StartedAt
        finished_at  = $finished
        commit       = $script:CurrentTag
    }
    $tmp = "$StatusFile.tmp"
    [System.IO.File]::WriteAllText($tmp, ($status | ConvertTo-Json -Compress), $Utf8)
    Move-Item -LiteralPath $tmp -Destination $StatusFile -Force
    Write-Log "status: $State - $Message"
}

function Get-InstalledTag {
    if (-not (Test-Path -LiteralPath $BuildInfoFile)) { return $null }
    try {
        $info = Get-Content -LiteralPath $BuildInfoFile -Raw | ConvertFrom-Json
        return [string]$info.tag
    } catch {
        return $null
    }
}

function Initialize-StateDir {
    foreach ($dir in @($StateDir, $InstallerDir, $BackupDir)) {
        if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
    }
    # SYSTEM and Administrators only, by SID: the names are translated on a
    # Spanish Windows (Administradores).
    $acl = New-Object System.Security.AccessControl.DirectorySecurity
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($sid in @('S-1-5-18', 'S-1-5-32-544')) {
        $identity = New-Object System.Security.Principal.SecurityIdentifier $sid
        $rule = New-Object System.Security.AccessControl.FileSystemAccessRule(
            $identity, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
        $acl.AddAccessRule($rule)
    }
    Set-Acl -LiteralPath $StateDir -AclObject $acl
}

function Get-Release([string]$Name) {
    $base = "https://api.github.com/repos/$Repo/releases"
    if ($Name -eq '' -or $Name -eq 'main' -or $Name -eq 'latest') {
        $url = "$base/latest"
    } else {
        $url = "$base/tags/" + [System.Uri]::EscapeDataString($Name)
    }
    Write-Log "Looking up release: $url"
    return Invoke-RestMethod -Uri $url -Headers $GitHubHeaders -UseBasicParsing
}

function Save-Asset([string]$Url, [string]$Path) {
    Write-Log "Downloading $Url"
    Invoke-WebRequest -Uri $Url -OutFile $Path -Headers @{ 'User-Agent' = 'bambuddy-fork-updater' } -UseBasicParsing
}

function Save-ReleaseInstaller($Release, [string]$Path) {
    # Downloads the release's installer to $Path and checks its SHA-256.
    $exe = @($Release.assets | Where-Object { $_.name -like '*-windows-x64-setup.exe' }) | Select-Object -First 1
    if (-not $exe) { throw "Release $($Release.tag_name) has no Windows installer." }
    $sum = @($Release.assets | Where-Object { $_.name -eq ($exe.name + '.sha256') }) | Select-Object -First 1
    if (-not $sum) { throw "Release $($Release.tag_name) has no $($exe.name).sha256." }

    $sumPath = "$Path.sha256"
    Save-Asset $sum.browser_download_url $sumPath
    Save-Asset $exe.browser_download_url $Path
    $expected = ((Get-Content -LiteralPath $sumPath -Raw).Trim() -split '\s+')[0].ToLowerInvariant()
    $actual = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
    Remove-Item -LiteralPath $sumPath -Force
    if ($expected -ne $actual) {
        Remove-Item -LiteralPath $Path -Force
        throw "Checksum mismatch for $($exe.name): expected $expected, got $actual."
    }
    Write-Log "Checksum OK for $($exe.name)"
}

function Get-RollbackInstaller {
    # The installer of the version that is installed now.
    if (-not $script:CurrentTag) {
        throw 'The installed version is unknown (no build_info.json), so there is nothing to go back to. Install the new version by hand.'
    }
    if ((Test-Path -LiteralPath $InstalledExe) -and (Test-Path -LiteralPath $InstalledTagFile)) {
        $tag = (Get-Content -LiteralPath $InstalledTagFile -Raw).Trim()
        if ($tag -eq $script:CurrentTag) { return $InstalledExe }
    }
    Write-Log "Fetching the installer of the installed version $($script:CurrentTag) for rollback"
    $release = Get-Release $script:CurrentTag
    Save-ReleaseInstaller $release $InstalledExe
    [System.IO.File]::WriteAllText($InstalledTagFile, $script:CurrentTag, $Utf8)
    return $InstalledExe
}

function Stop-Bambuddy {
    Write-Log "Stopping service $ServiceName"
    $service = Get-Service -Name $ServiceName
    if ($service.Status -ne 'Stopped') {
        Stop-Service -Name $ServiceName -Force
        $service.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(90))
    }
}

function Start-Bambuddy {
    Write-Log "Starting service $ServiceName"
    Start-Service -Name $ServiceName
}

function Backup-Database {
    $target = Join-Path $BackupDir ('pre-update-' + (Get-Date).ToString('yyyyMMdd-HHmmss-fff'))
    New-Item -ItemType Directory -Path $target | Out-Null
    $copied = 0
    foreach ($name in $DatabaseFiles) {
        $source = Join-Path $DataDir $name
        if (Test-Path -LiteralPath $source) {
            Copy-Item -LiteralPath $source -Destination (Join-Path $target $name)
            $copied++
        }
    }
    if ($copied -eq 0) { throw "No SQLite database found in $DataDir." }
    Write-Log "Database copied to $target"
    return $target
}

function Restore-Database([string]$Source) {
    foreach ($name in $DatabaseFiles) {
        $path = Join-Path $DataDir $name
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Force }
    }
    foreach ($name in $DatabaseFiles) {
        $path = Join-Path $Source $name
        if (Test-Path -LiteralPath $path) { Copy-Item -LiteralPath $path -Destination (Join-Path $DataDir $name) }
    }
    Write-Log "Database restored from $Source"
}

function Invoke-Installer([string]$Path) {
    $log = Join-Path $StateDir 'installer.log'
    Write-Log "Running installer $Path"
    $arguments = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-', ('/LOG="' + $log + '"'))
    $process = Start-Process -FilePath $Path -ArgumentList $arguments -Wait -PassThru
    if ($process.ExitCode -ne 0) { throw "Installer exited with code $($process.ExitCode) (log: $log)." }
}

function Get-ServicePort {
    $key = 'HKLM:\SYSTEM\CurrentControlSet\Services\' + $ServiceName + '\Parameters'
    try {
        $extra = (Get-ItemProperty -LiteralPath $key -Name AppEnvironmentExtra).AppEnvironmentExtra
        foreach ($entry in $extra) {
            if ($entry -match '^PORT=(\d+)$') { return [int]$Matches[1] }
        }
    } catch {
        Write-Log "Could not read the service port, using 8000: $($_.Exception.Message)"
    }
    return 8000
}

function Test-Health([int]$Port) {
    try {
        $response = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 5 -UseBasicParsing
        return $response.StatusCode -eq 200
    } catch {
        return $false
    }
}

function Wait-Healthy {
    $port = Get-ServicePort
    $deadline = (Get-Date).AddSeconds($HealthTimeoutSeconds)
    Write-Log "Waiting for http://127.0.0.1:$port/health"
    while ((Get-Date) -lt $deadline) {
        if (Test-Health $port) {
            Write-Log 'Health check passed'
            return
        }
        Start-Sleep -Seconds 3
    }
    throw "Bambuddy did not answer /health within $HealthTimeoutSeconds seconds."
}

function Restore-Previous([string]$Installer, [string]$Backup) {
    Write-Log "Rolling back to $($script:CurrentTag)"
    try { Stop-Bambuddy } catch { Write-Log "Stop failed, going on: $($_.Exception.Message)" }
    Invoke-Installer $Installer
    Stop-Bambuddy
    Restore-Database $Backup
    Start-Bambuddy
    Wait-Healthy
}

function Remove-OldFiles {
    Get-ChildItem -LiteralPath $BackupDir -Directory -Filter 'pre-update-*' |
        Sort-Object Name -Descending | Select-Object -Skip $KeepBackups |
        ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force }
    Get-ChildItem -LiteralPath $InstallerDir -File -Filter 'download-*' |
        ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force }
}

function Invoke-ForkUpdate {
    if (-not (Test-Path -LiteralPath $DeployDir)) { New-Item -ItemType Directory -Path $DeployDir | Out-Null }
    if (-not (Test-Path -LiteralPath $RequestFile)) {
        Write-Host 'No deploy request; nothing to do.'
        return
    }
    $request = Get-Content -LiteralPath $RequestFile -Raw | ConvertFrom-Json
    Remove-Item -LiteralPath $RequestFile -Force
    [System.IO.File]::WriteAllText($LogFile, '', $Utf8)

    $script:Ref = [string]$request.ref
    $script:RequestedBy = $request.requested_by
    $script:StartedAt = Get-UtcStamp
    $script:CurrentTag = Get-InstalledTag
    $previousTag = $script:CurrentTag
    Write-Status 'running' "Deploying $($script:Ref)"

    $stopped = $false
    $changed = $false
    $backup = $null
    $rollbackExe = $null
    $tag = $script:Ref
    try {
        if ($script:Ref -notmatch '^[A-Za-z0-9._/-]{1,100}$' -or $script:Ref -match '\.\.' -or $script:Ref.StartsWith('-')) {
            throw "Invalid release name: $($script:Ref)"
        }
        $release = Get-Release $script:Ref
        $tag = [string]$release.tag_name
        if ($previousTag -and $tag -eq $previousTag) {
            Write-Status 'success' "Already on $tag"
            return
        }

        Initialize-StateDir
        $newExe = Join-Path $InstallerDir ('download-' + ($tag -replace '[^A-Za-z0-9._-]', '_') + '.exe')
        Save-ReleaseInstaller $release $newExe
        $rollbackExe = Get-RollbackInstaller

        Stop-Bambuddy
        $stopped = $true
        $backup = Backup-Database

        $changed = $true
        Invoke-Installer $newExe
        Wait-Healthy
        $now = Get-InstalledTag
        if ($now -ne $tag) { throw "The installed version is $now, expected $tag." }

        Copy-Item -LiteralPath $newExe -Destination $InstalledExe -Force
        [System.IO.File]::WriteAllText($InstalledTagFile, $tag, $Utf8)
        $script:CurrentTag = $tag
        Remove-OldFiles
        Write-Status 'success' "Installed $tag (was $previousTag)"
    } catch {
        $err = $_.Exception.Message
        Write-Log "ERROR: $err"
        if ($changed) {
            try {
                Restore-Previous $rollbackExe $backup
                Write-Status 'failed' "Update to $tag failed: $err Rolled back to $previousTag."
            } catch {
                Write-Log "ROLLBACK FAILED: $($_.Exception.Message)"
                Write-Status 'failed' "Update to $tag failed: $err Rollback failed too: $($_.Exception.Message) Database copy: $backup"
            }
        } else {
            if ($stopped) {
                try { Start-Bambuddy } catch { Write-Log "Could not start the service: $($_.Exception.Message)" }
            }
            Write-Status 'failed' "Update to $tag failed before anything changed: $err"
        }
    }
}

# Dot-sourcing (tests) loads the functions without running the update.
if ($MyInvocation.InvocationName -ne '.') {
    Invoke-ForkUpdate
}

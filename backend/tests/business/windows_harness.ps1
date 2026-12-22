# Runs backend/app/business/windows/update.ps1 with the Windows-only parts
# (services, installer, GitHub, ACLs) replaced by fakes. Driven by
# test_windows_updater.py; needs PowerShell 7 (pwsh) on the test machine.
#
# A fake installer is a text file "exe:<tag>"; "running" it writes that tag
# into build_info.json, as a real install replaces the app directory.

param(
    [Parameter(Mandatory = $true)][string]$UpdateScript,
    [Parameter(Mandatory = $true)][string]$Root,
    [string]$Releases = 'fork-1.4.0-1,fork-1.4.0-2',
    [string]$Latest = 'fork-1.4.0-2',
    [string]$CrashTag = '',
    [string]$TamperTag = ''
)

$deploy = Join-Path $Root 'deploy'
$app = Join-Path $Root 'app'
$data = Join-Path $Root 'data'
$state = Join-Path $Root 'state'

. $UpdateScript -DeployDir $deploy -AppDir $app -DataDir $data -Repo 'owner/repo' `
    -StateDir $state -HealthTimeoutSeconds 1

$script:Calls = New-Object System.Collections.ArrayList
$script:KnownReleases = $Releases -split ','

function Record([string]$What) { [void]$script:Calls.Add($What) }

function Initialize-StateDir {
    foreach ($dir in @($StateDir, $InstallerDir, $BackupDir)) {
        if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
    }
}

function Get-Release([string]$Name) {
    Record "release:$Name"
    $tag = $Name
    if ($Name -eq 'main' -or $Name -eq 'latest' -or $Name -eq '') { $tag = $Latest }
    if ($script:KnownReleases -notcontains $tag) { throw "404 Not Found: $tag" }
    $exeName = "bambuddy-$tag-windows-x64-setup.exe"
    return [pscustomobject]@{
        tag_name = $tag
        assets   = @(
            [pscustomobject]@{ name = $exeName; browser_download_url = "https://example.invalid/$tag/exe" },
            [pscustomobject]@{ name = "$exeName.sha256"; browser_download_url = "https://example.invalid/$tag/sha" }
        )
    }
}

function Get-Sha([string]$Text) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $bytes = $sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($Text))
    return -join ($bytes | ForEach-Object { $_.ToString('x2') })
}

function Save-Asset([string]$Url, [string]$Path) {
    $parts = $Url -split '/'
    $tag = $parts[3]
    $kind = $parts[4]
    Record "download:$tag/$kind"
    if ($kind -eq 'sha') {
        [System.IO.File]::WriteAllText($Path, (Get-Sha "exe:$tag") + "  file.exe`n")
    } else {
        $content = "exe:$tag"
        if ($tag -eq $TamperTag) { $content = 'tampered' }
        [System.IO.File]::WriteAllText($Path, $content)
    }
}

function Stop-Bambuddy { Record 'stop' }
function Start-Bambuddy { Record 'start' }
function Get-ServicePort { return 8000 }
function Start-Sleep { }

function Invoke-Installer([string]$Path) {
    $tag = (Get-Content -LiteralPath $Path -Raw).Substring(4)
    Record "install:$tag"
    New-Item -ItemType Directory -Force -Path (Split-Path $BuildInfoFile) | Out-Null
    Set-Content -LiteralPath $BuildInfoFile -Value (@{ tag = $tag } | ConvertTo-Json)
    # The new version "migrates" the database.
    [System.IO.File]::WriteAllText((Join-Path $data 'bambuddy.db'), "db-after-$tag")
}

function Test-Health([int]$Port) {
    $healthy = (Get-InstalledTag) -ne $CrashTag
    Record "health:$healthy"
    return $healthy
}

Invoke-ForkUpdate
[System.IO.File]::WriteAllText((Join-Path $Root 'calls.txt'), ($script:Calls -join "`n"))

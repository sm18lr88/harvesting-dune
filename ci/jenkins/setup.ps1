<#
.SYNOPSIS
  Runs Jenkins for harvesting-dune in Docker Desktop, with this PC as its Windows build agent.

.DESCRIPTION
  1. Creates the secrets in ci\jenkins\.secrets (not in git, readable by you only): a random
     admin password, and the token of the signed-in GitHub CLI, which Jenkins uses to read the
     repository and to attach installers to releases.
  2. Builds and starts the Jenkins container, reachable from this PC only (http://localhost:8080).
  3. Registers the logon task "harvesting-dune jenkins agent", which runs agent.ps1 hidden, starts
     it, and waits until the agent is online.

  Rerunning it is safe: it keeps the password and the build history.
  -RefreshToken takes the GitHub CLI's current token again (after "gh auth login" or "gh auth refresh").
  -Uninstall removes the task and the container. -RemoveData also deletes the build history.
#>
param(
    [switch]$RefreshToken,
    [switch]$Uninstall,
    [switch]$RemoveData
)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$secrets = Join-Path $here '.secrets'
$agentRoot = Join-Path $env:LOCALAPPDATA 'harvesting-dune-jenkins'
$taskName = 'harvesting-dune jenkins agent'
$url = 'http://localhost:8080/'

function Invoke-Native([string]$what, [scriptblock]$command) {
    # Windows PowerShell turns a native tool's stderr into errors: judge by the exit code instead
    $ErrorActionPreference = 'Continue'
    & $command 2>&1 | ForEach-Object { Write-Host "  $_" }
    if ($LASTEXITCODE) { throw "$what failed (exit code $LASTEXITCODE)." }
}

function Stop-Agent {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and ($_.CommandLine -like "*$here\agent.ps1*" -or $_.CommandLine -like "*$agentRoot\agent.jar*") } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

$ErrorActionPreference = 'Continue'
docker info *> $null
$dockerUp = -not $LASTEXITCODE
$ErrorActionPreference = 'Stop'

if ($Uninstall) {
    Stop-Agent
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
    if ($dockerUp) {
        $down = @('compose', '-f', (Join-Path $here 'docker-compose.yml'), 'down')
        if ($RemoveData) { $down += '--volumes' }
        Invoke-Native 'Removing the container' { docker @down }
    } else {
        Write-Host 'Docker Desktop is not running: the container stays. Rerun this once it runs.' -ForegroundColor Yellow
    }
    Write-Host 'Removed the Jenkins agent task and the Jenkins container.'
    return
}

if (-not $dockerUp) { throw 'Docker Desktop is not running. Start it, then run this again.' }
if (-not (Get-Command java -ErrorAction SilentlyContinue)) {
    throw 'Java is not installed; the build agent needs it. Install it with: winget install EclipseAdoptium.Temurin.21.JDK'
}

Write-Host '[1/3] Secrets' -ForegroundColor Cyan
if (-not (Test-Path $secrets)) {
    New-Item -ItemType Directory $secrets | Out-Null
    $me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    icacls $secrets /inheritance:r /grant:r "${me}:(OI)(CI)F" | Out-Null
}
$passwordFile = Join-Path $secrets 'admin_password'
if (-not (Test-Path $passwordFile)) {
    $bytes = New-Object byte[] 18
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    [IO.File]::WriteAllText($passwordFile, [Convert]::ToBase64String($bytes).Replace('+', 'A').Replace('/', 'B'))
}
$tokenFile = Join-Path $secrets 'github_token'
if ($RefreshToken -or -not (Test-Path $tokenFile)) {
    $ErrorActionPreference = 'Continue'
    $token = (gh auth token 2>$null | Out-String).Trim()
    $ErrorActionPreference = 'Stop'
    if (-not $token) { throw 'The GitHub CLI is not signed in. Run "gh auth login", then run this again.' }
    [IO.File]::WriteAllText($tokenFile, $token)
}
[IO.File]::WriteAllText((Join-Path $here '.env'), "AGENT_ROOT=$agentRoot`n")

Write-Host '[2/3] Jenkins container (the first build downloads the image and plugins: a few minutes)' -ForegroundColor Cyan
Invoke-Native 'Starting Jenkins' { docker compose -f (Join-Path $here 'docker-compose.yml') up -d --build --force-recreate }
$deadline = (Get-Date).AddMinutes(5)
do {
    Start-Sleep -Seconds 3
    try { $ready = (Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 -Uri "${url}login").StatusCode -eq 200 } catch { $ready = $false }
} until ($ready -or (Get-Date) -gt $deadline)
if (-not $ready) { throw 'Jenkins did not come up within 5 minutes. See: docker logs harvesting-dune-jenkins' }

Write-Host '[3/3] Build agent (this PC)' -ForegroundColor Cyan
Stop-Agent
$action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument (
    "--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$here\agent.ps1`" -Root `"$agentRoot`"")
$me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $me
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
$principal = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName $taskName

$password = (Get-Content -Raw $passwordFile).Trim()
$auth = @{ Authorization = 'Basic ' + [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("admin:$password")) }
$deadline = (Get-Date).AddMinutes(2)
do {
    Start-Sleep -Seconds 3
    try { $online = -not (Invoke-RestMethod -Headers $auth -TimeoutSec 5 -Uri "${url}computer/windows/api/json").offline } catch { $online = $false }
} until ($online -or (Get-Date) -gt $deadline)
if (-not $online) { throw "The agent did not connect within 2 minutes. See $agentRoot\agent-launcher.log and $agentRoot\agent.log" }

Write-Host ''
Write-Host "Jenkins is running at $url with this PC as its build agent." -ForegroundColor Green
Write-Host "Sign in as admin; the password is in $passwordFile"

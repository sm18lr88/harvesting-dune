<#
.SYNOPSIS
  Runs this PC as the "windows" build agent of the harvesting-dune Jenkins.

.DESCRIPTION
  The logon task that setup.ps1 registers starts this script hidden. It waits for Jenkins on
  localhost:8080 (Docker Desktop may start after logon), fetches the agent's secret and
  agent.jar, and runs the agent at below-normal priority, which builds inherit, so a build never
  competes with the game. It reconnects whenever Jenkins or the agent stops.
#>
param(
    [string]$Url = 'http://localhost:8080/',
    [string]$Root = (Join-Path $env:LOCALAPPDATA 'harvesting-dune-jenkins')
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force $Root | Out-Null
$launcherLog = Join-Path $Root 'agent-launcher.log'
function Log([string]$message) { Add-Content $launcherLog ('{0:yyyy-MM-dd HH:mm:ss} {1}' -f (Get-Date), $message) }

$password = (Get-Content -Raw (Join-Path $PSScriptRoot '.secrets\admin_password')).Trim()
$auth = @{ Authorization = 'Basic ' + [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("admin:$password")) }
$jar = Join-Path $Root 'agent.jar'
$secretFile = Join-Path $Root 'agent-secret'
$lastProblem = ''
# builds get their own temp folder: they do not depend on the state or permissions of the system one
$env:TEMP = $env:TMP = Join-Path $Root 'tmp'
New-Item -ItemType Directory -Force $env:TEMP | Out-Null

while ($true) {
    try {
        $content = (Invoke-WebRequest -UseBasicParsing -Headers $auth -TimeoutSec 10 -Uri "${Url}computer/windows/jenkins-agent.jnlp").Content
        # Windows PowerShell hands back a .jnlp file as bytes
        if ($content -is [byte[]]) { $content = [Text.Encoding]::UTF8.GetString($content) }
        $jnlp = [xml]$content
        [IO.File]::WriteAllText($secretFile, [string]$jnlp.jnlp.'application-desc'.argument[0])
        Invoke-WebRequest -UseBasicParsing -TimeoutSec 60 -Uri "${Url}jnlpJars/agent.jar" -OutFile $jar
        Log 'Jenkins is up: starting the agent'
        $lastProblem = ''
        $agent = Start-Process java -PassThru -WindowStyle Hidden -ArgumentList @(
            '-jar', "`"$jar`"", '-url', $Url, '-name', 'windows', '-secret', "@`"$secretFile`"",
            '-webSocket', '-workDir', "`"$Root`"") `
            -RedirectStandardOutput (Join-Path $Root 'agent.out.log') -RedirectStandardError (Join-Path $Root 'agent.log')
        $agent.PriorityClass = 'BelowNormal'
        $agent.WaitForExit()
        Log "The agent stopped (exit code $($agent.ExitCode)); reconnecting in 30 s"
    } catch {
        # usually Docker Desktop or the container is not running yet: log it once, keep waiting
        if ($_.Exception.Message -ne $lastProblem) { Log "Waiting for Jenkins: $($_.Exception.Message)" }
        $lastProblem = $_.Exception.Message
    }
    Start-Sleep -Seconds 30
}

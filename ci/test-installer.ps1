<#
.SYNOPSIS
  Tests the installer in dist\: a silent install without autorun into a temporary folder, a start
  of the installed tool, and a silent uninstall. An installed copy elsewhere, and its autorun
  task, are left alone: the install scripts only stop and remove what belongs to their own folder.

.PARAMETER LocalGuildPython
  python.exe of a synced checkout. The installer then checks a throwaway key with a throwaway
  local guild server (installer\local-guild.ps1). Without it, HARVESTING_DUNE_KEY must hold a key.
#>
param([string]$LocalGuildPython = '')
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$exe = @(Get-Item (Join-Path $repo 'dist\harvesting-dune-setup-*.exe'))
if ($exe.Count -ne 1) { throw "Expected one installer in dist\, found $($exe.Count). Run ci\build-installer.ps1 first." }
if (-not $LocalGuildPython -and -not $env:HARVESTING_DUNE_KEY) { throw 'Set HARVESTING_DUNE_KEY to a guild key first, or pass -LocalGuildPython.' }
. (Join-Path $repo 'installer\local-guild.ps1')

# not under TEMP: install.ps1 refuses a temporary install folder
$work = Join-Path $repo "dist\installer-test-$PID"
$dir = Join-Path $work 'app'
$log = Join-Path $work 'setup.log'
$guild = $null
New-Item -ItemType Directory -Force $work | Out-Null
try {
    $setupArgs = @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/TASKS=""', "/DIR=`"$dir`"", "/LOG=`"$log`"")
    if ($LocalGuildPython) {
        $guild = Start-LocalGuild $LocalGuildPython $repo
        $setupArgs += @("/SYNCSERVER=$($guild.Server)", "/CAFILE=`"$($guild.CaFile)`"")
    }
    $p = Start-Process $exe[0].FullName -ArgumentList $setupArgs -Wait -PassThru
    Stop-LocalGuild $guild
    $guild = $null
    if ($p.ExitCode) { Get-Content $log -Tail 40; Get-Content "$dir\data\install.log" -Tail 40 -ErrorAction SilentlyContinue; throw "Setup failed with exit code $($p.ExitCode)" }
    # the detector starts after step 5 already; only "Done." shows the guild key step passed too
    if (-not (Select-String -LiteralPath "$dir\data\install.log" -Pattern '^Done\.' -Quiet)) { Get-Content "$dir\data\install.log" -Tail 40; throw 'install.ps1 did not finish' }

    & "$dir\.venv\Scripts\harvesting-dune.exe" --help | Out-Null
    if ($LASTEXITCODE) { Get-Content "$dir\data\install.log" -Tail 40; throw 'The installed tool does not start' }

    # the setup script's warnings go only to install.log in a silent install: show them here
    $installLog = Get-Content "$dir\data\install.log" -ErrorAction SilentlyContinue
    $installLog | Select-String -Pattern '^WARNING' | ForEach-Object { Write-Host "install.log: $($_.Line)" }
    . (Join-Path $repo 'scripts\companion-path.ps1')
    if ((Find-Companion) -and -not ($installLog | Select-String -Pattern '^\s+found: ')) {
        throw 'The companion is installed on this PC, but the installer did not find it (see install.log above).'
    }

    $p = Start-Process "$dir\unins000.exe" -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait -PassThru
    if ($p.ExitCode) { throw "Uninstall failed with exit code $($p.ExitCode)" }
    # the uninstaller finishes from a copy of itself in the temp folder: give it a moment
    $deadline = (Get-Date).AddSeconds(30)
    while ((Test-Path "$dir\.venv") -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 1 }
    if (Test-Path "$dir\.venv") { throw 'The uninstaller left the .venv folder' }
    Write-Host 'Installer test passed: install with the guild key check, start and uninstall.'
} finally {
    Stop-LocalGuild $guild
    Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
}

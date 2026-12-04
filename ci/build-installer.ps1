<#
.SYNOPSIS
  Builds the Windows installer into dist\ with Inno Setup 6.

.PARAMETER Version
  The installer version, such as 1.2.3 or v1.2.3. Default: what ci\release-version.ps1 prints
  without a tag (the pyproject.toml version plus "-dev...").
#>
param([string]$Version)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot

$Version = if ($Version) { $Version.TrimStart('v') } else { & (Join-Path $PSScriptRoot 'release-version.ps1') }

$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
    Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Inno Setup 6 is not installed. Install it with: winget install JRSoftware.InnoSetup' }

$dist = Join-Path $repo 'dist'
Remove-Item (Join-Path $dist 'harvesting-dune-setup-*.exe') -ErrorAction SilentlyContinue
& $iscc /Q "/DAppVersion=$Version" (Join-Path $repo 'installer\harvesting-dune.iss')
if ($LASTEXITCODE) { throw "ISCC failed with exit code $LASTEXITCODE" }
Get-ChildItem (Join-Path $dist '*.exe') | Format-Table Name, Length -AutoSize | Out-String | Write-Host

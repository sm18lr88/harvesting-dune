<#
.SYNOPSIS
  Prints the version to build. With -Tag (a release tag such as v1.2.3) it is the tag without
  the "v", and it must equal the version in pyproject.toml: the installed app, its problem
  reports and the guild server read that version, never the tag. Without -Tag it is the
  pyproject version plus "-dev.<build number>" under Jenkins, or "-dev" otherwise.
#>
param([string]$Tag)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$base = (Select-String -Path (Join-Path $repo 'pyproject.toml') -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value

if ($Tag) {
    $version = $Tag.TrimStart('v')
    if ($version -ne $base) {
        throw "Release tag $Tag does not match version $base in pyproject.toml. Set it there, run 'uv lock', then tag again."
    }
} elseif ($env:BUILD_NUMBER) {
    $version = "$base-dev.$env:BUILD_NUMBER"
} else {
    $version = "$base-dev"
}
Write-Output $version

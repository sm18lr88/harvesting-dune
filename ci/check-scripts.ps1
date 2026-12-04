# Checks that every PowerShell script parses in Windows PowerShell 5.1 (which the autorun task
# uses) and is plain ASCII (5.1 misreads non-ASCII text in files without a byte order mark).
$repo = Split-Path -Parent $PSScriptRoot
$bad = 0
Get-ChildItem (Join-Path $repo 'scripts\*.ps1'), (Join-Path $repo 'installer\*.ps1'), (Join-Path $repo 'ci\*.ps1'), (Join-Path $repo 'ci\jenkins\*.ps1') | ForEach-Object {
    $e = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile($_.FullName, [ref]$null, [ref]$e)
    if ($e) { Write-Error "$($_.Name): $($e -join '; ')" -ErrorAction Continue; $bad++ }
    if ((Get-Content -Raw $_.FullName) -match '[^\x00-\x7F]') {
        Write-Error "$($_.Name): non-ASCII text breaks Windows PowerShell 5.1" -ErrorAction Continue; $bad++
    }
}
if ($bad) { exit 1 }
Write-Host 'PowerShell scripts: all parse and are ASCII.'

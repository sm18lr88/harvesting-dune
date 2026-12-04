# A throwaway guild server on 127.0.0.1 for the install tests (installer\test-zip.ps1,
# ci\test-installer.ps1). It uses the test certificates in tests\certs and an empty database,
# and it issues a throwaway key into HARVESTING_DUNE_KEY, so no real guild key is needed.

function Start-LocalGuild([string]$Python, [string]$RepoRoot) {
    $dir = Join-Path ([IO.Path]::GetTempPath()) ('guild-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $guild = @{ Process = $null; Dir = $dir; Server = ''; CaFile = '' }
    $db = Join-Path $dir 'guild.sqlite'
    $listener = New-Object Net.Sockets.TcpListener ([Net.IPAddress]::Loopback), 0
    $listener.Start(); $port = $listener.LocalEndpoint.Port; $listener.Stop()
    $env:PYTHONPATH = Join-Path $RepoRoot 'server'
    $certs = Join-Path $RepoRoot 'tests\certs'
    $guild.Process = Start-Process -FilePath $Python -PassThru -WindowStyle Hidden -RedirectStandardError (Join-Path $dir 'server.log') `
        -ArgumentList @('-m', 'guildsync', '--db', "`"$db`"", '--cert', "`"$certs\test-server.pem`"", '--key', "`"$certs\test-server.key`"", '--host', '127.0.0.1', '--port', $port)
    $up = $false
    for ($i = 0; $i -lt 60 -and -not $up; $i++) {
        if ($guild.Process.HasExited) { throw "the local guild server exited early: $(Get-Content -LiteralPath (Join-Path $dir 'server.log') -Raw)" }
        $c = New-Object Net.Sockets.TcpClient
        try { $c.Connect('127.0.0.1', $port); $up = $true } catch { Start-Sleep -Milliseconds 500 } finally { $c.Close() }
    }
    if (-not $up) { throw 'the local guild server did not open its port in 30 s' }
    $key = & $Python -m guildsync.keysctl --db $db issue --label ci-throwaway
    if ($LASTEXITCODE -ne 0 -or -not $key) { throw 'keysctl could not issue a key' }
    $env:HARVESTING_DUNE_KEY = "$key".Trim()
    $guild.Server = "https://127.0.0.1:$port"
    $guild.CaFile = Join-Path $certs 'test-ca.pem'
    Write-Host "local guild server on $($guild.Server) (pid $($guild.Process.Id)), throwaway key issued"
    return $guild
}

function Stop-LocalGuild($guild) {
    if (-not $guild) { return }
    if ($guild.Process) { & "$env:SystemRoot\System32\taskkill.exe" /PID $guild.Process.Id /T /F 2>&1 | Out-Null }
    if (Test-Path -LiteralPath $guild.Dir) { Remove-Item -LiteralPath $guild.Dir -Recurse -Force -ErrorAction SilentlyContinue }
}

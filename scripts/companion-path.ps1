<#
.SYNOPSIS
  Dot-source to get Find-Companion: the path of the installed gaming.tools companion
  (GT.Launcher.exe), wherever it was installed.
#>

function Get-ProcessImagePath([int]$Id) {
    # The companion runs as administrator. A normal user's process can see it but not read its
    # .Path (that needs PROCESS_VM_READ); QueryFullProcessImageName needs only the "limited
    # query" right, which Windows grants across that boundary.
    try {
        if (-not ('HarvestingDune.ProcessPath' -as [type])) {
            Add-Type -Namespace HarvestingDune -Name ProcessPath -MemberDefinition @'
[DllImport("kernel32.dll", SetLastError = true)]
public static extern IntPtr OpenProcess(uint access, bool inherit, int processId);
[DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
public static extern bool QueryFullProcessImageName(IntPtr process, int flags, System.Text.StringBuilder name, ref int size);
[DllImport("kernel32.dll")]
public static extern bool CloseHandle(IntPtr handle);
'@
        }
        $handle = [HarvestingDune.ProcessPath]::OpenProcess(0x1000, $false, $Id)  # PROCESS_QUERY_LIMITED_INFORMATION
        if ($handle -eq [IntPtr]::Zero) { return $null }
        try {
            $name = New-Object System.Text.StringBuilder 1024
            $size = $name.Capacity
            if ([HarvestingDune.ProcessPath]::QueryFullProcessImageName($handle, 0, $name, [ref]$size)) { return $name.ToString() }
        } finally { [void][HarvestingDune.ProcessPath]::CloseHandle($handle) }
    } catch { }  # no compiler or a restricted shell: the other ways below still find it
    return $null
}

function Find-Companion {
    # 1) a running companion knows exactly where it lives
    foreach ($p in @(Get-Process -Name 'GT.Launcher' -ErrorAction SilentlyContinue)) {
        $path = if ($p.Path) { $p.Path } else { Get-ProcessImagePath $p.Id }
        if ($path) { return $path }
    }

    # 2) the installer's own uninstall entry (per-machine or per-user install)
    $keys = @(
        'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*'
    )
    $entry = Get-ItemProperty $keys -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -eq 'gaming.tools Companion' } | Select-Object -First 1
    if ($entry) {
        foreach ($candidate in @($entry.DisplayIcon, (Join-Path ([string]$entry.InstallLocation) 'GT.Launcher.exe'))) {
            if ($candidate) {
                $candidate = ($candidate -split ',')[0].Trim('"')
                if (Test-Path -LiteralPath $candidate) { return $candidate }
            }
        }
    }

    # 3) the default install folder
    $default = Join-Path $env:ProgramFiles 'gaming_tools\Companion\GT.Launcher.exe'
    if (Test-Path -LiteralPath $default) { return $default }
    return $null
}

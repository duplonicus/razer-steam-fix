<#
Windows: rebuild Steam's old-style appinfo.vdf whenever Steam deletes or outdates it, so
Razer's automatic scan (every 12 h) always finds your Steam games. Runs every 2 minutes,
hidden, as you, without admin rights.

  powershell -ExecutionPolicy Bypass -File scripts\install-task.ps1
  powershell -ExecutionPolicy Bypass -File scripts\install-task.ps1 -Uninstall
#>
param(
    [switch]$Uninstall,
    [string]$Appcache,                    # Steam's appcache folder, if detection gets it wrong
    [string]$TaskName = 'razer-steam-fix'
)
$ErrorActionPreference = 'Stop'

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed. Delete appinfo.vdf from Steam's appcache folder to undo the rest."
    return
}

# Run Python and read what it prints. Both sides use UTF-8, or a path with an accent
# comes back garbled. stderr is shown, not treated as an error by Windows PowerShell.
function Read-Python([string]$Exe, [string[]]$Rest) {
    $ErrorActionPreference = 'Continue'
    $before = [Console]::OutputEncoding; $env:PYTHONIOENCODING = 'utf-8'
    try {
        [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
        $out = @(& $Exe @Rest)   # collected first, so $LASTEXITCODE is the program's
        if ($out) { $out[0] }
    } finally {
        [Console]::OutputEncoding = $before; Remove-Item Env:PYTHONIOENCODING
    }
}

# Ask Python where it lives. The Microsoft Store placeholder answers with nothing.
$python = $null
foreach ($try in @('py', 'python', 'python3')) {
    if (-not (Get-Command $try -ErrorAction SilentlyContinue)) { continue }
    $found = Read-Python $try @('-c', 'import sys; print(sys.executable)')
    if ($found -and (Test-Path -LiteralPath $found)) { $python = $found; break }
}
if (-not $python) { throw 'Python 3 not found. Install it from https://www.python.org/downloads/ and run this again.' }

$src = Join-Path (Split-Path -Parent $PSScriptRoot) 'src'
$script = Join-Path $src 'steam_appinfo_legacy.py'
$ErrorActionPreference = 'Continue'
if (-not $Appcache) {
    $Appcache = Read-Python $python @((Join-Path $src 'winpaths.py'), 'appcache')
    if ($LASTEXITCODE -or -not $Appcache) { Write-Host 'Nothing installed: Steam was not found (see above).'; exit 1 }
}

# One visible run first, so a problem shows up here and not in a hidden task.
& $python $script --if-needed $Appcache
if ($LASTEXITCODE) { Write-Host 'Nothing installed: the script failed (see above).'; exit 1 }
$ErrorActionPreference = 'Stop'

$pythonw = Join-Path (Split-Path -Parent $python) 'pythonw.exe'  # no console window
if (-not (Test-Path -LiteralPath $pythonw)) { $pythonw = $python }
$action = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$script`" --if-needed `"$Appcache`""
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 2)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force `
    -Description "Rebuild legacy Steam appinfo.vdf for Razer's game scanner" | Out-Null
Write-Host "Installed for $Appcache"
Write-Host "Check it with: Get-ScheduledTaskInfo $TaskName   (LastTaskResult 0 is good)"

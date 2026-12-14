# Starts Don at every Windows sign-in, with no window. -Restart reloads him after code changes, -Remove undoes it.
param([switch]$Remove, [switch]$Restart)

$root = Split-Path $PSScriptRoot -Parent
$link = Join-Path ([Environment]::GetFolderPath('Startup')) 'Don Draper CMO.lnk'
$hidden = Join-Path $PSScriptRoot 'don-hidden.vbs'

function Stop-Don {
    $all = Get-CimInstance Win32_Process
    # the restart loop first, or it would start him again
    $loops = $all | Where-Object { $_.Name -eq 'cmd.exe' -and $_.CommandLine -like "*$root*don-service.cmd*" }
    foreach ($loop in $loops) {
        $children = $all | Where-Object { $_.ParentProcessId -eq $loop.ProcessId }
        Stop-Process -Id $loop.ProcessId -Force -ErrorAction SilentlyContinue
        foreach ($child in $children) { & taskkill /PID $child.ProcessId /T /F | Out-Null }
    }
}

if ($Remove) {
    Stop-Don
    if (Test-Path $link) { Remove-Item $link }
    Write-Output 'Don is stopped and will not start at sign-in.'
    return
}
if (-not (Test-Path (Join-Path $root '.venv\Scripts\python.exe'))) { throw 'No .venv here: set the project up first (README).' }
if ($Restart) { Stop-Don }

$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$shortcut.TargetPath = 'wscript.exe'
$shortcut.Arguments = "`"$hidden`""
$shortcut.WorkingDirectory = $root
$shortcut.Save()
Start-Process wscript.exe -ArgumentList "`"$hidden`""
Write-Output "Don starts at sign-in and is starting now. Log: $root\logs\don.log"

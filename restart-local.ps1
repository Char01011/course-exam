$ErrorActionPreference='Stop'
$root=$PSScriptRoot
$venv=Join-Path $root '.venv\Scripts\python.exe'
$processes=@(Get-CimInstance Win32_Process -Filter "Name='python.exe'")
foreach($server in $processes) {
    $parent=$processes | Where-Object ProcessId -eq $server.ParentProcessId
    if($parent.ExecutablePath -eq $venv -and $server.CommandLine -match '(?i)\bpreview\.py"?\s*$') {
        Stop-Process -Id $server.ProcessId
        Wait-Process -Id $server.ProcessId -ErrorAction SilentlyContinue
    }
}
Set-Location -LiteralPath $root
& $venv preview.py

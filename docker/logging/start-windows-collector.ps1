param(
    [Parameter(Mandatory)] [uri] $ArchiveUrl,
    [Parameter(Mandatory)] [string] $TokenFile,
    [string[]] $Project = @('pbdmps', 'pbdmps-dev')
)

$ErrorActionPreference = 'Stop'
$tokenPath = (Resolve-Path -LiteralPath $TokenFile).Path
$statePath = Join-Path (Split-Path -Parent $tokenPath) 'container-cursors.json'
$python = (Get-Command python.exe).Source
$python = Join-Path (Split-Path -Parent $python) 'pythonw.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw '需要安装 pythonw.exe' }
$docker = (Get-Command docker.exe).Source
$powershell = (Get-Command pwsh.exe).Source
$collector = Join-Path $PSScriptRoot 'collect.py'
$arguments = @('-B', $collector, 'docker', '--environment', 'development', '--url', $ArchiveUrl.AbsoluteUri,
    '--token-file', $tokenPath, '--state-file', $statePath, '--docker-command', $docker, '--windows-powershell', $powershell)
foreach ($name in $Project) { $arguments += @('--project', $name) }
$quoted = ($arguments | ForEach-Object { '"' + $_ + '"' }) -join ' '
$taskName = 'PBDMPS Runtime Log Collector'
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $python -Argument $quoted
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing -and $existing.State -eq 'Running') { Stop-ScheduledTask -TaskName $taskName }
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -User $user -RunLevel Limited -Force | Out-Null
Start-ScheduledTask -TaskName $taskName

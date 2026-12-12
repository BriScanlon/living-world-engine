# A Living World Engine helper machine on Windows (epic #137, #141). The .msi from the engine's Machines page runs
# this (as SYSTEM); by hand, in an administrator PowerShell:
#
#   & ([scriptblock]::Create((irm @ENGINE@/api/agents/install.ps1))) -Join CODE [-Workers N]
#
# Installs its own Python (python.org, signature checked) and the engine's code under Program Files\LWE Helper, joins,
# and registers a scheduled task "LWE Helper" that starts with the machine as LocalService at below-normal priority.
# Run it again (without -Join) to update to the engine's code. Settings and logs: %ProgramData%\LivingWorldHelper.
param(
  [string]$Engine = "@ENGINE@",
  [string]$Join = "",
  [string]$Name = $env:COMPUTERNAME,
  [int]$Workers = 0,
  [string]$Prefix = (Join-Path $env:ProgramFiles "LWE Helper"),
  [switch]$NoTask
)
$ErrorActionPreference = "Stop"
$Join = $Join.Trim()  # the .msi passes " " for none
$ProgressPreference = "SilentlyContinue"  # Invoke-WebRequest crawls while it draws progress
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$PythonVersion = "3.13.11"
$TaskName = "LWE Helper"
$LocalService = "*S-1-5-19"
$Data = Join-Path $env:ProgramData "LivingWorldHelper"
$Config = Join-Path $Data "helper.json"
$Logs = Join-Path $Data "logs"
function Say($m) { Write-Host "==> $m" }
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit $LASTEXITCODE)" } }

$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "Run it as an administrator." }
if (-not $Join -and -not (Test-Path $Config)) { throw "Give a join code from the engine's Machines page: -Join CODE" }
New-Item -ItemType Directory -Force $Prefix, $Data, $Logs | Out-Null
Start-Transcript -Path (Join-Path $Logs "install.log") -Append | Out-Null
try {
  Say "Stopping the helper if it runs"
  if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $TaskName }
  Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($Prefix, "OrdinalIgnoreCase") } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

  $py = Join-Path $Prefix "python\python.exe"
  if (-not (Test-Path $py)) {
    Say "Python $PythonVersion from python.org"
    $setup = Join-Path $Prefix "python-setup.exe"  # kept: uninstall.ps1 removes Python with it
    Invoke-WebRequest "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-amd64.exe" -OutFile $setup -UseBasicParsing
    $sig = Get-AuthenticodeSignature $setup
    if ($sig.Status -ne "Valid" -or $sig.SignerCertificate.Subject -notmatch "Python Software Foundation") {
      Remove-Item $setup -Force
      throw "The Python installer's signature didn't check out ($($sig.Status))"
    }
    $p = Start-Process $setup -Wait -PassThru -ArgumentList @("/quiet", "InstallAllUsers=1", "TargetDir=`"$(Join-Path $Prefix 'python')`"",
      "PrependPath=0", "Include_launcher=0", "Include_test=0", "Include_doc=0", "Include_tcltk=0", "Shortcuts=0", "AssociateFiles=0")
    if ($p.ExitCode -ne 0 -or -not (Test-Path $py)) { throw "Python didn't install (exit $($p.ExitCode))" }
  }

  Say "The engine's code, from $Engine"
  $tmp = Join-Path $env:TEMP ("lwe-helper-" + [guid]::NewGuid())
  New-Item -ItemType Directory $tmp | Out-Null
  try {
    Invoke-WebRequest "$Engine/api/agents/package.tar.gz" -OutFile (Join-Path $tmp "app.tar.gz") -UseBasicParsing
    $new = Join-Path $Prefix "app.new"
    if (Test-Path $new) { Remove-Item $new -Recurse -Force }
    & $py -I -c "import sys, tarfile; tarfile.open(sys.argv[1]).extractall(sys.argv[2], filter='data')" (Join-Path $tmp "app.tar.gz") $new
    Check "Unpacking the code"
  } finally { Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue }

  Say "Python packages (a minute or two the first time)"
  $venv = Join-Path $Prefix "venv\Scripts\python.exe"
  if (-not (Test-Path $venv)) { & $py -m venv (Join-Path $Prefix "venv"); Check "Making the venv" }
  & $venv -m pip install -q --disable-pip-version-check --upgrade pip; Check "Updating pip"
  & $venv -m pip install -q --disable-pip-version-check -r (Join-Path $new "requirements-helper.txt"); Check "Installing packages"
  $app = Join-Path $Prefix "app"
  if (Test-Path $app) { Remove-Item $app -Recurse -Force }
  Move-Item $new $app

  if ($Join) {
    Say "Joining as $Name"
    Push-Location $app
    try { & $venv -m helper --engine $Engine --join $Join --name $Name --join-only; Check "Joining" } finally { Pop-Location }
  }

  Say "Access: the helper (LocalService) reads the code and keeps its settings; only it and administrators see its key"
  icacls $Prefix /grant "${LocalService}:(OI)(CI)RX" /T /Q | Out-Null; Check "Setting access to the code"
  icacls $Data /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "${LocalService}:(OI)(CI)M" /T /Q | Out-Null
  Check "Setting access to the settings"

  $argList = "-m helper --log `"$(Join-Path $Logs 'helper.log')`""
  if ($Workers -gt 0) { $argList += " --workers $Workers" }
  if ($NoTask) {
    Say "Installed. Start it with:"
    Write-Host "   cd `"$app`"; & `"$venv`" $argList"
  } else {
    Say "The `"$TaskName`" task (starts with the machine)"
    $action = New-ScheduledTaskAction -Execute $venv -Argument $argList -WorkingDirectory $app
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $principal = New-ScheduledTaskPrincipal -UserId "NT AUTHORITY\LOCALSERVICE" -LogonType ServiceAccount -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 `
      -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
      -MultipleInstances IgnoreNew -Priority 7
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
      -Description "Living World Engine helper machine: builds work for $Engine" -Force | Out-Null
    Start-ScheduledTask -TaskName $TaskName
    Say "Done: helping $Engine (log: $(Join-Path $Logs 'helper.log'))"
  }
} finally {
  Stop-Transcript | Out-Null
}

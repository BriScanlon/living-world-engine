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
$joined = Test-Path $Config  # a repair or upgrade runs this again with the .msi's (used) code
if (-not $Join -and -not $joined) { throw "Give a join code from the engine's Machines page: -Join CODE" }
New-Item -ItemType Directory -Force $Prefix, $Data, $Logs | Out-Null
Start-Transcript -Path (Join-Path $Logs "install.log") -Append | Out-Null
try {
  Say "Stopping the helper if it runs"
  if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $TaskName }
  Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($Prefix, "OrdinalIgnoreCase") } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

  $py = Join-Path $Prefix "python\python.exe"
  if (-not (Test-Path $py)) {
    # python.org's NuGet package: a whole Python in a zip, no installer. Its installer can't be used: it is an
    # installation itself, and Windows runs one at a time (the .msi running this is one).
    Say "Python $PythonVersion (python.org's package)"
    $unpack = Join-Path $env:TEMP ("lwe-python-" + [guid]::NewGuid())
    New-Item -ItemType Directory $unpack | Out-Null
    try {
      $zip = Join-Path $unpack "python.zip"
      Invoke-WebRequest "https://www.nuget.org/api/v2/package/python/$PythonVersion" -OutFile $zip -UseBasicParsing
      Expand-Archive $zip (Join-Path $unpack "pkg")
      $tools = Join-Path $unpack "pkg\tools"
      $sig = Get-AuthenticodeSignature (Join-Path $tools "python.exe")
      if ($sig.Status -ne "Valid" -or $sig.SignerCertificate.Subject -notmatch "Python Software Foundation") {
        throw "Python's signature didn't check out ($($sig.Status))"
      }
      $dir = Join-Path $Prefix "python"
      if (Test-Path $dir) { Remove-Item $dir -Recurse -Force }
      Move-Item $tools $dir
    } finally { Remove-Item $unpack -Recurse -Force -ErrorAction SilentlyContinue }
    & $py -c "import venv, ensurepip"; Check "Checking Python"
  }
  # it was unpacked in the temp folder and moved, which keeps the temp folder's permissions: take Program Files'
  icacls (Join-Path $Prefix "python") /reset /T /Q | Out-Null; Check "Setting access to Python"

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
  Remove-Item (Join-Path $Prefix "update-error.json") -ErrorAction SilentlyContinue  # fresh code: try updates again

  if ($Join -and $joined) {
    Say "Already joined: keeping this machine's key (uninstall first to join afresh)"
  } elseif ($Join) {
    Say "Joining as $Name"
    Push-Location $app
    try { & $venv -m helper --engine $Engine --join $Join --name $Name --join-only; Check "Joining" } finally { Pop-Location }
  }

  Say "Access: the helper (LocalService) updates its own code and keeps its settings; only it and administrators see its key"
  # On the folders only (what's inside inherits): /T would put (OI)(CI) entries on files, which can't hold them,
  # and with /inheritance:r leave the files with no entries at all (no one could read the key)
  # modify: helper.launch swaps in the engine's newer code itself (#144)
  icacls $Prefix /grant "${LocalService}:(OI)(CI)M" /Q | Out-Null; Check "Setting access to the code"
  icacls $Data /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "${LocalService}:(OI)(CI)M" /Q | Out-Null
  Check "Setting access to the settings"
  icacls (Join-Path $Data "*") /reset /T /Q | Out-Null
  Check "Setting access to the settings"

  # the launcher by its path, from the install folder: on Windows the venv's python.exe is a redirector that stays
  # running in the task's working folder, and the code folder couldn't be swapped while it sat there (#144)
  $argList = "`"$(Join-Path $app 'helper\launch.py')`" --log `"$(Join-Path $Logs 'helper.log')`""
  if ($Workers -gt 0) { $argList += " --workers $Workers" }
  if ($NoTask) {
    Say "Installed. Start it with:"
    Write-Host "   cd `"$Prefix`"; & `"$venv`" $argList"
  } else {
    Say "The `"$TaskName`" task (starts with the machine)"
    $action = New-ScheduledTaskAction -Execute $venv -Argument $argList -WorkingDirectory $Prefix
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

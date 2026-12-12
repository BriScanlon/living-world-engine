# A Living World Engine helper machine on Windows (epic #137, #141). The .msi from the engine's Machines page runs
# this (as SYSTEM); by hand, in an administrator PowerShell:
#
#   & ([scriptblock]::Create((irm @ENGINE@/api/agents/install.ps1))) -Join CODE [-Workers N]
#
# Installs its own Python (python.org, signature checked) and the engine's code under Program Files\LWE Helper, joins,
# and registers a scheduled task "LWE Helper" that starts with the machine as LocalService at below-normal priority.
# Run it again (without -Join) to update to the engine's code. Settings and logs: %ProgramData%\LivingWorldHelper.
# -Battlemap: also render battle maps (#159): Blender (blender.org, checksum and signature checked), its textures and
# models (Poly Haven, CC0), about 650 MB; the helper runs the battle-map worker on port 8095 (-BattlemapPort N), opens
# its port in the firewall (the engine and the table may be on other subnets), and the engine adds it to the battle-map farm.
param(
  [string]$Engine = "@ENGINE@",
  [string]$Join = "",
  [string]$Name = $env:COMPUTERNAME,
  [int]$Workers = 0,
  [string]$Prefix = (Join-Path $env:ProgramFiles "LWE Helper"),
  [switch]$NoTask,
  [switch]$Battlemap,
  [int]$BattlemapPort = 0
)
$ErrorActionPreference = "Stop"
$Join = $Join.Trim()  # the .msi passes " " for none
$ProgressPreference = "SilentlyContinue"  # Invoke-WebRequest crawls while it draws progress
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$PythonVersion = "3.13.11"
$BlenderVersion = "4.2.5"  # the version the battle-map worker is made for; sha256 as blender.org publishes it
$BlenderSha256 = "633a0e62734537cfc6a4244e856909ba0742f263d9fddccc72da9d250ba44ec3"
$FirewallRule = "LWE Helper battle maps"
if ($BattlemapPort -gt 0) { $Battlemap = $true }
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
  if ($Battlemap) {
    $blenderDir = Join-Path $Prefix "blender"
    $stamp = Join-Path $blenderDir ".version"
    if (-not (Test-Path $stamp) -or (Get-Content $stamp -Raw).Trim() -ne $BlenderVersion) {
      Say "Battle maps: Blender $BlenderVersion (blender.org, about 380 MB)"
      $unpack = Join-Path $env:TEMP ("lwe-blender-" + [guid]::NewGuid())
      New-Item -ItemType Directory $unpack | Out-Null
      try {
        $zip = Join-Path $unpack "blender.zip"
        Invoke-WebRequest "https://download.blender.org/release/Blender4.2/blender-$BlenderVersion-windows-x64.zip" -OutFile $zip -UseBasicParsing
        if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $BlenderSha256.ToUpper()) { throw "Blender's download doesn't match its checksum" }
        Expand-Archive $zip (Join-Path $unpack "pkg")
        $inner = Get-ChildItem (Join-Path $unpack "pkg") -Directory | Select-Object -First 1
        $sig = Get-AuthenticodeSignature (Join-Path $inner.FullName "blender.exe")
        if ($sig.Status -ne "Valid" -or $sig.SignerCertificate.Subject -notmatch "Blender") {
          throw "Blender's signature didn't check out ($($sig.Status))"
        }
        if (Test-Path $blenderDir) { Remove-Item $blenderDir -Recurse -Force }
        Move-Item $inner.FullName $blenderDir
        Set-Content $stamp $BlenderVersion -Encoding ascii
      } finally { Remove-Item $unpack -Recurse -Force -ErrorAction SilentlyContinue }
      icacls $blenderDir /reset /T /Q | Out-Null; Check "Setting access to Blender"
    }
    Say "Battle maps: the worker's packages, and textures and models from Poly Haven (CC0, about 260 MB the first time)"
    & $venv -m pip install -q --disable-pip-version-check -r (Join-Path $new "battlemap\requirements.txt"); Check "Installing the worker's packages"
    $env:BATTLEMAP_ASSETS = Join-Path $Prefix "battlemap-assets"
    & $venv (Join-Path $new "battlemap\scripts\fetch_assets.py") | Out-Null; Check "Fetching textures and models"
    Remove-Item Env:BATTLEMAP_ASSETS
  }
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

  if ($Battlemap) {
    Say "Battle maps: the worker's settings (its own key) and the firewall (its port; jobs need its key)"
    $port = if ($BattlemapPort -gt 0) { $BattlemapPort } else { 0 }
    & $venv -I -c @"
import json, os, secrets, sys
p, pre, data, port = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
c = json.load(open(p, encoding='utf-8'))
j = os.path.join
c.update(battlemap_blender=j(pre, 'blender', 'blender.exe'), battlemap_assets=j(pre, 'battlemap-assets'),
         battlemap_work=j(data, 'battlemap-work'), battlemap_key=c.get('battlemap_key') or secrets.token_urlsafe(24))
if port:
    c['battlemap_port'] = port
open(p, 'w', encoding='utf-8').write(json.dumps(c, indent=1))
"@ $Config $Prefix $Data $port
    Check "Writing the worker's settings"
    $listen = if ($BattlemapPort -gt 0) { $BattlemapPort } else { 8095 }
    Remove-NetFirewallRule -DisplayName $FirewallRule -ErrorAction SilentlyContinue
    New-NetFirewallRule -DisplayName $FirewallRule -Direction Inbound -Protocol TCP -LocalPort $listen -Action Allow `
      -Profile Any -Description "The battle-map worker the helper runs (#159)" | Out-Null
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

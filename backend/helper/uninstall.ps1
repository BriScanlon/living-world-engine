# Removes a Living World Engine helper machine installed by install.ps1 (or its .msi, which runs this when it is
# uninstalled): the task, its Python, the code and the settings. Remove the machine from the Machines page too.
#   & ([scriptblock]::Create((irm @ENGINE@/api/agents/uninstall.ps1)))
param([string]$Prefix = (Join-Path $env:ProgramFiles "LWE Helper"))
$ErrorActionPreference = "Continue"
$TaskName = "LWE Helper"
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
  Stop-ScheduledTask -TaskName $TaskName
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}
Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($Prefix, "OrdinalIgnoreCase") } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Remove-NetFirewallRule -DisplayName "LWE Helper battle maps" -ErrorAction SilentlyContinue  # #159
foreach ($d in "app", "app.new", "app.old", "venv", "python", "blender", "battlemap-assets") {
  $p = Join-Path $Prefix $d
  if (Test-Path $p) { Remove-Item $p -Recurse -Force -ErrorAction SilentlyContinue }
}
$data = Join-Path $env:ProgramData "LivingWorldHelper"
if (Test-Path $data) {
  # whatever its files' permissions have become, administrators can take them back, and then remove them
  takeown /F $data /R /A /D Y 2>&1 | Out-Null
  icacls $data /reset /T /C /Q 2>&1 | Out-Null
  Remove-Item $data -Recurse -Force -ErrorAction SilentlyContinue
}
Write-Host "Removed. Remove this machine from the engine's Machines page as well."
exit 0

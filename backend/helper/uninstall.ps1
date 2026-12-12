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
$setup = Join-Path $Prefix "python-setup.exe"
if (Test-Path $setup) { Start-Process $setup -Wait -ArgumentList "/quiet", "/uninstall" | Out-Null }
foreach ($d in "app", "app.new", "venv", "python", "python-setup.exe") {
  $p = Join-Path $Prefix $d
  if (Test-Path $p) { Remove-Item $p -Recurse -Force -ErrorAction SilentlyContinue }
}
Remove-Item (Join-Path $env:ProgramData "LivingWorldHelper") -Recurse -Force -ErrorAction SilentlyContinue
Write-Host "Removed. Remove this machine from the engine's Machines page as well."
exit 0

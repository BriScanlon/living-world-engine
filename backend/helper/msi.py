"""The Windows helper installer (#141): an .msi built by the engine with wixl (msitools), with the engine's address and
a join code baked in, so an admin downloads it from the Machines page and double-clicks it.

It holds only install.ps1 and uninstall.ps1 (in Program Files\\LWE Helper): a deferred custom action runs install.ps1 as
SYSTEM after the files are in place (it fetches Python and the engine's code, joins and registers the task); removing
the .msi runs uninstall.ps1 first. Repairing it runs install.ps1 again, which updates the code."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

UPGRADE_CODE = "6D3B0C52-8F47-4E0B-9B57-0C1D7A5E4C21"  # never change: it ties versions of the installer together
COMPONENT_GUID = "A4F1E7B2-3C59-4D8E-8A61-5B2F9C0D7E13"
VERSION = "1.0.0"
# wixl has no Directory= on custom actions: powershell.exe runs through a property (type 50, found on the system path)
ARGS = "-NoProfile -NonInteractive -ExecutionPolicy Bypass"


def wxs(engine: str, join: str = "", battlemap: bool = False) -> str:
    """The WiX source (wixl's WiX 3 dialect). ``battlemap``: the helper renders battle maps too (#159); BATTLEMAPPORT
    (0: no) can also be set on msiexec's command line."""
    run_install = (f'{ARGS} -File "[INSTALLDIR]install.ps1" -Engine "[ENGINE]" -Join "[JOIN]" -Workers [WORKERS]'
                   ' -BattlemapPort [BATTLEMAPPORT]')
    run_uninstall = f'{ARGS} -File "[INSTALLDIR]uninstall.ps1"'
    return f"""<?xml version="1.0" encoding="utf-8"?>
<Wix xmlns="http://schemas.microsoft.com/wix/2006/wi">
  <Product Id="*" Name="Living World Engine helper" Language="1033" Version="{VERSION}"
           Manufacturer="Living World Engine" UpgradeCode="{UPGRADE_CODE}">
    <Package InstallerVersion="500" Compressed="yes" InstallScope="perMachine"
             Description="Lets this PC take work from a Living World Engine server"/>
    <Media Id="1" Cabinet="helper.cab" EmbedCab="yes"/>
    <MajorUpgrade AllowSameVersionUpgrades="yes" DowngradeErrorMessage="A newer helper is already installed."/>
    <Property Id="ENGINE" Value={quoteattr(engine)}/>
    <Property Id="JOIN" Value={quoteattr(join or " ")}/>
    <Property Id="WORKERS" Value="0"/>
    <Property Id="BATTLEMAPPORT" Value="{8095 if battlemap else 0}"/>
    <Property Id="POWERSHELL" Value="powershell.exe"/>
    <Property Id="ARPNOMODIFY" Value="1"/>
    <Directory Id="TARGETDIR" Name="SourceDir">
      <Directory Id="ProgramFiles64Folder">
        <Directory Id="INSTALLDIR" Name="LWE Helper">
          <Component Id="Scripts" Guid="{COMPONENT_GUID}" Win64="yes">
            <File Id="InstallPs1" Name="install.ps1" Source="install.ps1" KeyPath="yes"/>
            <File Id="UninstallPs1" Name="uninstall.ps1" Source="uninstall.ps1"/>
          </Component>
        </Directory>
      </Directory>
    </Directory>
    <Feature Id="Main" Level="1"><ComponentRef Id="Scripts"/></Feature>
    <CustomAction Id="RunInstall" Property="POWERSHELL" Execute="deferred" Impersonate="no" Return="check"
                  ExeCommand={quoteattr(run_install)}/>
    <CustomAction Id="RunUninstall" Property="POWERSHELL" Execute="deferred" Impersonate="no" Return="ignore"
                  ExeCommand={quoteattr(run_uninstall)}/>
    <InstallExecuteSequence>
      <!-- numbers, not Before/After: with MajorUpgrade wixl put Before="RemoveFiles" ahead of InstallInitialize (1500),
           where a deferred action can't run (error 2762); RemoveFiles is 3500, InstallFiles 4000 -->
      <Custom Action="RunUninstall" Sequence="3490">REMOVE="ALL" AND NOT UPGRADINGPRODUCTCODE</Custom>
      <Custom Action="RunInstall" Sequence="4010">NOT REMOVE</Custom>
    </InstallExecuteSequence>
  </Product>
</Wix>
"""


def available() -> bool:
    return shutil.which("wixl") is not None


def build(engine: str, join: str = "", battlemap: bool = False) -> bytes:
    """The .msi for helpers of ``engine`` (a join code, if given, makes it a double-click install)."""
    here = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        for name in ("install.ps1", "uninstall.ps1"):
            text = (here / name).read_text(encoding="utf-8").replace("\r\n", "\n").replace("@ENGINE@", engine)
            (t / name).write_bytes(text.replace("\n", "\r\n").encode("utf-8-sig"))  # BOM: PowerShell 5.1 reads it as UTF-8
        (t / "helper.wxs").write_text(wxs(engine, join, battlemap), encoding="utf-8")
        subprocess.run(["wixl", "-a", "x64", "-o", str(t / "helper.msi"), str(t / "helper.wxs")], cwd=t, check=True,
                       capture_output=True, timeout=120)
        return (t / "helper.msi").read_bytes()

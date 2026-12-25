; OpenAuteur desktop app installer (Inno Setup 6). Built by installer/build.py, which passes
; /DAppVersion=<x.y.z> and /DAppDir=<electron-builder's win-unpacked folder>.
;
; Why Inno Setup and not electron-builder's NSIS target: NSIS generates its uninstaller by running a
; freshly built helper exe, and antivirus software (Trend Micro on the dev machine) blocks that, so the
; build fails. Inno Setup never runs what it builds.
;
; Per-user install into %LOCALAPPDATA%\Programs\OpenAuteur, no admin prompt. The app keeps all user data
; (projects, settings, Python environment, models) in %APPDATA%\OpenAuteur, which uninstall leaves alone.

#ifndef AppVersion
  #define AppVersion "0.2.1"
#endif
#ifndef AppDir
  #define AppDir "..\dist\desktop\win-unpacked"
#endif
; The browser-based 0.1.0 preview (installer/OpenAuteur.iss) used this AppId and the same folder.
#define PreviewAppId "{6B2E8C1F-7A4D-4E5B-9C3A-0F1D2E3B4A5C}"

#ifdef Edition
; AMD beta: its own identity, name and folder, so it can sit next to the main build.
#define AppIdGuid "{{3D7B91E4-6C2A-4F58-8E0B-5A1C9D2F7E46}"
#define AppTitle "OpenAuteur (AMD beta)"
#define InstallFolder "OpenAuteur-AMD"
#define OutName "OpenAuteur-AMD-Setup-"
#else
#define AppIdGuid "{{9F3C2A71-5E84-4B6D-A1C9-7D2E8F4B0C63}"
#define AppTitle "OpenAuteur"
#define InstallFolder "OpenAuteur"
#define OutName "OpenAuteur-Setup-"
#endif

[Setup]
AppId={#AppIdGuid}
AppName={#AppTitle}
AppVersion={#AppVersion}
AppPublisher=OpenAuteur contributors
AppPublisherURL=https://github.com/labjankiness/OpenAuteur
LicenseFile=..\LICENSE
DefaultDirName={localappdata}\Programs\{#InstallFolder}
DefaultGroupName={#AppTitle}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
; Always ask where to install (e.g. a second NVMe SSD instead of C:). Updates reuse the folder chosen first.
DisableDirPage=no
UsePreviousAppDir=yes
#ifdef Sign
; build.py --sign: Inno signs the setup and the uninstaller it generates (ISCC /Soasign=...)
SignTool=oasign
SignedUninstaller=yes
#endif
OutputBaseFilename={#OutName}{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayName={#AppTitle} {#AppVersion}
UninstallDisplayIcon={app}\OpenAuteur.exe
CloseApplications=yes

[Messages]
SelectDirBrowseLabel=To continue, click Next. To install on another drive (for example a second NVMe SSD), click Browse.%n%nComfyUI and its video models (15 GB or more) are installed into this folder too, later, from the Setup check.%n%n* Pick an SSD if you can. On a hard drive (HDD) models load much more slowly and renders take longer.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#AppDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\{#AppTitle}"; Filename: "{app}\OpenAuteur.exe"; WorkingDir: "{app}"
Name: "{group}\Uninstall {#AppTitle}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppTitle}"; Filename: "{app}\OpenAuteur.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\OpenAuteur.exe"; Description: "Start OpenAuteur"; Flags: postinstall nowait skipifsilent
; In-app update: the app starts this setup with /RELAUNCH=1 and /SILENT, so reopen OpenAuteur when it is done.
Filename: "{app}\OpenAuteur.exe"; Flags: nowait; Check: RelaunchRequested

[Code]
function RelaunchRequested: Boolean;
begin
  Result := ExpandConstant('{param:RELAUNCH|0}') = '1';
end;

// Earlier test builds installed into the same folder: the 0.1.0 browser preview (Inno Setup) and the
// 0.2.0 desktop build (electron-builder NSIS, registry key = its appId-derived GUID). Remove them first;
// both uninstallers leave the user's projects alone.
const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\';
  PreviewKey = '{#PreviewAppId}_is1';
  NsisKey = 'ac49ff00-2532-5a82-a6e9-3c92fddaaba3';

function UninstallerOf(Key: String): String;
var
  Cmd: String;
begin
  Result := '';
  if RegQueryStringValue(HKCU, UninstallKey + Key, 'UninstallString', Cmd) then
  begin
    // "C:\...\Uninstall OpenAuteur.exe" /currentuser -> the exe path only
    if (Length(Cmd) > 0) and (Cmd[1] = '"') then
    begin
      Delete(Cmd, 1, 1);
      Cmd := Copy(Cmd, 1, Pos('"', Cmd) - 1);
    end;
    Result := Cmd;
  end;
end;

procedure RunUninstaller(Exe, Params, Key: String);
var
  Code, Waited: Integer;
begin
  Exec(Exe, Params, '', SW_SHOW, ewWaitUntilTerminated, Code);
  // NSIS uninstallers re-launch themselves from %TEMP% and return at once: wait for the key to go.
  Waited := 0;
  while RegKeyExists(HKCU, UninstallKey + Key) and (Waited < 120) do
  begin
    Sleep(500);
    Waited := Waited + 1;
  end;
end;

function InitializeSetup(): Boolean;
var
  Preview, Nsis: String;
begin
  Result := True;
  Preview := UninstallerOf(PreviewKey);
  Nsis := UninstallerOf(NsisKey);
  if ((Preview = '') or not FileExists(Preview)) and ((Nsis = '') or not FileExists(Nsis)) then
    Exit;
  if MsgBox('An earlier OpenAuteur test version is installed in the same place.' + #13#10 +
      'Remove it first? Your projects and settings are kept.', mbConfirmation, MB_YESNO) <> IDYES then
  begin
    Result := False;
    Exit;
  end;
  // The preview kept projects inside its install folder; the NSIS uninstaller deletes that folder
  // recursively, so move them to the desktop app's data folder first.
  if (Preview <> '') and DirExists(ExtractFileDir(Preview) + '\backend\projects') then
  begin
    ForceDirectories(ExpandConstant('{userappdata}\OpenAuteur'));
    RenameFile(ExtractFileDir(Preview) + '\backend\projects', ExpandConstant('{userappdata}\OpenAuteur\projects-from-preview'));
  end;
  // Preview first: the NSIS uninstaller deletes the whole folder, the preview's unins000.exe included,
  // which would leave a stale 0.1.0 entry pointing at the new install's own unins000.exe.
  if (Preview <> '') and FileExists(Preview) then
    RunUninstaller(Preview, '/SILENT /NORESTART', PreviewKey);
  if (Nsis <> '') and FileExists(Nsis) then
    RunUninstaller(Nsis, '/S /currentuser', NsisKey);
  // Entries whose uninstaller is already gone are stale: drop them.
  if RegKeyExists(HKCU, UninstallKey + PreviewKey) and not FileExists(UninstallerOf(PreviewKey)) then
    RegDeleteKeyIncludingSubkeys(HKCU, UninstallKey + PreviewKey);
  if RegKeyExists(HKCU, UninstallKey + NsisKey) and not FileExists(UninstallerOf(NsisKey)) then
    RegDeleteKeyIncludingSubkeys(HKCU, UninstallKey + NsisKey);
end;

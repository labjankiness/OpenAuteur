; OpenAuteur Windows installer (Inno Setup 6). Build with installer/build.py, which passes
; /DAppVersion=<x.y.z> and /DStageDir=<staged app folder>.
;
; Per-user install into %LOCALAPPDATA%\Programs\OpenAuteur: no admin prompt, and the app can write its
; settings, projects and Python environment next to itself. Models and Python packages are NOT bundled:
; OpenAuteur.exe sets up Python on first start, and the in-app setup check lists the models to fetch.

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif
#ifndef StageDir
  #define StageDir "..\build\installer\stage"
#endif

[Setup]
AppId={{6B2E8C1F-7A4D-4E5B-9C3A-0F1D2E3B4A5C}
AppName=OpenAuteur
AppVersion={#AppVersion}
AppPublisher=OpenAuteur contributors
AppPublisherURL=https://github.com/labjankiness/OpenAuteur
DefaultDirName={localappdata}\Programs\OpenAuteur
DefaultGroupName=OpenAuteur
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
#ifdef Sign
; build.py --sign: Inno signs the setup and the uninstaller it generates (ISCC /Soasign=...)
SignTool=oasign
SignedUninstaller=yes
#endif
OutputBaseFilename=OpenAuteur-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayName=OpenAuteur {#AppVersion}
UninstallDisplayIcon={app}\OpenAuteur.exe

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\OpenAuteur"; Filename: "{app}\OpenAuteur.exe"; WorkingDir: "{app}"
Name: "{group}\Uninstall OpenAuteur"; Filename: "{uninstallexe}"
Name: "{autodesktop}\OpenAuteur"; Filename: "{app}\OpenAuteur.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\OpenAuteur.exe"; Description: "Start OpenAuteur (first start sets up Python, a few minutes)"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; Created after install by OpenAuteur.exe; the user's projects (backend\projects) and settings are kept.
Type: filesandordirs; Name: "{app}\backend\.venv"
Type: filesandordirs; Name: "{app}\backend\__pycache__"

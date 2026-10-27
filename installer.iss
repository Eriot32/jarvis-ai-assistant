; J.A.R.V.I.S. one-file Windows installer spec (Inno Setup 6).
; Build:  build_release.ps1  (invokes ISCC with /DAppVersion=x.y.z)
; Result: release/Setup_Jarvis_<version>.exe

#define AppName "J.A.R.V.I.S."
#define AppPublisher "Jarvis Project"
#define AppExeName "Jarvis.exe"

#ifndef AppVersion
#define AppVersion "0.0.0"
#endif

[Setup]
; Per-user install into LOCALAPPDATA: no admin prompt, the folder is always
; writable (the app keeps all settings/data inside it), and installer-extracted
; files do not inherit Mark of the Web, avoiding DLL-init blocks.
AppId={{8F1B4A9E-2C7D-4E22-9C44-6E9A21D3AB77}}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\Jarvis
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=release
OutputBaseFilename=Setup_Jarvis_{#AppVersion}
OutputManifestFile=Setup_Manifest_{#AppVersion}.txt
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppExeName}
UninstallFilesDir={app}

[Files]
; Stage: the PyInstaller onedir output (already stripped of data/, logs and
; caches by build_release.ps1 - this manifest must never contain them).
Source: "build_stage\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Dirs]
; The app's single data directory - survives upgrades and uninstall.
Name: "{app}\data"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "Shortcuts:"

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; The uninstaller removes what it installed; runtime-created files (the
; data/ folder) are deliberately left on disk and can be deleted by hand
; from Explorer afterwards.

; S1LF1 Windows installer (Inno Setup 6).
;
; build_release.ps1 compiles this with:
;   ISCC.exe installer.iss /DAppVersion=<version>
; and expects release\Setup_S1LF1_<version>.exe.
;
; Per-user install into %LOCALAPPDATA%\Programs\S1LF1: no admin rights, and
; data\ (settings, memory, logs) stays next to S1LF1.exe and survives both
; upgrades and uninstall. The AppId below is the upgrade identity: never
; change it, or every release will install side by side instead of upgrading.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

#define AppName "S1LF1"
#define AppPublisher "S1LF1 Project"
#define AppExeName "S1LF1.exe"
#define AppIconPath "app-icon.ico"

[Setup]
AppId={{8F1B4A9E-2C7D-4E22-9C44-6E9A21D3AB77}}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
VersionInfoVersion={#AppVersion}
VersionInfoCompany={#AppPublisher}
VersionInfoDescription={#AppName} Setup
VersionInfoProductName={#AppName}
VersionInfoProductVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\S1LF1
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
MinVersion=10.0
OutputDir=release
OutputBaseFilename=Setup_S1LF1_{#AppVersion}
OutputManifestFile=Setup_Manifest_{#AppVersion}.txt
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile={#AppIconPath}
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\{#AppExeName}
UninstallFilesDir={app}
CloseApplications=yes
RestartApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "build_stage\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Dirs]
; Created up front so the app always has a writable data folder. The
; uninstaller deliberately leaves it (and its contents) in place.
Name: "{app}\data"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

; No [UninstallDelete]: data\ holds the user's settings, history, logs and app
; catalog. Uninstalling the program must never delete it.
